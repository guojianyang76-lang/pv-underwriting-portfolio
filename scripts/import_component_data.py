"""把业务方填写的组件参数导入系统数据目录。

用法：python scripts/import_component_data.py <填好的模板.xlsx>
产物：data/组件抗灾参数库.xlsx

会跳过空行与示例行，并报告质量问题（缺冰雹、来源不是 datasheet 等）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data" / "组件抗灾参数库.xlsx"

HEADERS = ["型号", "厂商", "功率", "抗冰雹等级(mm)", "抗风压等级(Pa)", "雪荷载等级(Pa)", "来源链接"]


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    parser = argparse.ArgumentParser(description="导入组件抗灾参数")
    parser.add_argument("source", help="业务方填写的模板 xlsx")
    args = parser.parse_args()

    source = Path(args.source)
    if not source.exists():
        print(f"文件不存在：{source}")
        return 1

    sheet = load_workbook(source)["组件抗灾参数库"]
    rows: list[list] = []
    skipped: list[str] = []
    issues: list[str] = []

    for index, row in enumerate(sheet.iter_rows(min_row=2, values_only=True), start=2):
        values = list(row) + [None] * 7
        model = str(values[0] or "").strip()
        vendor = str(values[1] or "").strip()
        source_link = str(values[6] or "").strip()

        if not model:
            if vendor:
                skipped.append(f"第 {index} 行：只有厂商没有型号（{vendor}）")
            continue
        if "示例行" in source_link:
            skipped.append(f"第 {index} 行：模板自带的示例行（{model}）")
            continue

        hail, wind, snow = values[3], values[4], values[5]
        if hail in (None, "") and wind in (None, "") and snow in (None, ""):
            skipped.append(f"第 {index} 行：{model} 三个参数都为空")
            continue

        if hail in (None, ""):
            issues.append(f"{model}：缺抗冰雹等级")
        if "pdf" not in source_link.lower():
            issues.append(f"{model}：来源不是 datasheet 文件（{source_link or '未填'}）")
        if isinstance(hail, (int, float)) and hail >= 50:
            issues.append(f"{model}：抗冰雹 {hail}mm 明显高于常规（25-35mm），需确认是否为特种型号")

        rows.append([model, vendor, values[2], hail, wind, snow, source_link])

    if not rows:
        print("没有可导入的有效数据")
        return 1

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "组件抗灾参数库"
    worksheet.append(HEADERS)
    for cell in worksheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="0B2545")
        cell.alignment = Alignment(horizontal="center")
    for row in rows:
        worksheet.append(row)

    widths = [38, 26, 12, 16, 16, 16, 60]
    for index, width in enumerate(widths, start=1):
        worksheet.column_dimensions[chr(64 + index)].width = width

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(OUTPUT)

    print(f"已导入 {len(rows)} 个型号 -> {OUTPUT}")
    if skipped:
        print(f"\n跳过 {len(skipped)} 行：")
        for item in skipped:
            print(f"  · {item}")
    if issues:
        print(f"\n需要补的数据（{len(issues)} 处）：")
        for item in issues:
            print(f"  · {item}")

    complete = sum(1 for row in rows if all(row[i] not in (None, "") for i in (3, 4, 5)))
    print(f"\n三项参数齐全：{complete}/{len(rows)} 个型号")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
