"""照片信息提取通道：把照片上的水印、文字标注、铭牌等信息抽成结构化字段。

对应命题 M1-4（水印日期与经纬度）与 M7-1（铭牌型号），并按 KR5 的要求
为每条信息给出**在图片中的位置**（归一化坐标）。

设计要点：
1. 每条信息都带 `meaning`（这条信息是什么）、`value`（归一化后的值）、
   `bbox`（位置）与 `confidence`——没有位置的识别结果无法定位，等于没用
2. 提取结果只作为"建议值"与交叉验证的输入，不直接作为核保结论依据
3. 坐标统一成**归一化角点格式** [左上x, 左上y, 右下x, 右下y]（0~1），
   与图片实际尺寸解耦，前端据此在原图上画框
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Iterable

from .vlm import VisionError

PHOTO_INFO_PROMPT = """你是光伏核保信息提取助手。请找出这张照片上的所有标识信息（水印、文字标注、招牌、铭牌、贴纸等），只输出 JSON。

{
  "marks": [
    {
      "type": "水印",
      "content": "识别到的原文，逐字抄录",
      "meaning": "datetime",
      "value": "归一化后的值",
      "bbox": [0.72, 0.93, 0.97, 0.98],
      "confidence": 0.0
    }
  ],
  "visible_text": "",
  "notes": ""
}

meaning 只能从下列取值里选：
- company_name：公司名称 / 企业名称 / 项目单位（**必须同时给出 party，见下**）
- address：地址 / 地理位置 / 场所名称
- datetime：拍摄日期或时间
- coordinates：经纬度坐标
- equipment_brand：设备品牌
- equipment_model：设备型号（像 "JAM72D42-630W" 这样的字母数字型号）
- project_name：项目名称（如 "2.2MW屋顶分布式光伏发电项目"，**不是设备型号**）
- capacity：装机容量 / 功率
- other：其他文字信息

字段要求：
- **合同、协议、备案证、证件上往往有两方甚至三方，必须分别单独成条，不许只记一个。**
  每条 company_name 都要带 party，取值只能是：甲方 / 乙方 / 项目单位 / 供电公司 /
  施工单位 / 监理单位 / 其他。例如购售电合同上写着"甲方：国网嘉兴供电公司""乙方：示例包装制品有限公司"，
  就要输出两条 company_name，一条 party=甲方 值为"国网嘉兴供电公司"，
  另一条 party=乙方 值为"示例包装制品有限公司"；不要因为只想要一个名字就漏掉另一方。
- content 逐字抄录照片上的原文，不要改写、不要推测。
- value 为归一化后的值：datetime 用 YYYY-MM-DD HH:MM 格式；coordinates 拆成 "纬度,经度"；
  company_name / address / equipment_model 保留原文；看不清就留空字符串。
- bbox 是这条信息在图片中的位置，用**两个角点**表示：
  [左上角x, 左上角y, 右下角x, 右下角y]，**取值都是 0 到 1 之间的小数**（相对整张图片的比例）。
  例如水印条在图片右下角、占右下角一小块，就是 [0.70, 0.90, 0.98, 0.98]。
  注意右下角的数值一定要**大于**左上角，不要把宽度和高度填进来。
- 公司名称和地址**必须分成两条 mark**：meaning=company_name 的 value 只放公司名称，
  meaning=address 的 value 只放地址，不要把两者拼在同一段文字里。
  如果水印上写的是"广东省佛山市高明区蓬山路82号示例新能源科技有限公司"，
  就输出两条：address 的 value 是"广东省佛山市高明区蓬山路82号"，
  company_name 的 value 是"示例新能源科技有限公司"。
- confidence 填你对这条信息识别的把握（0~1），不要保留模板里的 0.0。
- 只有明显是型号的字符串才标 equipment_model；"XX屋顶分布式光伏发电项目"这类是 project_name，
  不是型号。拿不准宁可不标 equipment_model。
- 如果照片上没有任何标识信息，marks 留空数组。
- 只填你确实看到的内容，不要根据常识补充。"""


def _normalize_bbox(raw: Any) -> list[float] | None:
    """把模型给的坐标收敛成统一的**角点格式** [左上x, 左上y, 右下x, 右下y]。

    实测模型返回的格式不固定：有的按提示词给 [x, y, 宽, 高]，有的直接给两个角点，
    两种都在真实数据里出现过（同一批照片里都有）。所以这里做兼容：
      1. 若第 3、4 个数分别大于第 1、2 个数，先按角点理解；
      2. 否则按 [x, y, 宽, 高] 换算成角点。
    像素坐标（明显大于 1）无法安全折算，直接丢弃——没有位置的框没法在界面上定位。
    """
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    try:
        values = [float(item) for item in raw]
    except (TypeError, ValueError):
        return None
    # 像素坐标（或离谱的数值）不能当成比例用
    if max(values) > 1.5 or min(values) < -0.5:
        return None

    x0, y0, third, fourth = values
    if third > x0 and fourth > y0:
        x1, y1 = third, fourth
    else:
        x1, y1 = x0 + third, y0 + fourth

    x0, x1 = sorted((min(max(x0, 0.0), 1.0), min(max(x1, 0.0), 1.0)))
    y0, y1 = sorted((min(max(y0, 0.0), 1.0), min(max(y1, 0.0), 1.0)))
    # 退化成一条线或一个点的框没法展示，按无效处理
    if x1 - x0 < 0.004 or y1 - y0 < 0.004:
        return None
    return [round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4)]


def extract_photo_info(
    image_paths: Iterable[Path | str],
    tier: str = "balanced",
    use_cache: bool = True,
) -> dict[str, Any]:
    """从一张或多张照片里提取标识信息，并按类型归并。"""
    from .engine import recognize

    files = [Path(path) for path in image_paths]
    marks: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    latencies: dict[str, float] = {}

    for path in files:
        if not path.exists():
            raise VisionError(f"照片不存在：{path}")

    # 逐张照片并行提取。
    # 原来是 for 循环串行跑的：一张照片一次调用要十秒上下，十七张照片就四分钟，
    # 这是冷启动最耗时的一段。改成并行后按原顺序合并，结论不变、时间按并发度摊薄。
    results: list[tuple[Path, Any]] = []
    if files:
        with ThreadPoolExecutor(max_workers=min(5, len(files))) as pool:
            futures = {
                pool.submit(recognize, path, PHOTO_INFO_PROMPT, tier=tier, use_cache=use_cache): path
                for path in files
            }
            for future in as_completed(futures):
                results.append((futures[future], future))
        order = {path: index for index, path in enumerate(files)}
        results.sort(key=lambda item: order[item[0]])

    for path, future in results:
        try:
            result = future.result()
        except Exception as error:  # noqa: BLE001 - 单张照片失败不拖垮整批
            errors[path.name] = f"{type(error).__name__}: {error}"
            continue
        latencies[path.name] = result.latency_seconds
        if not result.parsed:
            errors[path.name] = str(result.errors)
            continue
        # 多次采样时取全部结果合并（信息提取宁可多留，后续按置信度筛）
        for sample in result.samples:
            parsed = sample.get("parsed") or {}
            for mark in parsed.get("marks") or []:
                if not isinstance(mark, dict):
                    continue
                bbox = _normalize_bbox(mark.get("bbox"))
                marks.append(
                    {
                        "file": path.name,
                        # 备案证常叫"电网备案证.png"，单看文件名分不出它是 M5；
                        # 保留材料编号，供身份来源过滤和一致性核验使用。
                        "material_id": path.parent.name,
                        "type": str(mark.get("type") or "").strip(),
                        "content": str(mark.get("content") or "").strip(),
                        "meaning": str(mark.get("meaning") or "").strip(),
                        "value": str(mark.get("value") or "").strip(),
                        # 合同 / 备案证上的"这一方是谁"：甲方、乙方、项目单位、供电公司……
                        # 没有它就分不清"国网嘉兴供电公司"和"示例包装制品有限公司"谁是被保人
                        "party": str(mark.get("party") or "").strip(),
                        "bbox": bbox,
                        "confidence": (
                            float(mark["confidence"])
                            if isinstance(mark.get("confidence"), (int, float))
                            else None
                        ),
                        "provider": sample.get("provider"),
                    }
                )

    return {
        "marks": marks,
        "by_meaning": group_by_meaning(marks),
        "latency_seconds": {key: round(value, 2) for key, value in latencies.items()},
        "errors": errors,
    }


def group_by_meaning(marks: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """按信息类型分组：同一个 meaning 可能被多张照片、多个模型读到。"""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for mark in marks:
        meaning = mark.get("meaning") or "other"
        if not mark.get("value") and not mark.get("content"):
            continue
        grouped.setdefault(meaning, []).append(mark)
    return grouped


def best_value(
    grouped: dict[str, list[dict[str, Any]]], meaning: str
) -> dict[str, Any] | None:
    """在同一类型的信息里挑最可信的一条（置信度优先，带位置优先）。"""
    items = [item for item in grouped.get(meaning, []) if item.get("value")]
    if not items:
        return None
    return max(
        items,
        key=lambda item: (
            item.get("confidence") or 0,
            1 if item.get("bbox") else 0,
        ),
    )


def as_suggested_fields(info: dict[str, Any]) -> dict[str, Any]:
    """把提取结果整理成"建议填充值 + 来源 + 位置"的结构。"""
    grouped = info.get("by_meaning") or {}
    mapping = {
        "address": "insured_address",
        "datetime": "photo_datetime",
        "coordinates": "photo_coordinates",
        "equipment_model": "equipment_model",
        "equipment_brand": "equipment_brand",
        "capacity": "capacity",
        "project_name": "project_name",
    }
    suggested: dict[str, Any] = {}
    # 公司名单独挑：合同 / 备案证上往往有两三方，得按"谁是被保人"来挑，不能随便取一条最可信的
    company = pick_company(grouped)
    if company:
        suggested["insured_name"] = {
            "value": company["value"],
            "raw_text": company.get("content"),
            "file": company.get("file"),
            "material_id": company.get("material_id"),
            "bbox": company.get("bbox"),
            "confidence": company.get("confidence"),
            "source": "照片识别（建议人工确认）",
            "party": company.get("party") or "",
            "is_utility": is_utility(str(company["value"])),
            "other_parties": [
                {
                    "value": item["value"],
                    "party": item.get("party") or "",
                    "file": item.get("file"),
                    "material_id": item.get("material_id"),
                }
                for item in grouped.get("company_name", [])
                if item.get("value") and item is not company
            ][:4],
            "agreement": len(
                {item["value"] for item in grouped.get("company_name", []) if item.get("value")}
            ),
        }
    for meaning, field in mapping.items():
        best = best_value(grouped, meaning)
        if not best:
            continue
        if meaning == "equipment_model" and not looks_like_model(str(best["value"])):
            # 备案证 / 合同上的文号经常被模型当成"型号"，这类值不要填进设备型号字段
            continue
        suggested[field] = {
            "value": best["value"],
            "raw_text": best.get("content"),
            "file": best.get("file"),
            "material_id": best.get("material_id"),
            "bbox": best.get("bbox"),
            "confidence": best.get("confidence"),
            "source": "照片识别（建议人工确认）",
            "agreement": len(
                {item["value"] for item in grouped.get(meaning, []) if item.get("value")}
            ),
        }
    return suggested


# 合同、备案证上出现的公司可能有好几方，只有项目业主那一方才是被保人。
# 关键：**不能按"甲方/乙方"这种位置标签猜**——同一份材料里，标签的含义会变：
#   · 购售电合同（购电方甲方 / 售电方乙方）：甲方是业主，乙方才是供电公司
#   · 并网调度协议（甲方供电公司 / 乙方项目单位）：正好反过来
# 所以要读每一方"到底是什么身份"：写的是购电方、用电方、项目单位的是被保人；
# 写的是售电方、供电方、电网经营企业，或者名字本身就是电网公司的，就不是。
# （2026-10-12 在这上面判错过两次：把合同的"甲方：国网嘉兴供电公司"当成被保人，
#   又拿它去和投保单比对报"不一致"，把合规标的判成了建议补材。）
PROJECT_PARTY_ROLES = ("购电方", "用电方", "项目单位", "项目公司", "业主", "被保人", "投资方", "承租人", "用电客户")
UTILITY_PARTY_ROLES = ("售电方", "供电方", "电网经营企业", "发电方", "电网企业", "电能供应")
UTILITY_MARKERS = ("国网", "南方电网", "供电公司", "供电局", "电力公司", "电业局", "电网")

# 相机 / App 的水印经常出现在照片角上，它不是公司名：
# 实测把 "WORKBUDDY"、"豆包 AI 生成" 这类当成公司名挑进被保人候选，会污染交叉验证。
APP_WATERMARK_MARKERS = (
    "WORKBUDDY", "HUAWEI", "华为", "XIAOMI", "小米", "REDMI", "iPhone", "DJI", "OPPO", "VIVO",
    "豆包", "即梦", "美图", "轻颜", "相机", "水印相机", "AI 生成", "AI生成",
)
# 公司名应该带这些后缀之一，否则不参与"被保人"候选（挡掉 App 名、路牌名等噪声）
COMPANY_NAME_SUFFIXES = (
    "公司", "厂", "集团", "合作社", "事务所", "研究院", "学院", "大学", "中心",
    "商行", "商店", "农场", "电站", "电站有限公司", "企业",
)


def looks_like_company(name: str) -> bool:
    """这个名字像不像"企业"（用来挡掉相机 App 水印、路牌之类的噪声）。"""
    text = (name or "").strip()
    if len(text) < 4:
        return False
    upper = text.upper()
    if any(marker.upper() in upper for marker in APP_WATERMARK_MARKERS):
        return False
    if any(suffix in text for suffix in COMPANY_NAME_SUFFIXES):
        return True
    # 没有常见后缀，但通篇是中文、又带"省/市/县"这类字组织感的名字，也算企业
    has_cjk = any("\u4e00" <= char <= "\u9fff" for char in text)
    return has_cjk and len(text) >= 6


def is_utility(name: str) -> bool:
    """这个名字是不是电网 / 供电公司（合同的另一方）。"""
    return any(marker in (name or "") for marker in UTILITY_MARKERS)


# 型号长这样：字母 + 数字混排（JAM72D42-630W、LR7-72HVD-640M），不会有中文和文号特征词
DOCUMENT_NUMBER_MARKERS = ("协议", "合同", "备案", "编号", "文号", "GRID", "NO.", "№", "证字", "号")


def looks_like_model(value: str) -> bool:
    """值看着像不像组件 / 设备型号（用来挡掉把备案证文号当成型号的情况）。"""
    text = (value or "").strip()
    if len(text) < 4 or len(text) > 32:
        return False
    if any("\u4e00" <= char <= "\u9fff" for char in text):
        return False
    if any(marker in text.upper() for marker in DOCUMENT_NUMBER_MARKERS):
        return False
    return any(char.isdigit() for char in text) and any(char.isalpha() for char in text)


IDENTITY_FILE_RE = re.compile(r"(^|[/\\])M[15]([/\\-]|$)")


def _is_identity_file(file: Any, material_id: Any = "") -> bool:
    """只有电站全景（M1）和备案证/并网许可（M5）能作为被保人身份来源。

    M2/M3/M4/M6 是安装现场照片，水印里出现安装商、施工队、相册 App 很常见；
    M7 逆变压器铭牌上的华为/阳光电源等是设备厂商。把这些当“另一家投保企业”
    会造成材料一致性误报，进而把本来能承保的案件压成建议补材。
    """

    if str(material_id or "") in {"M1", "M5"}:
        return True
    return bool(IDENTITY_FILE_RE.search(str(file or "").replace("\\", "/")))


def pick_company(grouped: dict[str, list[dict[str, Any]]]) -> dict[str, Any] | None:
    """从照片读到的公司名里挑"最可能是被保人"的那一个。

    打分规则：带"乙方 / 项目单位 / 业主"这类角色加分；写着"甲方"扣一点（购售电合同里
    甲方通常就是供电公司）；名字本身是电网公司的一票扣到底。分不出高下时比置信度。
    """
    items = [
        item
        for item in grouped.get("company_name", [])
        if str(item.get("value") or "").strip()
        and _is_identity_file(item.get("file"), item.get("material_id"))
        and looks_like_company(str(item["value"]))
    ]
    if not items:
        return None

    def score(item: dict[str, Any]) -> float:
        name = str(item.get("value") or "")
        party = str(item.get("party") or "")
        # 角色描述可能写在 content 里（"购电方（以下简称甲方）：上海华鹏电缆有限公司"）
        description = f"{party} {item.get('content') or ''}"
        points = float(item.get("confidence") or 0)
        if any(role in description for role in PROJECT_PARTY_ROLES):
            points += 3
        if any(role in description for role in UTILITY_PARTY_ROLES):
            points -= 3
        if is_utility(name):
            points -= 4
        if item.get("bbox"):
            points += 0.01
        return points

    return max(items, key=score)


COMPANY_SUFFIXES = (
    "股份有限公司",
    "有限责任公司",
    "有限公司",
    "集团有限公司",
    "集团",
    "公司",
    "实业公司",
    "研究院",
    "事务所",
    "合作社",
    "厂",
)

# 出现这些字，说明这段还是地址，不是公司名
ADDRESS_MARKERS = (
    "省", "市", "区", "县", "镇", "乡", "村", "路", "街", "巷", "道",
    "号", "栋", "幢", "座", "楼", "室", "园", "弄", "里", "组", "队",
)

MIN_COMPANY_LEN = 4
MAX_COMPANY_LEN = 24


def split_address_and_company(value: str) -> tuple[str, str]:
    """模型常把"地址+公司名"连在一串返回，这里做拆分。

    例："广东省佛山市高明区蓬山路82号示例新能源科技有限公司"
        → ("广东省佛山市高明区蓬山路82号", "示例新能源科技有限公司")

    做法：公司名一定在**末尾**（以公司后缀结尾），从后往前找第一个"不含地址特征字"
    且长度合理的候选段。之前用"从后缀位置往回固定取 16 个字"的写法，遇到
    "…机械实业股份有限公司"会因为先命中"实业"而把地址截成"广东省佛山市高"，
    这里改成按内容判断，不再数格子。
    """
    text = (value or "").strip().strip("，,、；;：: ")
    if not text:
        return "", ""
    if not text.endswith(COMPANY_SUFFIXES):
        return text, ""

    company = ""
    for start in range(0, max(0, len(text) - MIN_COMPANY_LEN + 1)):
        candidate = text[start:]
        if len(candidate) > MAX_COMPANY_LEN:
            continue
        if any(marker in candidate for marker in ADDRESS_MARKERS):
            continue
        company = candidate
        break

    if not company:
        return text, ""

    address = text[: len(text) - len(company)].strip("，,、；;：: ")
    return address, company.strip()


PROVINCE_PATTERN = r"([^省市区县]{2,8}(?:省|自治区|特别行政区))"
CITY_PATTERN = r"([^省市区县]{2,8}(?:市|自治州|地区|盟))"
DISTRICT_PATTERN = r"([^省市区县]{2,8}(?:区|县|旗|市))"


def infer_region(address: str) -> dict[str, str]:
    """从地址里推断省 / 市（用于查气象数据）。"""
    import re

    text = (address or "").strip()
    region: dict[str, str] = {}
    province = re.search(PROVINCE_PATTERN, text)
    if province:
        region["province"] = province.group(1)
        rest = text[province.end() :]
    else:
        rest = text
    city = re.search(CITY_PATTERN, rest)
    if city:
        region["city"] = city.group(1)
        rest = rest[city.end() :]
    district = re.search(DISTRICT_PATTERN, rest)
    if district:
        region["district"] = district.group(1)
    return region
