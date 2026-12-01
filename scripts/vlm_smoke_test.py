"""端到端冒烟测试：备案证图片 -> 视觉识别 -> 规则引擎 -> 核保结论。

用法：
    python scripts/vlm_smoke_test.py                       # 合成样例 + 两个模型交叉验证
    python scripts/vlm_smoke_test.py <备案证图片>
    python scripts/vlm_smoke_test.py <图片> --provider qwen
    python scripts/vlm_smoke_test.py <图片> --report        # 额外打印完整核保报告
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
from vision.certificate import extract_certificate, make_sample_certificate  # noqa: E402
from vision.vlm import available_providers  # noqa: E402

DEFAULT_APPLICANT = {
    "insured_name": "大丰新能发电有限公司",
    "insured_address": "江苏省盐城市大丰区三龙镇",
    "policy_start_date": "2026-10-25",
}


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    parser = argparse.ArgumentParser(description="备案证通道端到端冒烟测试")
    parser.add_argument("image", nargs="?", help="备案证图片；留空则生成合成样例")
    parser.add_argument(
        "--provider",
        choices=["qwen", "glm", "all"],
        default="all",
        help="用哪个模型识别（默认全部可用模型交叉验证）",
    )
    parser.add_argument("--report", action="store_true", help="打印完整核保报告")
    args = parser.parse_args()

    if args.image:
        image_path = Path(args.image)
        if not image_path.exists():
            print(f"图片不存在：{image_path}")
            return 1
    else:
        image_path = make_sample_certificate(ROOT / "tmp" / "smoke" / "sample_certificate.png")
        print(f"测试图片：{image_path}")

    providers = (
        available_providers() if args.provider == "all" else [args.provider]
    )
    if not providers:
        print("没有任何可用的视觉模型密钥，请检查 .env.local")
        return 1

    print(f"使用模型：{'、'.join(providers)}")
    observation = extract_certificate(
        image_path, applicant=DEFAULT_APPLICANT, providers=providers
    )

    diag = observation["diagnostics"]
    print(f"耗时（秒）：{diag['latency_seconds']}")
    if diag["errors"]:
        print(f"调用失败：{diag['errors']}")
    print(f"代码关键词命中：{diag['code_keyword_hits']}")
    print(f"语义近似命中：{diag['alias_keyword_hits']}")
    print(f"模型自报命中：{diag['model_keyword_hits']}")
    print(f"多模型抽取一致：{'是' if diag['agreement'] else '否（建议人工复核）'}")
    print()

    print("M5 材料观测结果（喂给规则引擎的格式）：")
    print(json.dumps(observation, ensure_ascii=False, indent=2))
    print()

    case = {
        "case_id": f"E2E-{image_path.stem}",
        "applicant": DEFAULT_APPLICANT,
        "materials": [observation],
    }
    result = evaluate_case(case, ruleset=Ruleset.load())

    print("=== 规则引擎判定 ===")
    for material in result.materials:
        if material.material_id != "M5":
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
