"""把照片分类结果导出成 Excel（含汇总页与逐张明细）。

用法：python scripts/export_classification_xlsx.py <分类结果.json> [--out 输出.xlsx]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

HEADER_FILL = PatternFill("solid", fgColor="0B2545")
HEADER_FONT = Font(color="FFFFFF", bold=True, size=11)
WARN_FILL = PatternFill("solid", fgColor="FFF1F0")
NOTICE_FILL = PatternFill("solid", fgColor="FFF7E6")
THIN = Side(style="thin", color="D0D5DD")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WRAP = Alignment(wrap_text=True, vertical="top")


def _header(sheet, columns: int) -> None:
    for index in range(1, columns + 1):
        cell = sheet.cell(row=1, column=index)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        cell.border = BORDER
    sheet.row_dimensions[1].height = 26
    sheet.freeze_panes = "A2"


def _widths(sheet, widths: list[int]) -> None:
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width


def build_summary(sheet, results: list[dict]) -> None:
    sheet.title = "汇总"
    sheet.append(["项目", "内容"])
    _header(sheet, 2)
    _widths(sheet, [22, 96])

    scene_counts = Counter(item.get("scene_type") or "未识别" for item in results)
    environment_counts = Counter(
        label
        for item in results
        for label in ((item.get("environment") or "").split("、") if item.get("environment") else [])
        if label
    )
    risky = [item for item in results if item.get("environment")]
    disagreement = [item for item in results if not item.get("scene_agreement", True)]

    rows: list[tuple[str, str]] = [
        ("照片总数", str(len(results))),
        (
            "场景类型分布",
            "；".join(f"{name} {count} 张" for name, count in scene_counts.most_common()),
        ),
        (
            "风险环境分布",
            "；".join(f"{name} {count} 张" for name, count in environment_counts.most_common())
            or "未检出风险环境",
        ),
        ("命中风险环境的照片", f"{len(risky)} 张"),
        ("两模型判断不一致", f"{len(disagreement)} 张（建议人工复核）"),
        ("", ""),
        ("【按环境分组的照片清单】", ""),
    ]
    for label, count in environment_counts.most_common():
        files = [
            item["file"]
            for item in risky
            if (item.get("environment") or "").split("、").__contains__(label)
        ]
        rows.append((f"{label}（{count} 张）", "、".join(files)))
    rows.append(("", ""))
    rows.append(("【两模型判断不一致】", "、".join(item["file"] for item in disagreement)))

    for index, (title, value) in enumerate(rows, start=2):
        sheet.cell(row=index, column=1, value=title).font = Font(bold=True)
        sheet.cell(row=index, column=1).alignment = WRAP
        sheet.cell(row=index, column=2, value=value).alignment = WRAP
        for column in (1, 2):
            sheet.cell(row=index, column=column).border = BORDER
        if title.startswith("【"):
            sheet.cell(row=index, column=1).fill = NOTICE_FILL


def build_detail(sheet, results: list[dict]) -> None:
    sheet.title = "逐张明细"
    headers = [
        "文件名",
        "场景类型",
        "安装类型",
        "风险环境",
        "遮挡",
        "通道阻塞",
        "置信度",
        "两模型一致",
        "无描述支撑的标签",
        "模型描述",
    ]
    sheet.append(headers)
    _header(sheet, len(headers))
    _widths(sheet, [10, 14, 12, 16, 10, 10, 10, 12, 18, 46])

    for item in results:
        unsupported_text = "、".join(
            f"{name}:{','.join(labels)}"
            for name, labels in (
                item.get("labels_without_text_support")
                or item.get("dropped_labels")
                or {}
            ).items()
        )
        sheet.append(
            [
                item.get("file", ""),
                item.get("scene_type", ""),
                item.get("installation_type", ""),
                item.get("environment", ""),
                item.get("obstruction", ""),
                "是" if item.get("passage_blocked") else "",
                item.get("confidence", ""),
                "是" if item.get("scene_agreement", True) else "否",
                unsupported_text,
                item.get("summary", ""),
            ]
        )

    for row_index in range(2, sheet.max_row + 1):
        risky = sheet.cell(row=row_index, column=4).value
        for column in range(1, len(headers) + 1):
            cell = sheet.cell(row=row_index, column=column)
            cell.alignment = WRAP
            cell.border = BORDER
            if risky:
                cell.fill = WARN_FILL


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    parser = argparse.ArgumentParser(description="导出照片分类结果到 Excel")
    parser.add_argument("json_path", help="分类结果.json 路径")
    parser.add_argument("--out", help="输出的 xlsx 路径")
    args = parser.parse_args()

    source = Path(args.json_path)
    if not source.exists():
        print(f"文件不存在：{source}")
        return 1

    payload = json.loads(source.read_text(encoding="utf-8"))
    results = payload.get("results") or []
    if not results:
        print("结果为空")
        return 1

    output = Path(args.out) if args.out else source.with_suffix(".xlsx")

    workbook = Workbook()
    build_summary(workbook.active, results)
    build_detail(workbook.create_sheet(), results)
    workbook.save(output)

    print(f"已导出：{output}")
    print(f"共 {len(results)} 张照片，其中命中风险环境 {sum(1 for item in results if item.get('environment'))} 张")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
