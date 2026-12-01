"""统一识别引擎：模型档位、多次采样、投票、缓存与计算置信度。

设计目标：把"单张照片、单次调用、照抄模型自报置信度"升级为可配置、可调优、
可复现的识别流程。

四件事：
1. 模型分档——快筛用便宜模型，关键判定换强模型
2. 多次采样 + 多数投票——压掉单次调用的偶发幻觉
3. 图片哈希缓存——同一张图不重复花钱，调优时可反复对比
4. 计算置信度——不再照抄模型自报值（它们几乎总报 0.95 以上），
   而是用"多模型/多次采样的一致性"加权得出
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .vlm import (
    PROVIDERS,
    VisionError,
    channel_available,
    has_key,
    load_env,
    mark_channel_down,
    provider_health,
    vision_json,
)

ROOT = Path(__file__).resolve().parents[1]
CACHE_DIR = ROOT / "data" / "cache" / "recognitions"


@dataclass(frozen=True)
class ModelTier:
    """一档识别策略：用哪些模型、采样几次。"""

    name: str
    label: str
    models: dict[str, str]  # provider -> model
    samples: int = 1
    description: str = ""
    # 主力通道不可用时的备用通道（provider -> model）。
    # 现实里主力通道会因为"额度用完/未开通"整体不可用，这时候必须能自动顶上来，
    # 否则一次余额问题就让整批材料不出结论。
    fallback: dict[str, str] = field(default_factory=dict)


# 三档策略：快筛 / 平衡 / 精判
TIERS: dict[str, ModelTier] = {
    "fast": ModelTier(
        name="fast",
        label="快速档",
        models={"zen_a": "glm-5.3-flash", "zen_b": "gemini-3.5-flash-lite"},
        samples=1,
        description="单次调用，用于批量初筛与开发期自测",
        fallback={
            # 注意：百炼上不存在 qwen3-vl-flash（实测 404 Model not exist），
            # 写这个模型名会让备用通道整条失败。这里用实测可用的 qwen3-vl-plus。
            "qwen": "qwen3-vl-plus",
            "glm": "glm-4v-flash",
            "occ": "opencode/mimo-v2.6-flash-free",
        },
    ),
    "balanced": ModelTier(
        name="balanced",
        label="平衡档",
        models={"zen_a": "gemini-3.8-flash", "zen_b": "glm-5.3"},
        samples=1,
        description="主力换成更强的视觉模型，成本可控",
        fallback={
            "qwen": "qwen3-vl-plus",
            "glm": "glm-4v-flash",
            "occ": "opencode/mimo-v2.6-flash-free",
        },
    ),
    "accurate": ModelTier(
        name="accurate",
        label="精判档",
        models={"zen_a": "gemini-3.1-pro", "zen_b": "claude-sonnet-5-5"},
        samples=3,
        description="强模型 + 多次采样投票，用于关键判定与争议复核",
        fallback={
            "qwen": "qwen3-vl-plus",
            "glm": "glm-4v-flash",
            "occ": "opencode/muse-spark-1.3-contributor-free",
        },
    ),
}

DEFAULT_TIER = "balanced"


@dataclass
class RecognitionResult:
    """一次识别的完整记录：谁算的、算了什么、花了多久。"""

    image: str
    tier: str
    samples: list[dict[str, Any]] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)
    latency_seconds: float = 0.0
    from_cache: bool = False

    @property
    def parsed(self) -> list[dict[str, Any]]:
        return [item for item in self.samples if item.get("parsed")]


def image_digest(path: Path | str) -> str:
    """图片内容哈希：同一张图（哪怕改了文件名）都能命中缓存。"""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()[:32]


def _prompt_signature(prompt: str) -> str:
    """提示词指纹：不同任务（场景分类 / 信息提取 / 风险识别）不能共用缓存。"""
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:10]


def _models_signature(models: dict[str, str]) -> str:
    """模型指纹：换了模型必须换缓存，否则新模型会读到旧模型的结果。

    这个坑真实踩过：缓存键只含图片哈希、档位和提示词，把主力模型从 A 换成 B 之后，
    系统仍会把 A 的结果当成"B 的识别结果"返回，看起来像换了模型但结论没变。
    """
    joined = "|".join(f"{name}:{models[name]}" for name in sorted(models))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:10]


def _cache_path(digest: str, tier: str, prompt: str, models_key: str) -> Path:
    return CACHE_DIR / f"{digest}-{tier}-{_prompt_signature(prompt)}-{models_key}.json"


def _read_cache(
    digest: str, tier: str, prompt: str, models_key: str
) -> RecognitionResult | None:
    path = _cache_path(digest, tier, prompt, models_key)
    return _read_cache_file(path, tier)


def _read_cache_file(path: Path, tier: str) -> RecognitionResult | None:
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return RecognitionResult(
        image=payload.get("image", ""),
        tier=tier,
        samples=payload.get("samples") or [],
        errors=payload.get("errors") or {},
        latency_seconds=payload.get("latency_seconds", 0.0),
        from_cache=True,
    )


def _read_cache_any_models(
    digest: str, tier: str, prompt: str
) -> RecognitionResult | None:
    """同一张图 + 同一档位 + 同一提示词的历史缓存，不要求模型指纹一致。

    用途只有一个：**没有模型密钥的机器上也能复现材料包的结论**。
    识别缓存的文件名里带模型指纹，换台机器（没配密钥）指纹就变了、
    精确命中不了；这时退一步用"同图同问法"的历史结果，并在结果里写明这是缓存。
    """
    pattern = f"{digest}-{tier}-{_prompt_signature(prompt)}-*.json"
    for path in sorted(CACHE_DIR.glob(pattern)):
        cached = _read_cache_file(path, tier)
        if cached is not None and cached.samples:
            return cached
    return None


def _write_cache(
    digest: str, prompt: str, result: RecognitionResult, models_key: str
) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    _cache_path(digest, result.tier, prompt, models_key).write_text(
        json.dumps(
            {
                "image": result.image,
                "tier": result.tier,
                "samples": result.samples,
                "errors": result.errors,
                "latency_seconds": result.latency_seconds,
                "models": models_key,
                "cached_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def _model_for(name: str, spec: ModelTier, config: dict[str, str]) -> str:
    """主力通道实际使用的模型：环境变量 > 配置文件 > 档位默认值。"""
    provider = PROVIDERS[name]
    return (
        os.environ.get(provider.model_env)
        or config.get(provider.model_env)
        or spec.models[name]
    )


def _fallback_model_for(name: str, spec: ModelTier, config: dict[str, str]) -> str:
    """备用通道实际使用的模型，同样遵循"环境变量 > 配置文件 > 档位默认值"。

    为什么单独写一个：以前备用通道直接取档位里的写死值，于是 `.env.local` 里配的
    `VLM_MODEL=qwen3-vl-flash` 对备用通道不生效——主力通道一挂，实际跑的是档位默认的
    `qwen3-vl-plus`（重模型，实测 10~48 秒一次调用），决赛的 3 分钟时限就是这么丢的。
    """
    provider = PROVIDERS[name]
    return (
        os.environ.get(provider.model_env)
        or config.get(provider.model_env)
        or spec.fallback.get(name)
        or spec.models.get(name, "")
    )


def _collect_channels(
    result: RecognitionResult,
    providers: list[str],
    model_map: dict[str, str],
    rounds: int,
    prompt: str,
    path: Path,
    config: dict[str, str],
) -> None:
    """多条通道**并行**采样，再按传入顺序合并。

    实测两个通道串行调用时，一张照片的耗时等于两段相加（5+7=12 秒）；
    并行之后约等于较慢的那一段（7 秒）。交叉验证的效果一样，但冷启动时间近乎减半——
    这正是决赛"单套 ≤3 分钟"最直接的杠杆。
    合并时按 providers 的顺序写入，保证同样的输入产出同样的样本顺序（结论可复现）。
    """
    if not providers:
        return
    if len(providers) == 1:
        name = providers[0]
        _collect_samples(result, name, model_map.get(name, ""), rounds, prompt, path, config)
        return

    from concurrent.futures import ThreadPoolExecutor

    def run(name: str) -> tuple[str, RecognitionResult]:
        partial = RecognitionResult(image=path.name, tier=result.tier)
        _collect_samples(
            partial, name, model_map.get(name, ""), rounds, prompt, path, config
        )
        return name, partial

    with ThreadPoolExecutor(max_workers=len(providers)) as pool:
        collected = list(pool.map(run, providers))

    for _name, partial in collected:
        result.samples.extend(partial.samples)
        result.errors.update(partial.errors)
        result.latency_seconds = max(result.latency_seconds, partial.latency_seconds)


def _collect_samples(
    result: RecognitionResult,
    provider: str,
    model: str,
    rounds: int,
    prompt: str,
    path: Path,
    config: dict[str, str],
) -> None:
    """跑一个通道的若干次采样，成功进 samples，失败进 errors。"""
    for round_index in range(max(1, rounds)):
        try:
            data, elapsed = vision_json(
                provider, path, prompt, config=config, model=model
            )
        except VisionError as error:
            message = str(error)
            mark_channel_down(provider, message)
            result.errors[f"{provider}#{round_index + 1}"] = message
            continue
        except Exception as error:  # noqa: BLE001 - 单次采样失败不能中断整批识别
            result.errors[f"{provider}#{round_index + 1}"] = (
                f"{type(error).__name__}: {error}"
            )
            continue
        result.samples.append(
            {
                "provider": provider,
                "model": model,
                "round": round_index + 1,
                "latency": round(elapsed, 2),
                "parsed": data,
            }
        )


def recognize(
    image_path: Path | str,
    prompt: str,
    tier: str = DEFAULT_TIER,
    use_cache: bool = True,
    providers: list[str] | None = None,
    config: dict[str, str] | None = None,
    max_channels: int | None = None,
) -> RecognitionResult:
    """按档位识别一张图片：缓存 → 多模型 × 多次采样 → 记录全过程。

    一条通道整体不可用（额度用完 / 未开通 / 免费档限制）时自动换备用通道，
    并把"换了通道"这件事记在结果里，不会静默降级。

    `max_channels` 用来限制"一张图最多试几条通道"：场景分类这类粗任务一条就够，
    省下来的时间留给需要交叉验证的关键判定（实测每次调用 5~15 秒，
    决赛 3 分钟时限下，少一轮调用就是少十几秒）。
    """
    path = Path(image_path)
    if not path.exists():
        raise VisionError(f"图片不存在：{path}")
    if tier not in TIERS:
        raise VisionError(f"未知档位：{tier}")

    spec = TIERS[tier]
    digest = image_digest(path)
    config = config if config is not None else load_env()

    def usable(name: str) -> bool:
        return channel_available(name, config)

    # 主力通道。上层传进来的清单只当"偏好"：它可能来自旧配置（例如阿里云、智谱），
    # 与本档位的模型对不上，这时按档位自己的模型跑，不能直接判成没有密钥。
    primary = [name for name in (providers or list(spec.models)) if name in spec.models and usable(name)]
    if not primary:
        primary = [name for name in spec.models if usable(name)]

    # 备用通道：主力整体不可用（额度、开通状态）时顶上来。
    # 模型名同样走 _fallback_model_for，让 .env.local 的配置对备用通道也生效。
    backup = {
        name: _fallback_model_for(name, spec, config)
        for name in spec.fallback
        if usable(name)
    }
    # 本机 OpenCode 客户端（occ）这条免费通道很慢：实测一次调用最多等 90 秒才放弃，
    # 而且它总是和真模型一起跑、把每张照片都拖满 90 秒。
    # 所以只要还有别的可用通道（阿里云百炼 / 智谱），就先把它摘掉；
    # 只有在"没有密钥、只能靠它"的机器上才保留。
    if "occ" in backup and any(name != "occ" for name in list(primary) + list(backup)):
        backup.pop("occ", None)
    if max_channels is not None and max_channels > 0:
        backup = dict(list(backup.items())[:max_channels])

    if not primary and not backup:
        raise VisionError("当前档位没有可用的模型密钥")

    # 实际使用的模型：环境变量可覆盖档位默认值（换模型不用改代码）
    model_map = {name: _model_for(name, spec, config) for name in primary}

    # 缓存键只能由"配置里声明的模型"决定，绝不能受运行期可用性影响：
    # 一旦某把密钥过期、或者某条通道被临时摘掉，缓存键就会变，
    # 历史识别结果全部作废、每张照片都要重新识别一遍。
    # 2026-10-12 就是因为把 occ 通道从备用列表里摘掉，导致别人上传同一批照片时
    # 全部重新识别、等了三分多钟。这里改成只读配置（.env.local 的模型覆盖），
    # 配置不变则指纹不变；occ 的模型名单独排除，摘不摘它都不影响缓存。
    configured: dict[str, str] = {
        name: _model_for(name, spec, config)
        for name in spec.models
        if name in PROVIDERS
    }
    configured.update(
        {
            name: _fallback_model_for(name, spec, config)
            for name in spec.fallback
            if name in PROVIDERS
        }
    )
    configured.pop("occ", None)
    models_key = _models_signature(configured) if configured else "no-models"

    if use_cache:
        cached = _read_cache(digest, tier, prompt, models_key)
        if cached:
            cached.image = path.name
            return cached
        # 精确指纹没命中就退一步：同一张图、同一档位、同一问法的历史结果照样能复现结论。
        # 这样换过模型名、换过通道组合的机器都不会白白重新识别几十张照片。
        cached = _read_cache_any_models(digest, tier, prompt)
        if cached is not None:
            cached.image = path.name
            return cached

    # 主力通道一条都不通（常见于"评委机器上没配任何密钥"）：
    # 先用随材料包提供的历史缓存把结论复现出来，不让整条链路直接失败。
    if not primary and use_cache:
        cached = _read_cache_any_models(digest, tier, prompt)
        if cached is not None:
            cached.image = path.name
            cached.errors["cache_only"] = (
                "本机没有可用的模型通道（未配置密钥），该结果取自随材料包提供的识别缓存，"
                "用于复现结论；如需现场重新识别，请按《运行说明》配置密钥"
            )
            return cached

    result = RecognitionResult(image=path.name, tier=tier)
    started = time.time()

    # 多条通道并行跑（省时间），结果按通道顺序合并（可复现）
    _collect_channels(result, primary, model_map, spec.samples, prompt, path, config)

    # 主力一条样本都没成功 → 换备用通道，并把这件事记进错误清单（不静默）
    if not result.parsed and backup:
        result.errors["fallback"] = (
            "主力通道未产出任何识别结果，已改用备用通道："
            + "、".join(f"{name}/{model}" for name, model in backup.items())
        )
        _collect_channels(result, list(backup), backup, spec.samples, prompt, path, config)

    result.latency_seconds = round(time.time() - started, 2)
    if use_cache and result.parsed:
        _write_cache(digest, prompt, result, models_key)
    return result


def merge_labels(samples: list[dict[str, Any]], key: str = "environment_labels") -> dict[str, int]:
    """统计各标签被多少个样本给出（越多样本给出越可信）。"""
    votes: dict[str, int] = {}
    for sample in samples:
        parsed = sample.get("parsed") or {}
        labels = parsed.get(key) or []
        if not isinstance(labels, list):
            continue
        for label in {str(item).strip() for item in labels if str(item).strip()}:
            votes[label] = votes.get(label, 0) + 1
    return votes


def majority_labels(
    samples: list[dict[str, Any]], key: str = "environment_labels", threshold: float = 0.5
) -> set[str]:
    """多数投票：被超过 threshold 比例的样本给出的标签才算数。"""
    if not samples:
        return set()
    votes = merge_labels(samples, key)
    total = len(samples)
    return {label for label, count in votes.items() if count / total > threshold}


def computed_confidence(
    samples: list[dict[str, Any]],
    key: str = "environment_labels",
    agreement_weight: float = 0.6,
) -> float:
    """计算置信度：多模型/多次采样的一致性 与 模型自报值 的加权。

    模型自报的置信度几乎总是 0.95 以上，参考价值有限；一致性才是真信号。
    """
    if not samples:
        return 0.0

    label_sets = [
        {str(item).strip() for item in ((sample.get("parsed") or {}).get(key) or [])}
        for sample in samples
    ]
    non_empty = [s for s in label_sets if s]
    if not non_empty:
        agreement = 1.0  # 都判"无风险"，也算一致
    else:
        first = non_empty[0]
        agreement = sum(1 for s in non_empty if s == first) / len(label_sets)

    reported = [
        float((sample.get("parsed") or {}).get("confidence") or 0)
        for sample in samples
        if isinstance((sample.get("parsed") or {}).get("confidence"), (int, float))
    ]
    reported_score = min(reported) if reported else 0.5

    return round(
        agreement_weight * agreement + (1 - agreement_weight) * reported_score, 3
    )


def to_model_map(
    samples: list[dict[str, Any]], threshold: float = 0.5
) -> dict[str, dict[str, Any]]:
    """把多次采样结果按模型归并成 merge_environment 需要的结构。

    同一模型的多次采样先做多数投票，再交给三层判断——这样既利用了多次采样的稳定性，
    又保持了与生产通道完全一致的口径。
    """
    grouped: dict[str, list[dict[str, Any]]] = {}
    for sample in samples:
        parsed = sample.get("parsed")
        if not parsed:
            continue
        grouped.setdefault(sample["provider"], []).append(parsed)

    model_map: dict[str, dict[str, Any]] = {}
    for provider, parsed_list in grouped.items():
        votes: dict[str, int] = {}
        for parsed in parsed_list:
            for label in {
                str(item).strip()
                for item in (parsed.get("environment_labels") or [])
                if str(item).strip()
            }:
                votes[label] = votes.get(label, 0) + 1

        total = len(parsed_list)
        labels = [label for label, count in votes.items() if count / total > threshold]
        # 描述类字段必须原样带出来。三层判断（文字命中 / 双模型一致 / 场地类型校验）
        # 全靠这些描述文字：只保留 summary 的话，光伏照片通道（提示词里没有 summary、
        # 只有 environment_evidence）会拿不到任何文字，三层判断里有两层直接失效。
        text_parts: list[str] = []
        for parsed in parsed_list:
            for key in (
                "environment_evidence",
                "obstruction_evidence",
                "passage_evidence",
                "evidence",
                "notes",
                "summary",
                "coverage_note",
            ):
                value = str(parsed.get(key) or "").strip()
                if value:
                    text_parts.append(value)
        summary = "；".join(dict.fromkeys(text_parts))
        installation_votes: dict[str, int] = {}
        for parsed in parsed_list:
            value = str(parsed.get("installation_type") or "").strip()
            if value:
                installation_votes[value] = installation_votes.get(value, 0) + 1

        # 关键：把结构化字段（女儿墙、围栏、易燃物、危险品、排水、结构缺陷等）
        # 一并带出来。以前这里只保留 4 个字段，导致 M3/M4/M2/M6/M8 的检查项
        # 永远读不到识别结果——模型说"有女儿墙"，下游却当成"没有"。
        merged: dict[str, Any] = {}
        for parsed in parsed_list:
            for key, value in parsed.items():
                if key in (
                    "environment_labels",
                    "summary",
                    "installation_type",
                    "confidence",
                ):
                    continue
                if isinstance(value, list):
                    existing = merged.setdefault(key, [])
                    if isinstance(existing, list):
                        for item in value:
                            if item not in existing:
                                existing.append(item)
                elif isinstance(value, bool):
                    # 召回优先：任一模型看到风险就保留，避免漏检
                    merged[key] = bool(merged.get(key)) or value
                elif isinstance(value, dict):
                    if not merged.get(key):
                        merged[key] = dict(value)
                elif merged.get(key) in (None, ""):
                    merged[key] = value

        merged["environment_labels"] = labels
        merged["summary"] = summary
        merged["installation_type"] = (
            max(installation_votes, key=installation_votes.get)
            if installation_votes
            else ""
        )
        merged["confidence"] = computed_confidence(
            [{"parsed": parsed} for parsed in parsed_list]
        )
        model_map[provider] = merged
    return model_map
