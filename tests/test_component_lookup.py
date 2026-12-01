"""组件参数查询链路自测：只测确定性部分（正则抽取、型号归一、索引匹配），不联网。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.component_lookup import (  # noqa: E402
    _raw_key,
    _strip_power_suffix,
    classify_model,
    extract_mechanical_loads,
    search_panel_index,
)


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    failures = 0

    def check(name: str, actual, expected) -> None:
        nonlocal failures
        ok = actual == expected
        if not ok:
            failures += 1
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {actual!r}")

    # ---- 型号主干：去掉功率后缀，但不能把有含义的段删掉 ----
    check("主干 JAM72D42-630W", _strip_power_suffix("JAM72D42-630W"), "JAM72D42")
    check("主干 LR5-72HTH-580M", _strip_power_suffix("LR5-72HTH-580M"), "LR5-72HTH")
    check("主干 JAM66D45-615-640/LB", _strip_power_suffix("JAM66D45-615-640/LB"), "JAM66D45")
    check("主干 JAM72D42-715/MB", _strip_power_suffix("JAM72D42-715/MB"), "JAM72D42")
    check("主干 RS8I570M-DG", _strip_power_suffix("RS8I570M-DG"), "RS8I570M")
    check("主干不会删空", _strip_power_suffix("630W"), "630W")
    check("空值返回空", _strip_power_suffix(""), "")

    check("归一化只留字母数字", _raw_key("JAM72D42-630W/LB"), "JAM72D42630WLB")

    # ---- 机械载荷抽取：公开页面上见过的几种写法都要认 ----
    check(
        "英文括号写法",
        extract_mechanical_loads(
            "Certified to withstand: wind load (2400 Pascal) and snow load (5400 Pascal)."
        ),
        {"wind_pa": 2400.0, "snow_pa": 5400.0, "hail_mm": None,
         "quote": "wind load (2400 Pa；snow load (5400 Pa"},
    )
    check(
        "Wind/Snow 组合写法",
        extract_mechanical_loads("Wind/Snow Load 2400Pa/5400Pa"),
        {"wind_pa": 2400.0, "snow_pa": 5400.0, "hail_mm": None,
         "quote": "Wind/Snow Load 2400Pa/5400"},
    )
    check(
        "& 连接写法",
        extract_mechanical_loads("2400Pa wind load & 5400Pa snow load"),
        {"wind_pa": 2400.0, "snow_pa": 5400.0, "hail_mm": None,
         "quote": "2400Pa wind load & 5400Pa snow"},
    )
    loads = extract_mechanical_loads("最大雪荷载 5.4 kPa，抗风压 2.4kN/m2")
    check("中文 + kPa 换算成 Pa：风压", loads["wind_pa"], 2400.0)
    check("中文 + kPa 换算成 Pa：雪压", loads["snow_pa"], 5400.0)
    check(
        "抗冰雹直径",
        extract_mechanical_loads("抗冰雹等级 35mm")["hail_mm"],
        35.0,
    )
    check(
        "没有参数时返回空值而不是猜",
        extract_mechanical_loads("这是一段没有载荷参数的说明")["wind_pa"],
        None,
    )

    # ---- 型号分类：逆变器不能拿去查组件参数 ----
    check("组件型号判定", classify_model("JAM72D42-630W"), "module")
    check("逆变器型号判定", classify_model("SUN2000-110KTL-M2"), "inverter")
    check("品牌名判定为逆变器", classify_model("SUNGROW"), "inverter")
    check("空值判定", classify_model(""), "unknown")

    # ---- 本地索引匹配：exact 优先，其次 family，且不能乱命中 ----
    index = {
        "entries": [
            {"model": "RS8I-M-DG 565-590W", "core": "RS8I-M-DG", "url": "/a"},
            {"model": "JA Solar DeepBlue 4.0 Pro JAM66D45-615-640/LB",
             "core": "JAM66D45-615-640", "url": "/b"},
            {"model": "【Hi-MO X10】Bifacial 640-665M LR7-72HVD",
             "core": "LR7-72HVD", "url": "/c"},
        ]
    }
    check(
        "同型号精确命中",
        [item["match_level"] for item in search_panel_index("RS8I-M-DG-565-590W", index)],
        ["exact"],
    )
    check(
        "同系列命中",
        [item["url"] for item in search_panel_index("JAM66D45-615-640/LB", index)],
        ["/b"],
    )
    check(
        "标题里夹着型号也能命中",
        [item["url"] for item in search_panel_index("LR7-72HVD-640M", index)],
        ["/c"],
    )
    check("完全无关的型号不乱命中", search_panel_index("TSM-NEG21C.20Q", index), [])
    check("太短的型号不做包含匹配", search_panel_index("LR5", index), [])
    check("空索引返回空", search_panel_index("JAM72D42-630W", {"entries": []}), [])

    print()
    if failures:
        print(f"{failures} 项未通过")
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
