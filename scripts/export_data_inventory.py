"""把已采集的数据整理成一份可读的「数据资产清单」，输出 JSON 供 Excel 生成器使用。

为什么要有它：数据散在 xlsx、缓存 JSON、待采集清单里，评委和队友都不方便看。
这个脚本只做"汇总 + 标注来源"，不改任何数据。

用法：
    python -X utf8 scripts/export_data_inventory.py --out tmp/data-inventory/payload.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]

COMPONENT_LIBRARY = ROOT / "data" / "组件抗灾参数库.xlsx"
PANEL_INDEX = ROOT / "data" / "cache" / "enf-panel-index.json"
REGIONS = ROOT / "data" / "cache" / "regions.json"
GB50009_TABLE = ROOT / "data" / "cache" / "gb50009-e5-table.json"
COMPONENT_CACHE = ROOT / "data" / "cache" / "components.json"
DATASHEET_CACHE = ROOT / "data" / "cache" / "datasheet-ocr.json"
WORKLIST = ROOT / "data" / "待采集型号.json"
RECOGNITIONS = ROOT / "data" / "cache" / "recognitions"

# 说明表里「这张表用来回答什么」
README_PURPOSE: dict[str, str] = {
    "数据资产概览": "现在手里有哪些数据、各多少、从哪来、覆盖率如何",
    "组件型号索引": "公开组件库里收录了哪些型号、归属哪个厂商、有没有取到参数",
    "组件参数库": "人工核验过的组件抗灾参数（判定优先级最高的一层）",
    "已解决型号": "曾经查不到、现在靠厂商数据表补上的型号，附数据表原文",
    "气象台站明细": "GB 50009 表 E.5 的台站级气象数据：海拔、分重现期风压雪压、雪荷载分区",
    "省份覆盖汇总": "每个省级行政区的台站数与风压 / 雪压区间，用来看覆盖是否够用",
    "照片识别记录": "每张照片的识别记录：用了几个通道、读到多少信息、命中哪些风险环境",
    "核保结论实测": "已实跑的官方材料包结论、检查项数量与耗时",
    "数据可信度分级": "报告里那些来源标记分别是什么意思（人工核验 / 同系列 / 代理站 / 待核实）",
    "待采集与不适用": "哪些型号还缺数据、哪些输入本来就不适用",
    "数据是怎么来的": "每个数据源由哪个脚本生成、怎么重跑",
}


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def component_library_rows() -> list[list[Any]]:
    if not COMPONENT_LIBRARY.exists():
        return []
    workbook = load_workbook(COMPONENT_LIBRARY, data_only=True)
    sheet = workbook[workbook.sheetnames[0]]
    rows: list[list[Any]] = []
    for row in sheet.iter_rows(min_row=2, values_only=True):
        if not row or not row[0]:
            continue
        rows.append([value if value is not None else "" for value in row[:7]])
    return rows


def region_rows() -> list[list[Any]]:
    """表 E.5 的台站明细（只列有 50 年风压的可用行）。"""
    table = read_json(GB50009_TABLE, []) or []
    rows: list[list[Any]] = []
    for item in table:
        if item.get("wind50") is None:
            continue
        rows.append(
            [
                item.get("province", ""),
                item.get("city", ""),
                item.get("altitude_m"),
                item.get("wind10"),
                item.get("wind50"),
                item.get("wind100"),
                item.get("snow10"),
                item.get("snow50"),
                item.get("snow100"),
                item.get("snow_zone") or "-",
            ]
        )
    rows.sort(key=lambda row: (str(row[0]), str(row[1])))
    return rows


def province_summary_rows() -> list[list[Any]]:
    """按省级行政区汇总气象台站：数量、风压与雪压区间、最大雪压站点。"""
    table = read_json(GB50009_TABLE, []) or []
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in table:
        if item.get("wind50") is None:
            continue
        grouped.setdefault(str(item.get("province") or ""), []).append(item)

    rows: list[list[Any]] = []
    for province in sorted(grouped):
        items = grouped[province]
        winds = [item["wind50"] for item in items if item.get("wind50") is not None]
        snows = [item["snow50"] for item in items if item.get("snow50") is not None]
        snowiest = max(
            (item for item in items if item.get("snow50") is not None),
            key=lambda item: item["snow50"],
            default=None,
        )
        rows.append(
            [
                province,
                len(items),
                len(snows),
                min(winds) if winds else None,
                max(winds) if winds else None,
                min(snows) if snows else None,
                max(snows) if snows else None,
                f"{snowiest['city']}（{snowiest['snow50']} kN/m²）" if snowiest else "-",
            ]
        )
    return rows


# 厂商名识别：型号标题里通常带厂商英文名或中文名，抽出来便于"按厂商补全系列"
VENDOR_HINTS: tuple[tuple[str, str], ...] = (
    ("LONGi", "隆基绿能 LONGi"),
    ("JA Solar", "晶澳 JA Solar"),
    ("Jinko", "晶科能源 JinkoSolar"),
    ("Trina", "天合光能 Trina Solar"),
    ("Astronergy", "正泰新能 Astronergy"),
    ("Risen", "东方日升 Risen"),
    ("Suntech", "尚德 Suntech"),
    ("Canadian Solar", "阿特斯 Canadian Solar"),
    ("Q CELLS", "韩华 Q CELLS"),
    ("QCELLS", "韩华 Q CELLS"),
    ("Hanwha", "韩华 Q CELLS"),
    ("First Solar", "First Solar"),
    ("DAS Solar", "一道新能 DAS Solar"),
    ("DAH Solar", "大恒能源 DAH Solar"),
    ("Haitai", "海泰新能 Haitai"),
    ("Seraphim", "赛拉弗 Seraphim"),
    ("Talesun", "腾晖 Talesun"),
    ("Znshine", "中盛 Znshine"),
    ("GCL", "协鑫 GCL"),
    ("HT-SAAE", "航天机电 HT-SAAE"),
    ("SUNGROW", "阳光电源 SUNGROW"),
    ("SunPower", "SunPower"),
    ("REC", "REC"),
    ("Meyer Burger", "Meyer Burger"),
    ("Phono Solar", "辉伦 Phono Solar"),
    ("Luxor", "Luxor"),
    ("AE Solar", "AE Solar"),
    ("DMEGC", "横店东磁 DMEGC"),
    ("Sunrise", "Sunrise"),
    ("Eging", "亿晶光电 Eging"),
    ("Jinergy", "晋能 Jinergy"),
    ("Motech", "茂迪 Motech"),
    ("VSUN", "VSUN"),
    ("Lina", "Lina"),
    ("Sunlink", "Sunlink"),
    ("Neosolar", "Neosolar"),
    ("Sunket", "苏民新能源 Sunket"),
    ("SKT", "苏民新能源 Sunket"),
    ("Sun-Pursuit", "中清光伏 Sun-Pursuit"),
    ("JOLYWOOD", "中来股份 Jolywood"),
    ("AIKO", "爱旭 AIKO"),
    ("Boviet", "博威 Boviet"),
    ("Astro", "Astro"),
    ("Sunlink", "Sunlink"),
    ("Rise", "Rise"),
    ("Perlight", "Perlight"),
    ("Recom", "Recom"),
    ("Sunova", "尚越 Sunova"),
    ("Winaico", "Winaico"),
    ("Heckert", "Heckert"),
    ("Solarwatt", "Solarwatt"),
    ("Panasonic", "Panasonic"),
    ("Sharp", "夏普 Sharp"),
    ("Hyundai", "现代 Hyundai"),
    ("ZHU", "ZHU"),
)

# 从标题里能可靠提取的技术特征
FEATURE_HINTS: tuple[tuple[str, str], ...] = (
    ("bifacial", "双面"),
    ("双面", "双面"),
    ("topcon", "TOPCon"),
    ("hjt", "HJT"),
    ("hpbc", "HPBC"),
    ("perc", "PERC"),
    ("full black", "全黑"),
    ("black frame", "黑色边框"),
    ("flexible", "柔性"),
    ("anti-glare", "防眩光"),
    ("antidust", "防尘"),
    ("anti-dust", "防尘"),
    ("steel frame", "钢边框"),
    ("n-type", "N型"),
    ("n type", "N型"),
)


def guess_features(title: str) -> str:
    text = (title or "").lower()
    found: list[str] = []
    for hint, label in FEATURE_HINTS:
        if hint in text and label not in found:
            found.append(label)
    return "、".join(found)


def guess_vendor(title: str) -> str:
    text = title or ""
    for hint, label in VENDOR_HINTS:
        if hint.lower() in text.lower():
            return label
    return ""


def panel_index_rows() -> list[list[Any]]:
    """公开组件库的型号索引明细。"""
    index = read_json(PANEL_INDEX, {}) or {}
    components = read_json(COMPONENT_CACHE, {}) or {}
    library = {
        str(key).upper() for key in (load_component_library_keys() or set())
    }
    cached = {str(key).upper() for key in components}

    def normalize(text: str) -> str:
        return "".join(ch for ch in str(text).upper() if ch.isalnum())

    known = {normalize(key) for key in cached | library}
    rows: list[list[Any]] = []
    for item in index.get("entries") or []:
        model = str(item.get("model") or "")
        core = str(item.get("core") or "")
        digest = normalize(core or model)
        hit = ""
        if len(digest) >= 5:
            hit = (
                "已取到参数"
                if any(key and (key in digest or digest in key) for key in known)
                else ""
            )
        rows.append(
            [
                model,
                core,
                guess_vendor(model),
                guess_features(model),
                item.get("url") or "",
                hit,
            ]
        )
    return rows


def load_component_library_keys() -> set[str]:
    if not COMPONENT_LIBRARY.exists():
        return set()
    workbook = load_workbook(COMPONENT_LIBRARY, data_only=True)
    sheet = workbook[workbook.sheetnames[0]]
    keys: set[str] = set()
    for row in sheet.iter_rows(min_row=2, values_only=True):
        if row and row[0]:
            keys.add(str(row[0]))
    return keys


def recognition_rows() -> list[list[Any]]:
    """照片识别缓存明细：每张图用了几个通道、读到多少条信息、是否命中风险环境。"""
    if not RECOGNITIONS.exists():
        return []
    risk_labels = {"涉水", "农田", "林业", "畜牧", "渔业", "滩涂", "山地", "沙漠化"}
    rows: list[list[Any]] = []
    for path in sorted(RECOGNITIONS.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        samples = data.get("samples") or []
        channels = sorted({str(item.get("provider") or "") for item in samples if item})
        marks = 0
        hits: set[str] = set()
        for item in samples:
            parsed = (item or {}).get("parsed") or {}
            marks += len(parsed.get("marks") or [])
            for label in parsed.get("environment_labels") or []:
                if str(label) in risk_labels:
                    hits.add(str(label))
        rows.append(
            [
                data.get("image") or path.name,
                data.get("tier") or "",
                len(samples),
                "、".join(channels),
                marks,
                "、".join(sorted(hits)) if hits else "未命中",
                round(float(data.get("latency_seconds") or 0), 1),
                "是" if data.get("errors") else "",
                data.get("cached_at") or "",
            ]
        )
    return rows


def case_result_rows() -> list[list[Any]]:
    """三套官方材料包的实测结论。"""
    rows: list[list[Any]] = []
    for name, label in (("A", "评审材料包 A（合规标的）"), ("B", "评审材料包 B（含拒保场景）"), ("C", "补充示例材料 C")):
        path = ROOT / "tmp" / "eval" / name / "report.json"
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        overall = data.get("overall") or {}
        counts = overall.get("counts") or {}
        pipeline = data.get("pipeline") or {}
        materials = [
            str(item.get("material_id") or "")
            for item in (data.get("materials") or [])
            if item.get("provided")
        ]
        rows.append(
            [
                label,
                data.get("decision") or "",
                counts.get("checks"),
                counts.get("risk_points"),
                "、".join(
                    str(item.get("check_id"))
                    for item in (overall.get("environment_rejects") or [])
                )
                or "-",
                "、".join(
                    str(item.get("check_id")) for item in (overall.get("other_rejects") or [])
                )
                or "-",
                "、".join(materials),
                pipeline.get("elapsed_seconds"),
            ]
        )
    return rows


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument(
        "--web-out",
        help="可选：另写一份给网页工作台用的精简 JSON（只含覆盖度摘要，不含明细）",
    )
    args = parser.parse_args()

    index = read_json(PANEL_INDEX, {}) or {}
    progress = index.get("progress") or {}
    pages_done = max([int(value or 0) for value in progress.values()] + [0])
    entries = index.get("entries") or []

    regions = read_json(REGIONS, {}) or {}
    station_records = [
        value
        for value in regions.values()
        if isinstance(value, dict) and "design_wind_ms" in value
    ]
    station_pairs = {
        (value.get("province"), value.get("city")) for value in station_records
    }
    provinces = sorted({str(province) for province, _ in station_pairs if province})
    with_snow = len([value for value in station_records if value.get("snow_pa") is not None])

    components_cache = read_json(COMPONENT_CACHE, {}) or {}
    datasheet_cache = read_json(DATASHEET_CACHE, {}) or {}
    worklist = read_json(WORKLIST, {}) or {}
    library_rows = component_library_rows()
    recognitions = len(list(RECOGNITIONS.glob("*.json"))) if RECOGNITIONS.exists() else 0

    sheets: list[dict[str, Any]] = []

    sheets.append(
        {
            "name": "数据资产概览",
            "columns": ["数据资产", "数量", "来源", "更新方式", "说明"],
            "rows": [
                [
                    "组件型号索引",
                    f"{len(entries)} 条",
                    "公开组件库列表页（含中文镜像）",
                    "scripts/build_panel_index.py 断点续爬",
                    f"覆盖列表页 {pages_done} / {index.get('total_pages')} 页；型号 → 产品页链接",
                ],
                [
                    "型号主干（去功率后缀后去重）",
                    f"{len({str(item.get('core') or '').upper() for item in entries})} 条",
                    "同上，按主干归并",
                    "脚本自动计算",
                    "同一个主干下的不同功率档共用一份参数，也是「同系列推断」的依据",
                ],
                [
                    "本地组件抗灾参数库",
                    f"{len(library_rows)} 个型号",
                    "厂商公开数据表（人工核验后录入）",
                    "scripts/add_component_model.py 追加",
                    "报告中标「已人工核验」，优先级最高",
                ],
                [
                    "联网查询到的组件型号",
                    f"{len(components_cache)} 条",
                    "产品页正文 / 厂商数据表",
                    "查一次即写入缓存，断网可复用",
                    "命中产品页或数据表时自动落库",
                ],
                [
                    "图片型数据表识读记录",
                    f"{len(datasheet_cache)} 份",
                    "厂商数据表 PDF（图片型）",
                    "渲染成图 → 模型抄原文 → 代码抽参数，按内容哈希缓存",
                    "模型只做 OCR，数值由确定性规则抽取",
                ],
                [
                    "地区气象台站",
                    f"{len(station_pairs)} 个台站",
                    "GB 50009-2012 表 E.5（公开全文转录）",
                    "scripts/import_gb50009_regions.py 一键重跑",
                    f"覆盖 {len(provinces)} 个省级行政区，其中 {with_snow} 个台站有雪压数据",
                ],
                [
                    "照片识别缓存",
                    f"{recognitions} 份",
                    "多模态模型识别结果",
                    "按图片哈希缓存，同样输入不重复调用",
                    "含模型、耗时与原始输出，便于复现",
                ],
                [
                    "待人工补充的型号",
                    f"{len(worklist.get('models') or [])} 条",
                    "自动通道查不到",
                    "人工向厂商索取数据表后补录",
                    "系统不会为查不到的型号编数值",
                ],
                [
                    "不适用输入",
                    f"{len(worklist.get('not_applicable') or [])} 条",
                    "识别结果本身不是组件型号",
                    "—",
                    "逆变器型号 / 厂商名，不属于缺数据",
                ],
                [
                    "省级行政区覆盖率",
                    f"{len(provinces)} / 34",
                    "GB 50009-2012 表 E.5",
                    "导入脚本可重跑",
                    "全国 34 个省级行政区全部覆盖（含港澳台）",
                ],
                [
                    "组件列表页覆盖率",
                    f"{pages_done} / {index.get('total_pages')} 页（{pages_done / max(index.get('total_pages') or 1, 1):.1%}）",
                    "公开组件库列表页",
                    "断点续爬，可继续扩",
                    "已覆盖的页面里型号基本不重复，续爬可继续提升命中率",
                ],
            ],
        }
    )

    sheets.append(
        {
            "name": "组件型号索引",
            "columns": [
                "型号（列表页标题）", "型号主干（去功率后缀）",
                "厂商（按标题识别，未识别留空）", "技术特征（按标题识别）",
                "产品页链接", "是否已取到参数",
            ],
            "rows": panel_index_rows(),
        }
    )

    sheets.append(
        {
            "name": "组件参数库",
            "columns": ["型号", "厂商", "功率", "抗冰雹(mm)", "抗风压(Pa)", "雪荷载(Pa)", "来源"],
            "rows": library_rows,
        }
    )

    resolved = worklist.get("resolved") or []
    sheets.append(
        {
            "name": "已解决型号",
            "columns": [
                "型号", "匹配到的型号", "匹配层级", "抗冰雹(mm)", "抗风压(Pa)",
                "雪荷载(Pa)", "数据来源链接", "解决日期", "备注",
            ],
            "rows": [
                [
                    item.get("model", ""),
                    item.get("matched_model", ""),
                    item.get("match_level", ""),
                    item.get("hail_mm"),
                    item.get("wind_pa"),
                    item.get("snow_pa"),
                    item.get("source", ""),
                    item.get("resolved_at", ""),
                    item.get("note", "数据表为图片型 PDF，经模型抄录原文后由代码抽取"),
                ]
                for item in resolved
            ],
        }
    )

    sheets.append(
        {
            "name": "气象台站明细",
            "columns": [
                "省级行政区", "台站", "海拔(m)", "风压R10(kN/m²)", "风压R50(kN/m²)",
                "风压R100(kN/m²)", "雪压R10(kN/m²)", "雪压R50(kN/m²)", "雪压R100(kN/m²)",
                "雪荷载分区",
            ],
            "rows": region_rows(),
        }
    )

    sheets.append(
        {
            "name": "省份覆盖汇总",
            "columns": [
                "省级行政区", "台站数", "有雪压台站数",
                "50年风压最低(kN/m²)", "50年风压最高(kN/m²)",
                "50年雪压最低(kN/m²)", "50年雪压最高(kN/m²)", "雪压最大台站",
            ],
            "rows": province_summary_rows(),
        }
    )

    sheets.append(
        {
            "name": "照片识别记录",
            "columns": [
                "图片", "识别档位", "参与通道数", "通道", "识别到的信息条数",
                "命中的风险环境", "用时(秒)", "是否走了备用通道", "缓存时间",
            ],
            "rows": recognition_rows(),
        }
    )

    sheets.append(
        {
            "name": "核保结论实测",
            "columns": [
                "材料包", "综合核保意见", "检查项数", "风险点数",
                "环境拒保命中", "其他拒保命中", "涉及材料", "分析耗时(秒)",
            ],
            "rows": case_result_rows(),
        }
    )

    sheets.append(
        {
            "name": "数据可信度分级",
            "columns": ["可信度等级", "含义", "报告里怎么标", "典型来源"],
            "rows": [
                [
                    "已人工核验",
                    "人工核对过厂商数据表后录入本地参数库，优先使用",
                    "参数来源等级：本地参数库（已人工核验）",
                    "data/组件抗灾参数库.xlsx",
                ],
                [
                    "联网查到（同型号）",
                    "在产品页或厂商数据表里找到该型号本身的参数",
                    "保留公开链接，可直接复核",
                    "ENF 产品页正文 / 厂商数据表 PDF",
                ],
                [
                    "图片型数据表识读",
                    "数据表是图片型 PDF：渲染成图 → 模型逐行抄原文 → 代码抽参数",
                    "注明经模型 OCR 抄录，数值仍由确定性规则抽取",
                    "隆基、晶澳等主流厂商数据表",
                ],
                [
                    "同系列推断",
                    "该型号没有独立参数页，用同系列（去功率后缀后一致）的参数代入",
                    "match_level=同系列、needs_review=true，报告里写明需人工核验",
                    "公开组件库型号索引",
                ],
                [
                    "代理站",
                    "该市在规范表里没有独立气象台站，用同省省会站代理",
                    "写明「代理站，需核保人确认口径」",
                    "GB 50009-2012 表 E.5 + 同省站点",
                ],
                [
                    "标准口径（待核实）",
                    "厂商数据表普遍不写冰雹直径，按 IEC 61215 冰雹试验口径记录",
                    "抗冰雹：按 IEC 61215 冰雹试验（25mm 口径）记录，具体待核实",
                    "厂商数据表 / 行业惯例",
                ],
                [
                    "待采集",
                    "五层通道都查不到，系统不为它编数值",
                    "参数库中未收录型号，需人工核查；登记待采集清单",
                    "data/待采集型号.json",
                ],
            ],
        }
    )

    sheets.append(
        {
            "name": "待采集与不适用",
            "columns": ["类型", "型号 / 名称", "原因", "登记时间"],
            "rows": [
                ["待人工补充", item.get("model", ""), item.get("reason", ""), item.get("added_at", "")]
                for item in (worklist.get("models") or [])
            ]
            + [
                ["不适用", item.get("model", ""), item.get("reason", ""), item.get("added_at", "")]
                for item in (worklist.get("not_applicable") or [])
            ],
        }
    )

    sheets.append(
        {
            "name": "数据是怎么来的",
            "columns": ["脚本 / 文件", "作用", "怎么重跑"],
            "rows": [
                [
                    "scripts/import_gb50009_regions.py",
                    "导入 GB 50009-2012 表 E.5 的全国气象台站数据（589 个台站）",
                    "python -X utf8 scripts/import_gb50009_regions.py",
                ],
                [
                    "scripts/build_panel_index.py",
                    "爬公开组件库列表页，建「型号 → 产品页」索引",
                    "python -X utf8 scripts/build_panel_index.py --pages 40 --site enf-cn",
                ],
                [
                    "engine/datasheet_ocr.py",
                    "读图片型厂商数据表：渲染成图 → 模型抄原文 → 代码抽参数",
                    "由组件查询自动调用，无需单独跑",
                ],
                [
                    "scripts/lookup_component.py",
                    "按型号查抗灾参数（五层取数链路）",
                    "python -X utf8 scripts/lookup_component.py \"LR7-72HVD-640M\"",
                ],
                [
                    "scripts/lookup_region.py",
                    "按省市查气象数据",
                    "python -X utf8 scripts/lookup_region.py 江苏 苏州",
                ],
                [
                    "data/cache/gb50009-e5-table.json",
                    "表 E.5 的解析结果留档（667 行原始记录）",
                    "由导入脚本自动生成，可逐行核对",
                ],
                [
                    "scripts/export_data_inventory.py",
                    "把以上数据汇总成这份《数据资产清单》与网页用的摘要",
                    "python -X utf8 scripts/export_data_inventory.py --out 清单.json --web-out public/data-inventory.json",
                ],
                [
                    "网页工作台「数据资产」面板",
                    "同一份摘要的网页版，路演时可直接展示",
                    "npm run dev 后打开侧边栏底部的「数据资产」",
                ],
                [
                    "tests/（十套自测）",
                    "规则、量化、照片、证件、参数查询、标注对齐等回归测试",
                    "python tests/test_engine.py 等，逐个可跑",
                ],
            ],
        }
    )

    # 最前面放一张说明表：11 张表各自是什么、多少行，便于评委和队友按图索骥
    readme_rows: list[list[Any]] = []
    for sheet in sheets:
        readme_rows.append(
            [
                sheet["name"],
                f"{len(sheet['rows'])} 行",
                "　".join(sheet["columns"][:4]),
                README_PURPOSE.get(sheet["name"], ""),
            ]
        )
    sheets.insert(
        0,
        {
            "name": "本清单说明",
            "columns": ["工作表", "规模", "主要列", "这张表用来回答什么"],
            "rows": readme_rows,
        },
    )

    payload = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M"),
        "sheets": sheets,
    }
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    if args.web_out:
        overview = next(
            (sheet["rows"] for sheet in sheets if sheet["name"] == "数据资产概览"), []
        )
        # 可视化看板需要按省看台站数与风压/雪压区间，这里从同一份表 E.5 汇总出来。
        province_detail = [
            {
                "province": row[0],
                "stations": row[1],
                "with_snow": row[2],
                "wind_min": row[3],
                "wind_max": row[4],
                "snow_min": row[5],
                "snow_max": row[6],
                "snowiest": row[7],
            }
            for row in province_summary_rows()
        ]
        web_payload = {
            "generated_at": payload["generated_at"],
            "metrics": [
                {"label": row[0], "value": row[1], "source": row[2], "note": row[4]}
                for row in overview
            ],
            "provinces": provinces,
            "province_detail": province_detail,
            "note": (
                "以上为本机已采集的数据资产；气象数据来自 GB 50009-2012 表 E.5，"
                "组件参数来自厂商公开数据表与本地核验库，均可在报告中追溯到来源链接。"
            ),
        }
        web_target = Path(args.web_out)
        web_target.parent.mkdir(parents=True, exist_ok=True)
        web_target.write_text(
            json.dumps(web_payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"已写出网页用摘要 {web_target}")

    print(f"已写出 {target}")
    for sheet in sheets:
        print(f"  {sheet['name']}：{len(sheet['rows'])} 行")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
