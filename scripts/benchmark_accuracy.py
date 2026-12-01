"""准确率基准测试：用人工核验当真值，量化对比不同识别档位。

用法：
    python scripts/benchmark_accuracy.py --tier fast        # 跑全部 89 张
    python scripts/benchmark_accuracy.py --tier balanced --challenge  # 只跑挑战集
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from openpyxl import load_workbook  # noqa: E402

from vision.engine import TIERS, recognize, to_model_map  # noqa: E402
from vision.photos import (  # noqa: E402
    ENVIRONMENT_ALIASES,
    merge_environment,
    strip_background_clauses,
)

PHOTO_DIR = Path(r"C:\Users\lenovo\pv-underwriting-agent\test picture")
TRUTH_XLSX = Path(
    r"C:\Users\lenovo\Documents\WeChat Files\wxid_jba32db7wh4422"
    r"\FileStorage\File\2026-09\分类结果-89张.xlsx"
)
OUTPUT = ROOT / "tmp" / "benchmark"

REJECT = {"涉水", "农田", "林业", "畜牧", "渔业", "滩涂", "山地", "沙漠化"}
NON_ENV = {"未看见光伏组件", "无围栏保护"}

# 挑战集：上一轮 4 张误报 + 8 张曾漏检 + 若干干净样本
CHALLENGE = [
    "4.jpg", "61.jpg", "62.jpg", "63.jpg", "70.jpg", "71.jpg", "73.jpg", "76.jpg",
    "23.jpg", "80.jpg", "81.jpg", "82.jpg",
    "1.jpg", "10.jpg", "18.jpg", "29.jpg", "35.jpg", "44.jpg", "55.jpg", "78.jpg",
    "5.jpg", "13.jpg", "67.jpg", "77.jpg",
]

PROMPT = """你是光伏电站照片分类助手。请观察这张照片，只输出 JSON，不要输出任何解释文字。

{
  "scene_type": "",
  "legible": true,
  "confidence": 0.0,
  "summary": "",
  "environment_labels": [],
  "installation_type": "",
  "array_obstruction": "none",
  "passage_blocked": false
}

要求：
- scene_type 只能从 ["电站全景照","屋顶连接处","女儿墙","屋顶下车间","电气与防雷","逆变器铭牌","汇流箱","监控区域","其他"] 里选。
- environment_labels 只能从 ["涉水","农田","林业","畜牧","渔业","滩涂","山地","沙漠化"] 里选，没有就留空数组。
- environment_labels 的判定口径（非常重要）：它判断的是"这座电站坐落在什么地貌上"，
  不是"画面背景里出现了什么"。厂房、园区、道路、停车场、屋顶、绿化带、零星的树木、
  远处的山影、屋顶上的水渍或湿滑地面，一律不计入任何标签；不确定就留空。
  屋顶光伏与厂区光伏绝大多数情况下应该是空数组，这是正常的，不要勉强归类。
- 但如果是地面电站（支架直接立在地面、水面、滩涂上），必须准确标出所在地貌。
- installation_type 从 ["彩钢瓦屋顶","平屋顶","瓦片屋顶","车棚顶","地面","其他"] 里选。
- array_obstruction 填 none / minor / severe；passage_blocked 填 true/false。
- summary 用一句话说明照片里是什么（15 字以内）。
- confidence 填真实把握（0~1），不要保留模板里的 0.0。"""


def split_labels(text) -> set[str]:
    if not text:
        return set()
    return {part.strip() for part in str(text).split("、") if part.strip()}


def load_truth() -> dict[str, set[str]]:
    sheet = load_workbook(TRUTH_XLSX)["逐张明细"]
    truth: dict[str, set[str]] = {}
    for row in sheet.iter_rows(min_row=2, values_only=True):
        values = list(row) + [None] * 12
        truth[values[0]] = split_labels(values[10]) - NON_ENV
    return truth


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    parser = argparse.ArgumentParser(description="识别准确率基准测试")
    parser.add_argument("--tier", default="balanced", choices=sorted(TIERS))
    parser.add_argument("--challenge", action="store_true", help="只跑挑战集")
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--photos", help="只跑指定的照片，逗号分隔，如 80.jpg,81.jpg")
    args = parser.parse_args()

    truth = load_truth()
    names = CHALLENGE if args.challenge else sorted(truth)
    if args.photos:
        names = [item.strip() for item in args.photos.split(",") if item.strip()]
    if args.limit:
        names = names[: args.limit]

    spec = TIERS[args.tier]
    print(f"档位：{spec.label}（{spec.description}）")
    print(f"模型：{spec.models}　采样：{spec.samples} 次")
    print(f"待测：{len(names)} 张\n")

    OUTPUT.mkdir(parents=True, exist_ok=True)
    system: dict[str, set[str]] = {}
    details: dict[str, dict] = {}

    for index, name in enumerate(names, start=1):
        path = PHOTO_DIR / name
        if not path.exists():
            print(f"[{index}/{len(names)}] {name} 不存在，跳过")
            continue
        result = recognize(
            path, PROMPT, tier=args.tier, use_cache=not args.no_cache
        )
        if not result.parsed:
            print(f"[{index}/{len(names)}] {name} 识别失败：{result.errors}")
            continue

        model_map = to_model_map(result.samples)
        environment = merge_environment([(path, model_map)])
        labels = set(environment) & REJECT
        system[name] = labels
        details[name] = {
            "tier": args.tier,
            "from_cache": result.from_cache,
            "latency": result.latency_seconds,
            "labels": sorted(labels),
            "votes": {k: v for k, v in environment.items()},
            "raw": result.samples,
        }
        flag = "缓存" if result.from_cache else f"{result.latency_seconds}s"
        print(
            f"[{index}/{len(names)}] {name:8} 系统={'、'.join(sorted(labels)) or '无':12} "
            f"人工={'、'.join(sorted(truth.get(name, set()))) or '无':12} ({flag})"
        )

    scored = [n for n in system if system[n] or truth.get(n)]
    missed = [n for n in scored if truth.get(n) and not system[n]]
    false_positive = [n for n in scored if system[n] and not truth.get(n)]

    print("\n===== 结果 =====")
    print(f"参与评分：{len(scored)} 张")
    print(f"漏检：{len(missed)} 张 {missed}")
    print(f"误报：{len(false_positive)} 张 {false_positive}")
    if scored:
        print(f"召回率：{(len(scored) - len(missed)) / len(scored):.1%}")
        print(f"精确率：{(len(scored) - len(false_positive)) / len(scored):.1%}")

    (OUTPUT / f"result-{args.tier}{'-challenge' if args.challenge else ''}.json").write_text(
        json.dumps(details, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\n明细已写入 {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
