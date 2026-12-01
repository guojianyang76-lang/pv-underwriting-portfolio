"""命令行跑一个材料包：python scripts/run_case.py <材料包目录> [--out 报告.json]

目录结构见 engine/pipeline.py 的说明。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.pipeline import process_case_dir  # noqa: E402


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    parser = argparse.ArgumentParser(description="跑一个光伏核保材料包")
    parser.add_argument("case_dir", help="材料包目录")
    parser.add_argument("--out", help="报告输出路径")
    parser.add_argument(
        "--provider", action="append", help="指定模型（可重复），默认用配置里全部可用模型"
    )
    parser.add_argument("--max-workers", type=int, default=4, help="并行处理的材料数")
    parser.add_argument(
        "--dry-run", action="store_true", help="只验证材料分派，不调用识别模型"
    )
    parser.add_argument("--components", help="组件抗灾参数库路径（默认取 data/ 下）")
    parser.add_argument("--regions", help="地区气象数据路径（默认取 data/ 下）")
    parser.add_argument(
        "--tier",
        default="balanced",
        choices=("fast", "balanced", "accurate"),
        help="识别档位：fast 省钱 / balanced 默认 / accurate 精判（多次采样）",
    )
    parser.add_argument(
        "--phase",
        type=int,
        default=2,
        choices=(1, 2, 3),
        help="执行到官方规则的第几阶段：1=命题验收口径，2=含已实现的阶段二能力（默认）",
    )
    parser.add_argument(
        "--deadline",
        type=float,
        default=None,
        help="整包识别的硬截止秒数（默认不限时）。到点未识别完的材料按缺失处理、结论降为建议补材",
    )
    args = parser.parse_args()

    report = process_case_dir(
        args.case_dir,
        providers=args.provider or None,
        dry_run=args.dry_run,
        max_workers=args.max_workers,
        components_path=args.components,
        regions_path=args.regions,
        tier=args.tier,
        phase=args.phase,
        deadline_seconds=args.deadline,
    )

    pipeline = report["pipeline"]
    print(f"处理材料：{pipeline['processed']}")
    print(f"识别档位：{pipeline.get('tier', '-')}")
    print(f"总耗时：{pipeline.get('elapsed_seconds', '-')} 秒")
    print(f"规则阶段：阶段{pipeline.get('phase', 1)}")
    if pipeline["unknown_folders"]:
        print(f"忽略的未知文件夹：{pipeline['unknown_folders']}")
    for warning in pipeline["warnings"]:
        print(f"提示：{warning}")
    print(f"综合核保意见：{report['decision']}")
    counts = report["overall"]["counts"]
    print(f"检查 {counts['checks']} 项，风险点 {counts['risk_points']} 项")

    if args.out:
        Path(args.out).write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"报告已写入：{args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
