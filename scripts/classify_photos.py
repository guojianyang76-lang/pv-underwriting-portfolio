"""批量分类光伏照片：给每张照片打标签并汇总，结果写入 CSV 与 JSON。

用法：
    python scripts/classify_photos.py "<照片目录>" [--provider glm] [--limit 5]
产物：<照片目录>/分类结果.csv 与 分类结果.json
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from vision.photos import (  # noqa: E402
    ENVIRONMENT_LABELS,
    labels_without_text_support,
    merge_environment,
)
from vision.vlm import VisionError, available_providers, load_env, vision_json  # noqa: E402

SCENE_TYPES = (
    "电站全景照",
    "屋顶连接处",
    "女儿墙",
    "屋顶下车间",
    "电气与防雷",
    "逆变器铭牌",
    "汇流箱",
    "监控区域",
    "其他",
)

CLASSIFY_PROMPT = """你是光伏电站照片分类助手。请观察这张照片，只输出 JSON，不要输出任何解释文字。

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
- installation_type 从 ["彩钢瓦屋顶","平屋顶","瓦片屋顶","车棚顶","地面","其他"] 里选，看不出来填空字符串。
- array_obstruction 填 none / minor / severe。
- summary 用一句话说明照片里是什么（15 字以内）。
- confidence 填你对本次判断的把握，0 到 1 之间的小数，不要保留模板里的 0.0。
- 只描述你确实看到的内容。

environment_labels 的判定口径（非常重要）：
- 它判断的是"这座电站坐落在什么地貌上"，不是"画面背景里出现了什么"。
- 厂房、园区、道路、停车场、屋顶、绿化带、零星的树木、远处的山影、屋顶上的水渍或湿滑地面，
  一律不计入任何标签。
- 只有当你确信整个电站位于这类地貌之中时才勾选；不确定就留空。
- 屋顶光伏、厂区光伏绝大多数情况下应该是空数组，这是正常的，不要勉强归类。"""


def find_latest_result(out_dir: Path) -> Path | None:
    """找出目录里最近一次的分类结果（用于增量续跑）。"""
    candidates = sorted(
        out_dir.glob("分类结果*.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    return candidates[0] if candidates else None


def cleanup_previous_results(out_dir: Path, keep: set[str]) -> list[str]:
    """删掉上一次的结果文件，只保留本次生成的。"""
    removed: list[str] = []
    for path in sorted(out_dir.glob("分类结果*")):
        if path.name in keep or path.suffix.lower() not in {".csv", ".json", ".xlsx"}:
            continue
        try:
            path.unlink()
            removed.append(path.name)
        except OSError as error:
            print(f"提示：{path.name} 删除失败（可能正被打开）：{error}")
    return removed


def summarize(
    image_name: str, per_model: dict[str, dict], errors: dict[str, str], size: int
) -> dict:
    """把（可能是缓存的）模型输出汇总成一条结果记录。

    与模型调用解耦，因此规则调整后可以只重算、不必重新调用模型。
    """
    # 复用生产通道的三层判断逻辑，保证分类工具与核保流程口径完全一致
    per_image = [(Path(image_name), per_model)]
    environment = merge_environment(per_image)
    dropped = labels_without_text_support(per_image)

    confidences = [
        float(data["confidence"])
        for data in per_model.values()
        if isinstance(data.get("confidence"), (int, float))
    ]

    scene_votes = [
        str(data.get("scene_type") or "")
        for data in per_model.values()
        if data.get("scene_type")
    ]
    scene = Counter(scene_votes).most_common(1)[0][0] if scene_votes else ""
    scene_agreement = len(set(scene_votes)) <= 1

    installation_votes = [
        str(data.get("installation_type") or "")
        for data in per_model.values()
        if data.get("installation_type")
    ]
    installation = (
        Counter(installation_votes).most_common(1)[0][0] if installation_votes else ""
    )

    obstruction_rank = {"none": 0, "minor": 1, "severe": 2}
    obstruction = "none"
    for data in per_model.values():
        level = str(data.get("array_obstruction") or "none").lower()
        if obstruction_rank.get(level, 0) > obstruction_rank.get(obstruction, 0):
            obstruction = level

    passed = any(bool(data.get("passage_blocked")) for data in per_model.values())
    summary = next(
        (str(data.get("summary")) for data in per_model.values() if data.get("summary")),
        "",
    )

    return {
        "file": image_name,
        "size": size,
        "scene_type": scene,
        "scene_agreement": scene_agreement,
        "installation_type": installation,
        "environment": "、".join(environment) if environment else "",
        "reject_environment": "、".join(
            label for label in environment if label in ENVIRONMENT_LABELS
        ),
        "obstruction": obstruction,
        "passage_blocked": passed,
        "confidence": round(min(confidences), 3) if confidences else 0.0,
        "summary": summary,
        "providers": list(per_model),
        "errors": errors,
        "labels_without_text_support": dropped,
        "raw": per_model,
    }


def classify_one(
    image_path: Path, providers: list[str], config: dict[str, str]
) -> dict:
    """识别一张照片：调用模型，再汇总成结果记录。"""
    per_model: dict[str, dict] = {}
    errors: dict[str, str] = {}

    with ThreadPoolExecutor(max_workers=max(1, len(providers))) as pool:
        futures = {
            pool.submit(vision_json, name, image_path, CLASSIFY_PROMPT, config=config): name
            for name in providers
        }
        for future in as_completed(futures):
            name = futures[future]
            try:
                data, _ = future.result()
            except VisionError as error:
                errors[name] = str(error)
                continue
            per_model[name] = data

    return summarize(image_path.name, per_model, errors, image_path.stat().st_size)


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    parser = argparse.ArgumentParser(description="批量分类光伏照片")
    parser.add_argument("folder", help="照片目录")
    parser.add_argument(
        "--provider",
        action="append",
        help="指定模型（可重复），默认用配置里全部可用模型",
    )
    parser.add_argument("--limit", type=int, help="只处理前 N 张（先试跑用）")
    parser.add_argument("--workers", type=int, default=6, help="并发处理的照片数")
    parser.add_argument(
        "--out-dir",
        help="结果输出目录，默认与照片目录相同（建议统一放到一个结果目录里）",
    )
    parser.add_argument(
        "--keep-history",
        action="store_true",
        help="保留历史结果文件（默认只保留最新一份，旧的自动删除）",
    )
    parser.add_argument(
        "--recompute",
        action="store_true",
        help="只用上次缓存的模型输出重新汇总（规则调整后用，不重新调用模型）",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="复用上次结果里文件未变动的照片，只跑新增或修改过的（省时省钱）",
    )
    args = parser.parse_args()

    folder = Path(args.folder)
    if not folder.is_dir():
        print(f"目录不存在：{folder}")
        return 1

    images = sorted(
        (
            path
            for path in folder.iterdir()
            if path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
        ),
        key=lambda path: (len(path.stem), path.stem),
    )
    if args.limit:
        images = images[: args.limit]
    if not images:
        print("目录里没有图片")
        return 1

    config = load_env()
    providers = args.provider or available_providers(config)
    if not providers:
        print("没有可用的模型密钥")
        return 1

    out_dir = Path(args.out_dir) if args.out_dir else folder
    out_dir.mkdir(parents=True, exist_ok=True)

    cached: dict[str, dict] = {}
    latest = find_latest_result(out_dir)
    if args.resume and latest:
        try:
            previous = json.loads(latest.read_text(encoding="utf-8"))
            for item in previous.get("results", []):
                cached[str(item.get("file"))] = item
            print(f"读取上次结果：{latest.name}")
        except (OSError, ValueError):
            cached = {}

    todo: list[Path] = []
    results: list[dict] = []
    if args.recompute:
        if not cached:
            print("没有可复用的结果，无法重算；请先正常跑一次。")
            return 1
        for path in images:
            hit = cached.get(path.name)
            if not hit or not hit.get("raw"):
                print(f"跳过（无缓存输出）：{path.name}")
                continue
            results.append(
                summarize(
                    path.name,
                    hit["raw"],
                    hit.get("errors") or {},
                    path.stat().st_size,
                )
            )
        print(f"用缓存输出重算 {len(results)} 张，未调用模型")
    else:
        for path in images:
            hit = cached.get(path.name)
            if hit and hit.get("size") == path.stat().st_size:
                results.append(hit)
            else:
                todo.append(path)

    if cached:
        print(
            f"复用上次结果 {len(results)} 张，需重新识别 {len(todo)} 张"
        )
    print(f"待分类 {len(todo)} 张，使用模型：{'、'.join(providers)}")

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {
            pool.submit(classify_one, path, providers, config): path for path in todo
        }
        for index, future in enumerate(as_completed(futures), start=1):
            path = futures[future]
            try:
                result = future.result()
            except Exception as error:  # noqa: BLE001
                print(f"[{index}/{len(todo)}] {path.name} 失败：{error}")
                continue
            results.append(result)
            print(
                f"[{index}/{len(todo)}] {path.name} -> {result['scene_type']}"
                f" | 环境: {result['environment'] or '无'}"
                f" | 置信度 {result['confidence']}"
            )

    results.sort(key=lambda item: (len(item["file"]), item["file"]))

    # 文件名带照片总数，便于一眼看出对应哪一批
    stem = f"分类结果-{len(results)}张"
    csv_path = out_dir / f"{stem}.csv"
    json_path = out_dir / f"{stem}.json"
    xlsx_path = out_dir / f"{stem}.xlsx"

    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "file",
                "scene_type",
                "installation_type",
                "environment",
                "obstruction",
                "passage_blocked",
                "confidence",
                "scene_agreement",
                "summary",
            ],
        )
        writer.writeheader()
        for item in results:
            writer.writerow({key: item.get(key, "") for key in writer.fieldnames})

    json_path.write_text(
        json.dumps({"results": results}, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 同步导出 Excel（汇总页 + 明细页）
    try:
        from export_classification_xlsx import build_detail, build_summary
        from openpyxl import Workbook

        workbook = Workbook()
        build_summary(workbook.active, results)
        build_detail(workbook.create_sheet(), results)
        workbook.save(xlsx_path)
        excel_note = str(xlsx_path)
    except Exception as error:  # noqa: BLE001
        excel_note = f"导出失败（可单独运行 export_classification_xlsx.py）：{error}"

    print()
    print("=== 场景类型分布 ===")
    for name, count in Counter(item["scene_type"] for item in results).most_common():
        print(f"  {name or '未识别'}: {count} 张")

    print()
    print("=== 风险环境分布 ===")
    environment_counter = Counter(
        label
        for item in results
        for label in (item["environment"].split("、") if item["environment"] else [])
    )
    if environment_counter:
        for name, count in environment_counter.most_common():
            print(f"  {name}: {count} 张")
    else:
        print("  未检出风险环境")

    risky = [item for item in results if item["reject_environment"]]
    print()
    print(f"=== 可能触发拒保的照片（{len(risky)} 张）===")
    for item in risky:
        print(f"  {item['file']}：{item['reject_environment']}（{item['summary']}）")

    disagreement = [item for item in results if not item["scene_agreement"]]
    if disagreement:
        print()
        print(f"=== 两个模型判断不一致的照片（{len(disagreement)} 张，建议人工复核）===")
        for item in disagreement:
            print(f"  {item['file']}：{item['summary']}")

    print()
    if not args.keep_history:
        keep = {csv_path.name, json_path.name, xlsx_path.name}
        removed = cleanup_previous_results(out_dir, keep)
        if removed:
            print()
            print(f"已删除上一次的结果：{'、'.join(removed)}")

    print()
    print(f"结果已写入：{csv_path}")
    print(f"结果已写入：{json_path}")
    print(f"结果已写入：{excel_note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
