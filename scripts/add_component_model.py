"""向组件抗灾参数库追加型号（用于补充评审材料包里出现的型号）。

用法：python scripts/add_component_model.py "型号" "厂商" "功率" 冰雹mm 风压Pa 雪压Pa "来源"
"""

from __future__ import annotations

import sys
from pathlib import Path

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
LIBRARY = ROOT / "data" / "组件抗灾参数库.xlsx"


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    if len(sys.argv) < 8:
        print(__doc__)
        return 1

    model, vendor, power, hail, wind, snow, source = sys.argv[1:8]
    workbook = load_workbook(LIBRARY)
    sheet = workbook[workbook.sheetnames[0]]

    for row in sheet.iter_rows(min_row=2, values_only=True):
        if row and str(row[0] or "").strip() == model:
            print(f"{model} 已存在，未重复添加")
            return 0

    sheet.append(
        [
            model,
            vendor,
            power,
            float(hail),
            float(wind),
            float(snow),
            source,
        ]
    )
    workbook.save(LIBRARY)
    print(f"已添加 {model}（{vendor}）-> {LIBRARY}")
    print(f"  抗冰雹 {hail}mm　抗风压 {wind}Pa　雪荷载 {snow}Pa")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
