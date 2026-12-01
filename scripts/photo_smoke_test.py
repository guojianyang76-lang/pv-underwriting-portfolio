"""照片通道冒烟测试：照片 -> 视觉识别 -> 规则引擎 -> 核保结论。

用法：
    python scripts/photo_smoke_test.py M1 tmp/photos/rooftop_hatil.jpg
    python scripts/photo_smoke_test.py M1 tmp/photos/floating_haltern.jpg --report
    python scripts/photo_smoke_test.py M1 <图1> <图2> --provider qwen
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine import Ruleset, evaluate_case  # noqa: E402
from engine.report import to_markdown  # noqa: E402
from vision.photos import analyze_material  # noqa: E402
from vision.vlm import available_providers  # noqa: E402

DEFAULT_APPLICANT = {
    "insured_name": "示例新能源有限公司",
    "insured_address": "江苏省苏州市吴中区",
    "policy_start_date": "2026-10-25",
}


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    parser = argparse.ArgumentParser(description="照片通道冒烟测试")
    parser.add_argument("material", help="材料编号：M1 全景照 / M2 屋顶连接处 / M3 女儿墙 / M4 车间")
    parser.add_argument("images", nargs="+", help="照片路径，可多张")
    parser.add_argument(
        "--provider",
        choices=["qwen", "glm", "all"],
        default="all",
        help="用哪个模型识别（默认全部可用模型交叉验证）",
    )
    parser.add_argument("--report", action="store_true", help="打印完整核保报告")
    parser.add_argument("--save", help="把观测结果保存为 JSON，便于反复回归而不再调用模型")
    args = parser.parse_args()

    ruleset = Ruleset.load()
    reject_labels = (
        (ruleset.policies.get("reject_environments") or {}).get("labels")
        or None
    )

    providers = available_providers() if args.provider == "all" else [args.provider]
    if not providers:
        print("没有任何可用的视觉模型密钥，请检查 .env.local")
        return 1

    print(f"材料：{args.material}　模型：{'、'.join(providers)}")
    observation = analyze_material(
        args.material,
        args.images,
        providers=providers,
        reject_labels=reject_labels,
        policy_start_date=DEFAULT_APPLICANT["policy_start_date"],
    )

    diag = observation["diagnostics"]
    print(f"耗时（秒）：{diag['latency_seconds']}")
    if diag["errors"]:
        print(f"调用失败：{diag['errors']}")
    print(f"环境命中：{diag['environment_hits']}")
    print(f"其中拒保场景：{diag['reject_hits']}")
    print()

    print("观测结果（喂给规则引擎的格式）：")
    print(json.dumps(observation, ensure_ascii=False, indent=2))
    print()

    if args.save:
        target = Path(args.save)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(observation, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"观测结果已保存：{target}")
        print()

    case = {
        "case_id": f"PHOTO-{args.material}",
        "applicant": DEFAULT_APPLICANT,
        "materials": [observation],
    }
    result = evaluate_case(case, ruleset=ruleset)

    print("=== 规则引擎判定 ===")
    for material in result.materials:
        if material.material_id != args.material.upper():
            continue
        for check in material.checks:
            print(f"  {check.check_id} {check.name}：{check.decision}（{check.reason}）")
    print(f"综合核保意见：{result.decision}")

    if args.report:
        print()
        print(to_markdown(result))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
