"""把 export_data_inventory.py 的 JSON 汇总表生成可交付的 Excel。

用法：
    python -X utf8 scripts/build_data_inventory_xlsx.py \
        --payload tmp/data-inventory/payload.json \
        --out data/数据资产清单.xlsx
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

NAVY = "0B2545"
TEAL = "0E7490"
SURFACE = "F6F8FB"
WHITE = "FFFFFF"
LINE = "D8DEE8"
MUTED = "5B667A"


def column_width(header: str, values: list[object]) -> float:
    widths = [len(str(header or ""))]
    for value in values[:500]:
        widths.append(len(str(value or "")))
    return min(58, max(12, max(widths) + 2))


def add_sheet(workbook: Workbook, name: str, sheet: dict, generated_at: str) -> None:
    ws = workbook.create_sheet(title=name)
    columns = [str(item) for item in sheet.get("columns") or []]
    rows = sheet.get("rows") or []

    # 顶部标题：让评委打开就知道这是哪份数据、什么时候生成。
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max(1, len(columns)))
    title = ws.cell(row=1, column=1, value=f"OPEN-AI-01 · 数据资产清单 · {name}")
    title.font = Font(name="微软雅黑", size=15, bold=True, color=WHITE)
    title.fill = PatternFill("solid", fgColor=NAVY)
    title.alignment = Alignment(vertical="center")
    ws.row_dimensions[1].height = 30

    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max(1, len(columns)))
    meta = ws.cell(
        row=2,
        column=1,
        value=f"更新时间：{generated_at}　｜　共 {len(rows)} 行　｜　由 scripts/export_data_inventory.py 汇总，原始数据未改动",
    )
    meta.font = Font(name="微软雅黑", size=9, color=MUTED)
    meta.fill = PatternFill("solid", fgColor=SURFACE)
    meta.alignment = Alignment(vertical="center")
    ws.row_dimensions[2].height = 22

    header_row = 4
    for col, header in enumerate(columns, 1):
        cell = ws.cell(row=header_row, column=col, value=header)
        cell.font = Font(name="微软雅黑", size=10, bold=True, color=WHITE)
        cell.fill = PatternFill("solid", fgColor=TEAL)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    for row_index, values in enumerate(rows, header_row + 1):
        for col, value in enumerate(values, 1):
            cell = ws.cell(row=row_index, column=col, value=value)
            cell.font = Font(name="微软雅黑", size=9, color="172033")
            cell.alignment = Alignment(vertical="top", wrap_text=True)
        if row_index % 2 == 0:
            for col in range(1, len(columns) + 1):
                ws.cell(row=row_index, column=col).fill = PatternFill("solid", fgColor=SURFACE)

    for col, header in enumerate(columns, 1):
        ws.column_dimensions[get_column_letter(col)].width = column_width(
            header, [row[col - 1] if col - 1 < len(row) else "" for row in rows]
        )

    ws.freeze_panes = f"A{header_row + 1}"
    ws.auto_filter.ref = f"A{header_row}:{get_column_letter(max(1, len(columns)))}{max(header_row, header_row + len(rows))}"
    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = f"{header_row}:{header_row}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--payload", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    payload = json.loads(Path(args.payload).read_text(encoding="utf-8"))
    generated_at = str(payload.get("generated_at") or "")
    sheets = payload.get("sheets") or []
    if not sheets:
        raise SystemExit("payload 里没有 sheets")

    workbook = Workbook()
    workbook.remove(workbook.active)
    for sheet in sheets:
        add_sheet(workbook, str(sheet.get("name") or "未命名"), sheet, generated_at)

    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    workbook.properties.title = "OPEN-AI-01 数据资产清单"
    workbook.properties.subject = "分布式光伏财产险 AI 智能核保"
    workbook.properties.creator = "OPEN-AI-01 项目组"
    workbook.save(target)
    print(target)
    print(f"sheets={len(sheets)} rows=" + ",".join(str(len(s.get("rows") or [])) for s in sheets))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
