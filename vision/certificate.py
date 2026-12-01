"""备案证识别通道（材料 M5）。

设计要点：模型只负责"抽取文字"，业务规则一律由代码执行。
原因：实测中 glm-4v-flash 能把"渔光互补"四个字原样读出来，
却在 reject_keywords_hit 里返回空数组——让模型自己执行规则会漏检，
而漏检拒保场景是命题的底线问题。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

from .vlm import (
    PREFERRED_PROVIDERS,
    PROVIDERS,
    VisionError,
    load_env,
    mark_channel_down,
    resolve_providers,
    vision_json,
)

CERT_PROMPT = """你是光伏财产险核保助手。请阅读这张备案证图片，只输出 JSON，不要输出任何解释文字。

JSON 结构：
{
  "doc_type": "备案证",
  "legible": true,
  "confidence": 0.0,
  "fields": {
    "project_name": "",
    "project_unit": "",
    "project_address": "",
    "capacity": ""
  },
  "reject_keywords_hit": [],
  "notes": ""
}

要求：
- 逐字抄录证件上的文字，不要改写、不要总结。
- reject_keywords_hit 只能从 ["集中式", "林光", "渔光", "滩涂"] 里选。
- confidence 是你对本次识别的把握，0 到 1 之间的小数。
- 如果图片模糊或不是备案证，legible 填 false，并在 notes 里说明。"""

# 禁投关键词（官方命题要求口径），代码做精确匹配，不依赖模型判断
REJECT_KEYWORDS: tuple[str, ...] = ("集中式", "林光", "渔光", "滩涂", "农光", "海上")

# 语义近似说法：字面不同但业务上等价，命中后仍要人工复核
KEYWORD_ALIASES: dict[str, tuple[str, ...]] = {
    "集中式": ("地面电站", "大型地面光伏", "集中式电站"),
    "林光": ("林光互补", "林地光伏", "林中光伏"),
    "渔光": ("渔光互补", "鱼塘光伏", "水产养殖光伏"),
    "滩涂": ("滩涂光伏", "滩地光伏"),
    "农光": ("农光互补", "农业光伏", "光伏农业"),
    "海上": ("海上光伏", "海面光伏", "海上电站"),
}


def _normalize(value: Any) -> str:
    return "".join(str(value or "").split())


def find_reject_keywords(texts: Iterable[str]) -> dict[str, Any]:
    """在文本里做确定性关键词匹配。

    返回 {"exact": [...], "alias": {标准词: [命中说法]}, "quote": "命中片段"}
    """
    merged = " ".join(_normalize(text) for text in texts if text)
    exact = [word for word in REJECT_KEYWORDS if word in merged]
    alias: dict[str, list[str]] = {}
    for canonical, variants in KEYWORD_ALIASES.items():
        if canonical in exact:
            continue
        hits = [variant for variant in variants if variant in merged]
        if hits:
            alias[canonical] = hits

    quotes = exact + [item for hits in alias.values() for item in hits]
    return {"exact": exact, "alias": alias, "quote": "、".join(quotes)}


def _field_text(result: dict[str, Any]) -> str:
    fields = result.get("fields") or {}
    if isinstance(fields, dict):
        return " ".join(str(value) for value in fields.values())
    return str(fields)


# 组织形式 / 修饰词：判断"同一集团"时先去掉，只比核心字号
COMPANY_NOISE: tuple[str, ...] = (
    "股份有限公司",
    "有限责任公司",
    "有限公司",
    "控股集团",
    "集团公司",
    "集团",
    "控股",
    "股份",
    "公司",
)

# 地址归一的噪声字符（"中国"前缀、空格、中英文标点）
ADDRESS_NOISE: tuple[str, ...] = (
    "中国",
    " ",
    "\u3000",
    "(",
    ")",
    "（",
    "）",
    "、",
    ",",
    "，",
    "-",
    "—",
)

# 判定"同一集团"时，核心字号至少要连续相同这么多字
SAME_GROUP_CORE_CHARS = 4

# 业务复核人第二轮补充：判定关联关系的权威渠道是国家企业信用信息公示系统，
# 系统只给"疑似关联"，由核保人查证后确认——所以疑似同集团不能直接通过。
RELATED_VERIFY_HINT = (
    "请核保人通过国家企业信用信息公示系统核验股东与实际控制人后再确认"
)


def _consistency(record_value: Any, insured_value: Any) -> tuple[bool, str]:
    """判断备案证字段与投保单字段是否一致（含包含关系）。"""
    left, right = _normalize(record_value), _normalize(insured_value)
    if not left or not right:
        return True, "一方缺少可比对信息，未判定为不一致"
    if left == right or left in right or right in left:
        return True, f"一致：{left} / {right}"
    return False, f"不一致：备案证为「{left}」，投保单为「{right}」"


def _core_company_name(value: Any) -> str:
    """去掉组织形式与修饰词，只留核心字号，用于判断是否属同一集团。"""
    text = _normalize(value)
    for token in COMPANY_NOISE:
        text = text.replace(token, "")
    return text


def _normalize_address(value: Any) -> str:
    """地址归一：去掉"中国"前缀、空格与标点，避免写法差异造成假不一致。"""
    text = _normalize(value)
    for token in ADDRESS_NOISE:
        text = text.replace(token, "")
    return text


def _longest_common_substring(left: str, right: str) -> str:
    """最长公共子串：用来判断两个公司名是否共享同一核心字号。"""
    if not left or not right:
        return ""
    best = ""
    previous = [0] * (len(right) + 1)
    for i in range(1, len(left) + 1):
        current = [0] * (len(right) + 1)
        for j in range(1, len(right) + 1):
            if left[i - 1] == right[j - 1]:
                current[j] = previous[j - 1] + 1
                if current[j] > len(best):
                    best = left[i - current[j] : i]
        previous = current
    return best


def _declared_relations(applicant: dict[str, Any] | None) -> list[str]:
    """投保材料里显式声明的关联方名单（applicant.related_parties）。"""
    if not applicant:
        return []
    raw = applicant.get("related_parties")
    if isinstance(raw, str):
        return [item.strip() for item in raw.replace("，", ",").split(",") if item.strip()]
    if isinstance(raw, list):
        return [str(item).strip() for item in raw if str(item).strip()]
    return []


def same_group(
    project_unit: Any,
    insured_name: Any,
    applicant: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """判断项目单位与被保人的关系（业务复核人业务复核人确认的口径）。

    只比字符串会漏掉子公司承保这类正常情形（母公司的电站、子公司做被保人）。
    返回值是三态，不是布尔——第二轮复核明确要求"判定为同一集团也不能直接通过"：

      same      名称相同或互相包含，同一主体，直接通过；
      related   核心字号一致或投保材料声明了关联关系，**疑似同一集团**，
                只输出提示，请核保人查国家企业信用信息公示系统确认；
      different 都不成立，输出预警。

    一方缺少可比对信息时按 same 处理（不判不一致），与第一轮口径保持一致。
    """
    left, right = _normalize(project_unit), _normalize(insured_name)
    if not left or not right:
        return "same", "一方缺少可比对信息，未判定为不一致"
    if left == right or left in right or right in left:
        return "same", f"一致：{left} / {right}"

    for declared in _declared_relations(applicant):
        item = _normalize(declared)
        if item and (item in left or item in right or left in item or right in item):
            return "related", (
                f"疑似同一集团：投保材料声明了关联关系（{declared}），"
                f"备案项目单位「{left}」与被保人「{right}」主体名称不同。"
                f"{RELATED_VERIFY_HINT}"
            )

    common = _longest_common_substring(
        _core_company_name(left), _core_company_name(right)
    )
    if len(common) >= SAME_GROUP_CORE_CHARS:
        return "related", (
            f"疑似同一集团：去掉组织形式后核心字号相同（{common}），"
            f"备案项目单位「{left}」与被保人「{right}」主体名称不同。"
            f"{RELATED_VERIFY_HINT}"
        )
    return "different", (
        f"不一致：备案证为「{left}」，投保单为「{right}」，"
        "且未识别到同一集团关系，需核保人核实是否属子公司或关联企业"
    )


def same_address(project_address: Any, insured_address: Any) -> tuple[bool, str]:
    """判断项目地址与被保险地址是否一致（业务复核人口径：看包含关系）。

    地址写法（有没有"省""市"、标点、空格）不能造成假不一致，
    归一化后一方包含另一方即通过；确实没有包含关系才预警。
    """
    left = _normalize_address(project_address)
    right = _normalize_address(insured_address)
    if not left or not right:
        return True, "一方缺少可比对信息，未判定为不一致"
    if left in right:
        return True, f"一致（包含关系）：备案证地址「{left}」包含于投保单地址「{right}」"
    if right in left:
        return True, f"一致（包含关系）：投保单地址「{right}」包含于备案证地址「{left}」"
    return False, f"不一致：备案证为「{left}」，投保单为「{right}」，两者无包含关系"


def extract_certificate(
    image_path: Path | str,
    applicant: dict[str, Any] | None = None,
    providers: list[str] | None = None,
    low_confidence_threshold: float = 0.6,
) -> dict[str, Any]:
    """识别备案证并产出 M5 材料的结构化观测结果。"""
    applicant = applicant or {}
    config = load_env()
    # 原来这里写死了阿里云 / 智谱两家；现在主力是 OpenCode Zen，
    # 由 resolve_providers 统一处理"主力优先 + 挂掉自动落到备选"
    queue = resolve_providers(providers or PREFERRED_PROVIDERS, config)
    if not queue:
        raise VisionError("没有任何可用的视觉模型密钥")

    results: dict[str, dict[str, Any]] = {}
    latencies: dict[str, float] = {}
    errors: dict[str, str] = {}
    index = 0
    while index < len(queue):
        name = queue[index]
        index += 1
        try:
            data, elapsed = vision_json(name, image_path, CERT_PROMPT, config=config)
        except VisionError as error:
            errors[name] = str(error)
            if mark_channel_down(name, str(error)):
                queue.extend(
                    item for item in resolve_providers([], config) if item not in queue
                )
            continue
        results[name] = data
        latencies[name] = elapsed

    if not results:
        raise VisionError(f"全部提供方调用失败：{errors}")

    primary_name = next(
        (name for name in ("zen_a", "zen_b", "qwen", "glm") if name in results),
        next(iter(results)),
    )
    primary = results[primary_name]
    fields = primary.get("fields") or {}

    # 1. 代码侧确定性关键词匹配：所有提供方读到的文字都参与，尽量不漏
    all_texts = [_field_text(result) for result in results.values()]
    keyword = find_reject_keywords(all_texts)

    # 2. 模型自己报的关键词命中（作为语义补充）
    model_hits: list[str] = []
    for result in results.values():
        for word in result.get("reject_keywords_hit") or []:
            if word and word not in model_hits:
                model_hits.append(str(word))

    confidences = [
        float(result.get("confidence") or 0)
        for result in results.values()
        if isinstance(result.get("confidence"), (int, float))
    ]
    confidence = min(confidences) if confidences else 0.0
    legible = all(bool(result.get("legible", True)) for result in results.values())

    hits = keyword["exact"] + [word for word in model_hits if word not in keyword["exact"]]
    alias_hits = keyword["alias"]

    checks: dict[str, Any] = {}

    evidence_note = []
    if keyword["exact"]:
        evidence_note.append(f"代码精确匹配命中：{'、'.join(keyword['exact'])}")
    if alias_hits:
        evidence_note.append(
            "语义近似命中：" + "、".join(f"{k}({v[0]})" for k, v in alias_hits.items())
        )
    if model_hits and model_hits != keyword["exact"]:
        evidence_note.append(f"模型报出：{'、'.join(model_hits)}")
    if not evidence_note:
        evidence_note.append("未命中禁投关键词")

    m5_1: dict[str, Any] = {
        "confidence": confidence,
        "evidence": {
            "file": str(image_path),
            "location": "备案证项目名称",
            "quote": f"{fields.get('project_name', '')}（{'；'.join(evidence_note)}）",
        },
    }
    if hits:
        m5_1["signal"] = "hit"
    if alias_hits and not hits:
        # 语义近似：进人工复核，不放行
        m5_1["signal"] = "hit"
        m5_1["evidence"]["needs_review"] = True
    checks["M5-1"] = m5_1

    project_unit = fields.get("project_unit")
    project_address = fields.get("project_address")

    if applicant.get("insured_name"):
        # M5-2 业务复核人口径：要比"是否属同一集团"，而不是比字符串；
        # 且第二轮明确"判定为同一集团也要提示，不能直接通过"。
        relation, note = same_group(project_unit, applicant["insured_name"], applicant)
        m5_2: dict[str, Any] = {
            "confidence": confidence,
            "evidence": {"quote": note},
        }
        if relation == "related":
            m5_2["signal"] = "related"
        elif relation == "different":
            m5_2["signal"] = "mismatch"
        checks["M5-2"] = m5_2

    if applicant.get("insured_address"):
        # M5-3 业务复核人口径：地址看包含关系，包含即通过；无包含关系才预警
        ok, note = same_address(project_address, applicant["insured_address"])
        checks["M5-3"] = {
            "confidence": confidence,
            "evidence": {"quote": note},
        }
        if not ok:
            checks["M5-3"]["signal"] = "mismatch"

    checks["M5-4"] = {
        "confidence": confidence,
        "evidence": {
            "quote": f"抽取字段：{fields}",
            "legible": legible,
        },
    }

    return {
        "id": "M5",
        "provided": True,
        "files": [str(image_path)],
        "confidence": confidence,
        "checks": checks,
        "diagnostics": {
            "providers": list(results),
            "latency_seconds": {k: round(v, 2) for k, v in latencies.items()},
            "errors": errors,
            "fields_by_provider": {
                name: result.get("fields") for name, result in results.items()
            },
            "code_keyword_hits": keyword["exact"],
            "alias_keyword_hits": keyword["alias"],
            "model_keyword_hits": model_hits,
            "agreement": len(results) < 2 or len({_field_text(r) for r in results.values()}) == 1,
        },
    }


def make_sample_certificate(path: Path | str) -> Path:
    """合成一张备案证图片，用于开发与自测（非真实证件）。"""
    from PIL import Image, ImageDraw, ImageFont

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (1000, 620), "#fbfbf7")
    draw = ImageDraw.Draw(img)
    font_title = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 34)
    font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 24)

    draw.rectangle([20, 20, 980, 600], outline="#999999", width=2)
    draw.text((300, 50), "分布式光伏发电项目备案证", font=font_title, fill="#111111")

    rows = [
        ("项目名称", "盐城市大丰区三龙镇渔光互补光伏电站项目"),
        ("项目单位", "大丰新能发电有限公司"),
        ("项目地址", "江苏省盐城市大丰区三龙镇斗龙港村"),
        ("装机容量", "12.6MW"),
        ("备案机关", "盐城市大丰区行政审批局"),
        ("备案日期", "2026年3月12日"),
    ]
    y = 150
    for label, value in rows:
        draw.text((70, y), f"{label}：", font=font, fill="#333333")
        draw.text((220, y), value, font=font, fill="#111111")
        y += 62

    draw.text((70, 530), "（本图为测试用合成样例，非真实备案证）", font=font, fill="#888888")
    img.save(target)
    return target
