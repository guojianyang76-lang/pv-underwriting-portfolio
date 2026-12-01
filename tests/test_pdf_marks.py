"""校验 PDF 报告里的标注框是否真的压在照片对应位置上。

为什么要专门测这个：标注框最容易出的 bug 不是"画不出来"，而是"画歪了"——
框按容器百分比摆，照片却被裁剪或缩放，肉眼看半天才发现错位。
这里用一张合成的照片（白底 + 一块纯红色块）走一遍真实的 PDF 生成流程，
再把 PDF 渲染成图片，用像素反推：

    红色块的实际像素范围  ==  蓝色标注框的实际像素范围  →  说明坐标换算是对的

运行：
    python -X utf8 tests/test_pdf_marks.py
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.build_pdf_report import build_pdf  # noqa: E402

WORK = ROOT / "tmp" / "pdf-marks-test"

# 合成照片：白底，用一块纯红色块当作"照片上的一行文字"
IMAGE_SIZE = (1200, 900)
BLOCK = (0.25, 0.30, 0.65, 0.45)  # 归一化 [x0, y0, x1, y1]
RED = np.array([220, 30, 30], dtype=np.int16)
ACCENT = np.array([14, 165, 233], dtype=np.int16)  # 与 build_pdf_report.ACCENT 一致
TOLERANCE = 45


def make_photo(path: Path) -> None:
    array = np.full((IMAGE_SIZE[1], IMAGE_SIZE[0], 3), 255, dtype=np.uint8)
    x0 = round(BLOCK[0] * IMAGE_SIZE[0])
    x1 = round(BLOCK[2] * IMAGE_SIZE[0])
    y0 = round(BLOCK[1] * IMAGE_SIZE[1])
    y1 = round(BLOCK[3] * IMAGE_SIZE[1])
    array[y0:y1, x0:x1] = RED.astype(np.uint8)
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(array).save(path, "JPEG", quality=95)


def build_report(photo: Path) -> dict:
    """拿一份真实报告当骨架，只把照片和标注换成可控的合成数据。"""
    skeleton = ROOT / "tmp" / "eval" / "A" / "report.json"
    if skeleton.exists():
        report = json.loads(skeleton.read_text(encoding="utf-8"))
    else:
        report = {"case_id": "TEST-PDF", "decision": "承保", "materials": []}
    report["materials"] = [
        {
            "material_id": "M1",
            "name": "带地理位置水印的现场照片",
            "provided": True,
            "decision": "通过",
            "confidence": 0.9,
            "files": [str(photo)],
            "checks": [],
        }
    ]
    report["photo_info"] = {
        "marks": [
            {
                "file": str(photo),
                "type": "文字标注",
                "meaning": "address",
                "value": "合成长方形",
                "bbox": list(BLOCK),
                "confidence": 0.99,
            }
        ],
        "suggested": {},
        "cross_check": [],
        "autofilled": {},
    }
    return report


def mask_bounds(mask: np.ndarray) -> tuple[int, int, int, int] | None:
    rows = np.where(mask.any(axis=1))[0]
    cols = np.where(mask.any(axis=0))[0]
    if rows.size == 0 or cols.size == 0:
        return None
    return int(cols[0]), int(rows[0]), int(cols[-1]), int(rows[-1])


def check_page(png: Path) -> tuple[str | None, str | None]:
    """返回 (失败原因或 None, 校验明细或 None)"""
    pixels = np.asarray(Image.open(png).convert("RGB"), dtype=np.int16)

    red_mask = (np.abs(pixels - RED).sum(axis=2) < TOLERANCE * 3)
    red = mask_bounds(red_mask)
    if red is None:
        return None, None  # 这一页不是照片页

    # 只在红块四周一小圈里找蓝框，避免把页面上其它蓝色元素算进来
    pad = 26
    y0 = max(0, red[1] - pad)
    y1 = min(pixels.shape[0], red[3] + pad)
    x0 = max(0, red[0] - pad)
    x1 = min(pixels.shape[1], red[2] + pad)
    window = pixels[y0:y1, x0:x1]
    accent_mask = (np.abs(window - ACCENT).sum(axis=2) < TOLERANCE * 3)
    if not accent_mask.any():
        return f"{png.name}: 找到了红块 {red}，但没有找到标注框", None

    # 蓝色的类型标签也画在框附近，会污染包围盒。标签只有几个字宽，
    # 而框的四条边横跨整个色块，所以按"整行/整列都有蓝色"来筛出边框本身。
    block_width = red[2] - red[0] + 1
    block_height = red[3] - red[1] + 1
    full_rows = np.where(accent_mask.sum(axis=1) > block_width * 0.5)[0]
    full_cols = np.where(accent_mask.sum(axis=0) > block_height * 0.5)[0]
    if full_rows.size == 0 or full_cols.size == 0:
        return f"{png.name}: 找到了红块 {red}，但蓝色像素不构成一个完整的框", None

    box = (
        x0 + int(full_cols[0]),
        y0 + int(full_rows[0]),
        x0 + int(full_cols[-1]),
        y0 + int(full_rows[-1]),
    )
    offset = max(abs(box[i] - red[i]) for i in range(4))
    label = f"{png.name}: 红块 {red} / 标注框 {box} → 最大偏差 {offset} 像素"
    return (None, label) if offset <= 4 else (f"[失败] {label}", label)


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    if shutil.which("pdftoppm") is None:
        print("[跳过] 本机没有 pdftoppm（poppler），无法把 PDF 渲染成图片做像素校验")
        return 0

    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True, exist_ok=True)

    photo = WORK / "synthetic.jpg"
    make_photo(photo)
    report_path = WORK / "report.json"
    report_path.write_text(
        json.dumps(build_report(photo), ensure_ascii=False), encoding="utf-8"
    )

    pdf_path = WORK / "report.pdf"
    build_pdf(json.loads(report_path.read_text(encoding="utf-8")), pdf_path, [WORK])
    size_mb = pdf_path.stat().st_size / 1024 / 1024
    print(f"合成报告已生成：{pdf_path.name}（{size_mb:.2f} MB）")

    subprocess.run(
        ["pdftoppm", "-png", "-r", "150", str(pdf_path), str(WORK / "page")],
        check=True,
    )

    results = [check_page(png) for png in sorted(WORK.glob("page*.png"))]
    for _, detail in results:
        if detail:
            print(detail)
    failures = [failure for failure, _ in results if failure]
    if failures:
        for message in failures:
            print(message)
        print(f"\n[失败] 标注框对齐校验未通过：{len(failures)} 页")
        return 1

    print("照片页标注框与照片内容完全对齐（偏差 ≤ 4 像素，仅来自抗锯齿）")
    print("\n[通过] PDF 标注框对齐校验通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
