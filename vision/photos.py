"""照片风险识别通道（M1 全景照 / M2 屋顶连接处 / M3 女儿墙 / M4 屋顶下车间）。

设计原则与备案证通道一致：**模型只负责"看到什么"，结论由代码按规则表判定**。
风险环境标签一律在代码侧做映射与兜底，避免模型漏报导致拒保场景漏检。
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import mean
from typing import Any, Iterable

from .vlm import VisionError, load_env, vision_json

# 命题给定的拒保环境标签
ENVIRONMENT_LABELS: tuple[str, ...] = (
    "涉水",
    "农田",
    "林业",
    "畜牧",
    "渔业",
    "滩涂",
    "山地",
    "沙漠化",
)

# 场景类型 → 材料编号：用于把"一堆照片"自动归类到 8 类材料
SCENE_TO_MATERIAL: dict[str, str] = {
    "电站全景照": "M1",
    "电站长景照": "M1",
    "电站远景照": "M1",
    "屋顶连接处": "M2",
    "女儿墙": "M3",
    "屋顶下车间": "M4",
    "电气与防雷": "M6",
    "逆变器铭牌": "M7",
    "汇流箱": "M7",
    "监控区域": "M8",
}

# 模型偶尔会给出不在枚举里的等价说法。按关键词兜底归位，宁可归到全景照
# 让核保人看得到，也不把照片丢进"无法归类"。
SCENE_KEYWORD_TO_MATERIAL: tuple[tuple[str, str], ...] = (
    ("全景", "M1"),
    ("长景", "M1"),
    ("远景", "M1"),
    ("电站", "M1"),
    ("车间", "M4"),
    ("女儿墙", "M3"),
    ("连接处", "M2"),
    ("电气", "M6"),
    ("防雷", "M6"),
    ("接地", "M6"),
    ("逆变器", "M7"),
    ("汇流", "M7"),
    ("铭牌", "M7"),
    ("监控", "M8"),
    ("摄像头", "M8"),
)


def material_for_scene(scene: str) -> str | None:
    """场景标签 → 材料编号：先精确匹配，再按关键词兜底。"""
    text = str(scene or "").strip()
    if not text:
        return None
    exact = SCENE_TO_MATERIAL.get(text)
    if exact:
        return exact
    for keyword, material_id in SCENE_KEYWORD_TO_MATERIAL:
        if keyword in text:
            return material_id
    return None

# 场景分类提示词（识别"这张照片属于哪类材料"，与风险环境判断分开）
CLASSIFY_PROMPT = """你是光伏电站照片分类助手。请观察这张照片，只输出 JSON，不要输出任何解释文字。

{
  "scene_type": "",
  "legible": true,
  "confidence": 0.0,
  "summary": "",
  "environment_labels": [],
  "installation_type": "",
  "array_obstruction": "none",
  "passage_blocked": false
}

要求：
- scene_type 只能从 ["电站全景照","屋顶连接处","女儿墙","屋顶下车间","电气与防雷","逆变器铭牌","汇流箱","监控区域","其他"] 里选。
- environment_labels 只能从 ["涉水","农田","林业","畜牧","渔业","滩涂","山地","沙漠化"] 里选，没有就留空数组。
- environment_labels 的判定口径（非常重要）：它判断的是"这座电站坐落在什么地貌上"，
  不是"画面背景里出现了什么"。厂房、园区、道路、停车场、屋顶、绿化带、零星的树木、
  远处的山影、屋顶上的水渍或湿滑地面，一律不计入任何标签；不确定就留空。
  屋顶光伏与厂区光伏绝大多数情况下应该是空数组，这是正常的，不要勉强归类。
- 但如果是地面电站（支架直接立在地面、水面、滩涂、农田上），必须准确标出所在地貌。
- installation_type 从 ["彩钢瓦屋顶","平屋顶","瓦片屋顶","车棚顶","地面","其他"] 里选。
- array_obstruction 填 none / minor / severe；passage_blocked 填 true/false。
- summary 用一句话说明照片里是什么（15 字以内）。
- confidence 填真实把握（0~1），不要保留模板里的 0.0。"""


def classify_scene(
    image_path: Path | str,
    tier: str = "balanced",
    use_cache: bool = True,
) -> tuple[str, dict[str, dict[str, Any]]]:
    """判断一张照片属于哪类材料，并返回归类后的模型观测。

    真实投保材料包是一堆扁平的照片，没有按材料编号分文件夹；
    这一步负责把它们自动归到 8 类材料上。

    只用**一条通道**：分类是粗任务（判断这是全景照还是车间照），一条足够；
    而每个型号一张照片要花 3~15 秒，扁平材料包里每张照片分类 + 识别各来一次，
    省掉一条通道就是省掉近一半的冷启动时间。关键判定（环境风险、铭牌）仍走双通道交叉验证。
    """
    from .engine import recognize, to_model_map

    result = recognize(
        image_path, CLASSIFY_PROMPT, tier=tier, use_cache=use_cache, max_channels=1
    )
    if not result.parsed:
        raise VisionError(f"{Path(image_path).name} 场景分类失败：{result.errors}")

    model_map = to_model_map(result.samples)
    scenes = [
        str((sample.get("parsed") or {}).get("scene_type") or "")
        for sample in result.samples
        if (sample.get("parsed") or {}).get("scene_type")
    ]
    if not scenes:
        return "其他", model_map
    scene = max(set(scenes), key=scenes.count)
    return scene, model_map

# 语义近似说法：模型常用这些词描述同一个风险环境，代码侧统一归一到上面的标签
ENVIRONMENT_ALIASES: dict[str, tuple[str, ...]] = {
    "涉水": (
        "涉水",
        "水体",
        "水面",
        "水域",
        "水上",
        "河面",
        "江面",
        "湖面",
        "海面",
        "海上",
        "鱼塘",
        "池塘",
        "水塘",
        "虾塘",
        "蟹塘",
        "养殖塘",
        "湖泊",
        "湖边",
        "河流",
        "河道",
        "水库",
        "沿海",
        "海边",
        "水渠",
        "滩头",
    ),
    "农田": ("农田", "耕地", "稻田", "水稻", "麦田", "菜地", "玉米地", "农地", "庄稼"),
    "林业": ("林业", "林地", "树林", "林区", "果园", "苗木"),
    "畜牧": ("畜牧", "牧场", "养殖场", "牛棚", "猪舍", "鸡舍", "羊圈"),
    "渔业": ("渔业", "鱼塘", "虾塘", "蟹塘", "网箱", "水产养殖", "养殖塘", "渔光"),
    "滩涂": ("滩涂", "滩地", "泥滩", "潮间带", "海滩", "滩区"),
    "山地": ("山地", "山坡", "丘陵", "山脚"),
    "沙漠化": ("沙漠", "荒漠", "沙地", "戈壁", "沙化"),
}

INSTALLATION_TYPES: tuple[str, ...] = (
    "彩钢瓦屋顶",
    "平屋顶",
    "瓦片屋顶",
    "车棚顶",
    "地面",
    "其他",
)

OBSTRUCTION_ORDER = {"none": 0, "minor": 1, "severe": 2}

# 安装类型的语义归一：模型常给出枚举之外的表述，代码统一收敛到命题口径
INSTALLATION_ALIASES: dict[str, tuple[str, ...]] = {
    "彩钢瓦屋顶": ("彩钢瓦", "彩钢板", "金属屋面", "钢构厂房", "钢结构屋顶"),
    "平屋顶": ("平屋顶", "平屋面", "水泥屋顶", "混凝土屋面", "水泥平顶", "水泥顶"),
    "瓦片屋顶": ("瓦片", "瓦房", "坡屋面", "坡屋顶", "斜屋顶", "琉璃瓦"),
    "车棚顶": ("车棚", "雨棚", "棚顶", "光伏车棚"),
    "地面": ("地面电站", "地面支架", "地面型", "地面"),
    "其他": ("水面", "水上", "漂浮", "浮筒", "渔光", "围墙", "立面"),
}

PROMPTS: dict[str, str] = {
    "M1": """你是光伏财产险核保助手。请仔细观察这张光伏电站照片，只输出 JSON，不要输出任何解释文字。

{
  "legible": true,
  "confidence": 0.0,
  "environment_labels": [],
  "environment_evidence": "",
  "array_obstruction": "none",
  "obstruction_evidence": "",
  "passage_blocked": false,
  "passage_cable_hazard": false,
  "passage_debris_ratio": 0,
  "passage_debris_blocks": false,
  "passage_evidence": "",
  "installation_type": "",
  "watermark": {"present": false, "date": "", "lat": "", "lon": ""},
  "panel_defects": [],
  "grounding_visible": true,
  "notes": ""
}

要求：
- confidence 填你对本次观察的把握（0 到 1 之间的小数），必须替换成真实数值，不要保留模板里的 0.0。
- environment_labels 只能从 ["涉水","农田","林业","畜牧","渔业","滩涂","山地","沙漠化"] 里选，按你实际看到的填，没有就留空数组。
- environment_labels 的判定口径（非常重要）：它判断的是"这座电站坐落在什么地貌上"，
  不是"画面背景里出现了什么"。厂房、园区、道路、停车场、屋顶、绿化带、零星的树木、
  远处的山影、屋顶上的水渍或湿滑地面，一律不计入任何标签；不确定就留空。
  屋顶光伏与厂区光伏绝大多数情况下应该是空数组，这是正常的，不要勉强归类。
- environment_evidence 用一句话说明依据，例如"照片左侧是鱼塘水面"。
- array_obstruction 填 none / minor / severe，指电池板是否被杂物、树木、建筑遮挡。
- passage_blocked 表示阵列间通道是否被阻塞到影响通行。
- passage_cable_hazard 表示通道里的线缆是否存在绊倒风险：线缆横跨通道、明显凸起、
  或者挡住通行路径，命中就填 true。
- passage_debris_ratio 填杂物占通道宽度的比例（0 到 1 之间的小数，例如 0.3 表示占三成），
  看不出比例就填 0，不要编。
- passage_debris_blocks 表示杂物是否已经影响通行（剩余有效宽度不够人正常通过时填 true）。
- installation_type 从 ["彩钢瓦屋顶","平屋顶","瓦片屋顶","车棚顶","地面","其他"] 里选。
- watermark 填照片上的日期与经纬度水印，没有就 present 为 false。
- panel_defects 填组件外观缺陷，只能从 ["背板变色","背板鼓包","组件弯曲","玻璃破损"] 里选，
  没有明显缺陷就留空数组；只在确实看得清时填写。
- grounding_visible 表示照片里能否看到防雷接地装置（接地扁铁、引下线、接地极）；看不清填 true。
- 只描述你确实看到的内容；看不清就在 notes 里说明。""",
    "M2": """你是光伏财产险核保助手。请仔细观察这张光伏组件与屋顶/支架连接处的照片，只输出 JSON。

{
  "legible": true,
  "confidence": 0.0,
  "installation_type": "",
  "installation_evidence": "",
  "environment_labels": [],
  "environment_evidence": "",
  "passage_blocked": false,
  "connection_condition": "",
  "support_defects": [],
  "roof_debris": [],
  "notes": ""
}

要求：
- confidence 填你对本次观察的把握（0 到 1 之间的小数），必须替换成真实数值，不要保留模板里的 0.0。
- installation_type 从 ["彩钢瓦屋顶","平屋顶","瓦片屋顶","车棚顶","地面","其他"] 里选。
- environment_labels 只能从 ["涉水","农田","林业","畜牧","渔业","滩涂","山地","沙漠化"] 里选，没有就留空数组。
- connection_condition 描述锚固、夹具、倾斜角是否规范。
- support_defects 填支架问题，只能从 ["支架弯曲","支架变形","支架锈蚀","支架缺失"] 里选，没有就留空数组。
- roof_debris 填屋顶杂物，只能从 ["鸟窝","杂物堆积","大面积积水"] 里选，没有就留空数组。
- 只描述你确实看到的内容。""",
    "M3": """你是光伏财产险核保助手。请仔细观察这张屋面女儿墙与围栏照片，只输出 JSON。

{
  "legible": true,
  "confidence": 0.0,
  "parapet_present": true,
  "fence_present": false,
  "drainage_ok": true,
  "drainage_outlet_present": true,
  "water_logged": false,
  "drainage_pipe_broken": false,
  "waterproof_damaged": false,
  "drainage_blocked": false,
  "evidence": "",
  "notes": ""
}

要求：
- confidence 填你对本次观察的把握（0 到 1 之间的小数），必须替换成真实数值，不要保留模板里的 0.0。
- parapet_present 表示是否有女儿墙：屋面边缘有没有一道高出屋面的矮墙（常见 0.5–1.5 米，顶部常有压顶/泛水）。只要照片里能看到屋面边缘有连续矮墙，就填 true；不要因为墙不高、被组件挡住一部分、或只拍到局部就填 false。
- fence_present 表示是否有围栏防护：屋面边缘有没有金属栏杆 / 防护栏。
- 排水设施按四个判据分别填，不要把四件事混成一个结论：
  drainage_outlet_present：屋面 / 女儿墙根部有没有排水口；
  drainage_blocked：排水口有没有被堵住、被组件支架或其他东西挡住；
  water_logged：排水沟或屋面上有没有积水；
  drainage_pipe_broken：排水管等排水设施有没有明显破裂。
- drainage_ok 只在上面四项都正常时填 true，否则填 false。
- waterproof_damaged 表示屋面防水层是否损坏。
- evidence 用一句话说明依据。只描述你确实看到的内容。""",
    "M4": """你是光伏财产险核保助手。请仔细观察这张屋顶下车间内部的照片，只输出 JSON。

{
  "legible": true,
  "confidence": 0.0,
  "combustibles": [],
  "hazardous_materials": [],
  "hazard_categories": [],
  "industrial_process": "",
  "fire_equipment_present": true,
  "storage_goods": [],
  "fire_load": "低",
  "hazardous_process": [],
  "clean_room": false,
  "structure_defects": [],
  "fire_system_note": "",
  "evidence": "",
  "notes": ""
}

要求：
- confidence 填你对本次观察的把握（0 到 1 之间的小数），必须替换成真实数值，不要保留模板里的 0.0。
- combustibles 填看到的易燃可燃物品，例如 ["纸箱","木材","布料","橡胶半成品"]，没有就留空数组。
- hazardous_materials 填看到的危险品，例如 ["油漆","溶剂","液化气罐"]，没有就留空数组。
- 请逐区扫描整张照片（地面、墙角、门外、棚下、角落），特别留意：黄色/红色金属桶或塑料桶（油类）、带阀门的钢瓶（气瓶）、化学品桶罐（溶剂/油漆）、成堆纸箱/木托盘/泡沫/塑料膜（可燃包装物）、成堆木材/布料/橡胶/塑料颗粒。只要画面里出现这类物品，即使数量不多也要填进 combustibles / hazardous_materials / hazard_categories，宁可多报不要漏报。
- hazard_categories 按下面这份清单归到类别，只能从
  ["油类","溶剂","油漆涂料","气体钢瓶","塑料制品","橡胶制品","木材纸品","纺织品",
   "可燃包装物","金属粉尘","电池及电池材料"] 里选，看到多久多选，没有就留空数组。
  对应关系：油类=汽油/柴油/润滑油/机油/液压油（油桶、铁桶、塑料桶、IBC 吨桶）；
  溶剂=稀释剂/香蕉水/丙酮/酒精/清洗剂（化学品桶、罐装容器）；
  油漆涂料=油漆桶/涂料桶/固化剂；气体钢瓶=氧气/乙炔/液化石油气/天然气瓶、气瓶笼；
  塑料制品=塑料颗粒/塑料箱/泡沫板；橡胶制品=大量堆放橡胶、轮胎、密封件；
  木材纸品=木托盘/纸箱/纸张/木材；纺织品=布料/棉花/纱线/成品服装；
  可燃包装物=大量集中堆放的纸箱/泡沫/塑料膜/木托盘；
  金属粉尘=镁、铝等可燃金属粉尘或粉末；电池及电池材料=锂电池/电芯/电芯箱/电池托盘。
- industrial_process 用一句话描述车间在做什么（例如"金属件装配"）。
- storage_goods 填仓库里存放的物品（如 ["塑料粒子","纸箱","成品家具"]），不是仓库就留空数组。
- fire_load 按堆放物品的可燃性与数量判断火灾荷载，只能填 ["低","中","高"]。
- hazardous_process 填危险工艺，只能从 ["化工","喷涂","粉尘","高温","易燃溶剂","锂电池"] 里选，没有就留空数组。
- clean_room 表示是否为洁净车间（半导体、医药等高洁净度车间）。
- structure_defects 填结构缺陷，只能从 ["梁柱裂缝","梁柱下挠","屋面变形"] 里选，没有就留空数组。
- fire_system_note 用一句话说明消防系统情况（如"有喷淋与烟感""只有灭火器"）。
- 只描述你确实看到的内容。""",
    "M8": """你是光伏财产险核保助手。请仔细观察这张电站监控覆盖照片，只输出 JSON。

{
  "legible": true,
  "confidence": 0.0,
  "monitoring_covered": true,
  "coverage_diagram_present": false,
  "coverage_note": "",
  "dead_angle": false,
  "evidence": ""
}

要求：
- monitoring_covered 表示照片中能否看到监控设施或监控画面。
- coverage_diagram_present 表示这张照片是不是"摄像头覆盖死角示意图 / 标注照"——
  即画面里画出了摄像头覆盖范围、盲区或标注点位的示意图。只拍到摄像头本体、
  监控屏幕画面、变电站围墙等，都填 false。承保优惠只认这类示意图 / 标注照。
- coverage_note 用一句话说明覆盖情况（例如"覆盖组件阵列与通道，屋顶角落存在盲区"）。
- dead_angle 表示监控角度是否存在明显死角（覆盖不到关键区域）。
- confidence 填你对本次观察的把握（0 到 1 之间的小数），必须替换成真实数值，不要保留模板里的 0.0。
- 只描述你确实看到的内容。""",
    "M6": """你是光伏财产险核保助手。请仔细观察这张光伏电站电气系统与防雷接地的照片，只输出 JSON。

{
  "legible": true,
  "confidence": 0.0,
  "cable_protection": "有保护",
  "surge_protector_present": true,
  "grounding_bolt_present": true,
  "evidence": "",
  "notes": ""
}

要求：
- confidence 填你对本次观察的把握（0 到 1 之间的小数），必须替换成真实数值，不要保留模板里的 0.0。
- cable_protection 只能填 ["有保护","未穿管或裸露","无法判断"]：线缆有穿管 / 桥架保护填"有保护"；
  裸露架空、或与尖锐边缘接触且无保护填"未穿管或裸露"；看不清填"无法判断"。
- 只评估**光伏系统自身**的线缆（组件到逆变器、逆变器到并网点这一段）。厂区里的电网高压架空线、变压器进出线、供电局线路不属于本项目范围，不要因为这些线裸露架空就填"未穿管或裸露"；如果画面里只有电网/变压器线路裸露、光伏自身线缆看不到，填"无法判断"。
- surge_protector_present 表示是否看到浪涌保护器；看不清填 true。
- grounding_bolt_present 表示是否看到专用接地螺栓 / 柜体门板接地连接；看不清填 true。
- evidence 用一句话说明依据（例如"直流线沿桥架敷设，未见裸露"）。只描述你确实看到的内容。""",
}


def _normalize(value: Any) -> str:
    return "".join(str(value or "").split())


# 背景类限定语：这些描述的是画面远处的景物，不代表电站坐落的地貌
BACKGROUND_MARKERS = ("背景", "远处", "远景", "周边", "周围", "旁边", "附近", "天际", "背后")

# 否定描述：这些从句里写的是"没有风险"，不能当风险证据
NEGATION_MARKERS = (
    "未见",
    "未发现",
    "未出现",
    "未观察到",
    "未看到",
    "未涉及",
    "未包含",
    "不属于",
    "不构成",
    "不在",
    "没有任何",
    "无任何",
    "没有发现",
    "不存在",
    "并无",
)

# 句首出现这些字，说明整句是否定/排除性陈述
NEGATION_PREFIXES = ("无", "未", "不", "非", "没")

# 描述里出现这些词，说明是地面电站——地貌类标签可信
GROUND_SITE_HINTS = ("地面电站", "地面光伏", "地面阵列", "地面安装", "地面型", "地面铺设")

# 描述里出现这些词，说明是屋面电站——地貌类标签不可信（那是背景景物）
ROOF_SITE_HINTS = (
    "屋顶",
    "屋面",
    "楼顶",
    "房顶",
    "彩钢瓦",
    "瓦片",
    "建筑顶部",
    "车棚",
    "棚顶",
)

# 描述"电站坐落的地形地貌"的标签：屋面电站不可能坐落在这类地貌上
TERRAIN_LABELS = frozenset(
    {"农田", "林业", "畜牧", "渔业", "滩涂", "山地", "沙漠化"}
)

# 涉水拒保要求证据里出现"大面积开阔水体"：江 / 河 / 湖 / 海 / 塘 / 水库等。
# 仅出现"水体 / 积水 / 水坑"这类泛化描述，多半是小水坑、屋顶积水，不构成涉水拒保。
LARGE_WATER_HINTS: tuple[str, ...] = (
    "江河",
    "河流",
    "河道",
    "江面",
    "河面",
    "湖泊",
    "湖面",
    "海面",
    "海上",
    "海边",
    "沿海",
    "水库",
    "水上",
    "漂浮",
    "鱼塘",
    "池塘",
    "水塘",
    "虾塘",
    "蟹塘",
    "养殖塘",
    "滩头",
)


def site_type_from_texts(texts: list[str]) -> str:
    """从模型的描述文字判断电站是地面电站还是屋面电站，判断不出返回 unknown。"""
    roof = sum(1 for text in texts if any(hint in text for hint in ROOF_SITE_HINTS))
    ground = sum(1 for text in texts if any(hint in text for hint in GROUND_SITE_HINTS))
    if ground > roof:
        return "ground"
    if roof > ground:
        return "roof"
    return "unknown"


# installation_type 是结构化的，比从描述文字里猜靠谱：模型说"彩钢瓦屋顶"就是屋面电站
ROOF_INSTALLATIONS = frozenset({"彩钢瓦屋顶", "平屋顶", "瓦片屋顶", "车棚顶", "屋顶"})
GROUND_INSTALLATIONS = frozenset({"地面"})

# 明确"不是屋顶 / 车棚"的安装类型特征词（命题只做屋顶式与车棚顶式）。
# 只有模型真的写出这些词才判"超出业务范围"，避免把无法归类的描述一律当成地面电站。
NON_ROOF_INSTALLATION_HINTS: tuple[str, ...] = (
    "地面电站",
    "地面光伏",
    "地面支架",
    "地面阵列",
    "地面安装",
    "地面型",
    "地面铺设",
    "水面",
    "水上",
    "漂浮",
    "浮筒",
    "渔光",
    "滩涂",
    "围墙",
    "立面",
    "幕墙",
)


def is_non_roof_installation(raw: Any) -> bool:
    """模型给出的安装类型是否明确属于"非屋顶 / 车棚"（超出本命题业务范围）。"""
    text = _normalize(raw)
    if not text:
        return False
    if text in ROOF_INSTALLATIONS:
        return False
    return any(hint in text for hint in NON_ROOF_INSTALLATION_HINTS)


def site_type_from_models(
    per_image: list[tuple[Path, dict[str, dict[str, Any]]]]
) -> str:
    """用 installation_type 判断场地类型（屋面 / 地面 / 未知）。"""
    roof = ground = 0
    for _, results in per_image:
        for data in results.values():
            install = str(data.get("installation_type") or "").strip()
            if install in ROOF_INSTALLATIONS:
                roof += 1
            elif install in GROUND_INSTALLATIONS:
                ground += 1
    if ground > roof:
        return "ground"
    if roof > ground:
        return "roof"
    return "unknown"


def detect_site_type(
    per_image: list[tuple[Path, dict[str, dict[str, Any]]]]
) -> str:
    """判断电站场地类型：roof（屋顶 / 车棚）/ ground（地面等非屋面）/ unknown。

    结构化字段 installation_type 优先，判断不出来再看描述文字。
    命题"只保屋顶式和车棚顶式"这条主判断标准要靠它落地。
    """
    kind = site_type_from_models(per_image)
    if kind != "unknown":
        return kind
    texts: list[str] = []
    for _, results in per_image:
        for data in results.values():
            texts.append(
                strip_background_clauses(
                    " ".join(
                        str(data.get(key) or "")
                        for key in (
                            "environment_evidence",
                            "installation_evidence",
                            "evidence",
                            "notes",
                            "summary",
                        )
                    )
                )
            )
    return site_type_from_texts(texts)


def strip_background_clauses(text: Any) -> str:
    """去掉"背景景物"与"否定描述"两类从句，只保留描述场地本体的部分。

    实测中模型会写"农村民居屋顶安装光伏板，背景为梯田山地"——电站装在村居屋顶，
    背景里的梯田和山并不构成高风险环境，这类从句必须排除，否则普通屋顶会被误判。

    否定句同理且更容易踩：「未见农田、林地、水域等任何地貌特征」「不属于任何指定地貌类型」
    这类句子里明明写着"没有风险"，但关键词匹配会命中"农田/林地/水域"，直接造成误拒保。
    （这是接入 OpenCode 免费模型后真实踩到的：同一个模型爱把否定结论写全，误报立刻出现。）
    """
    raw = str(text or "")
    # 这里**不能**用"、"切分：否定句常跨顿号列举，
    # "未见农田、林地、水域等任何地貌特征"是一个整体，切开就会漏出"林地/水域"变成误报
    parts = re.split(r"[，,。；;！!？?\n]", raw)
    kept = [
        part
        for part in parts
        if part
        and not any(marker in part for marker in BACKGROUND_MARKERS)
        and not any(marker in part for marker in NEGATION_MARKERS)
        # 句首否定：如"无涉水、农田等地貌""未发现风险""不属于任何地貌"
        and not part.lstrip().startswith(NEGATION_PREFIXES)
    ]
    return " ".join(kept)


def map_environment_labels(texts: Iterable[str]) -> dict[str, list[str]]:
    """把模型输出的标签与描述文字，归一到命题给定的风险环境标签。

    同时扫描"结构化标签"和"自然语言描述"，因为模型常有标签留空、
    但描述里写出风险的情况。
    """
    merged = " ".join(_normalize(text) for text in texts if text)
    hits: dict[str, list[str]] = {}
    for label, aliases in ENVIRONMENT_ALIASES.items():
        matched = [alias for alias in aliases if alias in merged]
        if matched:
            hits[label] = matched
    return hits


def normalize_installation_type(value: Any) -> str:
    """把模型给出的安装类型收敛到命题的枚举口径，无法判断时归为"其他"。"""
    text = _normalize(value)
    if not text:
        return ""
    for canonical, aliases in INSTALLATION_ALIASES.items():
        if text == canonical or any(alias in text for alias in aliases):
            return canonical
    if text in INSTALLATION_TYPES:
        return text
    return "其他"


def _parse_date(value: Any) -> date | None:
    text = _normalize(value)
    if not text:
        return None
    match = re.search(r"(\d{4})\D{1,2}(\d{1,2})\D{1,2}(\d{1,2})", text)
    if not match:
        return None
    year, month, day = (int(part) for part in match.groups())
    try:
        return date(year, month, day)
    except ValueError:
        return None


def watermark_within_days(
    watermark_date: Any, policy_start_date: Any, days: int = 15
) -> bool | None:
    """校验水印日期是否为起保前 N 日内；信息不足时返回 None。"""
    shot = _parse_date(watermark_date)
    start = _parse_date(policy_start_date)
    if shot is None or start is None:
        return None
    return start - timedelta(days=days) <= shot <= start


def _analyze_image(
    prompt: str,
    image_path: Path,
    providers: list[str],
    config: dict[str, str],
) -> tuple[dict[str, dict[str, Any]], dict[str, str], dict[str, float]]:
    results: dict[str, dict[str, Any]] = {}
    errors: dict[str, str] = {}
    latencies: dict[str, float] = {}
    for name in providers:
        try:
            data, elapsed = vision_json(name, image_path, prompt, config=config)
        except VisionError as error:
            errors[name] = str(error)
            continue
        results[name] = data
        latencies[name] = elapsed
    return results, errors, latencies


def _analyze_images(
    prompt: str,
    files: list[Path],
    providers: list[str],
    config: dict[str, str],
    max_workers: int = 6,
    tier: str = "balanced",
) -> tuple[
    list[tuple[Path, dict[str, dict[str, Any]]]],
    dict[str, str],
    dict[str, float],
]:
    """并行识别多张照片，走统一识别引擎（模型分档 + 多次采样投票 + 缓存）。

    以前这里直接调模型，结果 glm 免费档偶尔幻觉（把屋顶照片标成"山地"），
    同一批照片两次跑出不同结论——演示现场的致命问题。接入引擎后由投票压掉单次抖动。
    """
    from .engine import TIERS, recognize, to_model_map

    by_file: dict[Path, dict[str, dict[str, Any]]] = {}
    errors: dict[str, str] = {}
    latencies: dict[str, float] = {}

    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
        futures = {
            pool.submit(recognize, path, prompt, tier, True, providers, config): path
            for path in files
        }
        for future in as_completed(futures):
            path = futures[future]
            try:
                result = future.result()
            except VisionError as error:
                errors[path.name] = str(error)
                continue
            by_file[path] = to_model_map(result.samples)
            latencies[path.name] = result.latency_seconds
            for key, value in result.errors.items():
                errors[f"{path.name}:{key}"] = value

    return [(path, by_file[path]) for path in files], errors, latencies


def merge_environment(
    per_image: list[tuple[Path, dict[str, dict[str, Any]]]]
) -> dict[str, list[str]]:
    """三层判断汇总风险环境（依据 89 张真实照片 + 人工核验反复调出的口径）。

    第一层·文字命中：描述文字里出现风险词（已过滤"背景/远处"这类景物从句）→ 直接采信
    第二层·双模型一致：两个模型都给出同一标签 → 采信
    第三层·场地类型校验：描述能判断是地面电站 → 地貌类标签采信；
                          能判断是屋面电站 → 地貌类标签不可信（多半是背景景物）
    其余情况（单模型标签、描述无法印证、也判断不出场地类型）→ 不采信，避免误报

    这个组合是实测调出来的：一刀切要求"标签必须有描述支撑"会漏检 8 张（模型标签对、
    描述里没写标签字样）；一刀切"标签全采信"会误报 14 张（模型在屋顶照片上瞎勾山地林业）。
    三层判断同时把两者压到最低。
    """
    # 标签与描述按**照片**分组。这一步很关键：
    # "双模型一致"必须在同一张照片上成立。如果同一个模型在两张照片上都勾了"山地"，
    # 那不是两个模型一致，而是同一个模型的同一个误判出现了两次。
    # （评审材料包 A 就是这样被打成拒保的：glm 在两张全景照上都勾了"山地"，被当成了一致。）
    per_image_labels: list[list[tuple[list[str], str]]] = []
    texts: list[str] = []
    for _, results in per_image:
        entry: list[tuple[list[str], str]] = []
        for data in results.values():
            labels = [
                str(item).strip()
                for item in (data.get("environment_labels") or [])
                if str(item).strip()
            ]
            text = strip_background_clauses(
                " ".join(
                    str(data.get(key) or "")
                    for key in ("environment_evidence", "evidence", "notes", "summary")
                )
            )
            entry.append((labels, text))
            texts.append(text)
        per_image_labels.append(entry)

    # 第一层：文字命中
    merged = dict(map_environment_labels(texts))
    site_type = site_type_from_texts(texts)
    # installation_type 是结构化字段，比从描述里猜可靠；有它就覆盖文字判断
    install_site = site_type_from_models(per_image)
    if install_site != "unknown":
        site_type = install_site
    # 安装类型相互矛盾（同一批里既有屋顶 / 车棚、又有地面）时，结构化字段本身在打架。
    # 这种照片多半是特写（屋顶连接处、车间内部），单模型勾出的地貌标签不可直接拒保。
    roof_votes = ground_votes = 0
    for _, results in per_image:
        for data in results.values():
            install = str(data.get("installation_type") or "").strip()
            if install in ROOF_INSTALLATIONS:
                roof_votes += 1
            elif install in GROUND_INSTALLATIONS:
                ground_votes += 1
    installation_conflict = roof_votes > 0 and ground_votes > 0

    # 第二、三层：标签采信判断
    all_labels = {
        label
        for entry in per_image_labels
        for labels, _ in entry
        for label in labels
        if label in ENVIRONMENT_ALIASES
    }
    for label in all_labels:
        # 第二层：同一张照片上有几个模型都给出这个标签
        agreeing = max(
            (
                sum(1 for labels, _ in entry if label in labels)
                for entry in per_image_labels
            ),
            default=0,
        )
        # 描述文字支撑：必须是**提出该标签的那个模型自己**写出来的。
        # 拿另一个模型的描述去印证（尤其是另一个模型写的是"远处的山不构成遮挡"）
        # 会把否定句当成证据，反而制造误报。
        supported = any(
            label in map_environment_labels([text])
            for entry in per_image_labels
            for labels, text in entry
            if label in labels
        )

        if site_type == "roof" and label in TERRAIN_LABELS:
            # 屋面电站的地貌标签多半来自背景景物（远处的山、旁边的田），必须由描述文字
            # 直接印证才采信。注意"山坡"不在此列：业务复核人第二轮明确
            # "山坡地上的屋顶电站算山地风险"，而这类描述里一定会写出山坡/丘陵/山脚，
            # 所以能通过 description 支撑这一关，正常判拒保。
            accept = supported
        else:
            # 只有一条通道可用时（另一条欠费/未开通），第二层的"双模型一致"自然无法满足；
            # 这时靠第一层的描述文字命中（supported）与场地类型（ground）兜底。
            # 之所以不做"单通道就全采信"：实测那样会让 glm 在屋顶照片上瞎勾的
            # "涉水"直接变成拒保（涉水不在受屋面规则保护的地貌标签里）。
            accept = supported or agreeing >= 2 or site_type == "ground"

        if accept:
            merged.setdefault(label, [label])

    # 第一层文字命中也会产生标签，下面两道关卡把"小水坑 / 积水"与
    # "安装类型矛盾时单模型勾的地貌"这两类误报从最终结果里去掉。
    if "涉水" in merged:
        try:
            from engine.feedback import large_water_hints

            water_hints = large_water_hints()
        except Exception:  # noqa: BLE001 - 反馈库不可用时退回内置口径
            water_hints = LARGE_WATER_HINTS
        large_water = any(
            any(hint in text for hint in water_hints)
            for entry in per_image_labels
            for labels, text in entry
            if "涉水" in labels
        )
        if not large_water:
            del merged["涉水"]
    # 安装类型一旦矛盾（同一材料里既有屋顶 / 车棚、又有地面），说明其中有特写照片被
    # 误判成地面。此时地貌标签必须有"多模型在同一张照片上一致 + 非背景文字印证"，
    # 才允许直接拒保；否则只是小水坑 / 背景田地 / 远处山影这类误报。
    if installation_conflict:
        for label in list(merged):
            if label not in TERRAIN_LABELS:
                continue
            agreeing = max(
                (
                    sum(1 for labels, _ in entry if label in labels)
                    for entry in per_image_labels
                ),
                default=0,
            )
            supported = any(
                label in map_environment_labels([text])
                for entry in per_image_labels
                for labels, text in entry
                if label in labels
            )
            if not (agreeing >= 2 and supported):
                del merged[label]

    return merged


def cross_validation_note(
    per_image: list[tuple[Path, dict[str, dict[str, Any]]]]
) -> str:
    """交叉验证是否真的做成了：只有一条通道可用时提醒核保人。

    识别结果仍然采信（召回优先），但必须在报告里写明"这次只有一个模型在看"，
    不能让核保人误以为结论经过双模型验证。
    """
    counts = [len(results) for _, results in per_image if results]
    if not counts:
        return ""
    weakest = min(counts)
    if weakest >= 2:
        return ""
    return f"（注意：本次仅 {weakest} 个模型给出识别结果，未经双模型交叉验证，建议补拍或复核）"


def labels_without_text_support(
    per_image: list[tuple[Path, dict[str, dict[str, Any]]]]
) -> dict[str, list[str]]:
    """记录"标签没有描述支撑"的情况。

    这些标签**仍然会被采信**（召回优先），此处只做记录，供人工复核与调参参考。
    """
    unsupported_map: dict[str, list[str]] = {}
    for path, results in per_image:
        for name, data in results.items():
            claimed = [
                str(item).strip()
                for item in (data.get("environment_labels") or [])
                if str(item).strip()
            ]
            if not claimed:
                continue
            text = " ".join(
                str(data.get(key) or "")
                for key in ("environment_evidence", "evidence", "notes", "summary")
            )
            supported = set(map_environment_labels([strip_background_clauses(text)]))
            unsupported = [item for item in claimed if item not in supported]
            if unsupported:
                unsupported_map[f"{path.name}:{name}"] = unsupported
    return unsupported_map


def _worst_obstruction(
    per_image: list[tuple[Path, dict[str, dict[str, Any]]]]
) -> tuple[str, str]:
    worst = "none"
    evidence = ""
    for _, results in per_image:
        for data in results.values():
            level = str(data.get("array_obstruction") or "none").lower()
            if level not in OBSTRUCTION_ORDER:
                level = "none"
            if OBSTRUCTION_ORDER[level] > OBSTRUCTION_ORDER[worst]:
                worst = level
                evidence = str(data.get("obstruction_evidence") or "")
    return worst, evidence


def _any_true(
    per_image: list[tuple[Path, dict[str, dict[str, Any]]]], key: str
) -> bool:
    return any(
        bool(data.get(key))
        for _, results in per_image
        for data in results.values()
    )


def _collect_list(
    per_image: list[tuple[Path, dict[str, dict[str, Any]]]], key: str
) -> list[str]:
    """把多个模型、多张照片里同一个列表字段合并去重（阶段二缺陷类字段用）。"""
    merged: list[str] = []
    for _, results in per_image:
        for data in results.values():
            for item in data.get(key) or []:
                text = str(item).strip()
                if text and text not in merged:
                    merged.append(text)
    return merged


def _bool_votes(
    per_image: list[tuple[Path, dict[str, dict[str, Any]]]], key: str
) -> list[bool]:
    """收集布尔字段的投票，用于判断"所有模型都说没有"这种情况。"""
    votes: list[bool] = []
    for _, results in per_image:
        for data in results.values():
            if isinstance(data.get(key), bool):
                votes.append(bool(data[key]))
    return votes


def _all_illegible(
    per_image: list[tuple[Path, dict[str, dict[str, Any]]]]
) -> bool:
    """所有模型都说照片看不清（或过远、无法判断）时返回 True。

    业务复核人业务复核人的口径：图片模糊、过远、无法判断时不能硬出结论，转"建议补材"。
    """
    votes = _bool_votes(per_image, "legible")
    return bool(votes) and not any(votes)


def _max_number(
    per_image: list[tuple[Path, dict[str, dict[str, Any]]]], key: str
) -> float | None:
    """取多个模型、多张照片里同一个数值字段的最大值（阻塞率这类"取最严重"的字段）。"""
    values: list[float] = []
    for _, results in per_image:
        for data in results.values():
            raw = data.get(key)
            if isinstance(raw, (int, float)):
                value = float(raw)
                # 模型常把 30%（三成）写成 30，这里把 >1 的百分数收敛成比例
                values.append(value / 100 if value > 1 else value)
    return max(values) if values else None


def _min_confidence(
    per_image: list[tuple[Path, dict[str, dict[str, Any]]]]
) -> float:
    values = [
        value
        for _, results in per_image
        for data in results.values()
        if (value := _effective_confidence(data)) is not None
    ]
    return min(values) if values else 0.0


def _effective_confidence(data: dict[str, Any]) -> float | None:
    """提取模型给出的有效置信度。

    模型常把提示词模板里的 0.0 原样抄回来（等于没给），这种占位值要忽略，
    否则一张清晰照片也会被判成"待确认"。若照片本身看不清（legible=false），
    则保留 0 值，让系统按低置信度处理。
    """
    raw = data.get("confidence")
    if not isinstance(raw, (int, float)):
        return None
    value = float(raw)
    if value == 0 and data.get("legible", True):
        return None
    return value


def _first_value(
    per_image: list[tuple[Path, dict[str, dict[str, Any]]]], key: str
) -> Any:
    for _, results in per_image:
        for data in results.values():
            value = data.get(key)
            if value:
                return value
    return None


def _reject_hits(
    hits: dict[str, list[str]], reject_labels: Iterable[str]
) -> dict[str, list[str]]:
    allowed = {label for label in reject_labels}
    return {label: matched for label, matched in hits.items() if label in allowed}


# 火灾高风险行业特征词（官方阶段一：未按火灾高风险行业规则投保加费的，拦截或提示）。
# 这只是"没有投保信息可用时"的兜底判断；投保信息里填了 fire_risk_industry 就以它为准。
HIGH_FIRE_RISK_INDUSTRY_HINTS: tuple[str, ...] = (
    "化工",
    "橡塑",
    "橡胶",
    "塑料",
    "涂料",
    "油漆",
    "印刷",
    "纺织",
    "印染",
    "家具",
    "木材",
    "木制品",
    "造纸",
    "纸品",
    "包装",
    "锂电",
    "电池",
    "电子",
    "半导体",
    "喷涂",
    "危化",
    "石化",
    "制鞋",
    "皮革",
    "泡沫",
    "海绵",
    "沥青",
)

_TRUE_WORDS = frozenset({"是", "true", "yes", "y", "1", "高", "已加费", "已加收"})
_FALSE_WORDS = frozenset({"否", "false", "no", "n", "0", "低", "未加费", "未加收", "无"})


def _as_bool(value: Any) -> bool | None:
    """把投保信息里的"是/否""已加费/未加费"这类中文值转成布尔。

    转不出来就返回 None——按业务复核人的口径，任一条无法确认时只做提示，不拦截。
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if not text:
        return None
    if text in _TRUE_WORDS:
        return True
    if text in _FALSE_WORDS:
        return False
    if "未" in text or "没有" in text:
        return False
    if "已" in text or "是" in text:
        return True
    return None


def _fire_risk_verdict(
    applicant: dict[str, Any], hazard_categories: list[str]
) -> dict[str, Any]:
    """M4-2 火灾高风险行业校验：三条同时成立才拦截，否则只提示。

    业务复核人业务复核人确认的拦截条件：
      ① 明确属于高火灾风险行业；
      ② 规则明确规定必须加费；
      ③ 实际未加费。
    任一条不成立、或无法确认，都只做提示——避免把"信息没填全"当成"客户没加费"。
    """
    industry = str(
        applicant.get("industry") or applicant.get("industry_name") or ""
    ).strip()
    basis: list[str] = []

    high = _as_bool(applicant.get("fire_risk_industry"))
    if high is None:
        matched = [word for word in HIGH_FIRE_RISK_INDUSTRY_HINTS if word in industry]
        if matched:
            high = True
            basis.append(
                f"① 行业「{industry}」命中高火灾风险特征：{'、'.join(matched)}"
            )
        elif industry:
            high = False
            basis.append(f"① 行业「{industry}」未命中高火灾风险行业特征")
        else:
            basis.append("① 投保信息未填行业，无法确认是否属高火灾风险行业")
    else:
        basis.append(
            "① 投保信息标注为"
            + ("高火灾风险行业" if high else "非高火灾风险行业")
            + (f"（行业：{industry}）" if industry else "")
        )

    if hazard_categories:
        basis.append("车间已识别到易燃易爆品：" + "、".join(hazard_categories))

    required = _as_bool(applicant.get("fire_uplift_required"))
    if required is None:
        # 官方规则本身规定：属火灾高风险行业的须按规则加费
        required = high
    basis.append(
        "② 规则要求加费：" + {True: "是", False: "否", None: "无法确认"}[required]
    )

    applied = _as_bool(applicant.get("fire_uplift_applied"))
    basis.append(
        "③ 实际加费情况："
        + {True: "已加费", False: "未加费", None: "未提供，无法确认"}[applied]
    )

    if high is True and required is True and applied is False:
        signal = "unpaid"
        basis.append("三条同时成立 → 按拦截处理")
    elif high is False:
        signal = None
    else:
        signal = "unclear"
        if applied is None:
            basis.append("加费情况无法确认 → 只提示，请核保人核实")
        elif required is False:
            basis.append("规则未要求加费 → 只提示")
        else:
            basis.append("未同时满足三条 → 只提示，不拦截")

    return {"signal": signal, "quote": "；".join(basis)}


def _evidence_text(
    files: list[Path], data: dict[str, Any], key: str = "quote"
) -> str:
    return f"{files[0].name}：{data.get(key) or ''}" if key in data else str(files[0].name)


def analyze_material(
    material_id: str,
    image_paths: Iterable[Path | str],
    providers: list[str] | None = None,
    reject_labels: Iterable[str] | None = None,
    policy_start_date: Any = None,
    tier: str = "balanced",
    watermark_override: dict[str, Any] | None = None,
    applicant: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """识别一类材料的多张照片，产出规则引擎可消费的观测结果。

    watermark_override：由照片信息提取通道（photo_info）读出来的水印信息。
    它比场景识别的附带输出更细（有逐字原文和图片位置），M1-4 优先采用，
    避免出现"信息提取通道读到了日期、水印校验却说没有水印"的自相矛盾。

    applicant：投保单信息。M4-2 火灾高风险行业校验要拿行业与是否已加费来判三条同时成立，
    没有这个入参就只能给"提示"，给不出有依据的拦截。
    """
    material_id = material_id.upper()
    if material_id not in PROMPTS:
        raise VisionError(f"照片通道暂不支持材料 {material_id}")

    applicant = applicant or {}
    files = [Path(path) for path in image_paths]
    if not files:
        raise VisionError(f"{material_id} 没有传入照片")

    config = load_env()
    if providers is None:
        from .vlm import available_providers

        providers = available_providers(config)
    if not providers:
        raise VisionError("没有任何可用的视觉模型密钥")

    reject_labels = tuple(reject_labels or ENVIRONMENT_LABELS)
    prompt = PROMPTS[material_id]

    for path in files:
        if not path.exists():
            raise VisionError(f"照片不存在：{path}")

    per_image, errors, latencies = _analyze_images(
        prompt, files, list(providers), config, tier=tier
    )
    empty = [path.name for path, results in per_image if not results]
    if len(empty) == len(files):
        raise VisionError(f"{material_id} 全部照片识别失败：{errors}")

    environment = merge_environment(per_image)
    reject = _reject_hits(environment, reject_labels)
    confidence = _min_confidence(per_image)
    # 只有一条通道可用时，报告里必须说清楚，避免被当成"双模型验证过"
    channel_note = cross_validation_note(per_image)
    checks: dict[str, Any] = {}
    file_list = [str(path) for path in files]

    if material_id == "M1":
        # 主判断标准：只保屋顶式和车棚顶式。安装类型判定为地面 / 其他非屋面类型时直接拒保。
        raw_installation = _first_value(per_image, "installation_type")
        installation_type = normalize_installation_type(raw_installation)
        site_kind = detect_site_type(per_image)
        out_of_scope = site_kind == "ground"
        roof_site = site_kind == "roof"

        m1_1: dict[str, Any] = {"confidence": confidence}
        reject_detail = "、".join(
            f"{label}({matched[0]})" for label, matched in reject.items()
        )
        if out_of_scope and reject:
            # 既超出业务范围又命中高风险环境：两条证据都写进报告，不要互相盖掉
            m1_1["signal"] = "hit"
            m1_1["evidence"] = {
                "file": files[0].name,
                "location": "电站全景环境",
                "quote": (
                    f"识别为{installation_type or '地面（非屋顶 / 车棚）'}类型电站，"
                    "本命题只承保屋顶式与车棚顶式光伏，超出业务范围；"
                    f"同时命中高风险环境：{reject_detail}，直接拒保{channel_note}"
                ),
            }
        elif out_of_scope:
            m1_1["signal"] = "hit"
            m1_1["evidence"] = {
                "file": files[0].name,
                "location": "电站全景环境",
                "quote": (
                    f"识别为{installation_type or '地面（非屋顶 / 车棚）'}类型电站，"
                    "本命题只承保屋顶式与车棚顶式光伏，超出业务范围，直接拒保"
                    f"{channel_note}"
                ),
            }
        elif reject and roof_site:
            # 业务规则：环境风险看“光伏本体是否建在该地貌上”。
            # 屋顶式 / 车棚顶式即使周围有山地、农田，也只做披露提示，不直接拒保。
            m1_1["signal"] = "attention"
            m1_1["evidence"] = {
                "file": files[0].name,
                "location": "电站全景环境",
                "quote": (
                    f"安装类型为{installation_type or '屋顶式 / 车棚顶式'}，"
                    f"周围识别到{reject_detail}；但光伏组件未建在该地貌上，"
                    "作为环境披露提示，不直接拒保"
                    f"{channel_note}"
                ),
            }
        elif reject:
            m1_1["signal"] = "hit"
            m1_1["evidence"] = {
                "file": files[0].name,
                "location": "电站全景环境",
                "quote": f"识别到高风险环境：{reject_detail}{channel_note}",
            }
        else:
            m1_1["evidence"] = {
                "file": files[0].name,
                "location": "电站全景环境",
                "quote": (
                    f"安装类型{installation_type or '（未识别）'}属可承保范围"
                    f"（屋顶式 / 车棚顶式），未识别到涉水、农田、林业等高风险环境{channel_note}"
                ),
            }
        checks["M1-1"] = m1_1

        level, obstruction_evidence = _worst_obstruction(per_image)
        m1_2: dict[str, Any] = {
            "confidence": confidence,
            "evidence": {
                "file": files[0].name,
                "location": "电池板阵列",
                "quote": obstruction_evidence or f"遮挡程度：{level}",
            },
        }
        if level in {"minor", "severe"}:
            m1_2["signal"] = level
        checks["M1-2"] = m1_2

        blocked = _any_true(per_image, "passage_blocked")
        # 按业务复核人给的判据分档：线缆看绊倒风险，杂物看阻塞率与剩余有效宽度
        cable_hazard = _any_true(per_image, "passage_cable_hazard")
        debris_ratio = _max_number(per_image, "passage_debris_ratio")
        debris_blocks = _any_true(per_image, "passage_debris_blocks")
        blockage_notes: list[str] = []
        if cable_hazard:
            blockage_notes.append("线缆横跨通道 / 明显凸起，存在绊倒风险")
        if debris_ratio:
            blockage_notes.append(f"杂物占通道宽度约 {debris_ratio:.0%}")
        if debris_blocks:
            blockage_notes.append("剩余有效宽度不足以正常通行")
        if blocked and not blockage_notes:
            blockage_notes.append("通道被线缆或杂物阻塞")

        m1_3 = {
            "confidence": confidence,
            "evidence": {
                "file": files[0].name,
                "location": "阵列间通道",
                "quote": "；".join(blockage_notes) if blockage_notes else "通道畅通",
            },
        }
        if blockage_notes:
            m1_3["signal"] = "hit"
        elif _all_illegible(per_image):
            # 模糊 / 过远 / 角度不足时不许猜"通道畅通"，转建议补材
            m1_3["signal"] = "illegible"
            m1_3["evidence"]["quote"] = "照片模糊或拍摄过远，阵列间通道阻塞情况无法判断"
        checks["M1-3"] = m1_3

        watermark: dict[str, Any] = {}
        for _, results in per_image:
            for data in results.values():
                mark = data.get("watermark") or {}
                if isinstance(mark, dict) and mark.get("present"):
                    watermark = mark
                    break
            if watermark:
                break

        # 信息提取通道读到的水印信息更完整（带逐字原文与图片位置），优先采用
        if watermark_override:
            override = {
                key: value for key, value in watermark_override.items() if value
            }
            if override:
                watermark = {**watermark, **override, "present": True}

        m1_4: dict[str, Any] = {"confidence": confidence}
        has_date = bool(str(watermark.get("date") or "").strip())
        has_coords = bool(
            str(watermark.get("lat") or "").strip()
            and str(watermark.get("lon") or "").strip()
        )
        has_address = bool(
            str(watermark.get("address") or "").strip()
            or str(watermark.get("company_name") or "").strip()
        )
        if not watermark or not has_date or not (has_coords or has_address):
            m1_4["signal"] = "attention"
            if not watermark:
                note = "照片上没有读到日期与经纬度水印"
            elif not has_date and not (has_coords or has_address):
                note = "水印缺少拍摄日期，也没有可定位的经纬度或地址"
            elif not has_date:
                note = "水印缺少拍摄日期，无法判断是否在起保前 15 日内"
            else:
                note = "水印缺少经纬度，且没有读到可定位的地址"
            m1_4["evidence"] = {
                "file": files[0].name,
                "location": "照片水印",
                "quote": (
                    f"{note}；仅作风险提示：未提取到照片水印信息，"
                    "可能存在拟投保时间超过 15 日的风险，不直接转建议补材"
                ),
                "note": note,
            }
        else:
            within = watermark_within_days(
                watermark.get("date"), policy_start_date, days=15
            )
            m1_4["evidence"] = {
                "file": str(watermark.get("file") or files[0].name),
                "location": "照片水印（已定位）" if watermark.get("bbox") else "照片水印",
                "quote": (
                    f"水印日期 {watermark.get('date') or '-'}"
                    f"，经纬度 {watermark.get('lat') or '-'},{watermark.get('lon') or '-'}"
                ),
                "bbox": watermark.get("bbox"),
                "company_name": watermark.get("company_name") or "",
                "address": watermark.get("address") or "",
            }
            if within is False:
                m1_4["signal"] = "attention"
                shot = _parse_date(watermark.get("date"))
                start = _parse_date(policy_start_date)
                if shot is not None and start is not None:
                    gap = "早于起保前 15 日窗口" if shot < start else "晚于起保日"
                    window_text = f"，拍摄日期{gap}（相差 {(start - shot).days} 天）"
                else:
                    window_text = "，不在起保前 15 日窗口内"
                specific = (
                    f"水印日期不在起保前 15 日内：拍摄日期 "
                    f"{watermark.get('date') or '-'}，拟起保日 {policy_start_date or '-'}"
                    f"{window_text}"
                )
                m1_4["evidence"]["note"] = specific
                m1_4["evidence"]["quote"] = (
                    f"{m1_4['evidence']['quote']}；拟起保日 {policy_start_date}"
                    f"{window_text}；仅作风险提示：可能存在拟投保时间超过 15 日的风险，"
                    "不直接转建议补材"
                )
            else:
                m1_4["evidence"]["note"] = (
                    f"水印日期 {watermark.get('date') or '-'} 在起保前 15 日内"
                )
        checks["M1-4"] = m1_4

        # ---- 阶段二：组件外观缺陷（背板变色/鼓包/弯曲/玻璃破损） ----
        defects = _collect_list(per_image, "panel_defects")
        m1_5: dict[str, Any] = {"confidence": confidence}
        if defects:
            m1_5["signal"] = "hit"
            m1_5["evidence"] = {
                "file": files[0].name,
                "location": "组件外观",
                "quote": "组件外观异常：" + "、".join(defects),
            }
        else:
            m1_5["evidence"] = {
                "file": files[0].name,
                "location": "组件外观",
                "quote": "未见背板变色、鼓包、弯曲或玻璃破损",
            }
        checks["M1-5"] = m1_5

        # ---- 阶段二：防雷接地装置是否拍到 ----
        grounding_votes = _bool_votes(per_image, "grounding_visible")
        m1_6: dict[str, Any] = {"confidence": confidence}
        if grounding_votes and not any(grounding_votes):
            m1_6["signal"] = "missing"
            m1_6["evidence"] = {
                "file": files[0].name,
                "location": "全景照",
                "quote": "全景照中未见防雷接地装置，建议补充该角度照片",
            }
        else:
            m1_6["evidence"] = {
                "file": files[0].name,
                "location": "全景照",
                "quote": "照片中可见防雷接地装置",
            }
        checks["M1-6"] = m1_6

    elif material_id == "M2":
        raw_installation = _first_value(per_image, "installation_type")
        installation_type = normalize_installation_type(raw_installation)
        site_kind = detect_site_type(per_image)
        roof_site = site_kind == "roof"
        m2_1: dict[str, Any] = {
            "confidence": confidence,
            "evidence": {
                "file": files[0].name,
                "location": "组件与屋顶连接处",
                "quote": (
                    f"安装类型：{installation_type or '未识别'}"
                    + (
                        f"（模型原始输出：{raw_installation}）"
                        if raw_installation and raw_installation != installation_type
                        else ""
                    )
                ),
            },
        }
        # 业务复核人确认：命题只做屋顶式和车棚顶式，识别出"地面"等其他类型直接拒保
        if is_non_roof_installation(raw_installation):
            m2_1["signal"] = "out_of_scope"
            m2_1["evidence"]["quote"] = (
                f"{m2_1['evidence']['quote']}；非屋顶式 / 车棚顶式安装，"
                "超出本命题业务范围，直接拒保"
            )
        checks["M2-1"] = m2_1

        m2_2: dict[str, Any] = {"confidence": confidence}
        if reject and roof_site:
            detail = "、".join(
                f"{label}({matched[0]})" for label, matched in reject.items()
            )
            m2_2["signal"] = "attention"
            m2_2["evidence"] = {
                "file": files[0].name,
                "location": "屋顶安装环境",
                "quote": (
                    f"安装类型为{installation_type or '屋顶式 / 车棚顶式'}，"
                    f"周围识别到{detail}；但光伏组件未建在该地貌上，"
                    "作为环境披露提示，不直接拒保"
                ),
            }
        elif reject:
            detail = "、".join(
                f"{label}({matched[0]})" for label, matched in reject.items()
            )
            m2_2["signal"] = "hit"
            m2_2["evidence"] = {
                "file": files[0].name,
                "location": "屋顶安装环境",
                "quote": f"识别到高风险环境：{detail}",
            }
        else:
            m2_2["evidence"] = {"quote": "安装环境未发现高风险场景"}
        checks["M2-2"] = m2_2

        blocked = _any_true(per_image, "passage_blocked")
        m2_3: dict[str, Any] = {"confidence": confidence}
        if blocked:
            m2_3["signal"] = "hit"
            m2_3["evidence"] = {"quote": "通道被阻塞"}
        else:
            m2_3["evidence"] = {"quote": "通道畅通"}
        checks["M2-3"] = m2_3

        # ---- 阶段二：支架状态 / 屋顶杂物与积水 ----
        support_defects = _collect_list(per_image, "support_defects")
        m2_4: dict[str, Any] = {"confidence": confidence}
        if support_defects:
            m2_4["signal"] = "hit"
            m2_4["evidence"] = {
                "file": files[0].name,
                "location": "支架与连接处",
                "quote": "支架异常：" + "、".join(support_defects),
            }
        else:
            m2_4["evidence"] = {
                "file": files[0].name,
                "location": "支架与连接处",
                "quote": "未见支架弯曲、变形、大面积锈蚀或缺失",
            }
        checks["M2-4"] = m2_4

        roof_debris = _collect_list(per_image, "roof_debris")
        m2_5: dict[str, Any] = {"confidence": confidence}
        if roof_debris:
            m2_5["signal"] = "hit"
            m2_5["evidence"] = {
                "file": files[0].name,
                "location": "屋面",
                "quote": "屋面存在：" + "、".join(roof_debris),
            }
        else:
            m2_5["evidence"] = {
                "file": files[0].name,
                "location": "屋面",
                "quote": "未见鸟窝、杂物堆积或大面积积水",
            }
        checks["M2-5"] = m2_5

    elif material_id == "M3":
        parapet = _any_true(per_image, "parapet_present")
        fence = _any_true(per_image, "fence_present")
        evidence = _first_value(per_image, "evidence")
        m3_1: dict[str, Any] = {
            "confidence": confidence,
            "evidence": {"file": files[0].name, "quote": str(evidence or "")},
        }
        if not parapet and not fence:
            m3_1["signal"] = "missing"
        checks["M3-1"] = m3_1

        drainage_ok = _first_value(per_image, "drainage_ok")
        # 四个判据逐项看（业务复核人给的判据），命中哪项就在报告里写明哪项
        outlet_present = _first_value(per_image, "drainage_outlet_present")
        water_logged = _any_true(per_image, "water_logged")
        pipe_broken = _any_true(per_image, "drainage_pipe_broken")
        drainage_blocked = _any_true(per_image, "drainage_blocked")
        drainage_issues: list[str] = []
        if outlet_present is False:
            drainage_issues.append("未见排水口")
        if drainage_blocked:
            drainage_issues.append("排水口被堵住或被遮挡")
        if water_logged:
            drainage_issues.append("排水沟 / 屋面存在积水")
        if pipe_broken:
            drainage_issues.append("排水管等设施有明显破裂")
        if drainage_ok is False and not drainage_issues:
            drainage_issues.append("排水设施异常")

        m3_2 = {"confidence": confidence}
        if drainage_issues:
            m3_2["signal"] = "abnormal"
            m3_2["evidence"] = {
                "file": files[0].name,
                "location": "屋面排水设施",
                "quote": "；".join(drainage_issues),
            }
        else:
            m3_2["evidence"] = {
                "file": files[0].name,
                "location": "屋面排水设施",
                "quote": "排水口完好且未被遮挡，无积水、未见排水管破裂",
            }
        checks["M3-2"] = m3_2

        # ---- 阶段二：防水层与女儿墙根部排水口 ----
        waterproof_damaged = _first_value(per_image, "waterproof_damaged")
        drainage_blocked = _first_value(per_image, "drainage_blocked")
        m3_3: dict[str, Any] = {"confidence": confidence}
        if waterproof_damaged is True or drainage_blocked is True:
            m3_3["signal"] = "hit"
            reasons = []
            if waterproof_damaged is True:
                reasons.append("防水层损坏")
            if drainage_blocked is True:
                reasons.append("女儿墙根部无排水口或排水口被支架遮堵")
            m3_3["evidence"] = {
                "file": files[0].name,
                "location": "女儿墙与屋面",
                "quote": "；".join(reasons),
            }
        else:
            m3_3["evidence"] = {
                "file": files[0].name,
                "location": "女儿墙与屋面",
                "quote": "未见防水层损坏，排水口未被遮堵",
            }
        checks["M3-3"] = m3_3

        installation_type = None

    elif material_id == "M4":
        installation_type = None
        combustibles: list[str] = []
        hazardous: list[str] = []
        for _, results in per_image:
            for data in results.values():
                combustibles.extend(str(item) for item in (data.get("combustibles") or []))
                hazardous.extend(
                    str(item) for item in (data.get("hazardous_materials") or [])
                )
        m4_1: dict[str, Any] = {"confidence": confidence}
        # 易燃易爆品按业务复核人给的 11 类清单归类，报告里直接给类别，便于核保人对照
        hazard_categories = _collect_list(per_image, "hazard_categories")
        if combustibles or hazardous or hazard_categories:
            m4_1["signal"] = "hit"
            category_text = (
                f"命中类别：{'、'.join(hazard_categories)}；" if hazard_categories else ""
            )
            m4_1["evidence"] = {
                "file": files[0].name,
                "location": "车间内部",
                "quote": (
                    f"{category_text}"
                    f"易燃可燃物品：{'、'.join(dict.fromkeys(combustibles)) or '无'}；"
                    f"危险品：{'、'.join(dict.fromkeys(hazardous)) or '无'}"
                ),
            }
        else:
            m4_1["evidence"] = {
                "file": files[0].name,
                "location": "车间内部",
                "quote": "未发现清单内的易燃易爆品与危险品（油类、溶剂、气瓶、可燃包装物等）",
            }
        checks["M4-1"] = m4_1

        # ---- M4-2 火灾高风险行业校验：三条同时成立才拦截 ----
        fire_verdict = _fire_risk_verdict(applicant, hazard_categories)
        m4_2: dict[str, Any] = {
            "confidence": confidence,
            "evidence": {
                "file": files[0].name,
                "location": "车间 / 投保信息",
                "quote": fire_verdict["quote"],
            },
        }
        if fire_verdict["signal"]:
            m4_2["signal"] = fire_verdict["signal"]
        checks["M4-2"] = m4_2

        # ---- 阶段二：仓储物与危险工艺（官方："仓库类对仓储物识别，判断火灾荷载"、
        #      "危险工艺识别（化工等）"、"洁净车间识别（半导体等）"） ----
        storage_goods = _collect_list(per_image, "storage_goods")
        hazardous_process = _collect_list(per_image, "hazardous_process")
        fire_load = str(_first_value(per_image, "fire_load") or "")
        clean_room = _first_value(per_image, "clean_room")
        m4_3: dict[str, Any] = {"confidence": confidence}
        risky_storage = fire_load == "高" or bool(hazardous_process) or clean_room is True
        details: list[str] = []
        if storage_goods:
            details.append("仓储物：" + "、".join(storage_goods))
        if fire_load:
            details.append(f"火灾荷载：{fire_load}")
        if hazardous_process:
            details.append("危险工艺：" + "、".join(hazardous_process))
        if clean_room is True:
            details.append("洁净车间")
        if risky_storage:
            m4_3["signal"] = "hit"
            m4_3["evidence"] = {
                "file": files[0].name,
                "location": "车间内部",
                "quote": "；".join(details),
            }
        else:
            m4_3["evidence"] = {
                "file": files[0].name,
                "location": "车间内部",
                "quote": "；".join(details) or "未识别到高火灾荷载仓储物或危险工艺",
            }
        checks["M4-3"] = m4_3

        # ---- 阶段二：消防系统与建筑结构缺陷 ----
        structure_defects = _collect_list(per_image, "structure_defects")
        fire_system_note = _first_value(per_image, "fire_system_note")
        fire_equipment = _first_value(per_image, "fire_equipment_present")
        m4_4: dict[str, Any] = {"confidence": confidence}
        reasons: list[str] = []
        if structure_defects:
            reasons.append("结构缺陷：" + "、".join(structure_defects))
        if fire_equipment is False:
            reasons.append("车间内未见消防设施")
        if reasons:
            m4_4["signal"] = "hit"
            m4_4["evidence"] = {
                "file": files[0].name,
                "location": "车间内部",
                "quote": "；".join(reasons),
            }
        else:
            m4_4["evidence"] = {
                "file": files[0].name,
                "location": "车间内部",
                "quote": str(fire_system_note or "未见结构缺陷，车间消防设施可见"),
            }
        checks["M4-4"] = m4_4

    elif material_id == "M6":
        # ---- 阶段二：线缆保护与接地（官方口径：线缆未穿管/裸露且无浪涌保护器 → 不承保） ----
        installation_type = None
        cable_values = [
            str(data.get("cable_protection") or "").strip()
            for _, results in per_image
            for data in results.values()
            if str(data.get("cable_protection") or "").strip()
        ]
        unprotected = "未穿管或裸露" in cable_values
        evidence_text = _first_value(per_image, "evidence")
        m6_2: dict[str, Any] = {"confidence": confidence}
        if unprotected:
            m6_2["signal"] = "hit"
            m6_2["evidence"] = {
                "file": files[0].name,
                "location": "线缆敷设",
                "quote": f"线缆未穿管或裸露架空：{evidence_text or '见照片'}",
            }
        else:
            m6_2["evidence"] = {
                "file": files[0].name,
                "location": "线缆敷设",
                "quote": f"线缆有穿管或桥架保护：{evidence_text or '未见裸露'}",
            }
        checks["M6-2"] = m6_2

        surge_votes = _bool_votes(per_image, "surge_protector_present")
        bolt_votes = _bool_votes(per_image, "grounding_bolt_present")
        m6_3: dict[str, Any] = {"confidence": confidence}
        if (surge_votes and not any(surge_votes)) or (bolt_votes and not any(bolt_votes)):
            m6_3["signal"] = "missing"
            m6_3["evidence"] = {
                "file": files[0].name,
                "location": "接地与浪涌保护",
                "quote": "未见浪涌保护器或专用接地螺栓 / 柜体门板接地连接，建议补充该角度照片",
            }
        else:
            m6_3["evidence"] = {
                "file": files[0].name,
                "location": "接地与浪涌保护",
                "quote": "可见浪涌保护器与接地连接",
            }
        checks["M6-3"] = m6_3

    else:  # M8 监控区域
        installation_type = None
        covered = _any_true(per_image, "monitoring_covered")
        note = _first_value(per_image, "coverage_note")
        # 业务复核人确认：要拿承保优惠，必须提供摄像头覆盖死角示意图 / 标注照，
        # 只拍到摄像头本体不构成优惠依据
        diagram = _any_true(per_image, "coverage_diagram_present")
        m8_1 = {
            "confidence": confidence,
            "evidence": {
                "file": files[0].name,
                "location": "监控覆盖",
                "quote": str(note or ("有有效监控覆盖" if covered else "未看到有效监控覆盖")),
            },
        }
        if diagram:
            m8_1["signal"] = "hit"
            m8_1["evidence"]["quote"] = (
                f"{m8_1['evidence']['quote']}；已提供摄像头覆盖死角示意图 / 标注照，"
                "满足承保优惠依据"
            )
        else:
            m8_1["signal"] = "missing"
            if covered:
                m8_1["evidence"]["quote"] = (
                    f"{m8_1['evidence']['quote']}；但未提供摄像头覆盖死角示意图 / 标注照，"
                    "不构成承保优惠依据"
                )
        checks["M8-1"] = m8_1

        # ---- 阶段二：监控角度是否存在死角（承保优惠项相关） ----
        dead_angle = _first_value(per_image, "dead_angle")
        m8_2: dict[str, Any] = {"confidence": confidence}
        if dead_angle is True:
            m8_2["signal"] = "dead_angle"
            m8_2["evidence"] = {
                "file": files[0].name,
                "location": "监控覆盖",
                "quote": f"监控角度存在死角：{note or '覆盖不到关键区域'}",
            }
        else:
            m8_2["evidence"] = {
                "file": files[0].name,
                "location": "监控覆盖",
                "quote": "监控角度未见明显死角",
            }
        checks["M8-2"] = m8_2

    return {
        "id": material_id,
        "provided": True,
        "files": file_list,
        "confidence": confidence,
        "installation_type": installation_type,
        "checks": checks,
        "diagnostics": {
            "providers": list(providers),
            "latency_seconds": {key: round(value, 2) for key, value in latencies.items()},
            "errors": errors,
            "environment_hits": environment,
            "reject_hits": reject,
            "labels_without_text_support": labels_without_text_support(per_image),
            "raw": [
                {"file": path.name, "models": results}
                for path, results in per_image
            ],
        },
    }


def analyze_photos_as_case(
    material_images: dict[str, list[Path | str]],
    applicant: dict[str, Any] | None = None,
    providers: list[str] | None = None,
    reject_labels: Iterable[str] | None = None,
    case_id: str = "PHOTO-CASE",
) -> dict[str, Any]:
    """把多类材料照片批量识别成一个材料包结果，可直接喂给规则引擎。"""
    applicant = applicant or {}
    materials = []
    for material_id, images in material_images.items():
        materials.append(
            analyze_material(
                material_id,
                images,
                providers=providers,
                reject_labels=reject_labels,
                policy_start_date=applicant.get("policy_start_date"),
                applicant=applicant,
            )
        )
    return {
        "case_id": case_id,
        "applicant": applicant,
        "materials": materials,
    }
