"""用本机 Word 把 DOCX 导出成 PDF（后台，不弹窗）。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import win32com.client


def convert(docx: Path, pdf: Path) -> None:
    docx = docx.resolve()
    pdf = pdf.resolve()
    pdf.parent.mkdir(parents=True, exist_ok=True)
    word = win32com.client.DispatchEx("Word.Application")
    word.Visible = False
    word.DisplayAlerts = 0
    try:
        document = word.Documents.Open(str(docx), AddToRecentFiles=False)
        try:
            document.ExportAsFixedFormat(str(pdf), 17)  # 17 = wdExportFormatPDF
        except Exception:  # noqa: BLE001 - 退回 SaveAs2 的 PDF 格式
            document.SaveAs2(str(pdf), FileFormat=17)
        document.Close(0)
    finally:
        word.Quit()


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass
    parser = argparse.ArgumentParser()
    parser.add_argument("docx")
    parser.add_argument("pdf")
    args = parser.parse_args()
    convert(Path(args.docx), Path(args.pdf))
    print(f"已导出 {args.pdf}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
