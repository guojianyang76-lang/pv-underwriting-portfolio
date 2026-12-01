"""抗灾量化链路自测：只测确定性计算，不消耗 API 额度。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine import Ruleset, as_check_observation, assess, evaluate_case  # noqa: E402
from engine.quant import (  # noqa: E402
    load_components,
    load_regions,
    normalize_model,
    uplift_for,
    wind_pressure_pa,
)

FIXTURES = ROOT / "tests" / "fixtures"


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    failures = 0

    def check(name: str, actual, expected) -> None:
        nonlocal failures
        ok = actual == expected
        if not ok:
            failures += 1
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {actual!r}")

    components = load_components(FIXTURES / "组件抗灾参数库.测试.csv")
    regions = load_regions(FIXTURES / "地区气象数据.测试.csv")
    check("参数库载入条数", len(components), 4)
    check("气象数据载入省份数", len({item.province for item in regions.values()}), 2)

    # 型号归一：OCR 结果可能有空格、小写、斜杠差异
    check("型号归一（小写斜杠）", normalize_model("jam66d42-715/mb"), "JAM66D42-715-MB")
    check("型号归一（空格）", normalize_model(" JAM66D42-715 MB "), "JAM66D42-715MB")
    check(
        "归一后能查到型号",
        assess("jam66d42-715/mb", "山东省", "烟台市", components, regions)["status"],
        "ok",
    )

    # 风压换算：w = 0.5 * 1.225 * v^2
    check("32m/s 换算风压(Pa)", round(wind_pressure_pa(32), 1), 627.2)

    # 官方命题要求的例子：组件抗冰雹 25mm，安装地历史最大冰雹 35mm
    result = assess("JAM66D42-715/MB", "山东省", "烟台市", components, regions)
    check("命题例子：状态", result["status"], "ok")
    check(
        # 比值 25/35 = 0.714：按业务复核人确认的加费线 0.8，落在 [0.6,0.8) → 加费档
        "命题例子：落在加费档（0.8 加费线）",
        result["signals"],
        ["attention", "insufficient"],
    )
    check("命题例子：瓶颈是抗冰雹", result["detail"]["瓶颈环节"], "抗冰雹")
    check("命题例子：出险等级不为低", result["risk_level"] != "低", True)

    # 免责线 0.6：抗冰雹 15/35 = 0.429，比 0.6 还低 → 明显不足，给附加免责条款
    severe = assess("TEST-WEAKHAIL-500", "山东省", "烟台市", components, regions)
    check(
        "明显不足（低于免责线 0.6）",
        severe["signals"],
        ["attention", "insufficient", "insufficient_with_condition"],
    )

    # 支架 / 连接件折减：组件标称能力是实验室值，实际能力要乘安装方式折减系数
    derated = assess(
        "TEST-WEAKWIND-550", "江苏省", "苏州市", components, regions, mounting="defect"
    )
    wind = derated["detail"]["comparisons"]["抗风压"]
    check("支架缺陷：标称能力保留", wind["标称能力"], 400.0)
    check("支架缺陷：实际能力按 0.85 折减", wind["组件能力"], 340.0)
    check("支架缺陷：折减系数写入报告", derated["detail"]["安装方式折减系数"], 0.85)
    default_wind = assess(
        "TEST-WEAKWIND-550", "江苏省", "苏州市", components, regions
    )["detail"]["comparisons"]["抗风压"]
    check("默认口径不折减", default_wind["组件能力"], 400.0)

    # 合规情形：组件能力覆盖当地灾害
    good = assess("TEST-MODEL-580", "江苏省", "苏州市", components, regions)
    check("能力充足：无风险信号", good["signals"], [])
    check("能力充足：出险等级", good["risk_level"], "中")

    # 数据缺失时不能猜等级
    missing_model = assess("UNKNOWN-MODEL", "江苏省", "苏州市", components, regions)
    check("型号未收录：状态", missing_model["status"], "unknown_model")
    check("型号未收录：不给等级", missing_model["grade"], None)

    missing_region = assess("TEST-MODEL-580", "广东省", "深圳市", components, regions)
    check("地区未覆盖：状态", missing_region["status"], "unknown_region")

    # 风灾是行业首要出险原因，瓶颈为抗风压时提示要体现这一点
    weak_wind = assess("TEST-WEAK WIND-550", "江苏省", "苏州市", components, regions)
    check("弱风压型号：状态", weak_wind["status"], "ok")
    check("弱风压型号：瓶颈是抗风压", weak_wind["detail"]["瓶颈环节"], "抗风压")
    check(
        "风灾优先提示",
        "风灾是行业首要出险原因" in weak_wind["evidence"]["note"],
        True,
    )
    check(
        "报告附带行业出险统计",
        "风灾 73%" in weak_wind["evidence"]["行业出险参考"],
        True,
    )

    # 转成规则引擎的观测格式后应能被消费
    observation = as_check_observation(result)
    check("观测格式带信号", sorted(observation["signals"]), ["attention", "insufficient"])

    # 加费幅度三档（业务复核人第二轮：按风险高低给三档 +10% / +20% / +30%）
    check("加费幅度：0.7~0.8 档给 +10%", uplift_for(0.75), 0.10)
    check("加费幅度：0.6~0.7 档给 +20%", uplift_for(0.65), 0.20)
    check("加费幅度：低于免责线给 +30%", uplift_for(0.45), 0.30)
    check("加费幅度：到加费线则不加费", uplift_for(0.85), None)
    check("加费幅度：阈值边界 0.8 不加费", uplift_for(0.8), None)
    check("加费幅度：阈值边界 0.7 命中 0.7~0.8 档", uplift_for(0.7), 0.10)
    check("加费幅度：阈值边界 0.6 命中 0.6~0.7 档", uplift_for(0.6), 0.20)
    check(
        "加费幅度写进证据",
        "建议加费幅度" in severe["evidence"],
        True,
    )
    check(
        "加费幅度带校准说明",
        "待历史出险数据校准" in severe["evidence"]["note"],
        True,
    )

    # 端到端：把量化结果喂给规则引擎，结论应为加费 + 附加条件
    case = json.loads(
        (ROOT / "samples" / "case_c_conditional.json").read_text(encoding="utf-8")
    )
    for material in case["materials"]:
        if material["id"] == "M7":
            material["checks"]["M7-3"] = as_check_observation(severe)
    outcome = evaluate_case(case, ruleset=Ruleset.load())
    check("端到端综合意见", outcome.decision, "加费 + 附加条件")

    # 端到端：落在加费档（未到免责线）时，综合意见应为纯加费
    for material in case["materials"]:
        if material["id"] == "M7":
            material["checks"]["M7-3"] = observation
    outcome = evaluate_case(case, ruleset=Ruleset.load())
    check("端到端：仅加费档", outcome.decision, "加费")

    print()
    if failures:
        print(f"{failures} 项未通过")
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
