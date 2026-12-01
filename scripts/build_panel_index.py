"""从 ENF 组件库的列表页建"型号 → 产品页"本地索引。

为什么需要它：命题要求"组件型号 → 公开抗灾参数"，而 ENF 的站内搜索是按厂商名的，
不能按型号搜（实测 `?query=` / `?q=` 参数都不生效）。所以改成把列表页翻一遍建索引，
以后查型号就是本地命中，不用每次都上网。

用法：
    python -X utf8 scripts/build_panel_index.py                # 增量续爬（默认每次 40 页）
    python -X utf8 scripts/build_panel_index.py --pages 120    # 本次最多爬 120 页
    python -X utf8 scripts/build_panel_index.py --all          # 一直爬到最后一页
    python -X utf8 scripts/build_panel_index.py --show         # 只看现有索引统计

索引落在 data/cache/enf-panel-index.json，含每页进度，可以断点续爬。
ENF 的 robots.txt 写了 Crawl-delay: 3，这里按 3 秒一页的节奏爬，不做并发。
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX_FILE = ROOT / "data" / "cache" / "enf-panel-index.json"

# 站点按可用性自动切换：英文站对非浏览器请求返回 403，中文站正常且每页 40 个型号。
SITES = {
    "enfsolar": "https://www.enfsolar.com/pv/panel",
    "enf-cn": "https://www.enf.com.cn/pv/panel",
}
BASE = SITES["enfsolar"]
# ENF 的 robots.txt 写的是 Crawl-delay: 3，但实测按 3 秒爬到第 42 页就被 429 限流，
# 所以默认放宽到 6 秒；被限流时再退避重试。
CRAWL_DELAY = 6.0
RATE_LIMIT_BACKOFF = 90.0
MAX_RETRIES = 3
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)


def http_get(url: str, timeout: int = 60) -> str:
    # ENF 的列表页未压缩时有 500KB~600KB，单页可能要 40~60 秒；
    # 带上 gzip 后通常只有约 40KB，既能显著提速，也减少被限流的概率。
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept-Encoding": "gzip, deflate",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read()
        encoding = (response.headers.get("Content-Encoding") or "").lower()
        if encoding == "gzip":
            raw = gzip.decompress(raw)
        elif encoding == "deflate":
            raw = zlib.decompress(raw)
        return raw.decode("utf-8", "ignore")


def plain_text(html: str) -> str:
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = text.replace("&nbsp;", " ").replace("&amp;", "&")
    return re.sub(r"\s+", " ", text)


# 卡片里型号写在 h2 里，形如 <a href="/pv/panel-datasheet/..."><h2 ...>RS8I-M-DG 565-590W</h2>
CARD_RE = re.compile(
    r'href="(/pv/panel-datasheet/[^"]+)"[^>]*>\s*<h2[^>]*>(.*?)</h2>', re.S
)
# 中文站把型号写在图片的 alt 里：<a href="/pv/panel-datasheet/...">…<img alt="GKA144N 600-620W Pro" …>
CARD_ALT_RE = re.compile(
    r'(?s)href="(/pv/panel-datasheet/[^"]+)"[^>]*>.{0,2000}?alt="([^"]+)"'
)
# 型号主干：去掉后面的功率区间（" 565-590W" / "(565-590W)" 这类）
POWER_TAIL_RE = re.compile(r"[\s\(（]+\d{3,4}\s*[-~～]\s*\d{3,4}\s*[Ww]p?[\)）]?\s*$")
POWER_ONE_RE = re.compile(r"[\s\(（]+(?:最高|max\.?)?\s*\d{3,4}\s*[Ww]p?[\)）]?\s*$", re.I)


def parse_cards(html: str) -> list[dict[str, str]]:
    """从列表页抽出 (产品页链接, 型号, 厂商) 三元组。

    型号直接取卡片标题（h2），比从整页文本里猜型号准得多：
    整页文本里混着 TOPCon、IEC61215 这类技术词，还有图片的 URL 片段。
    """
    out: list[dict[str, str]] = []
    matches = [(m.group(1), m.group(2)) for m in CARD_RE.finditer(html)]
    if not matches:
        # 中文站结构：型号在 img 的 alt 里
        matches = [(m.group(1), m.group(2)) for m in CARD_ALT_RE.finditer(html)]
    for link, raw_title in matches:
        title = re.sub(r"\s+", " ", plain_text(raw_title)).strip()
        if not title or len(title) < 4:
            continue
        core = POWER_TAIL_RE.sub("", title)
        core = POWER_ONE_RE.sub("", core).strip()
        out.append({"model": title, "core": core or title, "url": link, "vendor": ""})
    # 同一链接只留一条
    seen: set[str] = set()
    unique: list[dict[str, str]] = []
    for item in out:
        if item["url"] in seen:
            continue
        seen.add(item["url"])
        unique.append(item)
    return unique


def load_index() -> dict:
    if INDEX_FILE.exists():
        try:
            return json.loads(INDEX_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    return {"version": 1, "last_page": 0, "total_pages": None, "entries": []}


def save_index(index: dict) -> None:
    INDEX_FILE.parent.mkdir(parents=True, exist_ok=True)
    INDEX_FILE.write_text(
        json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8"
    )


def detect_total_pages(html: str) -> int | None:
    pages = [int(item) for item in re.findall(r"pv/panel\?page=(\d+)", html)]
    return max(pages) if pages else None


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    parser = argparse.ArgumentParser()
    parser.add_argument("--pages", type=int, default=40, help="本次最多爬多少页")
    parser.add_argument("--all", action="store_true", help="一直爬到最后")
    parser.add_argument("--show", action="store_true", help="只看现有索引统计")
    parser.add_argument("--delay", type=float, default=CRAWL_DELAY)
    parser.add_argument(
        "--site",
        default="enf-cn",
        choices=sorted(SITES),
        help="列表页站点：英文站对脚本请求返回 403，默认用中文站",
    )
    args = parser.parse_args()

    index = load_index()
    entries: list[dict] = index.get("entries") or []
    known = {item["url"] for item in entries}
    # 两个站的每页条数不同（英文站 20 条、中文站 40 条），页码不能混用，
    # 所以按站分别记进度；entries 里按产品页 URL 去重，两边可以叠加。
    progress: dict[str, int] = index.get("progress") or {}
    if "progress" not in index and index.get("last_page"):
        progress["enfsolar"] = int(index["last_page"])
    index["progress"] = progress

    if args.show:
        print(f"索引文件：{INDEX_FILE}")
        print(f"总页数：{index.get('total_pages') or '未知'}")
        for name, done in sorted(progress.items()):
            print(f"  {name} 已爬 {done} 页")
        print(f"收录型号：{len(entries)} 条")
        for item in entries[:10]:
            print(f"  {item['model']:<32s} {item['url']}")
        return 0

    global BASE
    BASE = SITES[args.site]
    # 两个站的分页内容一致（实测第 1、2 页的型号与顺序完全相同），
    # 所以新站点的起点直接接在"目前爬到哪儿"之后，不用从第 1 页重爬。
    done = max([int(value or 0) for value in progress.values()] + [0])
    start = int(progress.get(args.site) or done) + 1
    limit = None if args.all else args.pages
    page = start
    added = 0
    empty_streak = 0

    while True:
        if limit is not None and page - start >= limit:
            break
        total = index.get("total_pages")
        if total and page > int(total):
            print(f"已到最后一页（共 {total} 页），停止")
            break

        url = BASE if page == 1 else f"{BASE}?page={page}"
        html = ""
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                html = http_get(url)
                break
            except urllib.error.HTTPError as error:
                if error.code == 429 and attempt < MAX_RETRIES:
                    print(
                        f"第 {page} 页被限流（429），等 {RATE_LIMIT_BACKOFF:.0f} 秒后重试"
                        f"（第 {attempt} 次）"
                    )
                    time.sleep(RATE_LIMIT_BACKOFF)
                    continue
                print(
                    f"第 {page} 页抓取失败：HTTP {error.code}，停止"
                    "（索引进度已保存，稍后重跑即可续爬）"
                )
                break
            except (urllib.error.URLError, TimeoutError, OSError) as error:
                print(f"第 {page} 页抓取失败：{type(error).__name__} {error}，停止（下次可续爬）")
                break
        if not html:
            break

        if not total:
            detected = detect_total_pages(html)
            if detected:
                index["total_pages"] = detected
                print(f"识别到总页数：{detected}")

        cards = parse_cards(html)
        fresh = [item for item in cards if item["url"] not in known]
        for item in fresh:
            known.add(item["url"])
            entries.append(item)
        added += len(fresh)
        empty_streak = empty_streak + 1 if not fresh else 0

        print(
            f"第 {page:>4d} 页：卡片 {len(cards):>3d} 条，新增 {len(fresh):>3d} 条，"
            f"累计 {len(entries)} 条"
        )

        index["last_page"] = page
        progress[args.site] = page
        index["entries"] = entries
        save_index(index)

        if empty_streak >= 3:
            print("连续 3 页没有新增，判定已到末尾，停止")
            break

        page += 1
        time.sleep(max(0.0, args.delay))

    index["entries"] = entries
    save_index(index)
    print()
    print(
        f"完成：本次新增 {added} 条，索引共 {len(entries)} 条；"
        f"{args.site} 进度 {progress.get(args.site, 0)} 页"
    )
    print(f"索引文件：{INDEX_FILE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
