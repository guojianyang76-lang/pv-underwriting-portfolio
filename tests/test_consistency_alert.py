"""材料一致性提醒：混投多家企业 / 多安装场景 / 投保单与照片不一致。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.pipeline import build_consistency_alert  # noqa: E402


def _photo_info(
    companies: list[str] | None = None,
    coords: list[str] | None = None,
    cross_check: list[dict] | None = None,
) -> dict:
    marks: list[dict] = []
    for name in companies or []:
        marks.append({"meaning": "company_name", "value": name})
    for coord in coords or []:
        marks.append({"meaning": "coordinates", "value": coord})
    return {"marks": marks, "cross_check": cross_check or []}


def _report_with_quotes(quotes: list[str]) -> dict:
    materials = []
    for quote in quotes:
        materials.append(
            {
                "material_id": "M1",
                "checks": [{"check_id": "M1-1", "evidence": {"quote": quote}}],
            }
        )
    return {"materials": materials}


def test_multiple_companies_raise_high_alert() -> None:
    info = _photo_info(companies=["甲公司", "乙公司"])
    alert = build_consistency_alert({"materials": []}, info)
    assert alert is not None
    assert alert["severity"] == "high"
    assert set(alert["companies"]) == {"甲公司", "乙公司"}
    assert any("2 家不同企业" in reason for reason in alert["reasons"])


def test_install_type_conflict_raises_medium_alert() -> None:
    report = _report_with_quotes(["安装类型：彩钢瓦屋顶", "安装类型：地面"])
    alert = build_consistency_alert(report, _photo_info())
    assert alert is not None
    assert alert["severity"] == "medium"
    assert any("多种安装场景" in reason for reason in alert["reasons"])


def test_cross_check_mismatch_raises_alert() -> None:
    info = _photo_info(
        cross_check=[
            {
                "field": "被保人名称",
                "applicant_value": "甲公司",
                "photo_value": "乙公司",
                "match": False,
            }
        ]
    )
    alert = build_consistency_alert({"materials": []}, info)
    assert alert is not None
    assert alert["severity"] == "medium"


def test_clean_case_returns_none() -> None:
    alert = build_consistency_alert({"materials": []}, _photo_info())
    assert alert is None
