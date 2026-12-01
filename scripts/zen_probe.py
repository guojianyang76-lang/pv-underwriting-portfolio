"""探测 OpenCode Zen 上有哪些模型能真正读图，并给出耗时与结果。

为什么要探测：Zen 的模型列表里很多是纯文本模型，接口会直接报"不支持图片"；
也有些模型能收图但答非所问。光看模型名选不出来，必须拿一张真照片试。
探测用的照片来自评审材料包（水印上有公司名与日期），能答对才说明"真的看到了"。

用法：
    python scripts/zen_probe.py                       # 跑内置候选清单
    python scripts/zen_probe.py --all                 # 跑 Zen 上全部模型（慢且费额度）
    python scripts/zen_probe.py --ids glm-5.2,gpt-5.6-luna
    python scripts/zen_probe.py --image tmp/eval/A/xxx.jpg
    python scripts/zen_probe.py --list                # 只列模型，不发请求
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import requests  # noqa: E402

from vision.vlm import PROVIDERS, VisionError, load_env, vision_json  # noqa: E402

# 内置候选：视觉能力通常较强的那些（不追求全，追求快）
#
# 这份清单按 2026-09-29 的实测结果筛过：只保留账号**已开通、只是缺额度**的模型
# （接口返回 402 Insufficient account funds）。返回 403 Model access is disabled
# 的模型不在订阅范围内，探测它们只是白跑。
SHORTLIST = [
    "gemini-3.8-flash",
    "gemini-3.1-pro",
    "gemini-3.5-flash-lite",
    "gpt-5.6-terra",
    "gpt-5.4-mini",
    "gpt-5.4-nano",
    "claude-sonnet-5-5",
    "claude-haiku-4-5",
    "glm-5.3",
    "glm-5.3-flash",
    "qwen3.6-plus",
    "qwen3.8-flash",
    "deepseek-v4-flash-vision-exp",
    "deepseek-v4-pro",
    "minimax-m3",
    "kimi-k2.7-code",
]

# 只有答出这些关键词，才算"真的看到了照片上的水印"
EXPECTED_KEYWORDS = ("高达", "蓬山路", "高明", "2025-07-23")

PROBE_PROMPT = """只输出 JSON，不要任何解释。
{
  "watermark": "这张照片上的水印文字原文，逐字抄录；没有水印就填空字符串",
  "is_solar": true
}
is_solar 表示照片里是不是太阳能光伏电站。"""


def list_models(base_url: str) -> list[str]:
    response = requests.get(f"{base_url}/models", timeout=30)
    response.raise_for_status()
    payload = response.json()
    return [item["id"] for item in payload.get("data") or []]


def probe(model: str, image: Path, config: dict[str, str]) -> dict:
    started = time.time()
    try:
        parsed, elapsed = vision_json(
            "zen_a", image, PROBE_PROMPT, config=config, model=model, timeout=90
        )
    except VisionError as error:
        return {
            "model": model,
            "status": "失败",
            "seconds": round(time.time() - started, 1),
            "vision": False,
            "detail": str(error)[:160],
        }
    except Exception as error:  # noqa: BLE001 - 探测脚本不因单个模型崩掉
        return {
            "model": model,
            "status": "异常",
            "seconds": round(time.time() - started, 1),
            "vision": False,
            "detail": f"{type(error).__name__}: {error}"[:160],
        }

    text = json.dumps(parsed, ensure_ascii=False)
    hit = any(keyword in text for keyword in EXPECTED_KEYWORDS)
    return {
        "model": model,
        "status": "可用",
        "seconds": elapsed,
        "vision": hit,
        "detail": text[:160],
    }


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    parser = argparse.ArgumentParser(description="探测 OpenCode Zen 的可用视觉模型")
    parser.add_argument("--ids", help="逗号分隔的模型 ID 清单")
    parser.add_argument("--all", action="store_true", help="跑 Zen 上全部模型")
    parser.add_argument("--list", action="store_true", help="只列模型，不发请求")
    parser.add_argument("--image", help="探测用照片，默认取 tmp/eval 里的第一张")
    parser.add_argument("--out", default="tmp/zen_probe.json", help="结果输出路径")
    args = parser.parse_args()

    config = dict(load_env())
    # 允许用系统环境变量覆盖（.env.local 没配时）
    import os

    for name in ("OPENCODE_API_KEY", "OPENCODE_BASE_URL"):
        if os.environ.get(name):
            config[name] = os.environ[name]

    if not config.get(PROVIDERS["zen_a"].key_env):
        print(f"缺少密钥 {PROVIDERS['zen_a'].key_env}：请在 .env.local 里配置后重试")
        return 1

    base_url = config.get("OPENCODE_BASE_URL") or PROVIDERS["zen_a"].default_base

    try:
        models = list_models(base_url)
    except Exception as error:  # noqa: BLE001
        print(f"拉取模型列表失败：{type(error).__name__}: {error}")
        return 1

    print(f"{base_url}/models 共 {len(models)} 个模型")
    if args.list:
        for model in models:
            print(f"  {model}")
        return 0

    targets = (
        models
        if args.all
        else [item.strip() for item in args.ids.split(",")]
        if args.ids
        else SHORTLIST
    )
    unknown = [model for model in targets if model not in models]
    if unknown:
        print(f"注意：Zen 上没有这些模型，已跳过：{unknown}")
        targets = [model for model in targets if model in models]

    image = Path(args.image) if args.image else None
    if image is None:
        candidates = sorted(Path("tmp/eval").glob("*/*.jpg"))
        if not candidates:
            print("找不到探测用照片，请用 --image 指定")
            return 1
        image = candidates[0]
    if not image.exists():
        print(f"照片不存在：{image}")
        return 1

    print(f"探测照片：{image}（{image.stat().st_size // 1024} KB）")
    print(f"共 {len(targets)} 个模型，逐个发一张图\n")

    results = []
    for index, model in enumerate(targets, start=1):
        result = probe(model, image, config)
        results.append(result)
        flag = "✔ 能看图" if result["vision"] else "✘"
        print(
            f"[{index}/{len(targets)}] {flag} {model}"
            f"（{result['status']}，{result['seconds']}s）"
        )
        print(f"        {result['detail']}")

    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps({"image": str(image), "results": results}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    usable = [item for item in results if item["vision"]]
    print(f"\n真的能读图的模型（{len(usable)}/{len(results)}）：")
    for item in sorted(usable, key=lambda row: row["seconds"]):
        print(f"  {item['model']}（{item['seconds']}s）")
    print(f"\n明细已写入 {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
