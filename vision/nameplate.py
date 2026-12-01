"""铭牌识别通道（材料 M7）：从铭牌照片读出组件型号，并接上抗灾量化。

型号是量化链路的入口——型号读错，后面所有抗灾参数都会查错，
所以这里同样坚持"模型只抄字、代码做判断"：型号归一与查库都由代码完成。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

from .vlm import (
    PREFERRED_PROVIDERS,
    VisionError,
    load_env,
    mark_channel_down,
    resolve_providers,
    vision_json,
)

PLATE_PROMPT = """你是光伏财产险核保助手。请阅读这张铭牌照片，只输出 JSON，不要输出任何解释文字。

{
  "plate_type": "组件铭牌",
  "scene": "组件铭牌",
  "legible": true,
  "confidence": 0.0,
  "model": "",
  "power": "",
  "serial": "",
  "combiner_box": {
    "seal_abnormal": null,
    "fuse_abnormal": null,
    "spd_abnormal": null,
    "terminal_loose": null,
    "evidence": ""
  },
  "evidence": ""
}

要求：
- model 逐字抄录铭牌上的型号（例如 JAM66D42-715/MB），不要改写、不要联想、不要补全。
- plate_type 从 ["组件铭牌","逆变器铭牌","汇流箱铭牌","其他"] 里选。
- scene 描述这张照片拍的是什么，从 ["组件铭牌","逆变器铭牌","汇流箱铭牌","汇流箱外观",
  "汇流箱内部","其他"] 里选。
- power 抄录功率（例如 715W），serial 抄录序列号，没有就留空字符串。
- combiner_box 只在照片确实是汇流箱（外观或内部）时才填，否则四个字段全部留 null：
  seal_abnormal=密封异常（箱门未关严 / 密封条破损脱落 / 有明显进水痕迹）；
  fuse_abnormal=熔断器异常（明显熔断、烧焦、熔化、破损或异常指示）；
  spd_abnormal=防雷器异常（状态窗口显示异常，常见为红色；或明显破损）；
  terminal_loose=端子排接线松动；
  evidence 用一句话说明依据，例如"箱门未关严，密封条脱落，有进水痕迹"。
- confidence 填你对本次识别的把握（0 到 1 之间的小数），必须替换成真实数值，不要保留模板里的 0.0。
- 如果照片模糊或不是铭牌，legible 填 false，并在 evidence 里说明。"""


def _min_confidence(results: Iterable[dict[str, Any]]) -> float:
    values = [
        float(item["confidence"])
        for item in results
        if isinstance(item.get("confidence"), (int, float))
        and not (float(item["confidence"]) == 0 and item.get("legible", True))
    ]
    return min(values) if values else 0.0


# 汇流箱异常判据（业务复核人业务复核人给的清单，直接写进报告便于核保人对照）
COMBINER_BOX_CHECKS: tuple[tuple[str, str], ...] = (
    ("seal_abnormal", "箱体密封异常（箱门未关严 / 密封条破损脱落 / 有明显进水痕迹）"),
    ("fuse_abnormal", "熔断器异常（明显熔断、烧焦、熔化、破损或异常指示）"),
    ("spd_abnormal", "防雷器异常（状态窗口显示异常，常见为红色 / 明显破损）"),
    ("terminal_loose", "端子排接线松动"),
)


def _provenance_fields(lookup: dict[str, Any]) -> dict[str, Any]:
    """把参数的来源与可信程度写进 M7-2 证据，方便核保人判断要不要复核。

    三级可信度：
      本地参数库      —— 人工核验过，直接用
      联网查到·同型号 —— ENF 产品页 / 厂商数据表上写的就是这个型号，可直接用，保留链接
      联网查到·同系列 —— 索引里没有该型号，用同系列参数代入，**必须人工核验**
    """
    origin = str(lookup.get("origin") or "")
    if "本地" in origin:
        return {"参数来源等级": "本地参数库（已人工核验）"}

    fields: dict[str, Any] = {
        "参数来源等级": "联网查到（保留公开链接，可复核）",
        "匹配层级": lookup.get("match_level") or "同型号",
        "匹配到的型号": lookup.get("matched_model") or "",
    }
    if lookup.get("quote"):
        fields["公开页面原文"] = str(lookup["quote"])[:160]
    if lookup.get("needs_review"):
        fields["需人工核验"] = True
        fields["核验原因"] = lookup.get("review_reason") or "同系列推断，建议人工核验"
    return fields


def _lookup_failure_note(lookup: dict[str, Any]) -> str:
    """联网也没查到时的补充说明：说清"查了哪里、覆盖了多少"，而不是只写一句查不到。"""
    status = str(lookup.get("status") or "")
    if status == "ok":
        return ""
    reason = str(lookup.get("reason") or "").strip()
    if not reason:
        return ""
    coverage = lookup.get("index_coverage") or {}
    if coverage:
        reason = (
            f"{reason}（本地组件索引已收录 {coverage.get('entries')} 个型号，"
            f"覆盖 ENF 列表 {coverage.get('pages_done')} / "
            f"{coverage.get('pages_total') or '?'} 页，可续爬后再查一次）"
        )
    return (
        f"；已在公开数据源查过：{reason}；"
        "可到 ENF 组件库（www.enf.com.cn/pv/panel）或品牌官网按型号人工复核；"
        "若铭牌照片模糊，建议补拍清晰铭牌；当前按「需人工核验」处理，不猜数值"
    )


def _combiner_box_observation(
    results: list[dict[str, Any]], confidence: float, files: list[Path]
) -> dict[str, Any]:
    """M7-4 汇流箱状态：密封 / 熔断器 / 防雷器窗口 / 端子排四类判据。

    汇流箱照片是 M7 材料的一部分（官方采集要求含"汇流箱外观及安装位置、箱体内部照片"）。
    材料里没有汇流箱照片时如实记"未评估"，不假装通过。
    """
    boxes = [
        item["combiner_box"]
        for item in results
        if isinstance(item.get("combiner_box"), dict)
    ]
    observed = [
        box
        for box in boxes
        if any(isinstance(box.get(key), bool) for key, _ in COMBINER_BOX_CHECKS)
    ]
    if not observed:
        return {
            "confidence": min(confidence, 0.5),
            "evidence": {
                "file": files[0].name if files else "",
                "location": "汇流箱",
                "quote": (
                    "本次材料未提供汇流箱外观 / 内部照片，箱体密封、熔断器、"
                    "防雷器窗口与端子排状态未评估，建议补充该角度照片"
                ),
            },
        }

    hits: list[str] = []
    notes: list[str] = []
    for box in observed:
        for key, label in COMBINER_BOX_CHECKS:
            if box.get(key) is True and label not in hits:
                hits.append(label)
        note = str(box.get("evidence") or "").strip()
        if note and note not in notes:
            notes.append(note)

    observation: dict[str, Any] = {
        "confidence": confidence,
        "evidence": {
            "file": files[0].name if files else "",
            "location": "汇流箱",
            "quote": (
                "汇流箱异常：" + "；".join(hits)
                if hits
                else "汇流箱密封、熔断器、防雷器窗口与端子排均未见异常"
            ),
        },
    }
    if notes:
        observation["evidence"]["note"] = "；".join(notes)
    if hits:
        observation["signal"] = "abnormal"
    return observation


def extract_nameplate(
    image_paths: Iterable[Path | str],
    applicant: dict[str, Any] | None = None,
    providers: list[str] | None = None,
    component_library: dict[str, Any] | None = None,
    region_library: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """识别铭牌照片并产出 M7 材料的观测结果（含抗灾量化）。"""
    from engine.quant import (
        as_check_observation,
        assess,
        load_components,
        load_regions,
        normalize_model,
    )

    applicant = applicant or {}
    files = [Path(path) for path in image_paths]
    if not files:
        raise VisionError("M7 没有传入铭牌照片")

    config = load_env()
    # 主力通道（OpenCode Zen）优先，挂掉或没配密钥时自动落到备选通道
    queue = resolve_providers(providers or PREFERRED_PROVIDERS, config)
    if not queue:
        raise VisionError("没有任何可用的视觉模型密钥")

    results: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    latencies: dict[str, float] = {}

    for path in files:
        if not path.exists():
            raise VisionError(f"铭牌照片不存在：{path}")
        index = 0
        while index < len(queue):
            name = queue[index]
            index += 1
            try:
                data, elapsed = vision_json(name, path, PLATE_PROMPT, config=config)
            except VisionError as error:
                errors[f"{path.name}:{name}"] = str(error)
                # 整条通道不可用（欠费/未开通）时，把备选通道补进队列继续识别这张
                if mark_channel_down(name, str(error)):
                    queue.extend(
                        item
                        for item in resolve_providers([], config)
                        if item not in queue
                    )
                continue
            results.append(data)
            latencies[f"{path.name}:{name}"] = elapsed

    if not results:
        raise VisionError(f"铭牌照片全部模型调用失败：{errors}")

    confidence = _min_confidence(results)
    legible = all(bool(item.get("legible", True)) for item in results)

    models = [
        str(item.get("model") or "").strip()
        for item in results
        if str(item.get("model") or "").strip()
    ]
    model = models[0] if models else ""
    model_agreement = len(set(normalize_model(item) for item in models)) <= 1
    power = next(
        (str(item.get("power") or "").strip() for item in results if item.get("power")),
        "",
    )
    serial = next(
        (str(item.get("serial") or "").strip() for item in results if item.get("serial")),
        "",
    )

    checks: dict[str, Any] = {}
    checks["M7-1"] = {
        "confidence": confidence,
        "evidence": {
            "file": files[0].name,
            "location": "组件铭牌",
            "quote": f"型号 {model or '未读出'}；功率 {power or '-'}；序列号 {serial or '-'}"
            + ("" if model_agreement else "（多个模型读出的型号不一致，需人工复核）"),
        },
    }

    components = component_library if component_library is not None else load_components()
    regions = region_library if region_library is not None else load_regions()
    province = str(applicant.get("province") or applicant.get("insured_province") or "")
    city = str(applicant.get("city") or applicant.get("insured_city") or "")

    # 判断读出来的是组件型号还是逆变器型号。命题说"从逆变器/组件铭牌提取组件型号"，
    # 但真实材料里逆变器铭牌给的是逆变器型号（如华为 SUN2000-110KTL-M2），
    # 它没有抗冰雹 / 雪荷载参数可比——判错就会拿逆变器的型号去查组件的参数。
    from engine.component_lookup import classify_model, lookup_component

    model_kind = classify_model(model) if model else "unknown"
    if model_kind == "inverter" and checks["M7-1"].get("evidence"):
        checks["M7-1"]["evidence"]["quote"] += "（识别为逆变器型号）"
    elif model_kind == "module" and checks["M7-1"].get("evidence"):
        checks["M7-1"]["evidence"]["quote"] += "（识别为组件型号）"

    if not model:
        checks["M7-2"] = {
            "confidence": min(confidence, 0.3),
            "evidence": {"quote": "未能从铭牌读出组件型号，无法匹配抗灾参数"},
        }
        checks["M7-3"] = {
            "confidence": min(confidence, 0.3),
            "evidence": {"quote": "缺少型号，未做量化测算"},
        }
    elif model_kind == "inverter":
        checks["M7-2"] = {
            "confidence": min(confidence, 0.4),
            "evidence": {
                "quote": (
                    f"型号 {model} 是逆变器型号，不是光伏组件：逆变器数据表里没有"
                    "抗冰雹 / 雪荷载这类机械载荷参数。抗灾量化需要组件型号，"
                    "请以组件铭牌、设备清单或备案证台账为准"
                )
            },
        }
        checks["M7-3"] = {
            "confidence": min(confidence, 0.3),
            "evidence": {
                "quote": "缺少组件型号，未做量化测算",
                "component_model": model,
                "note": "已识别逆变器信息；组件抗灾量化待补充组件型号",
            },
        }
    elif not components:
        checks["M7-2"] = {
            "confidence": min(confidence, 0.3),
            "evidence": {
                "quote": f"型号 {model} 已读出，但组件抗灾参数库尚未建立，无法匹配公开参数"
            },
        }
        checks["M7-3"] = {
            "confidence": min(confidence, 0.3),
            "evidence": {"quote": "参数库缺失，未做量化测算"},
        }
    else:
        # 型号不在本地参数库时，联网查一次公开抗灾参数（查到会写入缓存，下次直接用）
        lookup = lookup_component(model, local_library=components, budget_seconds=8)
        if lookup.get("status") == "ok" and normalize_model(model) not in components:
            from engine.quant import ComponentSpec

            components[normalize_model(model)] = ComponentSpec(
                model=str(lookup.get("model") or model),
                vendor=str(lookup.get("vendor") or ""),
                hail_mm=lookup.get("hail_mm"),
                wind_pa=lookup.get("wind_pa"),
                snow_pa=lookup.get("snow_pa"),
                source=str(lookup.get("source") or ""),
            )
        assessment = assess(model, province, city, components, regions)
        matched = assessment["status"] == "ok"
        if matched:
            comparisons = (assessment.get("detail") or {}).get("comparisons") or {}

            def _cap(name: str, unit: str) -> str:
                item = comparisons.get(name) or {}
                # M7-2 展示的是组件本身公开标称参数；支架折减后的实际能力在 M7-3 里体现
                value = item.get("标称能力", item.get("组件能力"))
                if value is None:
                    # 抗冰雹厂商数据表普遍不写直径，按业务复核人定的口径如实标注
                    if name == "抗冰雹":
                        return "未公开（按 IEC 61215 冰雹试验口径，具体待核实）"
                    return "-"
                text = f"{value:g}{unit}" if isinstance(value, (int, float)) else str(value)
                return f"直径 {text}" if name == "抗冰雹" else text

            checks["M7-2"] = {
                "confidence": confidence,
                "evidence": {
                    "quote": f"型号 {model} 匹配到公开抗灾参数",
                    "抗冰雹等级": _cap("抗冰雹", "mm"),
                    "抗风压等级": _cap("抗风压", "Pa"),
                    "雪荷载等级": _cap("雪荷载", "Pa"),
                    "来源链接": (assessment["evidence"].get("数据来源") or {}).get(
                        "组件参数", ""
                    ),
                    **_provenance_fields(lookup),
                },
            }
        else:
            checks["M7-2"] = {
                "confidence": min(confidence, 0.3),
                "evidence": {
                    "quote": str(
                        assessment["evidence"].get("note") or "参数库未收录该型号"
                    )
                    + _lookup_failure_note(lookup)
                },
            }
        observation = as_check_observation(assessment)
        # 型号没进参数库、量化的前提就不成立，不能拿"铭牌读得清"的置信度充当量化置信度
        observation.setdefault(
            "confidence", confidence if matched else min(confidence, 0.3)
        )
        checks["M7-3"] = observation

    # ---- M7-4 汇流箱状态（官方阶段一：箱体密封、熔断器、防雷器窗口、端子排）----
    checks["M7-4"] = _combiner_box_observation(results, confidence, files)

    return {
        "id": "M7",
        "provided": True,
        "files": [str(path) for path in files],
        "confidence": confidence,
        "checks": checks,
        "diagnostics": {
            "providers": list(queue),
            "requested_providers": list(providers or []),
            "latency_seconds": {key: round(value, 2) for key, value in latencies.items()},
            "errors": errors,
            "models_read": models,
            "component_model": model,
            "model_kind": model_kind,
            "legible": legible,
        },
    }


def extract_nameplate_from_model(
    model: str,
    province: str = "",
    city: str = "",
    component_library: dict[str, Any] | None = None,
    region_library: dict[str, Any] | None = None,
    source_note: str = "设备清单",
    mounting: str = "ok",
) -> dict[str, Any]:
    """已知组件型号时直接做抗灾量化（不调用视觉模型）。

    真实材料包里常常没有铭牌照片，但设备清单里写着组件型号——
    这条路径让量化链路在这种情况下也能跑通。
    """
    from engine.quant import (
        as_check_observation,
        assess,
        load_components,
        load_regions,
    )

    components = (
        component_library if component_library is not None else load_components()
    )
    regions = region_library if region_library is not None else load_regions()

    confidence = 0.85  # 型号来自书面材料，比照片 OCR 更可靠
    checks: dict[str, Any] = {
        "M7-1": {
            "confidence": confidence,
            "evidence": {
                "location": f"{source_note}组件型号",
                "quote": f"型号 {model}（来源：{source_note}）",
            },
        }
    }

    # 本地参数库没有这个型号时，联网查一次公开参数（设备清单路线同样要走这一步，
    # 否则"设备清单里写着型号、但参数库里没有"就只能等人工核验）
    from engine.component_lookup import lookup_component
    from engine.quant import ComponentSpec, normalize_model

    lookup = lookup_component(model, local_library=components, budget_seconds=8)
    if lookup.get("status") == "ok" and normalize_model(model) not in components:
        components[normalize_model(model)] = ComponentSpec(
            model=str(lookup.get("model") or model),
            vendor=str(lookup.get("vendor") or ""),
            hail_mm=lookup.get("hail_mm"),
            wind_pa=lookup.get("wind_pa"),
            snow_pa=lookup.get("snow_pa"),
            source=str(lookup.get("source") or ""),
        )

    assessment = assess(model, province, city, components, regions, mounting=mounting)
    matched = assessment["status"] == "ok"

    if matched:
        comparisons = (assessment.get("detail") or {}).get("comparisons") or {}

        def _cap(name: str, unit: str) -> str:
            # M7-2 展示组件公开标称参数；支架折减后的实际能力在 M7-3 里体现
            item = comparisons.get(name) or {}
            value = item.get("标称能力", item.get("组件能力"))
            if value is None:
                if name == "抗冰雹":
                    return "未公开（按 IEC 61215 冰雹试验口径，具体待核实）"
                return "-"
            text = f"{value:g}{unit}" if isinstance(value, (int, float)) else str(value)
            return f"直径 {text}" if name == "抗冰雹" else text

        checks["M7-2"] = {
            "confidence": confidence,
            "evidence": {
                "quote": f"型号 {model} 匹配到公开抗灾参数",
                "抗冰雹等级": _cap("抗冰雹", "mm"),
                "抗风压等级": _cap("抗风压", "Pa"),
                "雪荷载等级": _cap("雪荷载", "Pa"),
                "来源链接": (assessment["evidence"].get("数据来源") or {}).get(
                    "组件参数", ""
                ),
                **_provenance_fields(lookup),
            },
        }
    else:
        checks["M7-2"] = {
            "confidence": 0.3,
            "evidence": {
                "quote": str(
                    assessment["evidence"].get("note") or "参数库未收录该型号"
                )
                + _lookup_failure_note(lookup)
            },
        }

    observation = as_check_observation(assessment)
    observation.setdefault("confidence", confidence if matched else min(confidence, 0.3))
    checks["M7-3"] = observation

    return {
        "id": "M7",
        "provided": True,
        "files": [f"{source_note}：{model}"],
        "confidence": confidence,
        "checks": checks,
        "diagnostics": {
            "source": source_note,
            "component_model": model,
            "matched": matched,
        },
    }


def make_sample_nameplate(path: Path | str) -> Path:
    """合成一张组件铭牌图片，用于开发与自测（非真实铭牌）。"""
    from PIL import Image, ImageDraw, ImageFont

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (900, 540), "#f3f1ea")
    draw = ImageDraw.Draw(img)
    font_title = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 32)
    font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 24)

    draw.rectangle([18, 18, 882, 522], outline="#8d8d8d", width=3)
    draw.text((60, 52), "光伏组件铭牌", font=font_title, fill="#111111")

    rows = [
        ("型号", "JAM66D42-715/MB"),
        ("最大功率", "715W"),
        ("开路电压", "48.9V"),
        ("序列号", "JA2026A1937654"),
    ]
    y = 140
    for label, value in rows:
        draw.text((60, y), f"{label}：", font=font, fill="#333333")
        draw.text((230, y), value, font=font, fill="#111111")
        y += 68

    draw.text((60, 460), "（本图为测试用合成样例，非真实铭牌）", font=font, fill="#888888")
    img.save(target)
    return target
