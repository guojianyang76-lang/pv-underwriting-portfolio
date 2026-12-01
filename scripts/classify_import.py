"""把一批照片按内容自动归到 M1-M8，供"一键导入"在文件名认不出时兜底。

用法：
    python -X utf8 scripts/classify_import.py <图片目录> [--tier fast|balanced|accurate]

输出：一行 JSON，键是图片文件名，值是材料编号（"M1".."M8"）或 null（无法归类）。
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    parser = argparse.ArgumentParser()
    parser.add_argument("image_dir", help="待分类的图片目录")
    parser.add_argument(
        "--tier",
        default="fast",
        choices=("fast", "balanced", "accurate"),
        help="识别档位：内容分类是粗任务，默认用 fast 省钱提速",
    )
    parser.add_argument("--max-workers", type=int, default=4, help="并行分类的图片数")
    args = parser.parse_args()

    from vision.photos import classify_scene, material_for_scene

    directory = Path(args.image_dir)
    images = sorted(
        path
        for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
    )
    result: dict[str, str | None] = {}

    if images:
        with ThreadPoolExecutor(max_workers=max(1, args.max_workers)) as pool:
            futures = {
                pool.submit(classify_scene, path, args.tier, True): path
                for path in images
            }
            for future in as_completed(futures):
                path = futures[future]
                try:
                    scene, _ = future.result()
                    result[path.name] = material_for_scene(scene)
                except Exception:  # noqa: BLE001 - 单张分类失败不影响其它照片
                    result[path.name] = None

    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
