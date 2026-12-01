"""抽样统计：ENF 产品页里有多少能直接抽到风压 / 雪荷载。"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.component_lookup import fetch_panel_parameters, load_panel_index  # noqa: E402


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    index = load_panel_index()
    entries = index.get("entries") or []
    if not entries:
        print("索引为空")
        return 1

    count = int(sys.argv[1]) if len(sys.argv) > 1 else 12
    step = max(1, len(entries) // count)
    sample = entries[::step][:count]

    hits = 0
    for item in sample:
        result = fetch_panel_parameters(item["url"])
        if result.get("status") == "ok":
            hits += 1
            mark = "命中"
        else:
            mark = "无参数"
        print(
            f"  {mark}  {item['model'][:42]:<44s} "
            f"wind={result.get('wind_pa')} snow={result.get('snow_pa')}"
        )
        time.sleep(0.6)

    total = len(sample)
    print()
    print(f"抽样 {total} 个产品页，抽到载荷参数 {hits} 个（{hits / total:.0%}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
