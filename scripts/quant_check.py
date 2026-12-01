"""数据自检工具：检查组件参数库与气象数据能否被系统正确读取。

用法：python scripts/quant_check.py [型号] [省份] [城市]
默认用官方命题要求的例子：JAM66D42-715/MB 装在山东省烟台市
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.quant import (  # noqa: E402
    COMPONENT_FILE_CANDIDATES,
    REGION_FILE_CANDIDATES,
    assess,
    load_components,
    load_regions,
)

DEFAULT_MODEL = "JAM66D42-715/MB"
DEFAULT_REGION = ("山东省", "烟台市")


def _report_file(label: str, candidates) -> bool:
    for path in candidates:
        if path.exists():
            print(f"[就绪] {label}：{path.name}")
            return True
    names = " 或 ".join(path.name for path in candidates)
    print(f"[缺失] {label}：在 data/ 下没找到 {names}")
    return False


def _warn_incomplete(rows, label: str) -> None:
    if not rows:
        return
    missing_source = sum(1 for row in rows if not getattr(row, "source", ""))
    if missing_source:
        print(f"  · {label} 有 {missing_source} 条没有填来源，请补上")


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    print("=== 数据文件检查 ===")
    has_components = _report_file("组件抗灾参数库", COMPONENT_FILE_CANDIDATES)
    has_regions = _report_file("地区气象数据", REGION_FILE_CANDIDATES)

    if not has_components or not has_regions:
        print()
        print("数据还没准备好。请按 data/README.md 的表头格式采集，")
        print("文件名必须是 data/组件抗灾参数库.xlsx 与 data/地区气象数据.xlsx（或 .csv）。")
        return 1

    print()
    print("=== 数据内容检查 ===")
    components = load_components()
    regions = load_regions()
    print(f"  · 组件型号：{len(components)} 个")
    print(f"  · 覆盖省份：{len({item.province for item in regions.values()})} 个")
    _warn_incomplete(components.values(), "组件参数库")
    _warn_incomplete(regions.values(), "地区气象数据")

    incomplete = [
        spec.model
        for spec in components.values()
        if spec.hail_mm is None or spec.wind_pa is None or spec.snow_pa is None
    ]
    if incomplete:
        preview = "、".join(incomplete[:5])
        print(f"  · 有 {len(incomplete)} 个型号三项参数不齐（例：{preview}）")

    model = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_MODEL
    province = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_REGION[0]
    city = sys.argv[3] if len(sys.argv) > 3 else DEFAULT_REGION[1]

    print()
    print(f"=== 样例测算：{model} 装在 {province}{city} ===")
    result = assess(model, province, city, components, regions)

    if result["status"] != "ok":
        print(f"  状态：{result['status']}")
        print(f"  说明：{result['evidence'].get('note')}")
        print()
        print("  这不是程序出错，而是数据或型号还没覆盖到——请补数据，不要改程序。")
        return 0

    detail = result["detail"]
    print(f"  抗击能力等级：{result['grade']}　预期出险风险等级：{result['risk_level']}")
    print(f"  瓶颈环节：{detail['瓶颈环节']}（比值 {detail['min_ratio']}）")
    print("  逐项对比：")
    for name, item in detail["comparisons"].items():
        ratio = item["比值"]
        ratio_text = f"{ratio:.2f}" if isinstance(ratio, (int, float)) else "缺数据"
        print(
            f"    - {name}：组件 {item['组件能力']}{item['单位']}"
            f" / 当地需求 {item['当地需求']}{item['单位']}　比值 {ratio_text}"
        )
    signals = result["signals"] or ["无"]
    print(f"  核保动作信号：{'、'.join(signals)}")
    print()
    print("  对照 data/README.md 的判定表看是否合理；不合理说明数据有问题。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
