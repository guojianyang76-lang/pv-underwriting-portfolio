"""场景标签归位：枚举外的等价说法按关键词兜底，不把照片丢进无法归类。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from vision.photos import material_for_scene  # noqa: E402


def test_scene_mapping_exact_and_fallback() -> None:
    assert material_for_scene("电站全景照") == "M1"
    assert material_for_scene("电站长景照") == "M1"
    assert material_for_scene("屋顶连接处") == "M2"
    assert material_for_scene("车间内部") == "M4"
    assert material_for_scene("逆变器铭牌特写") == "M7"
    assert material_for_scene("监控摄像头画面") == "M8"
    assert material_for_scene("") is None
    assert material_for_scene("风景照片") is None
