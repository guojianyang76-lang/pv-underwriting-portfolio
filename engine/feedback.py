"""人工反馈校准库：把业务复核人 / 核保人的纠正沉淀成数据，供下一次材料输入自动套用。

为什么要数据化而不是只改代码：模型会有系统性误报（车棚顶判成山地、小水坑判成涉水）。
如果每次反馈都只改代码，下次换一批照片还会踩同样的坑；沉淀成规则后，
核保人每次复核的纠正都能追加进来，识别与判定在下一次输入时自动优化。
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
FEEDBACK_PATH = ROOT / "data" / "feedback.json"

_DEFAULT_LARGE_WATER_HINTS: tuple[str, ...] = (
    "江河",
    "河流",
    "河道",
    "江面",
    "河面",
    "湖泊",
    "湖面",
    "湖边",
    "湖中",
    "海面",
    "海上",
    "海边",
    "海域",
    "沿海",
    "水域",
    "水库",
    "水上",
    "水中",
    "漂浮",
    "鱼塘",
    "池塘",
    "水塘",
    "虾塘",
    "蟹塘",
    "养殖塘",
    "滩头",
)


def load() -> dict[str, Any]:
    try:
        return json.loads(FEEDBACK_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - 文件缺失或损坏时退回空规则
        return {}


def large_water_hints() -> tuple[str, ...]:
    for rule in load().get("environment_rules") or []:
        if rule.get("action") == "require_large_water":
            hints = rule.get("hints") or []
            return tuple(str(item) for item in hints)
    return _DEFAULT_LARGE_WATER_HINTS


def conflict_requires_agreement() -> bool:
    for rule in load().get("environment_rules") or []:
        if rule.get("action") == "conflict_requires_agreement":
            return True
    return False


def active_notes() -> list[str]:
    notes: list[str] = []
    for rule in load().get("environment_rules") or []:
        reason = str(rule.get("reason") or "").strip()
        if reason:
            notes.append(reason)
    return notes


def record(
    case: str,
    category: str,
    note: str,
    ai_decision: str = "",
    human_decision: str = "",
    risk_points: list[str] | None = None,
) -> dict[str, Any]:
    """追加一条人工反馈（供核保人复核纠正后调用）。"""
    data = load()
    entry: dict[str, Any] = {
        "case": str(case or ""),
        "category": str(category or "人工复核"),
        "note": str(note or "").strip(),
        "recorded_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    if ai_decision:
        entry["ai_decision"] = str(ai_decision)
    if human_decision:
        entry["human_decision"] = str(human_decision)
    if risk_points:
        entry["risk_points"] = [str(item) for item in risk_points if item]
    history = data.setdefault("history", [])
    if not isinstance(history, list):
        history = []
    history.append(entry)
    data["history"] = history[-500:]
    FEEDBACK_PATH.parent.mkdir(parents=True, exist_ok=True)
    FEEDBACK_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return entry


def override_threshold() -> int:
    """同一个检查项被核保人以更宽松结论推翻多少次后，自动降级为提示。"""
    value = load().get("override_threshold")
    return int(value) if isinstance(value, int) and value > 0 else 2


def lenient_override_counts() -> dict[str, int]:
    """统计"被核保人更宽松推翻"的检查项：check_id -> 推翻次数。

    只有 AI 给出硬性风险（拒保 / 预警 / 加费）、核保人却选了更宽松的结论时才算一次
    "宽松推翻"，并把当时驱动该结论的风险点都记到对应 check_id 头上。
    """
    hard = ("拒保", "预警", "加费", "附加条件")
    counts: dict[str, int] = {}
    seen_cases: dict[str, set[str]] = {}
    for entry in load().get("history") or []:
        ai = str(entry.get("ai_decision") or "")
        human = str(entry.get("human_decision") or "")
        if not ai or not human:
            continue
        if not any(word in ai for word in hard):
            continue
        if any(word in human for word in hard):
            continue
        case = str(entry.get("case") or "").strip()
        # 同一条复核记录里同一个检查项可能被重复写入；同一个案件重复复核也只算一次。
        # 否则一条“示例企业B”记录会把 M1-1 直接凑到阈值 2，导致所有案件都被降级。
        for check_id in dict.fromkeys(entry.get("risk_points") or []):
            key = str(check_id)
            if not key:
                continue
            if case:
                seen = seen_cases.setdefault(key, set())
                if case in seen:
                    continue
                seen.add(case)
            counts[key] = counts.get(key, 0) + 1
    return counts
