"""从一张电站全景照的水印里抽取公司名与地址，供"一键导入"自动填充投保表单。

用法：
    python -X utf8 scripts/extract_watermark_fields.py <全景照路径>

输出：一行 JSON：
    {"insured_name": "", "insured_address": "", "province": "", "city": ""}
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    parser = argparse.ArgumentParser()
    parser.add_argument("image_path", help="电站全景照图片路径")
    args = parser.parse_args()

    from vision.photo_info import (
        as_suggested_fields,
        extract_photo_info,
        infer_region,
        split_address_and_company,
    )

    info = extract_photo_info([args.image_path], tier="fast")
    suggested = as_suggested_fields(info)

    company = ""
    address = ""
    name_item = suggested.get("insured_name")
    if name_item:
        company = str(name_item.get("value") or "").strip()

    address_item = suggested.get("insured_address")
    if address_item:
        address = str(address_item.get("value") or "").strip()
        # 模型常把"地址 + 公司名"连成一串，这里拆开
        clean_address, clean_company = split_address_and_company(address)
        if clean_company:
            address = clean_address
            if not company:
                company = clean_company

    region = infer_region(address) if address else {}
    print(
        json.dumps(
            {
                "insured_name": company,
                "insured_address": address,
                "province": region.get("province", ""),
                "city": region.get("city", ""),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
