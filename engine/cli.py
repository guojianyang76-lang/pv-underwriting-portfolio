"""命令行入口：python -m engine.cli <材料包识别结果.json> [--json] [--out 报告.md]"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .evaluator import evaluate_case
from .report import to_dict, to_markdown
from .ruleset import DEFAULT_RULESET_PATH, Ruleset


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="光伏财产险智能核保规则引擎")
    parser.add_argument("case", help="材料包识别结果 JSON 路径")
    parser.add_argument("--rules", default=str(DEFAULT_RULESET_PATH), help="规则表路径")
    parser.add_argument("--phase", type=int, default=1, help="执行到第几阶段（默认 1）")
    parser.add_argument(
        "--json", action="store_true", help="输出结构化 JSON 而不是 Markdown 报告"
    )
    parser.add_argument("--out", help="把报告写入文件")
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    args = build_parser().parse_args(argv)

    case_path = Path(args.case)
    if not case_path.exists():
        print(f"找不到输入文件：{case_path}")
        return 1

    case = json.loads(case_path.read_text(encoding="utf-8"))
    ruleset = Ruleset.load(args.rules)
    result = evaluate_case(case, ruleset=ruleset, phase=args.phase)

    output = (
        json.dumps(to_dict(result), ensure_ascii=False, indent=2)
        if args.json
        else to_markdown(result)
    )

    if args.out:
        Path(args.out).write_text(output, encoding="utf-8")
        print(f"已写入：{args.out}")
    else:
        print(output)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
