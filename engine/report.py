"""把审核结果渲染成结构化 JSON 与可读报告（核保人员可直接使用）。"""

from __future__ import annotations

from typing import Any

from .evaluator import CaseResult

QUANT_MATERIAL_IDS = {"M7"}

SITE_LABELS = {
    "province": "省份",
    "city": "城市",
    "history_max_hail_mm": "历史最大冰雹(mm)",
    "design_wind_speed": "设计风速",
    "snow_load": "雪荷载",
}


def _format_site(site: dict[str, Any]) -> str:
    if not site:
        return ""
    place = f"{site.get('province', '')}{site.get('city', '')}".strip()
    extras = [
        f"{SITE_LABELS.get(key, key)} {value}"
        for key, value in site.items()
        if key not in {"province", "city"}
    ]
    if extras:
        return f"{place}（{'、'.join(extras)}）" if place else "、".join(extras)
    return place


def to_dict(result: CaseResult) -> dict[str, Any]:
    return result.to_dict()


def collect_quant(result: CaseResult) -> dict[str, Any]:
    """从铭牌材料里汇总自然灾害风险量化信息。"""
    quant: dict[str, Any] = {}
    for material in result.materials:
        if material.material_id not in QUANT_MATERIAL_IDS:
            continue
        for check in material.checks:
            if check.check_id == "M7-2" and check.evidence:
                quant.update({f"参数_{key}": value for key, value in check.evidence.items()})
            if check.check_id == "M7-3":
                if check.evidence:
                    quant.update(
                        {f"量化_{key}": value for key, value in check.evidence.items()}
                    )
                if check.decision != "未评估":
                    quant["量化_结论"] = check.decision
    if result.site:
        quant["安装地区"] = _format_site(result.site)
    return quant


def to_markdown(result: CaseResult) -> str:
    lines: list[str] = []
    overall = result.overall

    lines.append(f"# 核保评估报告（{result.case_id}）")
    lines.append("")
    lines.append(f"## 综合核保意见：**{result.decision}**")
    lines.append("")

    applicant = result.applicant
    if applicant:
        lines.append(
            f"- 投保人：{applicant.get('insured_name', '-')}"
            f"　投保地址：{applicant.get('insured_address', '-')}"
            f"　拟起保日期：{applicant.get('policy_start_date', '-')}"
        )
    counts = overall.get("counts", {})
    lines.append(
        f"- 审核范围：{counts.get('materials', 0)} 类材料 / "
        f"{counts.get('checks', 0)} 项检查　"
        f"命中风险点：{counts.get('risk_points', 0)} 项"
    )
    for note in overall.get("notes", []):
        lines.append(f"- {note}")
    lines.append("")

    lines.append("## 一、逐项材料审核结论")
    lines.append("")
    lines.append("| 材料 | 结论 | 风险点 |")
    lines.append("| --- | --- | --- |")
    for material in result.materials:
        risks = [check for check in material.checks if check.is_risk]
        risk_text = (
            "；".join(f"{check.name}({check.decision})" for check in risks) if risks else "-"
        )
        decision = material.decision
        if material.issue:
            decision = f"{decision}（{material.issue}）"
        lines.append(f"| {material.name} | {decision} | {risk_text} |")
    lines.append("")

    lines.append("## 二、风险点清单（含定位与依据）")
    lines.append("")
    risk_points = overall.get("risk_points", [])
    if not risk_points:
        lines.append("未发现风险点。")
    else:
        lines.append("| 结论 | 材料 | 检查项 | 依据条款 | 位置 / 证据 |")
        lines.append("| --- | --- | --- | --- | --- |")
        for point in risk_points:
            evidence = point.get("evidence") or {}
            location = (
                evidence.get("location") or evidence.get("file") or "见证据说明"
            )
            quote = evidence.get("quote")
            if quote and quote not in location:
                location = f"{location}：{quote}"
            lines.append(
                f"| {point.get('decision_label', point['decision'])} "
                f"| {point['material']} | {point['check']} "
                f"| {point['rule_ref']} | {location} |"
            )
    lines.append("")

    quant = collect_quant(result)
    if quant:
        lines.append("## 三、自然灾害风险量化")
        lines.append("")
        for key, value in quant.items():
            lines.append(f"- {key}：{value}")
        lines.append("")

    lines.append("## 四、风险提示与建议")
    lines.append("")
    suggestions = overall.get("suggestions", [])
    if suggestions:
        lines.extend(f"- {item}" for item in suggestions)
    else:
        lines.append("- 无附加条件，按标准条款承保。")
    lines.append("")

    return "\n".join(lines)
