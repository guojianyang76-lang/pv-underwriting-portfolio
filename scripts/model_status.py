"""打印"现在系统实际会用哪些模型"——只看本地配置，不发任何请求、不花钱。

用法：
    python scripts/model_status.py

回答三个问题：
1. 本机配了哪几把密钥（只显示变量名，不显示密钥内容）
2. 每个识别档位会依次调用哪些通道与模型
3. OpenCode Zen 上一次探测的结论（如果跑过 scripts/zen_probe.py）
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from vision.engine import DEFAULT_TIER, TIERS  # noqa: E402
from vision.vlm import (  # noqa: E402
    LEGACY_PROVIDERS,
    PREFERRED_PROVIDERS,
    PROVIDERS,
    has_key,
    load_env,
    resolve_wire,
)

PROBE_FILE = ROOT / "tmp" / "zen_probe_all.json"
PROBE_FILE_SHORT = ROOT / "tmp" / "zen_probe.json"
CACHE_DIR = ROOT / "data" / "cache" / "recognitions"


def recent_channel_errors(limit: int = 60) -> dict[str, str]:
    """从最近的识别缓存里读出各通道的真实表现。

    缓存里记着每次调用成功还是失败、失败原因是什么——不用再花钱发请求，
    就能看出"哪条通道其实已经欠费/未开通"。只在缓存携带错误信息时才有输出。
    """
    if not CACHE_DIR.exists():
        return {}
    files = sorted(
        (path for path in CACHE_DIR.glob("*.json")), key=lambda p: p.stat().st_mtime, reverse=True
    )[:limit]

    status: dict[str, str] = {}
    for path in files:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        healthy = {sample.get("provider") for sample in payload.get("samples") or []}
        for name in healthy:
            status.setdefault(str(name), "")
        for key, message in (payload.get("errors") or {}).items():
            name = str(key).split("#")[0].split(":")[0]
            if not name or name == "fallback" or name in status:
                continue
            status[name] = str(message)[:110]
    return status


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    config = dict(load_env())
    for name in PROVIDERS.values():
        if os.environ.get(name.key_env):
            config[name.key_env] = os.environ[name.key_env]

    print("=" * 64)
    print("一、本机已配置的密钥")
    print("=" * 64)
    for name, spec in PROVIDERS.items():
        mark = "已配置" if has_key(name, config) else "未配置"
        print(f"  {name:8} {spec.label:24} {spec.key_env:20} {mark}")
    for extra in ("HUAFENG_API_KEY",):
        mark = "已配置" if config.get(extra) or os.environ.get(extra) else "未配置"
        print(f"  {'天气':8} {'华风爱科气象数据':24} {extra:20} {mark}")

    print()
    print("=" * 64)
    print("二、每个档位实际会调用的模型（按顺序，前面失败才走后面）")
    print("=" * 64)
    for tier_name, spec in TIERS.items():
        default_mark = "（默认档）" if tier_name == DEFAULT_TIER else ""
        print(f"  {spec.label}{default_mark}　采样 {spec.samples} 次")
        for provider, model in spec.models.items():
            configured = has_key(provider, config)
            wire = resolve_wire(PROVIDERS[provider], model)
            state = "可用" if configured else "缺密钥"
            print(f"    主力  {provider:8} {model:26} 协议 {wire:9} {state}")
        for provider, model in spec.fallback.items():
            configured = has_key(provider, config)
            state = "可用" if configured else "缺密钥"
            wire = resolve_wire(PROVIDERS[provider], model)
            print(f"    备用  {provider:8} {model:26} 协议 {wire:9} {state}")
        print()

    print("=" * 64)
    print("三、当前实际生效的通道")
    print("=" * 64)
    primary = [name for name in PREFERRED_PROVIDERS if has_key(name, config)]
    backup = [name for name in LEGACY_PROVIDERS if has_key(name, config)]
    if primary:
        print(f"  主力通道：{'、'.join(primary)}")
    else:
        print("  主力通道：未配置（OpenCode Zen 需要先在 .env.local 放 OPENCODE_API_KEY）")
    print(f"  备用通道：{'、'.join(backup) if backup else '未配置'}")
    if primary and not backup:
        print("  注意：只有主力通道，一旦它不可用就没有兜底了")
    if not primary and backup:
        print("  说明：主力不可用时自动走备用通道，核保链路不受影响")

    # 最近一次识别里各通道的真实表现（从缓存文件里翻，不用再发请求）
    recent = recent_channel_errors()
    if recent:
        print()
        print("  最近一次识别中各通道的表现：")
        for name, reason in sorted(recent.items()):
            if reason:
                print(f"    {name:8} 失败：{reason}")
            else:
                print(f"    {name:8} 正常返回结果")

    probe = PROBE_FILE if PROBE_FILE.exists() else PROBE_FILE_SHORT
    if probe.exists():
        print()
        print("=" * 64)
        print(f"四、OpenCode Zen 上次探测结论（{probe.relative_to(ROOT)}）")
        print("=" * 64)
        payload = json.loads(probe.read_text(encoding="utf-8"))
        usable = [row for row in payload.get("results") or [] if row.get("vision")]
        blocked = [row for row in payload.get("results") or [] if not row.get("vision")]
        if usable:
            print("  能读图：")
            for row in usable:
                print(f"    {row['model']}（{row['seconds']}s）")
        print(f"  其余 {len(blocked)} 个模型不可用（未开通 / 余额不足 / 免费档限制）")
    else:
        print()
        print("  （还没跑过 scripts/zen_probe.py，无法判断 Zen 上哪些模型能用）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
