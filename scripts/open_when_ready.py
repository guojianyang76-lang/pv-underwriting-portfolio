"""等服务真的能打开页面之后，再打开浏览器。

为什么需要它：启动脚本原来只是"睡 5 秒就打开浏览器"。可是首次启动往往要先装依赖、
再构建（几十秒到几分钟），5 秒时页面还不存在，浏览器打开的就是一个"无法访问"的空白页；
用户以为没起来，关掉重开——第二次因为依赖和构建都有了，5 秒正好够，于是就"第一次不行、第二次行"。
这里改成轮询：页面返回 200 才开浏览器，最多等 5 分钟。
"""

from __future__ import annotations

import sys
import time
import urllib.error
import urllib.request
import webbrowser

URL = "http://localhost:3000"
DEADLINE_SECONDS = 300


def page_ready() -> bool:
    try:
        with urllib.request.urlopen(URL, timeout=4) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass
    started = time.time()
    while time.time() - started < DEADLINE_SECONDS:
        if page_ready():
            webbrowser.open(URL)
            print(f"页面已就绪（等了 {time.time() - started:.0f} 秒），已打开浏览器：{URL}")
            return 0
        time.sleep(2)
    print(f"等了 {DEADLINE_SECONDS} 秒页面还没就绪，请手动打开 {URL}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
