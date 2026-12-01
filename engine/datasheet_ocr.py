"""读图片型厂商数据表 PDF：渲染成图 → 多模态模型抄原文 → 确定性代码抽参数。

为什么需要它：主流厂商（隆基、晶澳等）的数据表是排版好的图片型 PDF，
pypdf 抽出来的文本只有几个字符，抗风压 / 雪荷载根本读不到。
但数据表里明明写着"Front Side Maximum Static Loading 5400Pa"这类参数。

做法上刻意分成两步，**不让模型直接给结论**：
  1. 模型只做 OCR，把图上与机械载荷有关的原文逐字抄出来；
  2. 数值由 `extract_mechanical_loads()` 用确定性规则从抄出来的文本里抽。
实测这一步很关键：直接问模型"风压多少、雪压多少"，它会把
"Min Designed Mechanical Load 1600Pa/1600Pa"当成答案；让它抄原文再由代码抽取，
得到的才是 "Front Side 5400Pa / Rear Side 2400Pa"。

识别结果按 PDF 内容哈希缓存，同一份数据表只花一次模型调用。
"""

from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any

from .component_lookup import extract_mechanical_loads

ROOT = Path(__file__).resolve().parents[1]
CACHE_FILE = ROOT / "data" / "cache" / "datasheet-ocr.json"
MAX_PAGES = 3  # 机械载荷一般在前两页，最多翻三页就够
# 提示词或渲染倍率一改，旧缓存就不该继续用（否则改了提示词也不生效），
# 把版本号并进哈希键即可自动失效。
CACHE_VERSION = 2

OCR_PROMPT = """这是一张光伏组件厂商数据表的截图。请把图上**机械参数 / 机械载荷 /
Mechanical Parameters / Mechanical Characteristics / Mechanical Loading**整块内容
**逐行逐字**抄写出来，一行都不要漏，只输出 JSON：
{
  "lines": ["原样抄写的文本行", "..."],
  "found": true 或 false
}
要求：
1. 只抄图上原文，不要翻译、不要解释、不要换算单位、不要总结；
2. 整块抄完，不要只挑几行。特别注意不要漏掉这几类行：
   - Front Side Maximum Static Loading 5400Pa
   - Rear Side Maximum Static Loading 2400Pa
   - Min Designed Mechanical Load 1600Pa/1600Pa
   - Hailstone Test 25mm Hailstone at the speed of 23m/s
   - 正面 / 背面 最大静态载荷、冰雹测试
3. 数字与单位照抄（5400Pa、5.4kPa 都照原样写，不要换算）；
4. 图上没有机械载荷内容时，lines 填空数组、found 填 false，不要猜。"""


def _load_cache() -> dict[str, Any]:
    if not CACHE_FILE.exists():
        return {}
    try:
        data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_cache(cache: dict[str, Any]) -> None:
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    CACHE_FILE.write_text(
        json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8"
    )


def _render_pages(pdf_bytes: bytes, limit: int) -> list[Path]:
    """把 PDF 前几页渲染成 PNG。用 pypdfium2，不依赖本机装没装 poppler。"""
    try:
        import pypdfium2 as pdfium
    except ImportError:  # pragma: no cover - 缺依赖时由调用方降级
        return []

    workdir = Path(tempfile.mkdtemp(prefix="datasheet-ocr-"))
    paths: list[Path] = []
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(pdf_bytes)
        temp_pdf = Path(handle.name)
    try:
        document = pdfium.PdfDocument(str(temp_pdf))
        try:
            for index in range(min(limit, len(document))):
                # 数据表字号很小，2 倍渲染会丢字（实测漏抄 Rear Side 那行），这里提到 3 倍
                image = document[index].render(scale=3.0).to_pil()
                target = workdir / f"page-{index + 1}.png"
                image.save(target)
                paths.append(target)
        finally:
            # Windows 上 pdfium 不显式关闭时仍占着这个临时文件，删不掉
            document.close()
    finally:
        try:
            temp_pdf.unlink(missing_ok=True)
        except OSError:
            pass  # 临时文件删不掉不影响结果，交给系统清理
    return paths


def read_loads_from_pdf(pdf_bytes: bytes, source: str = "") -> dict[str, Any]:
    """从图片型数据表里读出机械载荷参数；读不出来就如实返回 None。"""
    digest = hashlib.sha256(
        pdf_bytes + f"|v{CACHE_VERSION}".encode()
    ).hexdigest()[:20]
    cache = _load_cache()
    cached = cache.get(digest)
    if cached:
        cached = dict(cached)
        cached["from_cache"] = True
        return cached

    result: dict[str, Any] = {
        "wind_pa": None,
        "snow_pa": None,
        "hail_mm": None,
        "quote": "",
        "ocr_pages": 0,
        "ocr_channel": "",
        "ocr_lines": [],
        "cache_version": CACHE_VERSION,
        "from_cache": False,
    }
    paths = _render_pages(pdf_bytes, MAX_PAGES)
    if not paths:
        result["_error"] = "no_renderer"
        return result

    try:
        from vision.vlm import VisionError, load_env, vision_json_resilient
    except ImportError:  # pragma: no cover
        result["_error"] = "no_vision_module"
        return result

    config = load_env()
    lines: list[str] = []
    for path in paths:
        try:
            data, _elapsed, channel = vision_json_resilient(
                path, OCR_PROMPT, config=config
            )
        except VisionError:
            continue
        result["ocr_pages"] += 1
        result["ocr_channel"] = channel
        page_lines = data.get("lines") or []
        if isinstance(page_lines, str):
            page_lines = [page_lines]
        lines.extend(str(item) for item in page_lines if str(item).strip())
        loads = extract_mechanical_loads("\n".join(lines))
        if loads.get("wind_pa") and loads.get("snow_pa"):
            break  # 两项都拿到了，不必再翻后面的页

    loads = extract_mechanical_loads("\n".join(lines))
    result.update(
        {
            "wind_pa": loads.get("wind_pa"),
            "snow_pa": loads.get("snow_pa"),
            "hail_mm": loads.get("hail_mm"),
            "quote": loads.get("quote", ""),
            "ocr_lines": [line[:120] for line in lines[:40]],
        }
    )
    result["source"] = source
    cache[digest] = {key: value for key, value in result.items() if key != "from_cache"}
    # 顺手清掉旧版本留下的记录，避免同一个文件在缓存里躺两份
    for key in [
        key
        for key, value in cache.items()
        if isinstance(value, dict) and value.get("cache_version") != CACHE_VERSION
    ]:
        cache.pop(key, None)
    _save_cache(cache)
    return result
