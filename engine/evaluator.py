"""规则匹配：把识别结果映射成逐项审核结论与综合核保意见。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .ruleset import Check, Material, Ruleset

# 结论严重度：数字越大越严重。承保优惠、不适用属于信息项，不提升严重度。
DECISION_SEVERITY: dict[str, int] = {
    "通过": 0,
    "承保优惠": 0,
    "不适用": 0,
    "未评估": 0,
    "信息记录": 0,
    "待确认": 0,
    # "建议补材"不是风险点，但会改变综合意见（见 MORE_INFO_DECISIONS）
    "建议补材": 0,
    "提示": 1,
    "预警": 2,
    "附加条件": 3,
    "加费": 4,
    "拦截": 5,
    "不承保": 5,
    "拒保": 6,
}

OVERALL_BY_SEVERITY: dict[int, str] = {
    0: "承保",
    1: "承保",
    2: "承保",
    3: "附加条件",
    4: "加费",
    5: "拒保",
    6: "拒保",
}

NEEDS_MORE_INFO = "建议补材"

# 这些结论不构成风险点，但按官方口径必须让整案落到"建议补材"
# （材料看不清、水印不满足要求时，不允许直接出核保结论）
MORE_INFO_DECISIONS = frozenset({NEEDS_MORE_INFO})

# 直接拒保里"环境 / 业务范围"这一档：这几条命中时按最高优先级归因
ENVIRONMENT_REJECT_CHECKS = frozenset({"M1-1", "M2-1", "M2-2"})

# 可被"人工反馈学习"降级的硬性风险结论
HARD_REJECT_DECISIONS = frozenset({"拒保", "预警", "拦截", "不承保"})


def severity_of(decision: str) -> int:
    return DECISION_SEVERITY.get(decision, 0)


def _learned_overrides() -> dict[str, int]:
    """读取"被核保人更宽松推翻"的检查项次数（学习层，失败时返回空）。"""
    try:
        from engine.feedback import lenient_override_counts

        return lenient_override_counts()
    except Exception:  # noqa: BLE001 - 学习层不可用不影响主流程
        return {}


def _override_threshold() -> int:
    try:
        from engine.feedback import override_threshold

        return override_threshold()
    except Exception:  # noqa: BLE001
        return 2


@dataclass
class CheckResult:
    check_id: str
    name: str
    decision: str
    reason: str
    rule_ref: str
    signals: list[str] = field(default_factory=list)
    decisions: list[str] = field(default_factory=list)
    confidence: float | None = None
    low_confidence: bool = False
    evidence: dict[str, Any] = field(default_factory=dict)
    # 官方规则阶段：1=阶段一（命题验收口径）/ 2=阶段二（加分项）/ 3=阶段三
    phase: int = 1
    # 该条规则在官方文件中的出处
    source: str = ""
    # 按结论优先级被跳过的留痕：记录是哪几条检查已经出了更重的结论
    skipped_by: list[str] = field(default_factory=list)

    @property
    def severity(self) -> int:
        choices = self.decisions or [self.decision]
        return max(severity_of(item) for item in choices)

    @property
    def is_risk(self) -> bool:
        return self.severity > 0

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "check_id": self.check_id,
            "name": self.name,
            "decision": self.decision,
            "reason": self.reason,
            "rule_ref": self.rule_ref,
        }
        if self.phase != 1:
            data["phase"] = self.phase
        if self.source:
            data["source"] = self.source
        if self.signals:
            data["signals"] = self.signals
        if len(set(self.decisions)) > 1:
            data["decisions"] = self.decisions
        if self.confidence is not None:
            data["confidence"] = round(self.confidence, 3)
        if self.low_confidence:
            data["low_confidence"] = True
        if self.evidence:
            data["evidence"] = self.evidence
        if self.skipped_by:
            data["skipped_by"] = self.skipped_by
        return data


@dataclass
class MaterialResult:
    material_id: str
    name: str
    provided: bool
    file_count: int
    checks: list[CheckResult]
    required: bool = False
    files: list[str] = field(default_factory=list)
    confidence: float | None = None
    issue: str | None = None
    low_confidence: bool = False

    @property
    def severity(self) -> int:
        return max((check.severity for check in self.checks), default=0)

    @property
    def decision(self) -> str:
        if self.issue:
            return NEEDS_MORE_INFO
        if not self.provided and not self.required:
            return "不适用"
        if not self.checks:
            return "通过"
        return max(self.checks, key=lambda item: item.severity).decision

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "material_id": self.material_id,
            "name": self.name,
            "decision": self.decision,
            "provided": self.provided,
            "file_count": self.file_count,
            "files": self.files,
            "checks": [check.to_dict() for check in self.checks],
        }
        if self.confidence is not None:
            data["confidence"] = round(self.confidence, 3)
        if self.issue:
            data["issue"] = self.issue
        return data


@dataclass
class CaseResult:
    case_id: str
    decision: str
    materials: list[MaterialResult]
    overall: dict[str, Any]
    applicant: dict[str, Any] = field(default_factory=dict)
    site: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "decision": self.decision,
            "applicant": self.applicant,
            "site": self.site,
            "overall": self.overall,
            "materials": [material.to_dict() for material in self.materials],
        }


def _signals_of(observation: dict[str, Any]) -> list[str]:
    raw = observation.get("signals")
    if isinstance(raw, list):
        return [str(item) for item in raw]
    single = observation.get("signal")
    if single:
        return [str(single)]
    return []


def _decide(
    check: Check, observation: dict[str, Any]
) -> tuple[str, list[str], list[str]]:
    """按规则表里的 on_xxx 映射得出结论；没有任何信号就是通过。"""
    signals = _signals_of(observation)
    mapping = check.decision_keys

    matched = [(signal, mapping[signal]) for signal in signals if signal in mapping]
    if matched:
        _, best_decision = max(
            matched, key=lambda pair: severity_of(pair[1])
        )
        decisions: list[str] = []
        for _, decision in matched:
            if decision not in decisions:
                decisions.append(decision)
        return best_decision, [signal for signal, _ in matched], decisions

    # 少数规则没有 on_xxx，直接写 action: 拒保
    if signals:
        action = check.spec.get("action")
        if isinstance(action, str) and severity_of(action) > 0:
            return action, signals, [action]

    return "通过", [], []


def _evaluate_check(
    check: Check,
    observation: dict[str, Any] | None,
    threshold: float,
    learned_overrides: dict[str, int] | None = None,
) -> CheckResult:
    rule_ref = f"自核规则 {check.id}"
    detail = check.spec.get("detail") or ""

    if check.spec.get("method") == "none":
        return CheckResult(
            check_id=check.id,
            name=check.name,
            decision=str(check.spec.get("action") or "通过"),
            reason=detail or "首期不做深度识别",
            rule_ref=rule_ref,
            phase=check.phase,
            source=str(check.spec.get("source") or ""),
        )

    if observation is None:
        return CheckResult(
            check_id=check.id,
            name=check.name,
            decision="未评估",
            reason="没有拿到该项的识别结果，本项未参与判定",
            rule_ref=rule_ref,
            phase=check.phase,
            source=str(check.spec.get("source") or ""),
        )

    decision, signals, decisions = _decide(check, observation)

    confidence: float | None = None
    raw_confidence = observation.get("confidence")
    if isinstance(raw_confidence, (int, float)):
        confidence = float(raw_confidence)
    low_confidence = confidence is not None and confidence < threshold
    if low_confidence and decision == "通过":
        # 置信度不足时不能声称"未发现风险"，否则报告会误导核保人
        decision = "待确认"

    learned_note = ""
    if learned_overrides and decision in HARD_REJECT_DECISIONS:
        learned_count = learned_overrides.get(check.id, 0)
        if learned_count:
            # 决赛安全口径：硬性拒保信号永远不因历史反馈自动降级。
            # 历史反馈只提示“这里以前有分歧”，最终仍按本次证据出拒保，
            # 由核保人在具体案件上人工推翻，避免“该拒的”被悄悄放过。
            learned_note = (
                f"该检查项曾被核保人推翻 {learned_count} 次，本次请重点复核；"
                "硬性拒保信号保留，不自动降级"
            )

    evidence = observation.get("evidence") or {}
    reason_parts: list[str] = []
    if detail:
        reason_parts.append(detail)
    if evidence.get("note"):
        reason_parts.append(str(evidence["note"]))
    if learned_note:
        reason_parts.append(learned_note)
    if not reason_parts:
        reason_parts.append(
            f"{check.name}：{'未发现风险' if decision == '通过' else decision}"
        )
    # M1-4 的规则条文很长，核保人真正需要看的是“这一张照片为什么不过”。
    # 有具体水印说明时，直接用具体说明替换通用条文，避免结论写得模糊。
    if check.id == "M1-4" and evidence.get("note"):
        reason_parts = [str(evidence["note"])]

    return CheckResult(
        check_id=check.id,
        name=check.name,
        decision=decision,
        reason="；".join(reason_parts),
        rule_ref=rule_ref,
        signals=signals,
        decisions=decisions,
        confidence=confidence,
        low_confidence=low_confidence,
        evidence=evidence,
        phase=check.phase,
        source=str(check.spec.get("source") or ""),
    )


def _evaluate_material(
    material: Material,
    payload: dict[str, Any] | None,
    ruleset: Ruleset,
    phase: int,
    learned_overrides: dict[str, int] | None = None,
) -> MaterialResult:
    files = list((payload or {}).get("files") or [])
    # 没写明 provided 时按"有没有交文件"推断，避免样本漏字段被当成已提供
    provided = bool(payload) and bool(payload.get("provided", bool(files)))
    file_count = len(files)
    checks_obs = dict((payload or {}).get("checks") or {})
    raw_confidence = (payload or {}).get("confidence")
    confidence = (
        float(raw_confidence) if isinstance(raw_confidence, (int, float)) else None
    )

    checks = [
        _evaluate_check(
            check,
            checks_obs.get(check.id),
            ruleset.low_confidence_threshold,
            learned_overrides,
        )
        for check in material.checks
        if check.phase <= phase
    ]

    issue: str | None = None
    if material.required:
        if not provided:
            issue = f"缺少必需材料：{material.name}"
        elif file_count < material.min_count:
            issue = (
                f"{material.name} 数量不足：需要 {material.min_count} 份，"
                f"实际 {file_count} 份"
            )

    low_confidence = (
        confidence is not None and confidence < ruleset.low_confidence_threshold
    )

    return MaterialResult(
        material_id=material.id,
        name=material.name,
        provided=provided,
        file_count=file_count,
        checks=checks,
        required=material.required,
        files=files,
        confidence=confidence,
        issue=issue,
        low_confidence=low_confidence,
    )


def _collect_low_confidence(materials: list[MaterialResult]) -> list[dict[str, Any]]:
    check_items = [
        {
            "material_id": material.material_id,
            "material": material.name,
            "check_id": check.check_id,
            "check": check.name,
            "confidence": round(check.confidence, 3) if check.confidence is not None else None,
            # 只有必需材料、或直接决定拒保的环境检查项，低置信度才允许把
            # 整案压成“建议补材”。可选材料（M2/M3/M4/M6/M7/M8）的低置信度
            # 只标人工复核，避免把本来能承保的案子误杀。
            "blocking": bool(
                material.required or check.check_id in ENVIRONMENT_REJECT_CHECKS
            ),
        }
        for material in materials
        for check in material.checks
        if check.low_confidence
    ]
    # 整份材料置信度不足、但单项都没给置信度的，也要补进来
    covered = {item["material_id"] for item in check_items}
    material_items = [
        {
            "material_id": material.material_id,
            "material": material.name,
            "check_id": None,
            "check": "整份材料",
            "confidence": round(material.confidence, 3) if material.confidence is not None else None,
            "blocking": bool(material.required),
        }
        for material in materials
        if material.low_confidence and material.material_id not in covered
    ]
    return check_items + material_items


def _apply_priority_skips(
    materials: list[MaterialResult], ruleset: Ruleset
) -> None:
    """按结论优先级跳过重复判定，并把跳过原因留痕在检查项上。

    业务复核人业务复核人确认的口径：
      - M1-1 周围环境识别已判拒保时，M2-2 安装环境风险不再重复出结论；
      - M2-3 通道阻塞已被全景照的 M1-3 覆盖，M1-3 出了结论就跳过。
    跳过只影响"重复出结论"，不影响检查项数量——32 项一项不少，报告里写清为什么跳过。
    """
    by_id: dict[str, CheckResult] = {
        check.check_id: check for material in materials for check in material.checks
    }

    def _trigger_ids(value: Any) -> list[str]:
        if isinstance(value, list):
            return [str(item) for item in value]
        if value:
            return [str(value)]
        return []

    for material in materials:
        for check in material.checks:
            spec = ruleset.check(check.check_id)
            if spec is None:
                continue

            hits: list[str] = []
            for trigger_id in _trigger_ids(spec.spec.get("skip_if_rejected")):
                source = by_id.get(trigger_id)
                if source is not None and source.severity >= 5:
                    hits.append(f"{trigger_id} 已判定拒保")
            for trigger_id in _trigger_ids(spec.spec.get("skip_if_evaluated")):
                source = by_id.get(trigger_id)
                if source is not None and source.decision not in {"未评估", "不适用"}:
                    hits.append(f"{trigger_id} 已覆盖同一判定")
            if not hits:
                continue

            check.skipped_by = hits
            check.decision = "不适用"
            check.decisions = []
            check.reason = (
                f"{check.reason}｜按结论优先级跳过：{'；'.join(hits)}，本项不再重复出结论"
            )


def _build_overall(
    materials: list[MaterialResult],
    ruleset: Ruleset,
) -> dict[str, Any]:
    all_checks = [check for material in materials for check in material.checks]

    risk_points = [
        {
            "material_id": material.material_id,
            "material": material.name,
            "check_id": check.check_id,
            "check": check.name,
            "decision": check.decision,
            "decision_label": " + ".join(
                dict.fromkeys(check.decisions or [check.decision])
            ),
            "rule_ref": check.rule_ref,
            "report": check.reason,
            "evidence": check.evidence,
        }
        for material in materials
        for check in material.checks
        if check.is_risk
    ]
    risk_points.sort(key=lambda item: severity_of(item["decision"]), reverse=True)

    missing = [material.issue for material in materials if material.issue]
    unprovided = [
        material.name
        for material in materials
        if not material.provided and not material.required
    ]
    low_confidence_items = _collect_low_confidence(materials)
    # 官方口径：材料看不清 / 水印不满足要求时不允许直接出结论。
    # 这类检查项不是风险点（严重度为 0），但必须把整案拉到"建议补材"。
    more_info_checks = [
        {
            "material_id": material.material_id,
            "material": material.name,
            "check_id": check.check_id,
            "check": check.name,
            "decision": check.decision,
            # 用具体证据（例如"水印日期 2023-10-25，距起保 1099 天"）说明为什么要补材，
            # 而不是只贴规则条文，客户才知道到底哪一项不达标。
            "reason": str((check.evidence or {}).get("quote") or "").strip()
            or check.reason,
        }
        for material in materials
        for check in material.checks
        if check.decision in MORE_INFO_DECISIONS
    ]
    max_severity = max((check.severity for check in all_checks), default=0)
    decisions: set[str] = set()
    for check in all_checks:
        for item in check.decisions or [check.decision]:
            if severity_of(item) > 0:
                decisions.add(item)

    blocking_low_confidence = [
        item for item in low_confidence_items if item.get("blocking")
    ]
    requires_more_material = (
        bool(missing) or bool(blocking_low_confidence) or bool(more_info_checks)
    )
    notes: list[str] = []

    if max_severity >= 5:
        decision = "拒保"
        notes.append(
            "结论优先级：环境 / 业务范围拒保 > 其他明确拒保 > 材料不全或模糊（建议补材）> 一般提示。"
            "本案存在硬性拒保风险点，按命题要求不做变通"
        )
        reject_check_ids = {
            item["check_id"]
            for item in risk_points
            if severity_of(item["decision"]) >= 5
        }
        rejected_low_conf = any(
            check.low_confidence for check in all_checks if check.check_id in reject_check_ids
        )
        if rejected_low_conf:
            notes.append("拒保项中包含低置信度识别结果，建议人工复核后再正式出单")
        if requires_more_material:
            notes.append(
                "本案同时存在材料缺失 / 材料模糊项，但按结论优先级仍以拒保结论为准"
            )
    elif requires_more_material:
        decision = NEEDS_MORE_INFO
        notes.append("存在缺失材料或低置信度识别结果，按命题要求不出具核保结论")
    else:
        decision = OVERALL_BY_SEVERITY[max_severity]
        if {"加费", "附加条件"} <= decisions:
            decision = "加费 + 附加条件"
        notes.append("未发现拒保场景，可按下列风险点执行核保动作")
        if low_confidence_items:
            notes.append(
                f"{len(low_confidence_items)} 项可选材料识别置信度不足，"
                "已标注人工复核，不改变本次结论"
            )

    # 拒保风险点按"环境 / 业务范围 → 其他明确拒保"分档，报告里体现她的结论优先级
    environment_checks = set(
        (ruleset.policies.get("reject_tiering") or {}).get("environment_checks")
        or ENVIRONMENT_REJECT_CHECKS
    )
    environment_rejects = [
        item
        for item in risk_points
        if severity_of(item["decision"]) >= 5 and item["check_id"] in environment_checks
    ]
    other_rejects = [
        item
        for item in risk_points
        if severity_of(item["decision"]) >= 5 and item["check_id"] not in environment_checks
    ]

    suggestions: list[str] = []
    for issue in missing:
        if issue.startswith("缺少必需材料："):
            suggestions.append(f"请客户补充：{issue.split('：', 1)[1]}")
        else:
            suggestions.append(f"请客户补充或重拍：{issue}")
    if low_confidence_items:
        targets = "、".join(
            f"{item['material']}{'/' + item['check'] if item['check'] else ''}"
            for item in low_confidence_items
        )
        suggestions.append(
            "以下项目识别置信度低于 "
            f"{ruleset.low_confidence_threshold:g}，建议客户补拍清晰照片或补充材料：{targets}"
        )
    if more_info_checks:
        targets = "、".join(
            f"{item['material']}/{item['check']}" for item in more_info_checks
        )
        suggestions.append(
            f"以下项目按规则要求需先补齐材料才能出结论（{targets}），"
            "请客户按要求补拍或补充材料后重新提交"
        )
    if unprovided:
        suggestions.append(
            "以下补充材料未提供，不影响本次结论，但建议补齐以提升评估完整度："
            + "、".join(unprovided)
        )
    action_words = {
        "拒保": "拒保",
        "不承保": "不予承保",
        "拦截": "拦截",
        "加费": "建议加费",
        "附加条件": "建议附加免责条款",
        "预警": "预警，请核保人核实",
        "提示": "提示，请客户整改",
    }
    for material in materials:
        for check in material.checks:
            for outcome in dict.fromkeys(check.decisions or [check.decision]):
                if severity_of(outcome) <= 0:
                    continue
                action = action_words.get(outcome, outcome)
                # 量化链路给出了建议加费幅度时，把它带进处置建议里，
                # 否则核保人只看到"建议加费"，还得回头翻量化明细才知道加多少。
                uplift = (check.evidence or {}).get("建议加费幅度")
                if uplift and uplift != "无需加费":
                    action = f"{action} {uplift}"
                suggestions.append(
                    f"{material.name} - {check.name}：{action}（依据 {check.rule_ref}）"
                )

    return {
        "decision": decision,
        "requires_more_material": requires_more_material,
        "max_severity": max_severity,
        "notes": list(dict.fromkeys(note for note in notes if str(note).strip())),
        "risk_points": risk_points,
        "environment_rejects": environment_rejects,
        "other_rejects": other_rejects,
        "missing_materials": missing,
        "unprovided_materials": unprovided,
        "low_confidence_items": low_confidence_items,
        "more_info_items": more_info_checks,
        "suggestions": suggestions,
        "counts": {
            "materials": len(materials),
            "provided_materials": sum(1 for material in materials if material.provided),
            "checks": len(all_checks),
            "risk_points": len(risk_points),
            "environment_rejects": len(environment_rejects),
            "other_rejects": len(other_rejects),
            "low_confidence_items": len(low_confidence_items),
            "blocking_low_confidence": len(blocking_low_confidence),
        },
    }


def evaluate_case(
    case: dict[str, Any],
    ruleset: Ruleset | None = None,
    phase: int = 1,
) -> CaseResult:
    """对一份材料包识别结果执行规则匹配。"""
    ruleset = ruleset or Ruleset.load()

    payload_by_id: dict[str, dict[str, Any]] = {}
    for item in case.get("materials") or []:
        material_id = item.get("id") or item.get("material_id")
        if material_id:
            payload_by_id[str(material_id)] = item

    learned_overrides = _learned_overrides()
    material_results = [
        _evaluate_material(
            material,
            payload_by_id.get(material.id),
            ruleset,
            phase,
            learned_overrides,
        )
        for material in ruleset.materials
    ]

    # 结论优先级：某条已判拒保 / 已被其他材料覆盖时，声明了跳过规则的检查项不再重复出结论
    _apply_priority_skips(material_results, ruleset)

    overall = _build_overall(material_results, ruleset)

    return CaseResult(
        case_id=str(case.get("case_id") or "UNNAMED"),
        decision=overall["decision"],
        materials=material_results,
        overall=overall,
        applicant=case.get("applicant") or {},
        site=case.get("site") or {},
    )
