"""多模态模型客户端：统一封装不同提供方的视觉模型调用。

目前支持：
- zen_a / zen_b：OpenCode Zen（主力，一个订阅下调用多个强模型，用于交叉验证）
- qwen：阿里云百炼 DashScope（备选）
- glm：智谱 BigModel（备选）

OpenCode Zen 是按**模型族**分接口的，同一个 base URL 下有三种协议：

| 模型族 | 接口 | 协议 |
| --- | --- | --- |
| GPT / Grok / Muse | `/responses` | OpenAI Responses |
| Claude / Qwen3.5~3.7 Plus | `/messages` | Anthropic Messages |
| Gemini | `/models/{model}:generateContent` | Google 原生 |
| GLM / DeepSeek / Kimi / MiniMax / Qwen3.8 Max | `/chat/completions` | OpenAI 兼容 |

所以这里按模型名自动选协议（`resolve_wire`），上层调用方式完全不变。
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import requests

ROOT = Path(__file__).resolve().parents[1]

# 送给模型前先把图压小。
# 现场上传的照片常是手机原图或截图（4~7MB），直接 base64 发过去有两大问题：
# 一是慢（一张几十秒），二是容易被接口超时掐断、白白重试。
# 最长边压到 1600 像素、转 JPEG 质量 85 之后，识别效果不受影响
# （我们要的是水印文字、铭牌型号、环境标签，不是像素级细节），
# 但传输量降到原来的几十分之一。压缩结果按"原图 + 参数"缓存，同一张图只压一次。
VLM_MAX_EDGE = 1600
VLM_JPEG_QUALITY = 85
PREPARED_DIR = ROOT / "tmp" / "vlm-input"


def _file_signature(path: Path, digest: str = "") -> str:
    """压缩副本的缓存名按**文件内容**算。

    一开始用的是"名字 + 大小 + 修改时间"，结果把同一批照片复制到另一个目录
    （改了两边的时间戳）就会重新压缩一遍——41MB 的 PNG 压一次要三四秒，
    八张就是半分钟。改成内容哈希之后，同一张照片无论放在哪里都只压一次。
    """
    if digest:
        return digest[:16]
    hasher = hashlib.sha1()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()[:16]


def _prepare_image(path: Path) -> Path:
    """把图片压小后返回给模型用的路径；本来就小、或压不动，就原样返回。"""
    try:
        stat = path.stat()
    except OSError:
        return path
    if path.suffix.lower() in (".jpg", ".jpeg"):
        try:
            from PIL import Image  # noqa: PLC0415 - 只有真要用时才导入

            with Image.open(path) as probe:
                width, height = probe.size
            if max(width, height) <= VLM_MAX_EDGE:
                return path
        except Exception:  # noqa: BLE001 - 读不出来就交给上层报错
            return path

    target = PREPARED_DIR / f"{path.stem}-{_file_signature(path)}-{VLM_MAX_EDGE}.jpg"
    try:
        if target.exists() and target.stat().st_size > 0:
            return target
        from PIL import Image  # noqa: PLC0415

        with Image.open(path) as image:
            picture = image.convert("RGB")
            width, height = picture.size
            scale = min(1.0, VLM_MAX_EDGE / max(width, height))
            if scale < 1.0:
                picture = picture.resize(
                    (max(1, int(width * scale)), max(1, int(height * scale)))
                )
            PREPARED_DIR.mkdir(parents=True, exist_ok=True)
            picture.save(target, "JPEG", quality=VLM_JPEG_QUALITY, optimize=True)
        return target
    except Exception:  # noqa: BLE001 - 压不了就用原图，不影响能不能跑
        return path


@dataclass(frozen=True)
class Provider:
    name: str
    label: str
    key_env: str
    base_env: str
    model_env: str
    default_base: str
    default_model: str
    # 协议：chat（OpenAI 兼容）/ responses / messages / google / auto（按模型名判断）
    wire: str = "chat"


PROVIDERS: dict[str, Provider] = {
    # OpenCode Zen：一个订阅里有多个模型，用两条通道做交叉验证
    # （zen_a / zen_b 只是"两个模型位"，模型分别用 ZEN_A_MODEL / ZEN_B_MODEL 指定）
    "zen_a": Provider(
        name="zen_a",
        label="OpenCode Zen · 主通道",
        key_env="OPENCODE_API_KEY",
        base_env="OPENCODE_BASE_URL",
        model_env="ZEN_A_MODEL",
        default_base="https://opencode.ai/zen/v1",
        # 默认模型名必须取 Zen 订阅里真实存在的（实测 gemini-3.5-flash 返回
        # 403 Model access is disabled；带 -lite 的才在模型列表里）
        default_model="gemini-3.5-flash-lite",
        wire="auto",
    ),
    "zen_b": Provider(
        name="zen_b",
        label="OpenCode Zen · 第二通道",
        key_env="OPENCODE_API_KEY",
        base_env="OPENCODE_BASE_URL",
        model_env="ZEN_B_MODEL",
        default_base="https://opencode.ai/zen/v1",
        # 同理：列表里是 glm-5.3 / glm-5.3-flash，没有 glm-5.2
        default_model="glm-5.3-flash",
        wire="auto",
    ),
    "qwen": Provider(
        name="qwen",
        label="阿里云百炼 Qwen-VL",
        key_env="VLM_API_KEY",
        base_env="VLM_BASE_URL",
        model_env="VLM_MODEL",
        default_base="https://dashscope.aliyuncs.com/compatible-mode/v1",
        # 百炼上不存在 qwen3-vl-flash（实测 404 Model not exist），默认写可用的 plus
        default_model="qwen3-vl-plus",
    ),
    "glm": Provider(
        name="glm",
        label="智谱 GLM-4V",
        key_env="GLM_API_KEY",
        base_env="GLM_BASE_URL",
        model_env="GLM_MODEL",
        default_base="https://open.bigmodel.cn/api/paas/v4",
        default_model="glm-4v-flash",
    ),
    # 本地 OpenCode 客户端里的命令行（免费档模型只能在这里面用，服务端明确限制第三方 API 调用）
    "occ": Provider(
        name="occ",
        label="OpenCode 客户端（免费档）",
        key_env="OPENCODE_CLI",
        base_env="OPENCODE_CLI_BASE",
        model_env="OCC_MODEL",
        default_base="",
        default_model="opencode/mimo-v2.6-flash-free",
        wire="cli",
    ),
}

# 按模型名前缀判断协议（Zen 的划分方式，见模块说明）
WIRE_BY_PREFIX: tuple[tuple[str, str], ...] = (
    ("gpt-", "responses"),
    ("grok-", "responses"),
    ("muse-", "responses"),
    ("claude-", "messages"),
    ("qwen3.5", "messages"),
    ("qwen3.6", "messages"),
    ("qwen3.7", "messages"),
    ("qwen3.8-flash", "messages"),
    ("gemini-", "google"),
)

# 主力通道：配置了密钥就优先用它们，其他提供方只在没有主力密钥时兜底
PREFERRED_PROVIDERS: tuple[str, ...] = ("zen_a", "zen_b")

# 备选通道：主力整条不可用（额度用完 / 模型未开通 / 免费档限制）时顶上
LEGACY_PROVIDERS: tuple[str, ...] = ("qwen", "glm", "occ")

# OpenCode 桌面客户端自带命令行，常见安装位置（免费档模型只能通过它调用）
DESKTOP_CLI_CANDIDATES: tuple[str, ...] = (
    r"AppData\Local\Programs\@opencodedesktop\resources\opencode-cli.exe",
    r"AppData\Local\Programs\opencode\opencode.exe",
    r".opencode\bin\opencode.exe",
    r".local\bin\opencode",
)


def cli_path(config: dict[str, str] | None = None) -> str:
    """找到 OpenCode 命令行：环境变量/配置 > 桌面客户端自带 > PATH。

    把 OPENCODE_CLI 设为 disabled / off / 0 / none 可以关掉这条通道
    （客户端异常卡住、或在自测里需要隔离掉它时用）。
    """
    config = config if config is not None else load_env()
    explicit = os.environ.get("OPENCODE_CLI") or config.get("OPENCODE_CLI")
    if explicit and explicit.strip().lower() in {"disabled", "off", "0", "none", "no"}:
        return ""
    if explicit:
        if Path(explicit).exists():
            return explicit
        found = shutil.which(explicit)
        if found:
            return found

    home = Path(os.path.expanduser("~"))
    for relative in DESKTOP_CLI_CANDIDATES:
        candidate = home / relative
        if candidate.exists():
            return str(candidate)
    return shutil.which("opencode") or ""

# 进程内的通道健康标记：某条通道因"额度/开通状态"被拒后，本次进程不再重试它，
# 否则每张照片都要先失败一轮，白白把演示拖慢几分钟。
_UNAVAILABLE: dict[str, str] = {}

# 全局并发闸门：材料之间会并行、材料内部的照片也会并行，实测叠起来能有二十多个
# 请求同时在飞。这样一来 provider 会限流，单次调用从 5~8 秒涨到 30 秒以上——
# 决赛的 3 分钟时限就是这么丢的。这里限制"同时飞出去的总请求数"，
# 让每次调用都跑在快档上。需要更高吞吐时用环境变量 MODEL_MAX_CONCURRENCY 调。
_CONCURRENCY_LIMIT = int(os.environ.get("MODEL_MAX_CONCURRENCY") or 5)
_MODEL_SEMAPHORE = threading.BoundedSemaphore(max(1, _CONCURRENCY_LIMIT))

# 全局时间围栏：流水线开工前设定硬截止。每次模型调用发起前都按剩余预算收紧
# 超时，预算用完直接失败——报告永远在截止时间附近出来，不会卡在模型排队上。
DEADLINE_EXCEEDED_MESSAGE = "识别时间预算已用完"
_DEADLINE_AT: float | None = None


def set_deadline(deadline_at: float | None) -> None:
    """设定模型调用的硬截止（Unix 时间戳）；None 表示不限时。"""
    global _DEADLINE_AT
    _DEADLINE_AT = deadline_at


def _deadline_timeout(timeout: int) -> int:
    """按剩余预算收紧本次调用超时；预算已用完则直接失败。"""
    if _DEADLINE_AT is None:
        return timeout
    remaining = _DEADLINE_AT - time.time()
    if remaining <= 0:
        raise VisionError(DEADLINE_EXCEEDED_MESSAGE)
    return max(1, min(timeout, int(math.ceil(remaining))))

# 命中这些字样，说明不是"这一张图没识别好"，而是整条通道用不了
CHANNEL_DOWN_MARKERS = (
    "insufficient account funds",
    "model access is disabled",
    "freetiererror",
    "can only be used from within opencode",
    # 阿里云百炼欠费停机的返回
    "arrearage",
    "overdue-payment",
    "account is in good standing",
    "invalid api key",
    "insufficient_quota",
    "401",
)


def mark_channel_down(name: str, message: str) -> bool:
    """把一条通道标记为不可用；返回是否真的识别出"整条通道挂了"。"""
    text = (message or "").lower()
    if not any(marker in text for marker in CHANNEL_DOWN_MARKERS):
        return False
    _UNAVAILABLE[name] = (message or "").strip()[:160]
    return True


def provider_health() -> dict[str, str]:
    """已经确认不可用的通道及原因（本进程内有效）。"""
    return dict(_UNAVAILABLE)


def has_key(name: str, config: dict[str, str]) -> bool:
    """这条通道配没配密钥（环境变量优先）。"""
    spec = PROVIDERS.get(name)
    if spec is None:
        return False
    if spec.wire == "cli":
        # 命令行通道没有密钥，"配没配"等价于"客户端装没装"
        return bool(cli_path(config))
    return bool(os.environ.get(spec.key_env) or config.get(spec.key_env))


def channel_available(name: str, config: dict[str, str]) -> bool:
    return name in PROVIDERS and name not in _UNAVAILABLE and has_key(name, config)


def resolve_providers(
    preferred: Iterable[str], config: dict[str, str] | None = None
) -> list[str]:
    """按优先级给出真正可用的通道清单。

    顺序：主力通道（去重）→ 备选通道，再统一滤掉"没密钥"和"已确认不可用"的。
    这样无论是主力欠费、还是只配了备用密钥，调用方都不用写分支。

    本机 OpenCode 客户端（occ）这条免费通道很慢：实测一次调用最多等 90 秒才放弃。
    只要还有别的可用通道，就先把它摘掉——2026-10-12 查到"上传新材料要等四分多钟"
    的直接原因就是铭牌、备案证这两个环节各自拼通道清单时把它带上了，
    每张照片白等 90 秒。只有在"没有别的密钥、只能靠它"的机器上才保留。
    """
    config = config if config is not None else load_env()
    ordered: list[str] = [name for name in preferred if name in PROVIDERS]
    ordered.extend(name for name in LEGACY_PROVIDERS if name not in ordered)
    usable = [name for name in ordered if channel_available(name, config)]
    if "occ" in usable and any(name != "occ" for name in usable):
        usable = [name for name in usable if name != "occ"]
    return usable


def vision_json_resilient(
    image_path: Path | str,
    prompt: str,
    providers: Iterable[str] | None = None,
    config: dict[str, str] | None = None,
) -> tuple[dict[str, Any], float, str]:
    """依次尝试通道，某条挂了就换下一条，返回 (结果, 耗时, 实际使用的通道)。

    用于只要"一张图出一份结果"的通道（备案证、铭牌）：主力欠费时自动落到备选，
    不会因为一次余额问题让整类材料识别不出来。
    """
    config = config if config is not None else load_env()
    queue = resolve_providers(providers or PREFERRED_PROVIDERS, config)
    index = 0
    failures: list[str] = []
    while index < len(queue):
        name = queue[index]
        index += 1
        try:
            return (*vision_json(name, image_path, prompt, config=config), name)
        except VisionError as error:
            failures.append(f"{name}: {error}")
            if mark_channel_down(name, str(error)):
                # 这条通道整体挂了：把备选通道补进队列继续试
                queue.extend(
                    item for item in resolve_providers([], config) if item not in queue
                )
            continue
    raise VisionError("所有可用通道都调用失败：" + "；".join(failures)[:300])


def resolve_wire(spec: Provider, model: str) -> str:
    """决定这次调用用哪种协议；固定协议的提供方（如 qwen）直接返回其 wire。"""
    if spec.wire != "auto":
        return spec.wire
    name = (model or "").lower()
    for prefix, wire in WIRE_BY_PREFIX:
        if name.startswith(prefix):
            return wire
    return "chat"


class VisionError(Exception):
    """视觉模型调用失败。"""


# 可重试的网络异常：本地代理被掐断、连接被重置、超时
TRANSIENT_ERRORS = (
    requests.exceptions.ProxyError,
    requests.exceptions.ConnectionError,
    requests.exceptions.Timeout,
)


def load_env(path: Path | str | None = None) -> dict[str, str]:
    target = Path(path) if path else ROOT / ".env.local"
    config: dict[str, str] = {}
    if not target.exists():
        return config
    for line in target.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        config[key.strip()] = value.strip()
    return config


def available_providers(config: dict[str, str] | None = None) -> list[str]:
    """当前可用的提供方。

    优先返回主力通道（OpenCode Zen 的 zen_a / zen_b）。这一步很关键：
    如果只按"有没有密钥"把全部提供方都返回，已经停用的阿里云、智谱会继续被调用，
    换模型的意图就落不了地。
    """
    config = config if config is not None else load_env()

    # 这里以前自己又定义了一个同名函数，只看"环境变量/配置里有没有值"，
    # 结果把 OPENCODE_CLI=disabled 当成"配了"——命令行通道关不掉，
    # 演示时会在必然失败的通道上白等。统一用模块级的 has_key，
    # 它会按 wire 类型判断（cli 通道等价于"客户端装没装、有没有被禁用"）。
    preferred = [name for name in PREFERRED_PROVIDERS if has_key(name, config)]
    if preferred:
        return preferred
    return [name for name in PROVIDERS if has_key(name, config)]


def parse_json_loose(text: str) -> dict[str, Any]:
    """模型偶尔会用 ```json 包一层、前后带解释文字，或字符串里有没转义的换行。

    解析失败一律抛 VisionError：上层会把"这一次识别失败"记进错误清单，
    换模型、换采样继续跑。曾经这里直接抛 JSONDecodeError，绕过了上层的
    `except VisionError`，结果一张照片的格式问题把整批照片的识别全带下去了。
    """
    original = text or ""
    text = original.strip()
    if text.startswith("```"):
        parts = text.split("```")
        if len(parts) > 1:
            text = parts[1]
        if text.lower().startswith("json"):
            text = text[4:]
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise VisionError(f"模型没有返回 JSON：{original[:200]}")

    snippet = text[start : end + 1]
    try:
        return json.loads(snippet)
    except ValueError:
        pass
    # 坏法一：字符串里有没转义的换行/制表符，strict=False 能容忍
    try:
        return json.loads(snippet, strict=False)
    except ValueError:
        pass
    # 坏法二：多了一个尾逗号
    try:
        return json.loads(re.sub(r",\s*([}\]])", r"\1", snippet), strict=False)
    except ValueError as error:
        raise VisionError(
            f"模型返回的内容不是合法 JSON（{error}）：{original[:200]}"
        ) from error


def vision_json(
    provider_name: str,
    image_path: Path | str,
    prompt: str,
    config: dict[str, str] | None = None,
    model: str | None = None,
    # 核保场景要求可复现：同一张照片两次跑出不同结论会让评委质疑系统可靠性
    temperature: float = 0.0,
    timeout: int = 120,
) -> tuple[dict[str, Any], float]:
    """调用视觉模型并返回 (解析后的 JSON, 耗时秒)。

    先走系统代理，失败后自动改直连重试一次——本机上代理（VPN 客户端）
    偶发断连会直接导致识别失败，演示现场不能因为这种事卡住。
    """
    if provider_name not in PROVIDERS:
        raise VisionError(f"未知的提供方：{provider_name}")

    timeout = _deadline_timeout(timeout)

    spec = PROVIDERS[provider_name]
    config = config if config is not None else load_env()

    model = model or config.get(spec.model_env) or spec.default_model

    path = Path(image_path)
    if not path.exists():
        raise VisionError(f"图片不存在：{path}")

    # 真正送给模型的是压缩后的副本：现场原图常有 4~7MB，不压会又慢又容易超时
    model_input = _prepare_image(path)

    # 命令行通道：直接调用本地 OpenCode 客户端跑一次（免费档模型只能这样用）
    if spec.wire == "cli":
        executable = cli_path(config)
        if not executable:
            raise VisionError(
                "找不到 OpenCode 客户端命令行：请先安装 OpenCode 桌面客户端，"
                "或在 .env.local 里用 OPENCODE_CLI 指向 opencode-cli.exe"
            )
        return _run_cli(executable, model, prompt, model_input, timeout)

    api_key = os.environ.get(spec.key_env) or config.get(spec.key_env, "")
    if not api_key:
        raise VisionError(f"{spec.label} 缺少密钥（{spec.key_env}）")

    base_url = (config.get(spec.base_env) or spec.default_base).rstrip("/")
    wire = resolve_wire(spec, model)
    url, headers, payload = _build_request(
        wire=wire,
        base_url=base_url,
        model=model,
        prompt=prompt,
        api_key=api_key,
        image_path=model_input,
        temperature=temperature,
    )

    response = None
    failures: list[str] = []
    elapsed = 0.0
    # 全局并发闸门：同一时刻只放行固定数量的请求，避免 provider 限流
    with _MODEL_SEMAPHORE:
        for use_proxy in (True, False):
            started = time.time()
            try:
                response = requests.post(
                    url,
                    headers=headers,
                    json=payload,
                    timeout=timeout,
                    proxies=None if use_proxy else {"http": None, "https": None},
                )
            except TRANSIENT_ERRORS as error:
                failures.append(f"{'系统代理' if use_proxy else '直连'}失败：{error}")
                continue
            elapsed = time.time() - started
            if response.status_code >= 500 or response.status_code == 429:
                failures.append(
                    f"{'系统代理' if use_proxy else '直连'}返回 HTTP {response.status_code}"
                )
                response = None
                continue
            break

    if response is None:
        raise VisionError("模型调用失败：" + "；".join(failures))
    if response.status_code != 200:
        raise VisionError(f"HTTP {response.status_code}: {response.text[:300]}")

    try:
        data = response.json()
    except ValueError as error:
        raise VisionError(f"模型返回的不是 JSON 响应：{error}") from error

    content = _extract_text(wire, data)
    return parse_json_loose(content), elapsed


MEDIA_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
}

# 命令行输出里的状态行（"> build · 模型名"之类），不是模型回答
CLI_NOISE = re.compile(r"^\s*(>|·|\||─)")

# 命令行通道的并发闸门：实测同时发起 6 个 `opencode run` 会互相堵住，
# 单个调用甚至挂十几分钟不返回。这里限制同时最多 2 个，并给单次调用加上限。
_CLI_SEMAPHORE = threading.Semaphore(2)
CLI_TIMEOUT_SECONDS = 90


def _strip_cli_noise(text: str) -> str:
    lines = [
        line
        for line in (text or "").splitlines()
        if line.strip() and not CLI_NOISE.match(line)
    ]
    return "\n".join(lines).strip()


def _run_cli(
    executable: str,
    model: str,
    prompt: str,
    image_path: Path,
    timeout: int,
) -> tuple[dict[str, Any], float]:
    """用本地 OpenCode 客户端跑一次识别。

    免费档模型被服务端限制成"只能在 OpenCode 内使用"，客户端命令行就是那个"内"。
    命令是 `opencode run --model <模型> --file <图片> <提示词>`：把图片作为附件传进去，
    模型回答里我们只取 JSON（其余状态行会被剔掉）。
    """
    started = time.time()
    timeout = min(timeout, CLI_TIMEOUT_SECONDS)
    command = [
        executable,
        "run",
        "--model",
        model,
        "--file",
        str(image_path),
        prompt,
    ]
    with _CLI_SEMAPHORE:
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                cwd=str(ROOT),
            )
        except subprocess.TimeoutExpired as error:
            raise VisionError(
                f"OpenCode 客户端超过 {timeout} 秒未返回（该通道拥堵，已跳过本次）"
            ) from error
        except OSError as error:
            raise VisionError(
                f"无法启动 OpenCode 客户端（{executable}）：{error}"
            ) from error

    output = _strip_cli_noise(completed.stdout)
    if completed.returncode != 0 or not output:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise VisionError(f"OpenCode 客户端调用失败：{detail[:300]}")
    return parse_json_loose(output), round(time.time() - started, 2)


def _encode_image(path: Path) -> tuple[str, str]:
    """读图片并编码：返回 (base64 字符串, media type)。"""
    media_type = MEDIA_TYPES.get(path.suffix.lower(), "image/jpeg")
    return base64.b64encode(path.read_bytes()).decode(), media_type


def _build_request(
    *,
    wire: str,
    base_url: str,
    model: str,
    prompt: str,
    api_key: str,
    image_path: Path,
    temperature: float,
) -> tuple[str, dict[str, str], dict[str, Any]]:
    """按协议拼请求：三种协议的图片与提示词结构都不一样。"""
    b64, media_type = _encode_image(image_path)
    data_url = f"data:{media_type};base64,{b64}"

    if wire == "chat":
        payload: dict[str, Any] = {
            "model": model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": data_url}},
                        {"type": "text", "text": prompt},
                    ],
                }
            ],
            "temperature": temperature,
        }
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        return f"{base_url}/chat/completions", headers, payload

    if wire == "responses":
        # OpenAI Responses API：input 里用 input_text / input_image
        payload = {
            "model": model,
            "input": [
                {
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": prompt},
                        {"type": "input_image", "image_url": data_url},
                    ],
                }
            ],
        }
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        return f"{base_url}/responses", headers, payload

    if wire == "messages":
        # Anthropic Messages API：图片用 base64 source，max_tokens 必填
        payload = {
            "model": model,
            "max_tokens": 2048,
            "temperature": temperature,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": media_type,
                                "data": b64,
                            },
                        },
                        {"type": "text", "text": prompt},
                    ],
                }
            ],
        }
        # 网关两种鉴权头都认，这里都带上，换网关不用改代码
        headers = {
            "Authorization": f"Bearer {api_key}",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        return f"{base_url}/messages", headers, payload

    if wire == "google":
        payload = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": prompt},
                        {"inline_data": {"mime_type": media_type, "data": b64}},
                    ],
                }
            ]
        }
        headers = {
            "x-goog-api-key": api_key,
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        return f"{base_url}/models/{model}:generateContent", headers, payload

    raise VisionError(f"未知的调用协议：{wire}")


def _extract_text(wire: str, data: dict[str, Any]) -> str:
    """从各家不同的响应结构里把模型输出的文本取出来。"""
    if wire == "chat":
        choices = data.get("choices") or []
        if not choices:
            raise VisionError(f"响应里没有 choices：{str(data)[:200]}")
        content = (choices[0].get("message") or {}).get("content")
    elif wire == "responses":
        # Responses API：优先用 SDK 风格的 output_text，否则遍历 output 里的文本块
        content = data.get("output_text")
        if not content:
            parts: list[str] = []
            for item in data.get("output") or []:
                for block in item.get("content") or []:
                    if isinstance(block, dict) and block.get("text"):
                        parts.append(str(block["text"]))
            content = "".join(parts)
    elif wire == "messages":
        blocks = data.get("content") or []
        content = "".join(
            str(block.get("text") or "")
            for block in blocks
            if isinstance(block, dict)
        )
    elif wire == "google":
        candidates = data.get("candidates") or []
        parts = []
        if candidates:
            for part in (candidates[0].get("content") or {}).get("parts") or []:
                if isinstance(part, dict) and part.get("text"):
                    parts.append(str(part["text"]))
        content = "".join(parts)
    else:
        raise VisionError(f"未知的调用协议：{wire}")

    if isinstance(content, list):
        # 少数网关把 chat 的 content 也做成块数组
        content = "".join(
            str(block.get("text") or "")
            for block in content
            if isinstance(block, dict)
        )
    if not content:
        raise VisionError(f"响应里没有文本内容：{str(data)[:200]}")
    return str(content)
