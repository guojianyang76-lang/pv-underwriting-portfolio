"""按组件型号查公开抗灾参数（本地库 → 缓存 → 联网）。

用法：
    python scripts/lookup_component.py JAM72D42-630W
    python scripts/lookup_component.py SUN2000-110KTL-M2      # 逆变器，会提示不算组件
    python scripts/lookup_component.py --classify NS-700MH-132
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.component_lookup import classify_model, lookup_component  # noqa: E402

KIND_LABEL = {
    "module": "光伏组件",
    "inverter": "逆变器",
    "unknown": "无法判断（按组件尝试查询）",
}


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    parser = argparse.ArgumentParser(description="按型号查组件抗灾参数")
    parser.add_argument("model", nargs="?", help="组件或逆变器型号")
    parser.add_argument("--classify", metavar="型号", help="只看型号判断（组件/逆变器）")
    parser.add_argument("--no-cache", action="store_true", help="忽略本地缓存")
    args = parser.parse_args()

    target = args.classify or args.model
    if not target:
        parser.print_help()
        return 1

    print(f"型号：{target}")
    print(f"判断：{KIND_LABEL.get(classify_model(target), '未知')}")
    if args.classify:
        return 0

    result = lookup_component(target, use_cache=not args.no_cache)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result.get("status") == "ok":
        print("\n结论：拿到抗灾参数，可直接进入量化测算。")
    else:
        print(f"\n结论：{result.get('reason', '未查到')}")
        print("已登记到 data/待采集型号.json，人工只需补这一条。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
