"""光伏财产险智能核保规则引擎。

输入：材料包识别结果（JSON）
输出：逐项材料审核结论 + 综合核保意见 + 结构化报告

规则全部来自 docs/OPEN-AI-01/rules.v0.yaml，业务改规则不需要改代码。
"""

from .evaluator import CaseResult, CheckResult, MaterialResult, evaluate_case
from .quant import assess, as_check_observation, load_components, load_regions
from .report import to_dict, to_markdown
from .ruleset import Ruleset, RulesetError

__all__ = [
    "Ruleset",
    "RulesetError",
    "evaluate_case",
    "CaseResult",
    "MaterialResult",
    "CheckResult",
    "to_dict",
    "to_markdown",
    "assess",
    "as_check_observation",
    "load_components",
    "load_regions",
]
