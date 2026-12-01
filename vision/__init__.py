"""视觉识别通道：把照片和证件变成规则引擎能消费的结构化观测结果。"""

from .certificate import extract_certificate, find_reject_keywords
from .vlm import PROVIDERS, available_providers, vision_json

__all__ = [
    "PROVIDERS",
    "available_providers",
    "vision_json",
    "extract_certificate",
    "find_reject_keywords",
]
