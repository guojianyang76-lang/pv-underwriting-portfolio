"""设备清单解析通道。

实务中"施工合同 / 备案证 / 设备清单"三选一即可作为项目证明；评审材料包里给的就是设备清单。
它还能提供铭牌照片之外的第二个组件型号来源——材料包里常常没有铭牌照片，但设备清单里有型号。

产出两部分：
1. M5 观测结果（项目证明，参与禁投关键词与字段抽取）
2. 组件型号（供 M7 抗灾量化使用，来源标注为设备清单）
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .certificate import REJECT_KEYWORDS, find_reject_keywords

COMPONENT_KEYWORDS = ("组件", "光伏板", "光伏组件", "电池板")
INVERTER_KEYWORDS = ("逆变器",)

# 从规格型号里挑出真正的组件型号（JAM72D42-630W 这类），排除纯数字规格
MODEL_PATTERN = re.compile(r"[A-Za-z]{2,}[0-9A-Za-z\-/\.]{4,}")

# 只写功率的规格（700w / 720W / 585W）不是型号：设备清单里常见"组件 700w 张 6584 中节能"，
# 这种行只能提供"厂商 + 功率"，必须再去公开库按厂商同功率段定位，不能拿 700W 当型号查。
POWER_ONLY_PATTERN = re.compile(r"^\d{3,4}\s*(?:w|W|kw|KW|kW|千瓦|瓦)?$")

# 安装位置里出现这些词，说明电站可能装在涉水环境上（官方阶段二要求核实）
WATER_LOCATION_HINTS = (
    "水池",
    "蓄水池",
    "水面",
    "水塘",
    "池塘",
    "湖",
    "河",
    "海",
    "滩涂",
    "鱼塘",
    "渔光",
    "水上",
    "漂浮",
)

# 规模判断阈值（官方阶段二："判断电池组件规模，剔除集中式中大型光伏电站"）。
# 业务复核人业务复核人确认：5000 块以上才需要核实，避免把正常工商业屋顶项目全部标成待核实。
LARGE_UNITS_HINT = 5000
CENTRALIZED_UNITS_HINT = 10000

# 蓄水池顶不算涉水场景（业务复核人确认）：正常承保，但要在报告里提示。
# 涉水拒保指的是电站直接坐落于江河湖塘海等开放水体上。
# 注意：这里刻意不写单独的"水池"，避免把"污水池边"这类真正的涉水位置误放进"不算涉水"那一档。
WATER_NOT_REJECT_HINTS = ("蓄水池", "水池顶", "消防水池", "冷却池")


def _to_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _pick_model(raw: str) -> str:
    """从"JAM72D42-630W，8525块"这样的规格字段里挑出型号。"""
    candidate = _to_text(raw).split("，")[0].split(",")[0].strip()
    if not candidate:
        return ""
    # 纯功率（700w / 720W）不是型号：留空，交给"厂商 + 功率"去公开库定位。
    if POWER_ONLY_PATTERN.match(candidate):
        return ""
    match = MODEL_PATTERN.search(candidate)
    if match:
        return match.group(0)
    return candidate if candidate and not candidate.isdigit() else ""


def _to_int(value: Any) -> int:
    """把"402""8525块""3 台"这类数量解析成整数。"""
    text = _to_text(value)
    digits = ""
    for char in text:
        if char.isdigit():
            digits += char
        elif digits:
            break
    try:
        return int(digits) if digits else 0
    except ValueError:
        return 0


def _to_amount(value: Any) -> float:
    """把"340092""117,8155"这类金额解析成数字。"""
    text = _to_text(value).replace(",", "").replace("，", "")
    cleaned = ""
    for char in text:
        if char.isdigit() or char == ".":
            cleaned += char
        elif cleaned:
            break
    try:
        return float(cleaned) if cleaned else 0.0
    except ValueError:
        return 0.0


def _power_w(model: str) -> int:
    """从型号里猜组件功率（航天705 → 705W；JAM72D42-630W → 630W）。"""
    for match in re.finditer(r"\d{3,4}", _to_text(model)):
        value = int(match.group(0))
        if 100 <= value <= 1000:
            return value
    return 0


def _read_sheet_rows(target: Path) -> list[tuple]:
    """读出表格内容。

    老版 .xls（Excel 97-2003 二进制格式）openpyxl 读不了，实测会导致**整份设备清单丢失**、
    进而"组件型号取不到 → 量化链路断掉"。所以这里按扩展名分流：
    .xls 走 pandas + xlrd，其余走 openpyxl。
    """
    if target.suffix.lower() == ".xls":
        try:
            import pandas as pd
        except ImportError as error:  # pragma: no cover
            raise RuntimeError("解析 .xls 需要 pandas 与 xlrd（pip install pandas xlrd）") from error
        try:
            frame = pd.read_excel(target, header=None, engine="xlrd")
        except Exception as error:  # noqa: BLE001 - 缺 xlrd 时给出可执行的提示
            raise RuntimeError(
                f"读取 .xls 失败（{error}）。请安装 xlrd：pip install xlrd；"
                "或在 Excel 里另存为 .xlsx 后重新上传"
            ) from error
        return [tuple(row) for row in frame.itertuples(index=False, name=None)]

    try:
        from openpyxl import load_workbook
    except ImportError as error:  # pragma: no cover
        raise RuntimeError("解析 Excel 需要 openpyxl") from error

    workbook = load_workbook(target, data_only=True)
    sheet = workbook[workbook.sheetnames[0]]
    return list(sheet.iter_rows(values_only=True))


def parse_equipment_list(path: Path | str) -> dict[str, Any]:
    """解析设备清单，提取项目名称、组件与逆变器信息。"""
    target = Path(path)
    if not target.exists():
        raise FileNotFoundError(f"设备清单不存在：{target}")

    rows = _read_sheet_rows(target)
    if not rows:
        raise ValueError("设备清单是空的")

    # 第一行通常是项目名称，例如"高达重工项目设备清单"
    title = ""
    for row in rows[:3]:
        for cell in row:
            text = _to_text(cell)
            if text and "清单" in text:
                title = text
                break
        if title:
            break
    if not title:
        title = _to_text(rows[0][0]) if rows[0] else ""

    # 定位表头行
    header_index = 0
    for index, row in enumerate(rows[:10]):
        joined = " ".join(_to_text(cell) for cell in row)
        # 两种表头都见过："材料名称+规格型号"和"设备名称+设备型号规格"，
        # 只要同时出现名称列与规格/型号列就认为是表头行
        has_name = any(word in joined for word in ("材料名称", "设备名称", "名称"))
        has_spec = "规格" in joined or "型号" in joined
        if has_name and has_spec:
            header_index = index
            break
    header = [_to_text(cell) for cell in rows[header_index]]

    def column(*names: str) -> int | None:
        for position, value in enumerate(header):
            if any(name in value for name in names):
                return position
        return None

    # 表头写法实测至少有三种：
    #   材料名称 / 设备名称 / 名称（评审组给的设备清单直接写"名称"）
    #   品牌 / 生产厂商（浙江的清单写"生产厂商"）
    # 少认一种就会把整张表当成空表——组件型号取不到，量化整段消失。
    category_col = column("一级类别", "类别", "设备名称", "材料名称", "名称")
    brand_col = column("品牌", "生产厂商", "厂商")
    model_col = column("规格型号", "规格", "型号")
    quantity_col = column("数量")
    price_col = column("单价")
    amount_col = column("总价", "金额", "合计", "总资产", "保额")
    location_col = column("安装使用位置", "安装位置", "使用位置", "位置")

    components: list[dict[str, Any]] = []
    inverters: list[dict[str, Any]] = []
    locations: list[str] = []
    last_category = ""

    for row in rows[header_index + 1 :]:
        if not row:
            continue
        category = _to_text(row[category_col]) if category_col is not None else ""
        if category:
            last_category = category
        else:
            # 真实清单里同一类设备会拆成多行：只有第一行写"组件"，
            # 后面的延续行（如"航天705 / 375块 / 蓄水池顶"）类别列是空的。
            # 这里沿用上一行的类别，否则会丢掉后几组组件。
            category = last_category
        if not category:
            continue
        brand = _to_text(row[brand_col]) if brand_col is not None else ""
        raw_model = _to_text(row[model_col]) if model_col is not None else ""
        quantity = _to_text(row[quantity_col]) if quantity_col is not None else ""
        location = _to_text(row[location_col]) if location_col is not None else ""
        # 清单里大量空行会沿用上一行的类别，白占位置还可能混进"组件行"摘要。
        if not (brand or raw_model or quantity or location):
            continue
        if location and location not in locations:
            locations.append(location)
        amount = _to_amount(row[amount_col]) if amount_col is not None else 0.0
        if not amount and price_col is not None:
            amount = _to_amount(row[price_col]) * _to_int(quantity)
        entry = {
            "品牌": brand,
            "规格": raw_model,
            "型号": _pick_model(raw_model),
            "功率W": _power_w(raw_model),
            "数量": quantity,
            "数量值": _to_int(quantity),
            "安装位置": location,
            "金额": amount,
        }
        if any(keyword in category for keyword in COMPONENT_KEYWORDS):
            components.append(entry)
        elif any(keyword in category for keyword in INVERTER_KEYWORDS):
            inverters.append(entry)

    # 组件规模与造价汇总：官方阶段二要求"判断组件规模，剔除集中式中大型电站"、
    # "投资造价是否与保额存在较大差异"，这两项都能从设备清单直接算出来
    component_units = sum(int(item.get("数量值") or 0) for item in components)
    power_w = max(
        (
            int(item.get("功率W") or 0) or _power_w(item.get("型号", ""))
            for item in components
        ),
        default=0,
    )
    capacity_kw = round(component_units * power_w / 1000, 1) if power_w else 0.0
    total_amount = round(
        sum(float(item.get("金额") or 0) for item in components + inverters), 2
    )
    water_locations = [
        item
        for item in locations
        if any(hint in item for hint in WATER_LOCATION_HINTS)
    ]

    return {
        "file": target.name,
        "title": title,
        "components": components,
        "inverters": inverters,
        "locations": locations,
        "component_units": component_units,
        "component_power_w": power_w,
        "capacity_kw": capacity_kw,
        "total_amount": total_amount,
        "water_locations": water_locations,
        "row_count": len(rows) - header_index - 1,
    }


def as_certificate_observation(
    parsed: dict[str, Any], applicant: dict[str, Any] | None = None
) -> dict[str, Any]:
    """把设备清单转成 M5（项目证明）的观测结果。"""
    applicant = applicant or {}
    title = parsed.get("title", "")
    keyword = find_reject_keywords([title])
    components = parsed.get("components") or []

    summary = "；".join(
        f"{item['品牌']} {item['型号']}（{item['数量']}）"
        for item in components[:4]
        if item.get("型号") or item.get("品牌")
    )

    checks: dict[str, Any] = {
        "M5-1": {
            "confidence": 0.9,
            "evidence": {
                "file": parsed.get("file"),
                "location": "设备清单项目名称",
                "quote": f"{title}（设备清单作为项目证明材料）",
            },
        },
        "M5-4": {
            "confidence": 0.85,
            "evidence": {
                "file": parsed.get("file"),
                "location": "设备清单明细",
                "quote": f"组件：{summary or '未识别到组件行'}",
            },
        },
    }
    if keyword["exact"]:
        checks["M5-1"]["signal"] = "hit"
    elif keyword["alias"]:
        checks["M5-1"]["signal"] = "hit"
        checks["M5-1"]["evidence"]["needs_review"] = True

    # M5-5（阶段二）：电站规模、投资造价与安装位置核对
    units = int(parsed.get("component_units") or 0)
    capacity_kw = float(parsed.get("capacity_kw") or 0)
    total_amount = float(parsed.get("total_amount") or 0)
    water_locations = parsed.get("water_locations") or []
    locations = parsed.get("locations") or []
    insured_amount = _to_amount(applicant.get("insured_amount_wan"))

    attention: list[str] = []
    facts: list[str] = []
    if units:
        facts.append(f"组件 {units} 块" + (f"，估算容量 {capacity_kw} kW" if capacity_kw else ""))
        if units >= CENTRALIZED_UNITS_HINT:
            attention.append(f"组件数量 {units} 块，已达到大型电站规模，需核实是否属于集中式")
        elif units >= LARGE_UNITS_HINT:
            attention.append(
                f"组件数量 {units} 块，已超过 5000 块核实线，需核实电站类型"
            )
    if total_amount:
        facts.append(f"设备清单金额合计约 {round(total_amount / 10000, 1)} 万元")
    if water_locations:
        # 蓄水池顶 / 水池顶不算涉水（业务复核人确认）：正常承保，只提示
        pond_like = [
            item for item in water_locations
            if any(hint in item for hint in WATER_NOT_REJECT_HINTS)
        ]
        open_water = [item for item in water_locations if item not in pond_like]
        if pond_like:
            # 业务复核人的口径是"不算涉水，正常承保但要提示"，所以走提示而不是拒保线索
            attention.append(
                "安装位置为"
                + "、".join(pond_like)
                + "（蓄水池 / 水池顶，按业务口径不算涉水场景，正常承保；"
                "因水池顶结构承载与防水与普通屋面不同，提示核保人核实屋面承重与防水做法）"
            )
        if open_water:
            attention.append(
                "安装位置出现开放水体线索："
                + "、".join(open_water)
                + "，需核实是否属于涉水场景"
            )
    if locations:
        facts.append("安装位置：" + "、".join(locations))
    if insured_amount:
        difference = abs(total_amount / 10000 - insured_amount)
        ratio = difference / insured_amount if insured_amount else 0
        if ratio >= 0.5:
            attention.append(
                f"设备清单金额（{round(total_amount / 10000, 1)} 万元）与投保保额"
                f"（{insured_amount} 万元）差异较大，需核实投资造价"
            )
        facts.append(f"投保保额 {insured_amount} 万元")

    checks["M5-5"] = {
        "confidence": 0.85,
        "evidence": {
            "file": parsed.get("file"),
            "location": "设备清单汇总",
            "quote": "；".join(facts) or "设备清单未提供规模与造价信息",
            "note": "；".join(attention),
        },
    }
    if attention:
        checks["M5-5"]["signal"] = "attention"

    return {
        "id": "M5",
        "provided": True,
        "files": [parsed.get("file") or "设备清单"],
        "confidence": 0.9,
        "checks": checks,
        "diagnostics": {
            "source": "设备清单",
            "title": title,
            "components": components,
            "inverters": parsed.get("inverters") or [],
        },
    }


def primary_component_model(parsed: dict[str, Any]) -> str:
    """取设备清单里第一个可用的组件型号（供抗灾量化使用）。"""
    component = primary_component(parsed)
    return _to_text(component.get("型号"))


def primary_component(parsed: dict[str, Any]) -> dict[str, Any]:
    """挑出用于抗灾量化的主组件行。

    优先选写了完整型号的行；都只写功率时，选"数量 × 功率"最大的一行
    （即装机容量占比最大的那一款），避免拿一个边角型号代表整个电站。
    返回的行可能只有"品牌 + 功率W"（例如"通威 720W"），这时型号为空，
    由上层再按"厂商 + 功率"去公开库定位。
    """
    candidates = [
        item
        for item in parsed.get("components") or []
        if _to_text(item.get("型号")) or int(item.get("功率W") or 0)
    ]
    if not candidates:
        return {}

    with_model = [item for item in candidates if _to_text(item.get("型号"))]
    pool = with_model or candidates

    def weight(item: dict[str, Any]) -> int:
        units = int(item.get("数量值") or 0) or 1
        power = int(item.get("功率W") or 0) or 1
        return units * power

    return max(pool, key=weight)


def component_rows(parsed: dict[str, Any]) -> list[dict[str, Any]]:
    """按装机容量从大到小返回所有可用组件行（供"厂商 + 功率"逐行定位型号）。"""
    rows = [
        item
        for item in parsed.get("components") or []
        if _to_text(item.get("型号")) or int(item.get("功率W") or 0)
    ]

    def weight(item: dict[str, Any]) -> int:
        units = int(item.get("数量值") or 0) or 1
        power = int(item.get("功率W") or 0) or 1
        return units * power

    return sorted(rows, key=weight, reverse=True)


def is_reject_title(title: str) -> bool:
    return any(word in (title or "") for word in REJECT_KEYWORDS)
