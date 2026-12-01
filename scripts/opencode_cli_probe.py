"""探测本地 OpenCode 客户端里哪些免费模型真的能读图（不花钱）。

免费档模型被服务端限制成"只能在 OpenCode 内使用"，所以只能通过客户端命令行调用。
这个脚本拿一张真实照片挨个试，回答"现在哪些免费模型能用、多快、读得准不准"。

用法：
    python scripts/opencode_cli_probe.py                 # 用默认照片，跑全部免费模型
    python scripts/opencode_cli_probe.py --models a,b    # 只跑指定模型
    python scripts/opencode_cli_probe.py --image <图片>
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from vision.vlm import cli_path, load_env  # noqa: E402

# 照片水印上的已知内容：答对才算"真的看到了"
EXPECTED = ("高达", "高明", "蓬山路", "2025-07-23")
PROMPT = "读出这张照片水印上的公司名称和日期，一行写完，不要解释。"


def list_free_models(cli: str) -> list[str]:
    """列出客户端当前可用的模型（未登录时就是免费档那一批）。"""
    completed = subprocess.run(
        [cli, "models"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    return [line.strip() for line in (completed.stdout or "").splitlines() if line.strip()]


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    parser = argparse.ArgumentParser(description="探测 OpenCode 客户端里的免费视觉模型")
    parser.add_argument("--models", help="逗号分隔的模型清单（默认探测全部）")
    parser.add_argument("--image", help="探测用照片（默认取评审材料包里的第一张）")
    parser.add_argument("--out", default="tmp/opencode_cli_probe.json")
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()

    executable = cli_path(load_env())
    if not executable:
        print("找不到 OpenCode 客户端命令行。请安装桌面客户端，"
              "或在 .env.local 里用 OPENCODE_CLI 指定路径。")
        return 1
    print(f"客户端命令行：{executable}")

    models = (
        [item.strip() for item in args.models.split(",") if item.strip()]
        if args.models
        else list_free_models(executable)
    )
    if not models:
        print("没有取到模型清单")
        return 1

    image = Path(args.image) if args.image else None
    if image is None:
        candidates = sorted(Path("tmp/eval").glob("*/*.jpg"))
        if not candidates:
            print("找不到探测用照片，请用 --image 指定")
            return 1
        image = candidates[0]
    print(f"探测照片：{image}\n共 {len(models)} 个模型\n")

    results = []
    for index, model in enumerate(models, start=1):
        started = time.time()
        try:
            completed = subprocess.run(
                [executable, "run", "--model", model, "--file", str(image), PROMPT],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=args.timeout,
                cwd=str(ROOT),
            )
            output = "\n".join(
                line
                for line in (completed.stdout or "").splitlines()
                if line.strip() and not line.lstrip().startswith((">", "·", "|"))
            ).strip()
            error = (completed.stderr or "").strip()
        except subprocess.TimeoutExpired:
            output, error = "", f"超过 {args.timeout} 秒未返回"
        except OSError as exc:
            output, error = "", f"无法启动客户端：{exc}"

        seconds = round(time.time() - started, 1)
        if not output and error:
            output = error
        reads_image = any(word in output for word in EXPECTED)
        results.append(
            {
                "model": model,
                "seconds": seconds,
                "reads_image": reads_image,
                "output": output[:300],
            }
        )
        print(f"[{index}/{len(models)}] {'✔ 能看图' if reads_image else '✘'} {model}（{seconds}s）")
        print(f"        {output[:160] or '（无输出）'}")

    output_path = Path(args.out)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps({"image": str(image), "results": results}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    usable = [item for item in results if item["reads_image"]]
    print(f"\n能读图的免费模型（{len(usable)}/{len(results)}）：")
    for item in sorted(usable, key=lambda row: row["seconds"]):
        print(f"  {item['model']}（{item['seconds']}s）")
    print(f"\n明细已写入 {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
