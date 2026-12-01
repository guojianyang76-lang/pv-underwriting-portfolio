"""生成给业务复核人填写的规则校验清单（Excel）。

用法：
    python -X utf8 scripts/build_rule_checklist.py 输出路径.xlsx [清单JSON]

不传清单 JSON 时用内置的第一轮内容不适用——本脚本要求传清单 JSON；
第二轮的内容在 scripts/rule-checklist-round2.json。

设计：与 build_rule_checklist.mjs 同一版式（标题蓝底、输入列淡黄、下拉校验、
选「要改」自动变色），但改用 openpyxl 实现——本地只要装了 openpyxl 就能重跑，
不依赖 Codex 环境里的 @oai/artifact-tool。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

FONT = "Microsoft YaHei"
FILL_TITLE = "1F3864"
FILL_HEADER = "D9E2F3"
FILL_INPUT = "FFF9E6"
FILL_SECTION = "EAF1F8"
HEADER_FONT = Font(name=FONT, size=10.5, bold=True, color="1F3864")
BODY_FONT = Font(name=FONT, size=10)
THIN = Side(style="thin", color="D9D9D9")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

HEADERS = [
    "序号",
    "材料",
    "检查项",
    "赛题原文要求",
    "我们的写法",
    "请你判断的问题",
    "你的结论",
    "要改成什么（写在这里）",
    "备注",
]
WIDTHS = [5, 13, 17, 38, 34, 32, 12, 30, 14]


def load_spec(path: Path | None) -> dict:
    if path is None:
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    if len(sys.argv) < 2:
        print(__doc__)
        return 2

    out_path = Path(sys.argv[1])
    spec_path = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    spec = load_spec(spec_path)

    items: list[list] = spec.get("items") or []
    questions: list[list] = spec.get("questions") or []
    if not items:
        print("清单里没有任何核对项；请通过第二个参数指定清单 JSON")
        return 2

    title = (
        spec.get("title")
        or "OPEN-AI-01 分布式光伏财产险 AI 智能核保 · 核保规则校验清单"
    )
    intro = spec.get("intro") or []
    part_two_title = spec.get("partTwoTitle") or (
        f"第二部分：需要业务拍板的 {len(questions)} 个关键问题"
        "（每题在第 7 列的下拉里选一个；不同意就在第 8 列写你的答案）"
    )

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "核对清单"
    sheet.sheet_view.showGridLines = False

    sheet.merge_cells("A1:I1")
    sheet["A1"] = title
    sheet["A1"].fill = PatternFill("solid", fgColor=FILL_TITLE)
    sheet["A1"].font = Font(name=FONT, size=14, bold=True, color="FFFFFF")
    sheet["A1"].alignment = Alignment(vertical="center")
    sheet.row_dimensions[1].height = 26

    for index, text in enumerate(intro[:4], start=2):
        sheet.merge_cells(f"A{index}:I{index}")
        sheet[f"A{index}"] = text
        sheet[f"A{index}"].font = Font(name=FONT, size=10, color="404040")
        sheet[f"A{index}"].alignment = Alignment(wrap_text=True, vertical="center")
        sheet.row_dimensions[index].height = 24

    header_row = 7
    for column, text in enumerate(HEADERS, start=1):
        cell = sheet.cell(row=header_row, column=column, value=text)
        cell.fill = PatternFill("solid", fgColor=FILL_HEADER)
        cell.font = HEADER_FONT
        cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        cell.border = BORDER
    sheet.row_dimensions[header_row].height = 22

    first_item_row = header_row + 1
    row = first_item_row
    for item in items:
        for column, value in enumerate(list(item)[:6], start=1):
            cell = sheet.cell(row=row, column=column, value=value)
            cell.font = BODY_FONT
            cell.alignment = Alignment(wrap_text=True, vertical="center")
            cell.border = BORDER
        for column in (7, 8, 9):
            cell = sheet.cell(row=row, column=column)
            cell.border = BORDER
            if column in (7, 8):
                cell.fill = PatternFill("solid", fgColor=FILL_INPUT)
            cell.font = Font(name=FONT, size=10, bold=(column == 7))
            cell.alignment = Alignment(
                wrap_text=True,
                vertical="center",
                horizontal="center" if column == 7 else "left",
            )
        sheet.row_dimensions[row].height = 58
        row += 1
    last_item_row = row - 1

    part_two_title_row = row + 1
    sheet.merge_cells(f"A{part_two_title_row}:I{part_two_title_row}")
    sheet[f"A{part_two_title_row}"] = part_two_title
    sheet[f"A{part_two_title_row}"].fill = PatternFill("solid", fgColor=FILL_SECTION)
    sheet[f"A{part_two_title_row}"].font = Font(
        name=FONT, size=11, bold=True, color="1F3864"
    )
    sheet[f"A{part_two_title_row}"].alignment = Alignment(vertical="center")
    sheet.row_dimensions[part_two_title_row].height = 22

    part_two_header_row = part_two_title_row + 1
    for column, text in enumerate(HEADERS, start=1):
        cell = sheet.cell(row=part_two_header_row, column=column, value=text)
        cell.fill = PatternFill("solid", fgColor=FILL_HEADER)
        cell.font = HEADER_FONT
        cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        cell.border = BORDER

    question_rows: list[tuple[int, list[str]]] = []
    row = part_two_header_row + 1
    for question in questions:
        for column, value in enumerate(list(question)[:6], start=1):
            cell = sheet.cell(row=row, column=column, value=value)
            cell.font = BODY_FONT
            cell.alignment = Alignment(wrap_text=True, vertical="center")
            cell.border = BORDER
        for column in (7, 8, 9):
            cell = sheet.cell(row=row, column=column)
            cell.border = BORDER
            if column in (7, 8):
                cell.fill = PatternFill("solid", fgColor=FILL_INPUT)
            cell.font = Font(name=FONT, size=10, bold=(column == 7))
            cell.alignment = Alignment(
                wrap_text=True,
                vertical="center",
                horizontal="center" if column == 7 else "left",
            )
        options = [str(value) for value in (question[6] if len(question) > 6 else [])]
        question_rows.append((row, options))
        sheet.row_dimensions[row].height = 62
        row += 1
    last_row = row - 1

    for index, width in enumerate(WIDTHS, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width

    sheet.freeze_panes = "C8"

    for cell_range in (
        f"G{first_item_row}:I{last_item_row}",
        f"G{part_two_header_row + 1}:I{last_row}",
    ):
        sheet.conditional_formatting.add(
            cell_range,
            FormulaRule(
                formula=['$G8="要改"'],
                fill=PatternFill("solid", fgColor="FFE8CC"),
                font=Font(name=FONT, size=10, bold=True, color="9A3412"),
            ),
        )
        sheet.conditional_formatting.add(
            cell_range,
            FormulaRule(
                formula=['$G8="不确定"'],
                fill=PatternFill("solid", fgColor="FFF7D6"),
                font=Font(name=FONT, size=10, color="854D0E"),
            ),
        )

    verdict = DataValidation(
        type="list", formula1='"同意,要改,不确定"', allow_blank=True, showDropDown=False
    )
    sheet.add_data_validation(verdict)
    verdict.add(f"G{first_item_row}:G{last_item_row}")
    for question_row, options in question_rows:
        if not options:
            continue
        joined = ",".join(options).replace('"', "'")
        validation = DataValidation(
            type="list", formula1=f'"{joined}"', allow_blank=True, showDropDown=False
        )
        sheet.add_data_validation(validation)
        validation.add(f"G{question_row}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(out_path)
    print(f"已生成 {out_path}（逐条核对 {len(items)} 条，关键问题 {len(questions)} 个）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
