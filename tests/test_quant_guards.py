"""量化口径守卫：支架缺陷升档、抗冰雹未核实提示、型号未收录不猜数值。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.quant import (  # noqa: E402
    ComponentSpec,
    assess,
    load_components,
    load_regions,
    normalize_model,
)

FIXTURES = ROOT / "tests" / "fixtures"


def _fixture_libraries() -> tuple[dict, dict]:
    components = load_components(FIXTURES / "组件抗灾参数库.测试.csv")
    regions = load_regions(FIXTURES / "地区气象数据.测试.csv")
    return components, regions


def test_defect_mounting_bumps_risk_level() -> None:
    components, regions = _fixture_libraries()
    result = assess(
        "TEST-MODEL-580",
        "山东省",
        "烟台市",
        components=components,
        regions=regions,
        mounting="defect",
    )
    assert result["status"] == "ok"
    assert result["detail"]["安装缺陷升档"] is True
    assert result["risk_level"] in ("中高", "高")
    assert "安装缺陷修正" in result["evidence"]["note"]


def test_unverified_hail_with_local_hail_records_gives_attention() -> None:
    regions = load_regions(FIXTURES / "地区气象数据.测试.csv")
    components = {
        normalize_model("TEST-NOHAIL-600"): ComponentSpec(
            model="TEST-NOHAIL-600",
            vendor="测试厂商",
            power_w="600W",
            hail_mm=None,
            wind_pa=2400.0,
            snow_pa=5400.0,
            source="测试占位值",
        )
    }
    result = assess(
        "TEST-NOHAIL-600",
        "山东省",
        "烟台市",
        components=components,
        regions=regions,
        mounting="ok",
    )
    assert result["status"] == "ok"
    assert "attention" in result["signals"]
    assert "抗冰雹能力未经公开数据表核实" in result["evidence"]["note"]


def test_unknown_model_does_not_guess_values() -> None:
    components, regions = _fixture_libraries()
    result = assess(
        "NO-SUCH-MODEL-999",
        "山东省",
        "烟台市",
        components=components,
        regions=regions,
    )
    assert result["status"] == "unknown_model"
    assert result["grade"] is None
    assert result["risk_level"] is None
