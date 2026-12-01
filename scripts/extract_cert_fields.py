"""从备案证 / 并网许可图片里抽取投保字段，供"一键导入"自动填充新建核保表单。

用法：
    python -X utf8 scripts/extract_cert_fields.py <证件图片路径>

输出：一行 JSON，字段与 vision/certificate.py 的 CERT_PROMPT 保持一致：
    {"project_name": "", "project_unit": "", "project_address": "", "capacity": ""}
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PREFERRED = ("zen_a", "zen_b", "qwen", "glm")


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    parser = argparse.ArgumentParser()
    parser.add_argument("image_path", help="证件图片路径")
    args = parser.parse_args()

    from vision.certificate import extract_certificate

    observation = extract_certificate(args.image_path, applicant={})
    by_provider = (observation.get("diagnostics") or {}).get("fields_by_provider") or {}

    fields: dict[str, str] = {}
    for name in PREFERRED:
        candidate = by_provider.get(name)
        if isinstance(candidate, dict) and candidate:
            fields = {str(key): str(value or "") for key, value in candidate.items()}
            break
    if not fields:
        for candidate in by_provider.values():
            if isinstance(candidate, dict) and candidate:
                fields = {str(key): str(value or "") for key, value in candidate.items()}
                break

    print(json.dumps(fields, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
