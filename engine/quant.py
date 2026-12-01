"""组件抗灾能力与出险风险量化（材料 M7 的第三项检查）。

链路：铭牌型号 -> 抗灾参数库 -> 安装地区气象数据 -> 抗击能力等级 + 出险风险等级

这是赛题点名的核心差异化能力：把核保从"看照片判断环境风险"升级为
"环境风险 + 设备抗灾能力 + 气象风险 = 综合出险等级预测"。

数据要求：参数库与气象数据都必须来自公开渠道，并保留来源链接。
数据文件缺失或型号查不到时，函数返回明确的状态而不是猜一个等级。
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"

COMPONENT_FILE_CANDIDATES = (
    DATA_DIR / "组件抗灾参数库.xlsx",
    DATA_DIR / "组件抗灾参数库.csv",
)
REGION_FILE_CANDIDATES = (
    DATA_DIR / "地区气象数据.xlsx",
    DATA_DIR / "地区气象数据.csv",
)

# 空气密度，用于把设计风速换算成风压（w = 0.5 * rho * v^2）
AIR_DENSITY = 1.225

# 抗击能力等级：按"组件能力 / 当地需求"的最小比值分档
GRADE_BANDS: tuple[tuple[float, str, str], ...] = (
    (1.5, "A", "低"),
    (1.0, "B", "中"),
    (0.8, "C", "中高"),
    (0.0, "D", "高"),
)

# 分档阈值（业务复核人业务复核人确认的加费线）：
#   ratio >= 1.0            → 通过
#   0.8 <= ratio < 1.0      → 提示（能力临界，记录风险但不加费）
#   0.6 <= ratio < 0.8      → 加费
#   ratio < 0.6             → 附加免责条款
# 她给的原始口径是"比值低于 0.8 才加费（宽松）"，免责线取 0.6 作为初始分级阈值，
# 后续可用历史出险数据继续校准。
ATTENTION_RATIO = 1.0
UPLIFT_RATIO = 0.8
DISCLAIMER_RATIO = 0.6

# 加费幅度三档（业务复核人第二轮：按风险高低给三档幅度，示例 +10% / +20% / +30%）：
#   0.7 ≤ 比值 < 0.8 → +10%
#   0.6 ≤ 比值 < 0.7 → +20%
#   比值 < 0.6       → +30%，并附加免责条款
# 加费线 0.8 与免责线 0.6 由她确认；0.7 这个档内切分点是我们取的初值，
# 与支架折减系数一样标注"待历史出险数据校准"。幅度只给方向与区间，
# 最终费率由核保人按公司费率表确定。
UPLIFT_TIER_SPLIT = 0.7
UPLIFT_TIERS: tuple[tuple[float, float], ...] = (
    (UPLIFT_TIER_SPLIT, 0.10),
    (DISCLAIMER_RATIO, 0.20),
    (0.0, 0.30),
)

# 当地历史最大冰雹达到该口径、而组件抗冰雹能力未经公开数据表核实时，
# 不能声称"覆盖"，按"宁可补材，不可放过"给提示（M7-3 落在 on_attention）。
HAIL_VERIFY_MM = 25.0

RISK_LEVEL_ORDER = ("低", "中", "中高", "高")


def uplift_for(min_ratio: float) -> float | None:
    """按最薄弱环节的比值给出建议加费幅度；不到加费线返回 None。"""
    if min_ratio >= UPLIFT_RATIO:
        return None
    for floor, uplift in UPLIFT_TIERS:
        if min_ratio >= floor:
            return uplift
    return UPLIFT_TIERS[-1][1]

# 抗冰雹参数在厂商公开数据表里普遍缺失。业务复核人确认的记录口径：
# 按"通过 IEC 61215 冰雹试验"记录，具体试验参数待核实，不直接当成本项目组的真实能力。
HAIL_IEC_NOTE = "按 IEC 61215 冰雹试验（25mm 口径）记录，具体待核实"

# 支架与连接件的承载折减系数（业务复核人确认：组件标称抗灾能力是实验室条件下
# 组件被牢固夹持时的值，实际荷载通过支架与连接件传递，最薄弱环节决定真实能力）。
MOUNTING_FACTORS: dict[str, float] = {
    "ok": 1.0,        # 支架与连接件状态良好、锚固到位
    "unknown": 0.9,   # 没拍到连接处 / 无法判断锚固方式
    "defect": 0.85,   # 支架弯曲、变形、锈蚀或缺失
}

MOUNTING_NOTES: dict[str, str] = {
    "ok": "安装方式：支架与连接件状态良好，组件标称抗灾能力全额计入",
    "unknown": (
        "安装方式：未取得支架 / 连接件的承载信息，按经验折减系数 "
        f"{MOUNTING_FACTORS['unknown']:.2f} 计算实际抗灾能力（建议补充屋顶连接处照片核实）"
    ),
    "defect": (
        "安装方式：识别到支架弯曲 / 变形 / 锈蚀 / 缺失，"
        f"按折减系数 {MOUNTING_FACTORS['defect']:.2f} 计算实际抗灾能力"
    ),
}

# 行业出险统计（来源：保险经纪机构基于历史承保理赔经验的统计）
# 光伏电站出险原因中自然灾害占 92.5%，其中风灾 73%、雨雪雷暴冰雹等合计 18%
INDUSTRY_CLAIM_STATS = {
    "自然灾害占比": "92.5%",
    "风灾占比": "73%",
    "风灾案均金额": "近 1.5 万元",
    "雨雪雷暴冰雹合计": "18%",
    "来源": "分布式光伏电站保险承保理赔经验统计（保险经纪机构公开文章）",
}

# 风灾是行业首要出险原因，定级仍看最薄弱环节，但提示优先级要体现这一点
TOP_HAZARD = "抗风压"
TOP_HAZARD_NOTE = "风灾是行业首要出险原因（占自然灾害出险的 73%），建议重点核查"


@dataclass(frozen=True)
class ComponentSpec:
    """组件抗灾参数。单位固定：冰雹 mm（直径）、风压 Pa、雪荷载 Pa。"""

    model: str
    vendor: str = ""
    power_w: str = ""
    hail_mm: float | None = None
    wind_pa: float | None = None
    snow_pa: float | None = None
    source: str = ""


@dataclass(frozen=True)
class RegionClimate:
    """安装地区气象数据。风速 m/s、雪荷载 Pa，与组件参数保持同一口径。"""

    province: str
    city: str = ""
    max_hail_mm: float | None = None
    design_wind_ms: float | None = None
    snow_pa: float | None = None
    source: str = ""
    # 雪压为空时的说明。用来区分"当地规范未列雪压（基本不积雪）"和"我们没查到"：
    # 前者是当地没有这项风险，后者是材料/数据缺口，两者对结论的影响完全不同。
    snow_note: str = ""


def normalize_model(text: Any) -> str:
    """型号归一：去空格、转大写、统一连字符，便于把 OCR 结果对上参数库。"""
    value = str(text or "").upper()
    for char in (" ", "\t", "\u3000", "－", "—", "–", "/"):
        value = value.replace(char, "-" if char in "－—–/" else "")
    while "--" in value:
        value = value.replace("--", "-")
    return value.strip("-")


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    cleaned = ""
    for char in text:
        if char.isdigit() or char == ".":
            cleaned += char
        elif cleaned:
            break
    try:
        return float(cleaned) if cleaned else None
    except ValueError:
        return None


def _first_existing(paths: Iterable[Path]) -> Path | None:
    for path in paths:
        if path.exists():
            return path
    return None


def _read_rows(path: Path) -> list[dict[str, Any]]:
    if path.suffix.lower() in {".xlsx", ".xlsm"}:
        try:
            import pandas as pd
        except ImportError as error:  # pragma: no cover
            raise RuntimeError(
                "读取 Excel 需要 pandas，请改用 CSV 或先安装 pandas"
            ) from error
        frame = pd.read_excel(path)
        return frame.to_dict(orient="records")

    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def load_components(path: Path | str | None = None) -> dict[str, ComponentSpec]:
    """读取组件抗灾参数库，键为归一后的型号。"""
    target = Path(path) if path else _first_existing(COMPONENT_FILE_CANDIDATES)
    if target is None or not target.exists():
        return {}

    library: dict[str, ComponentSpec] = {}
    for row in _read_rows(target):
        model = str(row.get("型号") or row.get("model") or "").strip()
        if not model:
            continue
        spec = ComponentSpec(
            model=model,
            vendor=str(row.get("厂商") or row.get("vendor") or "").strip(),
            power_w=str(row.get("功率") or row.get("power") or "").strip(),
            hail_mm=_to_float(
                row.get("抗冰雹等级(mm)") or row.get("抗冰雹等级") or row.get("hail_mm")
            ),
            wind_pa=_to_float(
                row.get("抗风压等级(Pa)") or row.get("抗风压等级") or row.get("wind_pa")
            ),
            snow_pa=_to_float(
                row.get("雪荷载等级(Pa)") or row.get("雪荷载等级") or row.get("snow_pa")
            ),
            source=str(row.get("来源链接") or row.get("source") or "").strip(),
        )
        library[normalize_model(model)] = spec
    return library


def load_regions(path: Path | str | None = None) -> dict[str, RegionClimate]:
    """读取地区气象数据，键为"省份|城市"与"省份"两种粒度。"""
    target = Path(path) if path else _first_existing(REGION_FILE_CANDIDATES)
    if target is None or not target.exists():
        return {}

    regions: dict[str, RegionClimate] = {}
    for row in _read_rows(target):
        province = str(row.get("省份") or row.get("province") or "").strip()
        if not province:
            continue
        city = str(row.get("城市") or row.get("city") or "").strip()
        climate = RegionClimate(
            province=province,
            city=city,
            max_hail_mm=_to_float(
                row.get("历史最大冰雹(mm)")
                or row.get("历史最大冰雹")
                or row.get("max_hail_mm")
            ),
            design_wind_ms=_to_float(
                row.get("设计风速(m/s)")
                or row.get("设计风速")
                or row.get("design_wind_ms")
            ),
            snow_pa=_to_float(
                row.get("雪荷载(Pa)") or row.get("雪荷载Pa") or row.get("雪荷载")
            ),
            source=str(row.get("来源") or row.get("source") or "").strip(),
        )
        regions[f"{province}|{city}"] = climate
        regions.setdefault(province, climate)
    return regions


def wind_pressure_pa(speed_ms: float) -> float:
    """由设计风速换算风压（未计入体型系数、阵风系数等，属于简化口径）。"""
    return 0.5 * AIR_DENSITY * speed_ms**2


def _ratio(available: float | None, required: float | None) -> float | None:
    if available is None or required in (None, 0):
        return None
    return available / required


def normalize_mounting(value: Any) -> str:
    """把安装方式 / 支架状态归一到折减档位：ok / unknown / defect。"""
    text = str(value or "").strip().lower()
    if text in MOUNTING_FACTORS:
        return text
    if text in {"ok", "good", "normal", "良好", "到位", "规范", "无异常"}:
        return "ok"
    if text in {"unknown", "unclear", "无法判断", "未知", "未拍到", "看不清", ""}:
        return "unknown"
    if text in {"defect", "bad", "异常", "有缺陷", "锈蚀", "变形", "缺失"}:
        return "defect"
    return "unknown"


def _grade_for(min_ratio: float) -> tuple[str, str]:
    for threshold, grade, risk in GRADE_BANDS:
        if min_ratio >= threshold:
            return grade, risk
    return "D", "高"


def assess(
    model: str,
    province: str,
    city: str = "",
    components: dict[str, ComponentSpec] | None = None,
    regions: dict[str, RegionClimate] | None = None,
    mounting: str = "ok",
) -> dict[str, Any]:
    """给定组件型号、安装地区与安装方式，测算抗灾能力等级与出险风险等级。

    mounting 是支架 / 连接件的承载档位（ok / unknown / defect）。组件标称的抗风压与
    雪荷载是实验室条件下组件被牢固夹持时的值，实际荷载要通过支架和连接件传到屋面，
    所以先按折减系数把标称值折算成"这套安装方式下的实际能力"，再与当地需求比。
    业务复核人明确要求：最终按关键环节最薄弱能力定级，不按组件标称值定级。
    """
    components = components if components is not None else load_components()
    regions = regions if regions is not None else load_regions()

    mounting_key = normalize_mounting(mounting)
    mounting_factor = MOUNTING_FACTORS[mounting_key]

    spec = components.get(normalize_model(model))
    if spec is None:
        return {
            "status": "unknown_model",
            "grade": None,
            "risk_level": None,
            "signals": [],
            "evidence": {
                "note": f"参数库中未收录型号 {model}，需人工核查该型号的公开抗灾参数",
                "component_model": model,
            },
        }

    climate = regions.get(f"{province}|{city}") or regions.get(province)
    if climate is None:
        return {
            "status": "unknown_region",
            "grade": None,
            "risk_level": None,
            "signals": [],
            "evidence": {
                "note": f"气象数据未覆盖 {province}{city}，需补充该地区的历史灾害数据",
                "component_model": model,
            },
        }

    required_wind_pa = (
        wind_pressure_pa(climate.design_wind_ms)
        if climate.design_wind_ms
        else None
    )
    required_snow_pa = climate.snow_pa
    # 华南等地的规范站点本来就不给雪压，这不是"没查到"，是"当地基本不积雪"
    no_snow = required_snow_pa is None and bool(climate.snow_note)

    # 组件标称能力 → 经支架/连接件折减后的实际能力（抗冰雹不经过支架受力，不折减）
    actual_wind_pa = spec.wind_pa * mounting_factor if spec.wind_pa is not None else None
    actual_snow_pa = spec.snow_pa * mounting_factor if spec.snow_pa is not None else None

    comparisons = {
        "抗冰雹": {
            "组件能力": spec.hail_mm,
            "当地需求": climate.max_hail_mm,
            "单位": "mm",
            "比值": _ratio(spec.hail_mm, climate.max_hail_mm),
            "说明": HAIL_IEC_NOTE if spec.hail_mm is None else "",
        },
        "抗风压": {
            "组件能力": round(actual_wind_pa, 1) if actual_wind_pa else None,
            "标称能力": spec.wind_pa,
            "当地需求": round(required_wind_pa, 1) if required_wind_pa else None,
            "单位": "Pa",
            "比值": _ratio(actual_wind_pa, required_wind_pa),
        },
        "雪荷载": {
            "组件能力": round(actual_snow_pa, 1) if actual_snow_pa else None,
            "标称能力": spec.snow_pa,
            "当地需求": required_snow_pa,
            "单位": "Pa",
            "比值": _ratio(actual_snow_pa, required_snow_pa),
            "说明": climate.snow_note if no_snow else "",
        },
    }

    ratios = {
        name: item["比值"] for name, item in comparisons.items() if item["比值"] is not None
    }
    if not ratios:
        return {
            "status": "insufficient_data",
            "grade": None,
            "risk_level": None,
            "signals": [],
            "evidence": {
                "note": "组件参数与气象数据不完整，无法完成量化测算，建议补材或人工评估",
                "component_model": model,
            },
        }

    worst_name = min(ratios, key=lambda name: ratios[name])
    min_ratio = ratios[worst_name]
    grade, risk_level = _grade_for(min_ratio)

    # 支架缺陷按"最薄弱环节"口径升一档：组件标称能力再高，荷载传不到屋面也白搭
    risk_bumped = mounting_key == "defect"
    if risk_bumped:
        index = RISK_LEVEL_ORDER.index(risk_level)
        risk_level = RISK_LEVEL_ORDER[min(index + 1, len(RISK_LEVEL_ORDER) - 1)]

    # 三项齐全时给高置信度；缺项时降低置信度但不直接判为不可用
    # （冰雹数据没有公开汇总表，实际业务里常常只能拿到风与雪）
    confidence_by_count = {3: 0.9, 2: 0.75, 1: 0.5}
    # "当地不适用"计入有效项：没有这项风险，就不该算成"数据缺失"
    effective_count = len(ratios) + (1 if no_snow else 0)
    confidence = confidence_by_count.get(effective_count, 0.5)
    missing_hazards = [
        name
        for name, item in comparisons.items()
        if item["比值"] is None and not (name == "雪荷载" and no_snow)
    ]

    # 分档：>=1.0 通过；[0.8,1.0) 提示；[0.6,0.8) 加费；<0.6 附加免责条款
    signals: list[str] = []
    if min_ratio < ATTENTION_RATIO:
        signals.append("attention")
    if min_ratio < UPLIFT_RATIO:
        signals.append("insufficient")
    if min_ratio < DISCLAIMER_RATIO:
        signals.append("insufficient_with_condition")
    # 抗冰雹能力未核实 + 当地有冰雹记录：比值再好也不能下"覆盖"的结论
    hail_unverified = (
        spec.hail_mm is None
        and isinstance(climate.max_hail_mm, (int, float))
        and float(climate.max_hail_mm) >= HAIL_VERIFY_MM
    )
    if hail_unverified and "attention" not in signals:
        signals.append("attention")

    gap_text = "、".join(
        f"{name} {item['组件能力']}{item['单位']} / 当地需求 {item['当地需求']}{item['单位']}"
        for name, item in comparisons.items()
        if item["比值"] is not None and item["比值"] < 1.0
    )
    if "insufficient_with_condition" in signals:
        level_text = "明显不足（低于免责线，建议附加免责条款）"
    elif "insufficient" in signals:
        level_text = "不足（低于加费线，建议加费）"
    elif "attention" in signals:
        level_text = "临界（仍在可承保区间，记录并提示）"
    else:
        level_text = "充足"
    uplift = uplift_for(min_ratio)
    note = (
        f"组件 {spec.model} 实际抗灾能力{level_text}：{gap_text}，最薄弱环节为{worst_name}"
        if signals
        else f"组件 {spec.model} 抗灾能力覆盖当地极端天气，最薄弱环节为{worst_name}"
    )
    if uplift is not None:
        note = f"{note}，建议加费幅度 +{uplift:.0%}（初值，待历史出险数据校准）"
    note = f"{note}。{MOUNTING_NOTES[mounting_key]}"
    if risk_bumped:
        note = (
            f"{note}。安装缺陷修正：支架 / 连接件存在缺陷，按最薄弱环节口径"
            f"将预期出险风险等级上调一档（升档依据待历史出险数据校准）"
        )
    if hail_unverified:
        note = (
            f"{note}。当地历史最大冰雹 {climate.max_hail_mm}mm 达到核实口径，"
            f"组件抗冰雹能力未经公开数据表核实，已给出提示供核保人复核"
        )
    # 抗冰雹这一项：厂商数据表普遍只写"通过 IEC 61215 冰雹试验"，没有具体直径。
    # 业务复核人确认的口径是如实标明"具体待核实"，不把 25mm 当成本型号的真实能力。
    hail_from_iec = spec.hail_mm is None or "IEC" in (spec.source or "").upper()
    if hail_from_iec:
        note = f"{note}。抗冰雹：{HAIL_IEC_NOTE}"
    if signals and worst_name == TOP_HAZARD:
        note = f"{TOP_HAZARD_NOTE}。{note}"
    if no_snow:
        note = f"{note}（当地规范未列雪压，雪荷载一项按不适用处理）"
    if missing_hazards:
        note = f"{note}（缺少{'、'.join(missing_hazards)}的对比数据，结果置信度相应降低）"

    return {
        "status": "ok",
        "grade": grade,
        "risk_level": risk_level,
        "signals": signals,
        "confidence": confidence,
        "evidence": {
            "component_model": spec.model,
            "vendor": spec.vendor,
            "抗灾能力等级": grade,
            "预期出险风险等级": risk_level,
            "建议加费幅度": (
                f"+{uplift:.0%}"
                if uplift is not None
                else "无需加费"
            ),
            "加费幅度说明": (
                "建议区间（比例 0.7~0.8 给 +10%、0.6~0.7 给 +20%、低于免责线给 +30%），"
                "切分点为初值，待历史出险数据校准；最终费率由核保人按公司费率表确定"
                if uplift is not None
                else "组件能力覆盖当地需求，无需加费"
            ),
            "note": note,
            "安装方式折减系数": mounting_factor,
            "安装方式档位": mounting_key,
            "安装缺陷升档": risk_bumped,
            "行业出险参考": (
                f"自然灾害占光伏电站出险的 {INDUSTRY_CLAIM_STATS['自然灾害占比']}，"
                f"其中风灾 {INDUSTRY_CLAIM_STATS['风灾占比']}、"
                f"雨雪雷暴冰雹合计 {INDUSTRY_CLAIM_STATS['雨雪雷暴冰雹合计']}"
            ),
            "数据来源": {
                "组件参数": spec.source,
                "气象数据": climate.source,
                "出险统计": INDUSTRY_CLAIM_STATS["来源"],
            },
        },
        "detail": {
            "min_ratio": round(min_ratio, 3),
            "瓶颈环节": worst_name,
            "建议加费幅度": uplift,
            "安装方式": mounting_key,
            "安装方式折减系数": mounting_factor,
            "安装缺陷升档": risk_bumped,
            "缺失对比项": missing_hazards,
            "不适用项": ["雪荷载"] if no_snow else [],
            "comparisons": comparisons,
            "region": {
                "province": climate.province,
                "city": climate.city,
            },
        },
    }


def as_check_observation(result: dict[str, Any]) -> dict[str, Any]:
    """把量化结果转成规则引擎能直接消费的 M7-3 观测结果。"""
    observation: dict[str, Any] = {"evidence": result.get("evidence") or {}}
    # 把逐项"能力 ÷ 需求"对比链写进 evidence，报告与前端可据此画决策链
    if result.get("detail"):
        observation["evidence"]["决策链"] = result["detail"]
    if result.get("signals"):
        observation["signals"] = list(result["signals"])
    if isinstance(result.get("confidence"), (int, float)):
        observation["confidence"] = float(result["confidence"])
    return observation
