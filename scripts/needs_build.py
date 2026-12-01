"""判断前端要不要重新构建。

为什么需要它：启动脚本原来只看 `.next/BUILD_ID` 在不在，改了代码之后
因为文件还在，就直接跳过构建、跑的还是旧版——修好的问题看不到效果。
这里改成比时间：源码比构建产物新就返回 0（需要重建），否则返回 1。

用法（启动脚本里调用）：python -X utf8 scripts/needs_build.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD_STAMP = ROOT / ".next" / "BUILD_ID"
WATCH = ("src", "public", "next.config.ts", "package.json", "postcss.config.mjs")


def newest_mtime(path: Path) -> float:
    if not path.exists():
        return 0.0
    if path.is_file():
        return path.stat().st_mtime
    newest = 0.0
    for item in path.rglob("*"):
        if item.is_file() and "node_modules" not in item.parts:
            try:
                newest = max(newest, item.stat().st_mtime)
            except OSError:
                continue
    return newest


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass
    if not BUILD_STAMP.exists():
        print("还没有构建产物，需要构建")
        return 0
    built_at = BUILD_STAMP.stat().st_mtime
    newest_source = max(newest_mtime(ROOT / item) for item in WATCH)
    if newest_source > built_at:
        print("源码比上次构建新，需要重新构建")
        return 0
    print("构建产物是最新的，跳过构建")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
