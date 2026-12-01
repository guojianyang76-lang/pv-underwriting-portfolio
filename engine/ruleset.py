"""加载并校验核保规则表（YAML）。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

DEFAULT_RULESET_PATH = (
    Path(__file__).resolve().parents[1] / "docs" / "OPEN-AI-01" / "rules.v0.yaml"
)


class RulesetError(Exception):
    """规则表格式错误。"""


@dataclass(frozen=True)
class Check:
    id: str
    name: str
    spec: dict[str, Any]

    @property
    def phase(self) -> int:
        return int(self.spec.get("phase", 1) or 1)

    @property
    def decision_keys(self) -> dict[str, str]:
        """返回 {on_xxx 里的信号名: 结论} 映射。"""
        out = {}
        for key, value in self.spec.items():
            if key.startswith("on_") and isinstance(value, str):
                out[key[3:]] = value
        return out


@dataclass(frozen=True)
class Material:
    id: str
    name: str
    required: bool
    min_count: int
    checks: tuple[Check, ...]
    capture: str = ""


@dataclass(frozen=True)
class Ruleset:
    raw: dict[str, Any]
    policies: dict[str, Any]
    materials: tuple[Material, ...]
    low_confidence_threshold: float

    @classmethod
    def load(cls, path: Path | str | None = None) -> "Ruleset":
        target = Path(path) if path else DEFAULT_RULESET_PATH
        if not target.exists():
            raise RulesetError(f"规则表不存在：{target}")

        raw = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
        materials: list[Material] = []
        seen: set[str] = set()

        for item in raw.get("materials") or []:
            checks: list[Check] = []
            for spec in item.get("checks") or []:
                check_id = spec.get("id")
                if not check_id:
                    raise RulesetError(f"材料 {item.get('id')} 下的检查项缺少 id")
                if check_id in seen:
                    raise RulesetError(f"检查项 id 重复：{check_id}")
                seen.add(check_id)
                checks.append(
                    Check(id=check_id, name=spec.get("name", check_id), spec=spec)
                )
            materials.append(
                Material(
                    id=item.get("id", ""),
                    name=item.get("name", ""),
                    required=bool(item.get("required", False)),
                    min_count=int(item.get("min_count", 0) or 0),
                    checks=tuple(checks),
                    capture=item.get("capture", ""),
                )
            )

        if not materials:
            raise RulesetError("规则表里没有任何材料定义")

        confidence_cfg = (raw.get("global_policies") or {}).get("confidence") or {}
        threshold = float(confidence_cfg.get("low_threshold", 0.6))

        return cls(
            raw=raw,
            policies=raw.get("global_policies") or {},
            materials=tuple(materials),
            low_confidence_threshold=threshold,
        )

    def material(self, material_id: str) -> Material | None:
        for item in self.materials:
            if item.id == material_id:
                return item
        return None

    def check(self, check_id: str) -> Check | None:
        """按检查项编号取规则定义（结论优先级跳过需要跨材料查规则）。"""
        for material in self.materials:
            for item in material.checks:
                if item.id == check_id:
                    return item
        return None
