"""把 .bat 文件统一成 cmd 能读的样子：**纯 ASCII + CRLF 行尾**。

为什么需要这个：cmd.exe 按 OEM 代码页（这台机器是 GBK）读批处理文件。
用编辑器/工具写成 UTF-8 中文、或者只写 LF 换行，双击时就会出现
"'t' 不是内部或外部命令""'package.json' 不是内部或外部命令"这类解析错误。
中文提示交给 Python 脚本打印（用 -X utf8），.bat 里只留英文。

用法：python -X utf8 scripts/fix_bat_crlf.py            # 修仓库里的 .bat（含 docs/ 模板）
      python -X utf8 scripts/fix_bat_crlf.py <目录或文件> # 修指定位置（材料包里也能用）
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TARGETS = (ROOT / "启动核保系统.bat", ROOT / "docs" / "决赛材料包" / "一键自检.bat")


def fix(path: Path) -> bool:
    data = path.read_bytes()
    non_ascii = [b for b in data if b > 127]
    if non_ascii:
        print(f"  [注意] {path.name} 里有 {len(non_ascii)} 个非 ASCII 字节，需要先把中文改成英文")
        print(f"         位置示例：{data[max(0, data.index(non_ascii[0]) - 30): data.index(non_ascii[0]) + 30]!r}")
        return False
    text = data.decode("ascii")
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
    if normalized.encode("ascii") == data:
        print(f"  [已是] {path.name}")
        return True
    path.write_bytes(normalized.encode("ascii"))
    print(f"  [已修] {path.name}：行尾统一成 CRLF")
    return True


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    arguments = sys.argv[1:]
    targets: list[Path] = []
    if arguments:
        for raw in arguments:
            candidate = Path(raw)
            targets.extend(sorted(candidate.rglob("*.bat")) if candidate.is_dir() else [candidate])
    else:
        targets = list(DEFAULT_TARGETS)

    print(f"检查 {len(targets)} 个 .bat 文件")
    ok = True
    for target in targets:
        if not target.exists():
            print(f"  [跳过] 找不到 {target}")
            continue
        ok = fix(target) and ok
    print("\n[通过] .bat 都是纯 ASCII + CRLF" if ok else "\n[需处理] 见上面的提示")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
