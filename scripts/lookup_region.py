"""命令行查询地区气象数据：python scripts/lookup_region.py 江苏 苏州

不传城市时，列出该省可用的气象站点。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.lookup import LookupError, list_cities, lookup_region  # noqa: E402


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    parser = argparse.ArgumentParser(description="查询地区设计风速与雪荷载")
    parser.add_argument("province", help="省份，如 江苏")
    parser.add_argument("city", nargs="?", help="城市，如 苏州；不填则列出可选站点")
    parser.add_argument("--no-cache", action="store_true", help="强制在线查询")
    args = parser.parse_args()

    if not args.city:
        cities = list_cities(args.province)
        print(f"{args.province} 可选气象站点（{len(cities)} 个）：")
        print("  " + "、".join(cities))
        return 0

    try:
        record = lookup_region(args.province, args.city, use_cache=not args.no_cache)
    except LookupError as error:
        print(f"查询失败：{error}")
        return 1

    origin = "本地缓存" if record.get("from_cache") else "在线查询"
    matched_note = (
        "（行政区名已匹配到该气象站点）" if record["city"] != args.city else ""
    )
    print(f"省份：{record['province']}")
    print(f"站点：{record['city']}{matched_note}")
    print(f"设计风速：{record['design_wind_ms']} m/s")
    print(f"雪荷载：{record['snow_pa']} Pa")
    hail = record.get("max_hail_mm")
    print(f"历史最大冰雹：{hail if hail else '待核实（无标准汇总表）'}")
    print(f"数据来源：{record['source']}")
    print(f"取数方式：{origin}　时间：{record.get('fetched_at', '-')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
