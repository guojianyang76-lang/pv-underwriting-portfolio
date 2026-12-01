"""批量回归：检查所有已跑案件的三类结论是否自洽。

不调用模型，只读 report.json，适合在 10/21 验收前快速跑一遍。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    paths = sorted(
        [
            *ROOT.glob("tmp/eval/*/report.json"),
            *ROOT.glob("tmp/uploads/*/report.json"),
            *ROOT.glob("public/reports/*.json"),
        ]
    )
    errors: list[str] = []
    rows: list[tuple[str, str, str]] = []
    for path in paths:
        if path.name == "index.json":
            continue
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except Exception as error:  # noqa: BLE001
            errors.append(f"{path}: 读取失败 {error}")
            continue
        overall = report.get("overall") or {}
        conclusion = report.get("conclusion") or {}
        decision = str(report.get("decision") or "")
        low = overall.get("low_confidence_items") or []
        blocking_low = [item for item in low if item.get("blocking")]
        high_alert = (overall.get("consistency_alert") or {}).get("severity") == "high"
        decisive = [
            point
            for point in overall.get("risk_points") or []
            if any(
                word in str(point.get("decision_label") or point.get("decision") or "")
                for word in ("拒保", "不承保", "拦截")
            )
        ]
        reasons: list[str] = []
        if not conclusion:
            reasons.append("缺少 conclusion")
        elif conclusion.get("decision") != decision:
            reasons.append("conclusion 与 decision 不一致")
        if decision == "拒保" and not decisive:
            reasons.append("拒保但无决定性风险")
        if decisive and "拒保" not in decision:
            reasons.append("有拒保级检查结论但综合意见不是拒保")
        if decision == "建议补材" and not (
            overall.get("more_info_items") or overall.get("missing_materials") or blocking_low or high_alert
        ):
            reasons.append("建议补材但无关键缺口")
        if decision == "承保" and (decisive or high_alert):
            reasons.append("承保但有硬性风险/高优先级一致性冲突")
        watermark = [
            check
            for material in report.get("materials") or []
            for check in material.get("checks") or []
            if str(check.get("check_id") or "") == "M1-4"
        ]
        if watermark and "通过条件" in str(watermark[0].get("reason") or ""):
            reasons.append("M1-4 仍是通用规则文字")
        name = str(report.get("case_id") or path.parent.name)
        rows.append((name, decision, "OK" if not reasons else "；".join(reasons)))
        if reasons:
            errors.append(f"{name}: {'；'.join(reasons)}")

    for name, decision, state in rows:
        print(f"{state:4} | {decision:6} | {name}")
    print(f"\n共检查 {len(rows)} 份报告，异常 {len(errors)} 份")
    for error in errors:
        print(f"  - {error}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
