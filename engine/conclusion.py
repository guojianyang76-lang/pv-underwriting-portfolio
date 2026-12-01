"""把结构化审核结果压缩成一段“人和报告都能直接读”的结论摘要。

页面和 PDF 都只读这一份摘要，避免同一条案件在网页上写一套、导出后又写一套。
摘要只做归纳，不重新判定：所有结论仍然来自规则引擎写好的 decision / overall。
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

DECISIVE = ("拒保", "不承保", "拦截")


def _text(value: Any, limit: int = 160) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else f"{text[:limit]}…"


def _evidence_of(point: dict[str, Any]) -> tuple[str, str]:
    evidence = point.get("evidence") or {}
    location = " ".join(
        part
        for part in (
            str(evidence.get("file") or "").strip(),
            str(evidence.get("location") or "").strip(),
        )
        if part
    )
    return location, _text(evidence.get("quote"))


def _short_point(point: dict[str, Any]) -> dict[str, Any]:
    location, quote = _evidence_of(point)
    return {
        "material_id": str(point.get("material_id") or ""),
        "material": str(point.get("material") or ""),
        "check_id": str(point.get("check_id") or ""),
        "check": str(point.get("check") or ""),
        "decision": str(point.get("decision_label") or point.get("decision") or ""),
        "rule_ref": str(point.get("rule_ref") or ""),
        "evidence_file": location,
        "evidence_quote": quote,
    }


def _dedupe(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    out: list[dict[str, Any]] = []
    for point in points:
        key = (str(point.get("material_id") or ""), str(point.get("check_id") or ""))
        if key in seen:
            continue
        seen.add(key)
        out.append(point)
    return out


def _version_seed(report: dict[str, Any]) -> str:
    overall = report.get("overall") or {}
    payload = {
        "decision": report.get("decision"),
        "counts": overall.get("counts"),
        "risk_points": [
            (
                point.get("material_id"),
                point.get("check_id"),
                point.get("decision_label") or point.get("decision"),
                (point.get("evidence") or {}).get("quote"),
            )
            for point in overall.get("risk_points") or []
        ],
        "more_info": [
            (item.get("material_id"), item.get("check_id"), item.get("reason"))
            for item in overall.get("more_info_items") or []
        ],
        "missing": overall.get("missing_materials") or [],
        "consistency": overall.get("consistency_alert") or None,
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]


def build_conclusion(
    report: dict[str, Any],
    generated_at: str | None = None,
) -> dict[str, Any]:
    """生成页面与 PDF 共用的结论摘要。"""

    overall = report.get("overall") or {}
    counts = overall.get("counts") or {}
    decision = str(report.get("decision") or "未评估")
    environment = list(overall.get("environment_rejects") or [])
    other = list(overall.get("other_rejects") or [])
    risk_points = list(overall.get("risk_points") or [])
    more_info = list(overall.get("more_info_items") or [])
    missing = [str(item) for item in (overall.get("missing_materials") or [])]
    low_conf = list(overall.get("low_confidence_items") or [])
    consistency = overall.get("consistency_alert") or {}

    decisive = _dedupe([*environment, *other])
    if not decisive and any(
        any(word in str(point.get("decision_label") or point.get("decision") or "") for word in DECISIVE)
        for point in risk_points
    ):
        decisive = [
            point
            for point in risk_points
            if any(
                word in str(point.get("decision_label") or point.get("decision") or "")
                for word in DECISIVE
            )
        ]
    # 旧报告里有时只把拒保结论放在 risk_points，没有单独归到 environment/other；
    # 这里补回“其他明确拒保”，确保摘要能点名具体检查项和证据，而不是只说“命中 N 项”。
    if not environment and not other and decisive:
        other = list(decisive)

    improvements = [
        point
        for point in risk_points
        if not any(
            word in str(point.get("decision_label") or point.get("decision") or "")
            for word in DECISIVE
        )
    ]

    reasons: list[str] = []
    if consistency.get("severity") == "high":
        reasons.append(
            f"材料一致性存疑：{_text(consistency.get('title'), 80)}；"
            "需先确认照片、备案证与投保信息是否属于同一家企业"
        )

    if decision == "拒保":
        if environment:
            first = environment[0]
            _, quote = _evidence_of(first)
            reasons.append(
                f"环境 / 业务范围硬性拒保：{first.get('check') or '检查项'}"
                + (f"（{quote}）" if quote else "")
            )
        other_without_env = [
            point
            for point in other
            if (point.get("material_id"), point.get("check_id"))
            not in {(item.get("material_id"), item.get("check_id")) for item in environment}
        ]
        if other_without_env:
            env_like = [
                point
                for point in other_without_env
                if str(point.get("check_id") or "") in {"M1-1", "M2-1"}
            ]
            other_like = [point for point in other_without_env if point not in env_like]

            def _named(items: list[dict[str, Any]]) -> str:
                values = []
                for point in items[:3]:
                    _, quote = _evidence_of(point)
                    name = str(point.get("check") or point.get("check_id") or "检查项")
                    values.append(f"{name}（{quote}）" if quote else name)
                return "、".join(values)

            if env_like:
                reasons.append("环境 / 业务范围硬性拒保：" + _named(env_like))
            if other_like:
                reasons.append("其他明确拒保：" + _named(other_like))
        if not environment and not other_without_env:
            reasons.append(f"规则引擎判定为拒保，命中 {len(risk_points)} 项风险点")
        if more_info or missing or low_conf:
            reasons.append(
                f"另有 {len(more_info) + len(missing) + len(low_conf)} 项材料缺口 / 待核实事项，"
                "不改变当前拒保结论"
            )
        headline = f"本案命中 {len(decisive) or len(risk_points)} 项硬性风险，AI 初步意见为「拒保」。"
        next_action = "拒绝承保；如材料归属或证据有异议，先由核保人复核证据链。"
    elif decision == "建议补材":
        gap_titles = [
            f"{item.get('material') or ''}·{item.get('check') or ''}".strip("·")
            for item in more_info
        ] + missing + [
            f"{item.get('material') or ''}·{item.get('check') or '整份材料'}（识别置信度不足）".strip("·")
            for item in low_conf
        ]
        gap_materials = list(
            dict.fromkeys(
                str(item.get("material") or "").strip()
                for item in [*more_info, *low_conf]
                if str(item.get("material") or "").strip()
            )
        )
        if missing and not gap_materials:
            gap_materials = ["缺失材料"]
        headline = (
            f"现有材料不足以形成承保结论，AI 初步意见为「建议补材」；"
            f"需补齐 {len(gap_materials) or 1} 类材料（{len(gap_titles)} 项检查）后重新核保。"
        )
        if gap_titles:
            reasons.append("优先补齐：" + "、".join(_text(item, 40) for item in gap_titles[:3]))
        if low_conf:
            reasons.append(
                f"其中 {len(low_conf)} 项为识别置信度不足，需补拍清晰照片或人工核实后才可出结论"
            )
        if improvements:
            reasons.append(
                f"已命中 {len(improvements)} 项提示，补材时一并核实，"
                "暂不据此直接拒保"
            )
        next_action = "按补材清单补齐材料后重新核保，补齐前不出承保结论。"
    else:
        headline = (
            f"未命中硬性拒保项，AI 初步意见为「{decision}」；"
            f"已核对 {counts.get('materials', 0)} 类材料、{counts.get('checks', 0)} 项检查。"
        )
        if improvements:
            reasons.append(
                f"{len(improvements)} 项风险改善 / 关注项："
                + "、".join(str(point.get("check") or "") for point in improvements[:4])
            )
        else:
            reasons.append(
                "未发现需附加条件的风险提示，可按标准条款承保。"
                if decision == "承保"
                else "未发现额外风险提示，具体条件由核保人确认。"
            )
        if low_conf:
            reasons.append(
                f"另有 {len(low_conf)} 项可选材料识别置信度不足，"
                f"已标注人工复核，不改变本次{decision}结论。"
            )
        if consistency:
            reasons.append(
                f"材料一致性提醒仍需核保人确认，但不改变当前{decision}意见。"
            )
        if "加费" in decision or "附加条件" in decision:
            next_action = (
                f"按「{decision}」处理；具体费率 / 免责条款由核保人确认后承保。"
            )
        else:
            next_action = "按标准条款承保；提示项纳入承保条件并留痕。"

    # 同一份摘要必须让页面和 PDF 都能逐字对上：这里不放任何页面专用文案。
    return {
        "decision": decision,
        "headline": headline,
        "reasons": list(dict.fromkeys(item for item in reasons if item.strip())),
        "next_action": next_action,
        "decisive": [_short_point(point) for point in decisive[:8]],
        "improvements": [_short_point(point) for point in improvements[:8]],
        "pending": [
            {
                "material_id": str(item.get("material_id") or ""),
                "material": str(item.get("material") or ""),
                "check_id": str(item.get("check_id") or ""),
                "check": str(item.get("check") or ""),
                "reason": _text(item.get("reason")),
            }
            for item in more_info[:8]
        ]
        + [
            {
                "material_id": str(item.get("material_id") or ""),
                "material": str(item.get("material") or ""),
                "check_id": str(item.get("check_id") or ""),
                "check": str(item.get("check") or "整份材料"),
                "reason": (
                    f"识别置信度 {round(float(item['confidence']), 2)}，低于规则阈值，需补拍或人工核实"
                    if isinstance(item.get("confidence"), (int, float))
                    else "识别置信度不足，需补拍或人工核实"
                ),
            }
            for item in low_conf[:8]
        ]
        + [
            {
                "material_id": "",
                "material": "",
                "check_id": "",
                "check": text,
                "reason": "缺少必需材料，补齐后可重新核保",
            }
            for text in missing[:8]
        ],
        "counts": {
            "materials": counts.get("materials", 0),
            "checks": counts.get("checks", 0),
            "risk_points": counts.get("risk_points", 0),
            "decisive": len(decisive),
            "pending": len(more_info) + len(missing) + len(low_conf),
            "improvements": len(improvements),
        },
        "generated_at": generated_at
        or datetime.now().astimezone().strftime("%Y-%m-%d %H:%M"),
        "version": f"v-{_version_seed(report)}",
        "source": "rule-engine",
    }
