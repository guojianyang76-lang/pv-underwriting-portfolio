"""把仓库里的脚本式自测收编成 pytest 用例，一条命令跑完整个回归。"""

from __future__ import annotations

import importlib

import pytest

SCRIPT_SUITES = (
    "tests.test_engine",
    "tests.test_quant",
    "tests.test_photos",
    "tests.test_lookup",
    "tests.test_component_lookup",
    "tests.test_certificate",
    "tests.test_photo_info",
    "tests.test_pdf_marks",
    "tests.test_vlm_wire",
)


@pytest.mark.parametrize("module_name", SCRIPT_SUITES)
def test_script_suite(module_name: str) -> None:
    module = importlib.import_module(module_name)
    result = module.main()
    assert result == 0, f"{module_name} 返回 {result}"
