"""现场验收前的单案自检：一眼看清为什么会承保 / 拒保 / 建议补材。

用法：
    python -X utf8 scripts/preflight_report.py --report tmp/eval/A/report.json
    python -X utf8 scripts/preflight_report.py --case-dir tmp/new_case --expect 承保

退出码 0 表示结论与期望一致；1 表示不一致或存在未解释的关键缺口。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.evaluator import DECISION_SEVERITY  # noqa: E402


def load_report(args: argparse.Namespace) -> dict[str, Any]:
    if args.report:
        return json.loads(Path(args.report).read_text(encoding="utf-8"))
    from engine.pipeline import process_case_dir

    return process_case_dir(
        args.case_dir,
        phase=args.phase,
        tier=args.tier,
        deadline_seconds=args.deadline,
    )


def print_list(title: str, items: list[str]) -> None:
    print(f"\n{title}（{len(items)}）")
    if not items:
        print("  - 无")
        return
    for item in items:
        print(f"  - {item}")


def main() -> int:
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--report", help="已跑好的 report.json")
    source.add_argument("--case-dir", help="材料包目录（会现场跑流水线）")
    parser.add_argument("--expect", choices=("承保", "拒保", "建议补材"))
    parser.add_argument("--phase", type=int, default=2, choices=(1, 2, 3))
    parser.add_argument("--tier", default="balanced", choices=("fast", "balanced", "accurate"))
    parser.add_argument("--deadline", type=float, default=None)
    args = parser.parse_args()

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    report = load_report(args)
    overall = report.get("overall") or {}
    conclusion = report.get("conclusion") or {}
    decision = str(report.get("decision") or "")
    low = overall.get("low_confidence_items") or []
    blocking_low = [item for item in low if item.get("blocking")]
    advisory_low = [item for item in low if not item.get("blocking")]
    more_info = overall.get("more_info_items") or []
    missing = overall.get("missing_materials") or []
    alert = overall.get("consistency_alert") or {}
    high_alert = alert.get("severity") == "high"

    print("=" * 60)
    print(f"案件：{report.get('case_id') or '-'}")
    print(f"综合意见：{decision}")
    print(f"结果版本：{conclusion.get('version') or '-'}")
    print(f"一句话结论：{conclusion.get('headline') or '-'}")

    decisive = []
    for point in overall.get("risk_points") or []:
        label = str(point.get("decision_label") or point.get("decision") or "")
        if not any(word in label for word in ("拒保", "不承保", "拦截")):
            continue
        evidence = point.get("evidence") or {}
        quote = str(evidence.get("quote") or "")
        decisive.append(
            f"{point.get('check_id')} {point.get('check')}：{quote[:140]}"
        )
    print_list("决定性拒保风险", decisive)

    blocking = []
    for item in missing:
        blocking.append(f"缺失必需材料：{item}")
    for item in more_info:
        blocking.append(
            f"{item.get('material_id')} {item.get('check')}：{str(item.get('reason'))[:160]}"
        )
    for item in blocking_low:
        blocking.append(
            f"{item.get('material_id')} {item.get('check')}：置信度 "
            f"{item.get('confidence')}（关键材料/关键检查项，影响结论）"
        )
    if high_alert:
        blocking.append(
            f"高优先级材料一致性：{alert.get('title')}；"
            + "；".join(alert.get("reasons") or [])
        )
    print_list("影响结论的关键缺口", blocking)

    advisory = []
    for item in advisory_low:
        advisory.append(
            f"{item.get('material_id')} {item.get('check')}：置信度 "
            f"{item.get('confidence')}（可选材料，仅标注人工复核，不改变结论）"
        )
    if alert and not high_alert:
        advisory.append(
            f"材料一致性提醒（{alert.get('severity')}）：{alert.get('title')}；"
            + "；".join(alert.get("reasons") or [])
        )
    print_list("不改变结论、但需人工留意", advisory)

    watermark = []
    for material in report.get("materials") or []:
        for check in material.get("checks") or []:
            if str(check.get("check_id") or "") == "M1-4":
                watermark.append(f"{check.get('decision')}：{check.get('reason')}")
    print_list("水印信息校验（M1-4）原因", watermark)

    chain = (report.get("quant") or {}).get("量化_决策链") or {}
    comparisons = chain.get("comparisons") or {}
    if comparisons:
        print("\n抗灾量化：组件能力 ÷ 当地需求")
        for name, item in comparisons.items():
            if not isinstance(item, dict):
                continue
            print(
                f"  - {name}：{item.get('组件能力')} {item.get('单位') or ''} ÷ "
                f"{item.get('当地需求')} {item.get('单位') or ''} = "
                f"{item.get('比值')}"
            )
        print(f"  最薄弱环节：{chain.get('瓶颈环节') or '-'}，比值 {chain.get('min_ratio')}")

    errors: list[str] = []
    if args.expect and decision != args.expect:
        errors.append(f"期望 {args.expect}，实际 {decision}")
    if "拒保" in decision and not decisive:
        errors.append("判为拒保，但没有点名任何决定性风险")
    if decisive and "拒保" not in decision:
        errors.append("存在拒保级检查结论，但综合意见不是拒保")
    if decision == "建议补材" and not blocking:
        errors.append("判为建议补材，但没有关键缺口（只剩可选材料低置信度）")
    if decision == "承保" and (decisive or high_alert):
        errors.append("判为承保，但仍存在硬性拒保风险或高优先级材料一致性冲突")

    print("\n" + "=" * 60)
    if errors:
        print("自检未通过：")
        for error in errors:
            print(f"  - {error}")
        return 1
    print("自检通过：结论与关键缺口口径一致。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
