"""规则引擎自测：跑四套样例，校验综合核保意见是否符合预期。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine import Ruleset, evaluate_case  # noqa: E402

EXPECTED = {
    "case_a_pass.json": "承保",
    "case_b_reject.json": "拒保",
    "case_c_conditional.json": "加费 + 附加条件",
    "case_d_lowconf.json": "建议补材",
}

# 业务复核人业务复核人给的是 0.7~0.8，第二轮复核明确"先按 0.7 上线，等测试集跑完再收紧"
EXPECTED_CONFIDENCE_THRESHOLD = 0.70

# 结论优先级：环境 / 业务范围拒保 > 其他明确拒保 > 建议补材 > 一般提示
ENVIRONMENT_PRIORITY_CHECKS = ("M1-1", "M2-1", "M2-2")


def _check_of(result, check_id: str):
    for material in result.materials:
        for check in material.checks:
            if check.check_id == check_id:
                return check
    raise AssertionError(f"报告里找不到检查项 {check_id}")


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    ruleset = Ruleset.load()
    failures = 0

    for filename, expected in EXPECTED.items():
        case = json.loads((ROOT / "samples" / filename).read_text(encoding="utf-8"))
        result = evaluate_case(case, ruleset=ruleset)
        actual = result.decision
        mark = "PASS" if actual == expected else "FAIL"
        if actual != expected:
            failures += 1
        print(
            f"[{mark}] {filename}: 期望 {expected} / 实际 {actual} "
            f"(风险点 {result.overall['counts']['risk_points']} 项)"
        )

    def check(name: str, actual, expected) -> None:
        nonlocal failures
        ok = actual == expected
        if not ok:
            failures += 1
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {actual!r}")

    # ---- 全局口径：置信度阈值（业务复核人要求从 0.6 收紧到 0.7~0.8）----
    check("置信度阈值", ruleset.low_confidence_threshold, EXPECTED_CONFIDENCE_THRESHOLD)
    check(
        "阈值落在她给的区间内",
        0.7 <= ruleset.low_confidence_threshold <= 0.8,
        True,
    )

    # ---- M1-4 水印：两个条件都满足才通过，任一不满足转建议补材 ----
    base = {
        "case_id": "M1-4-REG",
        "applicant": {},
        "materials": [
            {
                "id": "M1",
                "provided": True,
                "files": ["a.jpg", "b.jpg"],
                "confidence": 0.95,
                "checks": {"M1-4": {"confidence": 0.95}},
            },
            {
                "id": "M5",
                "provided": True,
                "files": ["c.pdf"],
                "confidence": 0.95,
                "checks": {"M5-1": {"confidence": 0.95}, "M5-4": {"confidence": 0.95}},
            },
        ],
    }

    def m1_4_case(signal: str | None):
        case = json.loads(json.dumps(base))
        for material in case["materials"]:
            if material["id"] == "M1":
                if signal:
                    material["checks"]["M1-4"]["signal"] = signal
        return case

    ok_case = evaluate_case(m1_4_case(None), ruleset=ruleset, phase=2)
    check("水印日期在窗口内：M1-4 通过", _check_of(ok_case, "M1-4").decision, "通过")
    check("水印合规：综合意见不是建议补材", ok_case.decision != "建议补材", True)

    for signal, label in (
        ("missing", "无水印 → 建议补材"),
        ("date_out_of_range", "日期超出起保前 15 日 → 建议补材"),
    ):
        case = evaluate_case(m1_4_case(signal), ruleset=ruleset, phase=2)
        check(f"{label}：检查项结论", _check_of(case, "M1-4").decision, "建议补材")
        check(f"{label}：综合意见", case.decision, "建议补材")

    # ---- M5-2：第二轮复核明确"判定为同一集团也要提示，不能直接通过" ----
    def m5_2_case(signal: str | None):
        case = json.loads(json.dumps(base))
        for material in case["materials"]:
            if material["id"] == "M5":
                material["checks"]["M5-2"] = {"confidence": 0.9}
                if signal:
                    material["checks"]["M5-2"]["signal"] = signal
        return case

    same_case = evaluate_case(m5_2_case(None), ruleset=ruleset, phase=1)
    check("M5-2 同一主体：通过", _check_of(same_case, "M5-2").decision, "通过")
    related_case = evaluate_case(m5_2_case("related"), ruleset=ruleset, phase=1)
    check("M5-2 疑似同集团：只提示", _check_of(related_case, "M5-2").decision, "提示")
    check("M5-2 疑似同集团：不影响承保结论", related_case.decision != "拒保", True)
    mismatch_case = evaluate_case(m5_2_case("mismatch"), ruleset=ruleset, phase=1)
    check("M5-2 不同主体：预警", _check_of(mismatch_case, "M5-2").decision, "预警")

    # ---- 结论优先级：M1-1 判拒保后，M2-2 / M2-3 不再重复出结论，但检查项一项不少 ----
    reject_case = json.loads(
        (ROOT / "samples" / "case_b_reject.json").read_text(encoding="utf-8")
    )
    reject_result = evaluate_case(reject_case, ruleset=ruleset, phase=2)
    check("检查项数量保持 32 项", reject_result.overall["counts"]["checks"], 32)
    check("M1-1 结论", _check_of(reject_result, "M1-1").decision, "拒保")
    check("M2-2 被跳过", _check_of(reject_result, "M2-2").decision, "不适用")
    check("M2-2 留下跳过留痕", bool(_check_of(reject_result, "M2-2").skipped_by), True)
    check("M2-3 被跳过", _check_of(reject_result, "M2-3").decision, "不适用")
    check(
        "环境拒保单独归因",
        [item["check_id"] for item in reject_result.overall["environment_rejects"]],
        ["M1-1"],
    )
    check(
        "其他明确拒保单独归因",
        [item["check_id"] for item in reject_result.overall["other_rejects"]],
        ["M5-1"],
    )

    # ---- 拒保优先于建议补材：材料不全也不能动摇拒保结论 ----
    mix_case = json.loads(
        (ROOT / "samples" / "case_b_reject.json").read_text(encoding="utf-8")
    )
    for material in mix_case["materials"]:
        if material["id"] == "M1":
            material["checks"]["M1-4"] = {"signal": "missing", "confidence": 0.9}
    mix_result = evaluate_case(mix_case, ruleset=ruleset, phase=2)
    check("同时有拒保与材料不全：仍判拒保", mix_result.decision, "拒保")
    check(
        "报告说明优先级取舍",
        any("结论优先级" in note for note in mix_result.overall["notes"]),
        True,
    )

    # ---- 业务范围：安装类型识别为地面电站时直接拒保 ----
    ground_case = json.loads(json.dumps(base))
    for material in ground_case["materials"]:
        if material["id"] == "M1":
            material["checks"]["M1-1"] = {"signal": "hit", "confidence": 0.9}
    ground_result = evaluate_case(ground_case, ruleset=ruleset, phase=2)
    check("地面 / 非屋顶类型：直接拒保", ground_result.decision, "拒保")

    print()
    if failures:
        print(f"{failures} 个用例未通过")
        return 1
    print("全部用例通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
