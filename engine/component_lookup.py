"""组件抗灾参数查询：型号 → 公开抗灾参数。

命题要求的链路是"铭牌/设备清单 OCR 出型号 → 查公开参数 → 结合当地气象 → 出险等级"。
这里负责中间那一步，取数顺序：

1. **本地参数库**（data/组件抗灾参数库.xlsx，人工核验过、带来源链接）
2. **本地缓存**（data/cache/components.json，之前联网查到过的）
3. **在线数据源**（目前接入 ENF 组件库：按型号找到产品页 → 取其挂的厂商数据表 PDF →
   从 PDF 里提取雪荷载 / 风压 / 冰雹）
4. **都查不到**：不猜数值，写入"待采集型号"清单，报告里提示人工核查

设计原则与项目一致：查得到就带来源，查不到就说查不到。
"""

from __future__ import annotations

import json
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CACHE_FILE = ROOT / "data" / "cache" / "components.json"
WORKLIST_FILE = ROOT / "data" / "待采集型号.json"
PANEL_INDEX_FILE = ROOT / "data" / "cache" / "enf-panel-index.json"

# 公开查询是 M7 的可选增强项，不能让它把整套核保拖过 3 分钟。
# 本地库/缓存命中不花这个预算；只有需要联网抓产品页时才计时。
DEFAULT_LOOKUP_BUDGET_SECONDS = 8.0

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)

# 逆变器型号的常见特征：查到这些字样说明铭牌读出来的是逆变器，不是组件。
# 逆变器数据表里没有抗冰雹 / 雪荷载这类机械载荷参数，硬套会得出错误结论。
INVERTER_HINTS = (
    "SUN2000",
    "KTL",
    "KTLA",
    # 逆变器品牌（实测铭牌上读到的常是品牌名，不是组件型号）
    "SUNGROW",
    "阳光",
    "HUAWEI",
    "华为",
    "GROWATT",
    "古瑞瓦特",
    "SOLIS",
    "锦浪",
    "GOODWE",
    "固德威",
    "爱士惟",
    "爱士维",
    "艾思玛",
    "上能",
    "科华",
    "特变",
    "首航",
    "三晶",
    "英威腾",
    "科士达",
    "禾望",
    "TESLA",
    "SG",
    "GW",
    "MID",
    "X1-",
    "X3-",
    "SOLAX",
    "GROWATT",
    "GOODWE",
    "SOLIS",
    "FRONIUS",
    "DELTA",
    "SMA",
    "INVERTER",
    "逆变器",
)

# 组件型号的常见特征：厂商前缀 + 功率瓦数后缀
MODULE_HINTS = (
    "JAM",
    "LR",
    "TSM",
    "CS",
    "RSM",
    "JKM",
    "NEOSTAR",
    "HIPEX",
    "DAS-DH",
    "SL",
    "MODULE",
    "MODULE",
    "组件",
)

# 机械载荷参数在公开页面上的写法很杂，实测 ENF 产品页至少出现过这几种：
#   Certified to withstand: wind load (2400 Pascal) and snow load (5400 Pascal).
#   Wind/Snow Load 2400Pa/5400Pa
#   2400Pa wind load & 5400Pa snow load
#   最大雪荷载 5400 Pa / 抗风压 2400 Pa
NUM = r"([0-9]+(?:[.,][0-9]+)?)"
UNIT = r"(kPa|KPa|Pa|帕|kN/m2|kN/m²|kN/㎡)"

COMBINED_PATTERNS = (
    rf"[Ww]ind\s*/?\s*[Ss]now\s*[Ll]oad[^\d]{{0,20}}{NUM}\s*(?:Pa|Pascal|帕)?\s*/\s*{NUM}",
    rf"{NUM}\s*(?:Pa|Pascal|帕)?\s*[Ww]ind\s*[Ll]oad\s*&\s*{NUM}\s*(?:Pa|Pascal|帕)?\s*[Ss]now",
)
SNOW_PATTERNS = (
    rf"[Ss]now\s*[Ll]oad[^\d]{{0,30}}{NUM}\s*(?:Pa|Pascal|帕)?",
    rf"(?:最大)?雪(?:荷)?载[^\d]{{0,20}}{NUM}\s*{UNIT}",
    # 数据表里"正面载荷"就是雪荷载（积雪压在玻璃正面），背面载荷是风压
    rf"(?:[Ff]ront(?:\s*[Ss]ide)?|正面)[^\d]{{0,40}}{NUM}\s*{UNIT}",
)
WIND_PATTERNS = (
    rf"[Ww]ind\s*[Ll]oad[^\d]{{0,30}}{NUM}\s*(?:Pa|Pascal|帕)?",
    rf"(?:最大)?(?:抗)?风(?:压|荷载)[^\d]{{0,20}}{NUM}\s*{UNIT}",
    rf"(?:[Rr]ear(?:\s*[Ss]ide)?|背面)[^\d]{{0,40}}{NUM}\s*{UNIT}",
)
HAIL_PATTERNS = (
    rf"(?:抗)?冰雹[^\d]{{0,30}}{NUM}\s*(?:mm|毫米)",
    rf"[Hh]ail[^\d]{{0,40}}{NUM}\s*mm",
)

# 保留旧名，供 _extract_from_pdf 使用
PATTERNS = {
    "snow_pa": r"(?:Maximum\s+Snow\s+Load|Snow\s+Load)[^\d]{0,24}([\d,\.]+)\s*Pa",
    "wind_pa": r"(?:Maximum\s+Wind\s+Load|Wind\s+Load)[^\d]{0,24}([\d,\.]+)\s*Pa",
    "hail_mm": r"[Hh]ail[^\d]{0,40}?(\d{1,2})\s*mm",
}


def _to_pa(value: str, unit: str | None) -> float:
    """把公开数据里的载荷值统一换算成 Pa。"""
    number = float(str(value).replace(",", ""))
    text = (unit or "").strip().lower()
    if text in {"kpa"} or text.startswith("kn/m"):
        return round(number * 1000, 1)
    return number


def _remaining_time(deadline: float | None) -> float | None:
    if deadline is None:
        return None
    return max(0.0, deadline - time.monotonic())


def _timeout_for(deadline: float | None, cap: int) -> int:
    """把单次网络超时收紧到剩余查询预算内，避免多个候选串行拖时。"""
    remaining = _remaining_time(deadline)
    if remaining is None:
        return cap
    if remaining <= 0:
        return 0
    return max(1, min(cap, int(math.ceil(remaining))))


def _match_text(patterns: tuple[str, ...], text: str) -> tuple[float | None, str]:
    """按一组写法依次匹配，返回（数值, 命中的原文片段）。"""
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.I)
        if not match:
            continue
        groups = match.groups()
        unit = next((g for g in groups[1:] if g), None)
        try:
            return _to_pa(groups[0], unit), re.sub(r"\s+", " ", match.group(0)).strip()[:90]
        except (TypeError, ValueError):
            continue
    return None, ""


def extract_mechanical_loads(text: str) -> dict[str, Any]:
    """从网页 / 数据表文本里提取抗风压、雪荷载、抗冰雹。

    组合写法（"Wind/Snow Load 2400Pa/5400Pa"）优先——先拆组合再单独匹配，
    否则容易把风速里的数字误当成载荷。
    """
    for pattern in COMBINED_PATTERNS:
        match = re.search(pattern, text, flags=re.I)
        if not match:
            continue
        values = [group for group in match.groups() if group]
        if len(values) >= 2:
            return {
                "wind_pa": _to_pa(values[0], None),
                "snow_pa": _to_pa(values[1], None),
                "quote": re.sub(r"\s+", " ", match.group(0)).strip()[:90],
                "hail_mm": None,
            }

    wind, wind_quote = _match_text(WIND_PATTERNS, text)
    snow, snow_quote = _match_text(SNOW_PATTERNS, text)
    hail, hail_quote = _match_text(HAIL_PATTERNS, text)
    return {
        "wind_pa": wind,
        "snow_pa": snow,
        "hail_mm": hail,
        "quote": "；".join(item for item in (wind_quote, snow_quote, hail_quote) if item)[
            :160
        ],
    }


def _html_to_text(raw: bytes) -> str:
    text = raw.decode("utf-8", "ignore")
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = text.replace("&nbsp;", " ").replace("&amp;", "&")
    return re.sub(r"\s+", " ", text)


def _hint_present(text: str, hint: str) -> bool:
    """短英文别名按"词首"匹配，避免 "GW" 命中 "TonGWei" 这种厂商名内部。

    逆变器前缀里 GW（古瑞瓦特）、SG（阳光电源）、SMA 都只有 2~3 个字母，
    直接做子串匹配会把 "Tongwei" 判成逆变器，进而整条量化链路断掉。
    """
    if hint.isascii() and hint.isalnum() and len(hint) <= 4:
        return re.search(rf"(?<![A-Z0-9]){re.escape(hint)}", text) is not None
    return hint in text


def classify_model(model: str) -> str:
    """判断型号是组件还是逆变器：module / inverter / unknown。

    这一步很关键——命题说"从逆变器/组件铭牌提取组件型号"，但实际材料里
    逆变器铭牌给出的是逆变器型号（如华为 SUN2000-110KTL-M2），
    它没有抗风压 / 雪荷载参数可比。判错就会拿逆变器的型号去查组件的参数。
    """
    text = (model or "").upper()
    if not text:
        return "unknown"
    if any(_hint_present(text, hint) for hint in INVERTER_HINTS):
        return "inverter"
    # 组件型号一般以功率瓦数结尾（630W、715、540 等）
    if any(_hint_present(text, hint) for hint in MODULE_HINTS) or re.search(
        r"\d{3,4}\s*(W|MH|HC|MB)?$", text
    ):
        return "module"
    return "unknown"


def _http_get(url: str, timeout: int = 25) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def _load_cache() -> dict[str, Any]:
    if not CACHE_FILE.exists():
        return {}
    try:
        return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_cache(cache: dict[str, Any]) -> None:
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    CACHE_FILE.write_text(
        json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def add_to_worklist(model: str, reason: str = "") -> None:
    """把查不到的型号登记到待采集清单，人工只需补这一条。"""
    items: list[dict[str, Any]] = []
    if WORKLIST_FILE.exists():
        try:
            payload = json.loads(WORKLIST_FILE.read_text(encoding="utf-8"))
            items = payload.get("models") or []
        except (OSError, ValueError):
            items = []
    if all(item.get("model") != model for item in items):
        items.append(
            {
                "model": model,
                "reason": reason,
                "added_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
        )
        WORKLIST_FILE.write_text(
            json.dumps({"models": items}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


def _extract_from_pdf(pdf_bytes: bytes) -> dict[str, Any]:
    """从数据表 PDF 文本里提取三项抗灾参数。

    参数缺失时不要把"没装 PDF 解析库"当成"数据表里没有参数"——
    这两种情况对核保的含义完全不同，所以这里显式返回 `_error`。
    """
    try:
        import io

        from pypdf import PdfReader
    except ImportError:  # pragma: no cover - 运行环境缺少 pypdf
        return {
            "_error": "missing_dependency",
            "_reason": "没有安装 pypdf，无法解析厂商数据表 PDF（pip install pypdf）",
        }

    reader = PdfReader(io.BytesIO(pdf_bytes))
    text = "\n".join((page.extract_text() or "") for page in reader.pages)
    loads = extract_mechanical_loads(text)
    result = {
        "wind_pa": loads.get("wind_pa"),
        "snow_pa": loads.get("snow_pa"),
        "hail_mm": loads.get("hail_mm"),
        "quote": loads.get("quote", ""),
    }
    if result["wind_pa"] or result["snow_pa"]:
        return result

    # 主流厂商的数据表多是"图片型 PDF"：pypdf 只能抽出几个字符，
    # 但图上确实写着 Front/Rear Side Loading。这时走"渲染成图 + 模型抄原文 +
    # 代码抽参数"的兜底通道，仍然不让模型直接给结论。
    if len(text.strip()) < 80:
        from .datasheet_ocr import read_loads_from_pdf

        ocr = read_loads_from_pdf(pdf_bytes, source="厂商数据表 PDF（图片型，经模型 OCR）")
        if ocr.get("wind_pa") or ocr.get("snow_pa") or ocr.get("hail_mm"):
            return {
                "wind_pa": ocr.get("wind_pa"),
                "snow_pa": ocr.get("snow_pa"),
                "hail_mm": ocr.get("hail_mm"),
                "quote": (ocr.get("quote") or "")[:200],
                "ocr": True,
                "ocr_lines": ocr.get("ocr_lines") or [],
            }
    return result


def datasheet_pdf_links(html: str) -> list[str]:
    """产品页上挂的厂商数据表 PDF 链接。"""
    found = re.findall(r'https://[^"\'\s<>]+?\.pdf', html)
    return list(dict.fromkeys(found))


def load_panel_index() -> dict[str, Any]:
    """读取 ENF 组件库的本地型号索引（由 scripts/build_panel_index.py 爬列表页生成）。

    ENF 的站内搜索是按厂商名的，不能按型号搜（实测 query / q 参数都不生效），
    所以改成把列表页翻一遍建索引：以后查型号先命中本地索引，再去抓那一页产品页。
    """
    if not PANEL_INDEX_FILE.exists():
        return {"entries": [], "last_page": 0, "total_pages": None}
    try:
        return json.loads(PANEL_INDEX_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"entries": [], "last_page": 0, "total_pages": None}


def _raw_key(text: str) -> str:
    """型号比较用的归一形式：只留字母数字，全大写。"""
    return re.sub(r"[^A-Za-z0-9]", "", text or "").upper()


def search_panel_index(
    model: str, index: dict[str, Any] | None = None, limit: int = 5
) -> list[dict[str, Any]]:
    """在本地索引里找候选产品页，返回带匹配层级的候选列表。

    匹配层级：
      exact  —— 型号（去掉功率后缀后）完全一致
      family —— 型号主干包含在索引条目里或反之（例如 LR7-72HVD 命中
                ENF 标题里的"【Hi-MO X10】… LR7-72HVD"）

    只在长主干（≥ 6 个字符）上做包含匹配，避免 LR5 这种短前缀乱命中。
    """
    index = index if index is not None else load_panel_index()
    target_keys = {
        key
        for key in (_raw_key(model), _raw_key(_strip_power_suffix(model)))
        if len(key) >= 4
    }
    if not target_keys:
        return []
    long_targets = {key for key in target_keys if len(key) >= 6}

    exact: list[dict[str, Any]] = []
    family: list[dict[str, Any]] = []
    for entry in index.get("entries") or []:
        entry_keys = {
            key
            for key in (
                _raw_key(entry.get("core") or ""),
                _raw_key(entry.get("model") or ""),
            )
            if key
        }
        if not entry_keys:
            continue
        if target_keys & entry_keys:
            exact.append({**entry, "match_level": "exact"})
            continue
        matched = any(
            target in candidate or candidate in target
            for target in long_targets
            for candidate in entry_keys
        )
        if matched:
            family.append({**entry, "match_level": "family"})

    return (exact + family)[:limit]


# 设备清单里常写中文厂商名，ENF 索引里常写英文名，只做单边包含匹配会漏掉
# "晶科 → Jinko"这类。这里维护一张常用别名表，命中不了就退回原名匹配。
VENDOR_ALIASES: dict[str, tuple[str, ...]] = {
    "通威": ("通威", "tongwei", "tw-"),
    "晶科": ("晶科", "jinko"),
    "东方日升": ("东方日升", "risen"),
    # 注意不要放 "cec"：ENF 型号里 "(Australia CEC)" 是澳洲认证缩写，不是厂商名。
    "中节能": ("中节能", "cecep"),
    "隆基": ("隆基", "longi"),
    "晶澳": ("晶澳", "ja solar", "jasolar"),
    "天合": ("天合", "trina"),
    "阿特斯": ("阿特斯", "canadian solar", "canadiansolar"),
    "纳百": ("纳百", "nabai"),
    "正泰": ("正泰", "chint", "astro"),
    "协鑫": ("协鑫", "gcl"),
    "尚德": ("尚德", "suntech"),
    "亿晶": ("亿晶", "eging"),
    "中来": ("中来", "jolywood"),
    "英利": ("英利", "yingli"),
    "韩华": ("韩华", "q cells", "qcells", "hanwha"),
}

# ENF 型号标题里的功率段写法："710-735W"、"700-720"、"565~590W"
POWER_RANGE_PATTERN = re.compile(r"(\d{3,4})\s*[-~～–—至]\s*(\d{3,4})\s*[wW]?")
POWER_SINGLE_PATTERN = re.compile(r"(?<!\d)(\d{3,4})\s*[wW](?!\w)")


def _vendor_tokens(vendor: str) -> tuple[str, ...]:
    """把厂商名展开成可匹配的别名集合（中文名 ↔ 英文名）。"""
    value = (vendor or "").strip().lower()
    if not value:
        return ()
    for key, aliases in VENDOR_ALIASES.items():
        lowered = tuple(item.lower() for item in aliases)
        if key.lower() in value or value in lowered:
            return lowered
    return (value,)


def _token_in_text(token: str, text: str) -> bool:
    """短英文别名（cec / gcl 这类）按整词匹配，避免"cec"命中别的厂商说明文字。"""
    if token.isascii() and token.isalnum() and len(token) <= 4:
        return (
            re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", text)
            is not None
        )
    return token in text


def _entry_power_range(text: str) -> tuple[int, int] | None:
    """从型号标题里读功率段（"710-735W" → (710,735)；"720W" → (720,720)）。"""
    match = POWER_RANGE_PATTERN.search(text)
    if match:
        low, high = int(match.group(1)), int(match.group(2))
        return (low, high) if low <= high else (high, low)
    match = POWER_SINGLE_PATTERN.search(text)
    if match:
        value = int(match.group(1))
        return (value, value)
    return None


def search_panel_index_by_vendor_power(
    vendor: str, power_w: int, index: dict[str, Any] | None = None, limit: int = 5
) -> list[dict[str, Any]]:
    """设备清单只给"厂商 + 功率"时，在本地索引里找同厂商、功率段覆盖该功率的型号。

    设备清单常见写法是"组件 / 700w / 张 / 6584 / 中节能"，没有完整型号。
    这时不能拿 700W 当型号去查数据表（会随机命中别的型号），而要按厂商 + 功率段
    在公开库里定位一个同厂商的型号，并明确标注"需人工核验"。
    """
    index = index if index is not None else load_panel_index()
    entries = index.get("entries") or []
    if not entries or not power_w:
        return []
    tokens = _vendor_tokens(vendor)
    if not tokens:
        return []

    hits: list[dict[str, Any]] = []
    for entry in entries:
        text = f"{entry.get('model') or ''} {entry.get('core') or ''}".lower()
        if not any(_token_in_text(token, text) for token in tokens):
            continue
        span = _entry_power_range(text)
        if span is None:
            continue
        low, high = span
        if low - 2 <= power_w <= high + 2:
            hits.append(
                {
                    **entry,
                    "match_level": "同厂商同功率段",
                    "power_range": [low, high],
                }
            )
    hits.sort(
        key=lambda item: (
            item["power_range"][1] - item["power_range"][0],
            abs(power_w - sum(item["power_range"]) / 2),
        )
    )
    return hits[:limit]


def _strip_power_suffix(model: str) -> str:
    """去掉型号里的功率后缀，留下系列主干。

    JAM72D42-630W       → JAM72D42
    LR5-72HTH-580M      → LR5-72HTH
    JAM66D45-615-640/LB → JAM66D45
    LR7-72HVD-640M      → LR7-72HVD

    做法是按 - / 空格 切段，从尾部往前丢掉"纯功率段"（3~4 位数字 + 最多 3 个字母，
    例如 630W / 580M / 615 / 640 / LB），遇到有含义的段就停——
    "72HTH" 这种带字母的段是有含义的，必须保留，所以不能见数字就删。
    """
    text = str(model or "").strip()
    if not text:
        return ""
    parts = [item for item in re.split(r"[\s\-/_]+", text) if item]
    # 交替往前丢：既能处理 "-640/LB"（先丢 LB 再丢 640），也能处理 "-580M"
    while len(parts) > 1 and (
        re.fullmatch(r"\d{3,4}[A-Za-z]{0,3}", parts[-1])
        or re.fullmatch(r"[A-Za-z]{1,3}", parts[-1])
    ):
        parts.pop()
    return "-".join(parts) if parts else text


def fetch_panel_parameters(
    url: str, timeout: int = 30, deadline: float | None = None
) -> dict[str, Any]:
    """抓 ENF 产品页并从页面文本里提机械载荷参数。

    实测：ENF 产品页的正文里就写着"wind load (2400 Pascal) and snow load (5400 Pascal)"，
    比下载厂商 PDF 稳得多（PDF 放在 CDN 上，网络受限时下不动）。
    正文没写时，再下载页面上挂的厂商数据表 PDF 兜底——数据表里一定有这两项。
    """
    # 英文站对脚本请求会返回 403（实测），中文站同一套页面且可访问，所以按镜像依次尝试
    if url.startswith("http"):
        candidates = [url]
        if "enfsolar.com" in url:
            candidates.append(url.replace("www.enfsolar.com", "www.enf.com.cn"))
    else:
        candidates = [
            "https://www.enfsolar.com" + url,
            "https://www.enf.com.cn" + url,
        ]
    raw = None
    full = candidates[0]
    failures: list[str] = []
    for candidate in candidates:
        call_timeout = _timeout_for(deadline, timeout)
        if call_timeout <= 0:
            failures.append("公开查询预算已用尽")
            break
        try:
            raw = _http_get(candidate, timeout=call_timeout)
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            failures.append(f"{candidate}：{error}")
            continue
        full = candidate
        break
    if raw is None:
        return {
            "status": "unreachable",
            "reason": "产品页抓取失败：" + "；".join(failures)[:200],
            "url": full,
        }

    html = raw.decode("utf-8", "ignore")
    text = _html_to_text(raw)
    loads = extract_mechanical_loads(text)
    model_match = re.search(r"Model No\.?\s*([A-Za-z0-9\-/\. ]{3,40})", text, flags=re.I)
    page_model = model_match.group(1).strip() if model_match else ""

    if loads.get("wind_pa") is None and loads.get("snow_pa") is None:
        # 正文没给参数 → 用厂商数据表 PDF 兜底
        for pdf_url in datasheet_pdf_links(html)[:2]:
            pdf_timeout = _timeout_for(deadline, 60)
            if pdf_timeout <= 0:
                break
            try:
                payload = _extract_from_pdf(_http_get(pdf_url, timeout=pdf_timeout))
            except (urllib.error.URLError, TimeoutError, OSError):
                continue
            if payload.get("_error") == "missing_dependency":
                return {
                    "status": "missing_dependency",
                    "reason": payload.get("_reason", ""),
                    "url": full,
                    "datasheet": pdf_url,
                }
            if payload.get("wind_pa") is not None or payload.get("snow_pa") is not None:
                origin = "厂商数据表 PDF"
                if payload.get("ocr"):
                    origin = "厂商数据表 PDF（图片型，经模型 OCR 抄录后由代码抽取）"
                return {
                    "status": "ok",
                    "url": full,
                    "wind_pa": payload.get("wind_pa"),
                    "snow_pa": payload.get("snow_pa"),
                    "hail_mm": payload.get("hail_mm"),
                    "quote": payload.get("quote", ""),
                    "page_model": page_model,
                    "from_datasheet": pdf_url,
                    "datasheet_origin": origin,
                }

    if loads.get("wind_pa") is None and loads.get("snow_pa") is None:
        return {
            "status": "no_parameters",
            "reason": "产品页正文里没有找到风压 / 雪荷载参数",
            "url": full,
            "page_model": page_model,
        }
    return {
        "status": "ok",
        "url": full,
        "wind_pa": loads.get("wind_pa"),
        "snow_pa": loads.get("snow_pa"),
        "hail_mm": loads.get("hail_mm"),
        "quote": loads.get("quote", ""),
        "page_model": page_model,
    }


def _lookup_from_panel_index(
    model: str, deadline: float | None = None
) -> dict[str, Any]:
    """本地索引命中后抓产品页取参数。"""
    index = load_panel_index()
    entries = index.get("entries") or []
    if not entries:
        return {
            "status": "index_empty",
            "reason": "本地组件索引还没建立，先跑 scripts/build_panel_index.py",
        }

    candidates = search_panel_index(model, index)
    if not candidates:
        return {
            "status": "not_found",
            "reason": (
                f"本地索引（已收录 {len(entries)} 个型号，覆盖 ENF 列表 "
                f"{index.get('last_page')} / {index.get('total_pages') or '?'} 页）里没有该型号"
            ),
        }

    tried: list[str] = []
    for candidate in candidates:
        if _timeout_for(deadline, 1) <= 0:
            break
        tried.append(str(candidate.get("model") or ""))
        result = fetch_panel_parameters(
            str(candidate.get("url") or ""), deadline=deadline
        )
        if result.get("status") != "ok":
            continue
        same_model = candidate.get("match_level") == "exact"
        return {
            "status": "ok",
            "model": model,
            "matched_model": candidate.get("model") or "",
            "match_level": "同型号" if same_model else "同系列",
            "wind_pa": result.get("wind_pa"),
            "snow_pa": result.get("snow_pa"),
            "hail_mm": result.get("hail_mm"),
            "source": result.get("url"),
            "quote": result.get("quote", ""),
            "needs_review": not same_model,
            "review_reason": (
                ""
                if same_model
                else f"索引里没有该型号，用同系列 {candidate.get('model')} 的参数代入，需人工核验"
            ),
            "candidates": tried,
        }

    exhausted = _remaining_time(deadline) == 0
    return {
        "status": "lookup_timeout" if exhausted else "no_parameters",
        "reason": (
            "公开查询预算已用尽，先按待人工核验继续出报告"
            if exhausted
            else "索引里有相近型号，但产品页没有给出风压 / 雪荷载"
        ),
        "candidates": tried,
    }


def _lookup_from_enf(model: str, deadline: float | None = None) -> dict[str, Any]:
    """在 ENF 组件库里按型号找产品页，再取其厂商数据表 PDF。

    实测：ENF 产品页本身只有电气与尺寸参数，抗灾参数在它挂的厂商 PDF 里；
    且 PDF 放在 CDN 上，网络受限时可能下不动——这种情况如实返回失败原因。
    """
    listing_timeout = _timeout_for(deadline, 30)
    if listing_timeout <= 0:
        return {"status": "lookup_timeout", "reason": "公开查询预算已用尽"}
    try:
        listing = _http_get(
            "https://www.enfsolar.com/pv/panel", timeout=listing_timeout
        ).decode("utf-8", "ignore")
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return {"status": "source_unreachable", "reason": f"ENF 列表页访问失败：{error}"}

    candidates = sorted(set(re.findall(r'href="(/pv/panel-datasheet/[^"]+)"', listing)))
    if not candidates:
        return {"status": "source_unreachable", "reason": "ENF 列表页没有解析到产品链接"}

    # 列表页只有前若干个产品，够验证链路；完整检索需要 ENF 的型号搜索接口
    for path in candidates[:12]:
        page_timeout = _timeout_for(deadline, 30)
        if page_timeout <= 0:
            return {"status": "lookup_timeout", "reason": "公开查询预算已用尽"}
        try:
            page = _http_get(
                f"https://www.enfsolar.com{path}", timeout=page_timeout
            ).decode("utf-8", "ignore")
        except (urllib.error.URLError, TimeoutError, OSError):
            continue
        if model.replace("-", "").lower() not in page.replace("-", "").lower():
            continue
        pdfs = re.findall(r'https://[^"\']+?\.pdf', page)
        if not pdfs:
            return {"status": "no_datasheet", "reason": "产品页没有可下载的数据表"}
        pdf_timeout = _timeout_for(deadline, 40)
        if pdf_timeout <= 0:
            return {"status": "lookup_timeout", "reason": "公开查询预算已用尽"}
        try:
            payload = _extract_from_pdf(_http_get(pdfs[0], timeout=pdf_timeout))
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            return {
                "status": "datasheet_unreachable",
                "reason": f"数据表 PDF 下载失败：{error}",
                "datasheet": pdfs[0],
            }
        if payload:
            payload.update(
                {"status": "ok", "source": f"ENF 组件库数据表 {pdfs[0]}", "origin": "在线查询"}
            )
            return payload
        return {"status": "parse_failed", "reason": "数据表里没有找到抗灾参数", "datasheet": pdfs[0]}
    return {"status": "not_found", "reason": "ENF 列表页范围内没有该型号"}


def lookup_component(
    model: str,
    *,
    use_cache: bool = True,
    local_library: dict[str, Any] | None = None,
    budget_seconds: float | None = DEFAULT_LOOKUP_BUDGET_SECONDS,
) -> dict[str, Any]:
    """按型号查抗灾参数。返回结构里始终带 status、source 与说明。"""
    raw = (model or "").strip()
    if not raw:
        return {"status": "empty_model", "reason": "没有拿到型号"}
    deadline = (
        time.monotonic() + max(0.1, float(budget_seconds))
        if budget_seconds is not None
        else None
    )

    from .quant import load_components, normalize_model

    library = local_library if local_library is not None else load_components()
    spec = library.get(normalize_model(raw))
    if spec is not None:
        return {
            "status": "ok",
            "origin": "本地参数库",
            "model": spec.model,
            "vendor": spec.vendor,
            "hail_mm": spec.hail_mm,
            "wind_pa": spec.wind_pa,
            "snow_pa": spec.snow_pa,
            "source": spec.source,
        }

    cache = _load_cache()
    cached = cache.get(normalize_model(raw))
    if use_cache and cached:
        return {**cached, "from_cache": True}

    kind = classify_model(raw)
    if kind == "inverter":
        result = {
            "status": "is_inverter",
            "model": raw,
            "reason": (
                "这个型号是逆变器，不是光伏组件：逆变器数据表里没有抗冰雹 / 雪荷载这类"
                "机械载荷参数。抗灾量化需要组件型号，请以组件铭牌或设备清单为准"
            ),
        }
        add_to_worklist(raw, result["reason"])
        return result

    # 第 1 层联网：本地索引（ENF 列表页爬下来的型号 → 产品页）→ 抓产品页取参数。
    # 这条路比"按型号找数据表 PDF"稳：产品页正文里直接写着风压 / 雪荷载。
    online = _lookup_from_panel_index(raw, deadline=deadline)
    if online.get("status") == "ok":
        record = {
            "status": "ok",
            "origin": "ENF 组件库产品页（联网查到）",
            "model": raw,
            "vendor": "",
            "matched_model": online.get("matched_model") or raw,
            "match_level": online.get("match_level") or "同型号",
            "hail_mm": online.get("hail_mm"),
            "wind_pa": online.get("wind_pa"),
            "snow_pa": online.get("snow_pa"),
            "source": online.get("source", ""),
            "quote": online.get("quote", ""),
            "needs_review": bool(online.get("needs_review")),
            "review_reason": online.get("review_reason", ""),
            "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        cache[normalize_model(raw)] = record
        _save_cache(cache)
        return record

    index_reason = str(online.get("reason") or "")

    # 第 2 层联网：老的 ENF 数据表 PDF 路径（索引没覆盖时再试一次）
    pdf_based = _lookup_from_enf(raw, deadline=deadline)
    if pdf_based.get("status") == "ok":
        record = {
            "status": "ok",
            "origin": "ENF 厂商数据表 PDF（联网查到）",
            "model": raw,
            "vendor": "",
            "matched_model": raw,
            "match_level": "同型号",
            "hail_mm": pdf_based.get("hail_mm"),
            "wind_pa": pdf_based.get("wind_pa"),
            "snow_pa": pdf_based.get("snow_pa"),
            "source": pdf_based.get("source", ""),
            "needs_review": False,
            "review_reason": "",
            "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        cache[normalize_model(raw)] = record
        _save_cache(cache)
        return record

    reason = (
        f"{index_reason}；{pdf_based.get('reason')}"
        if index_reason
        else (pdf_based.get("reason") or "联网没查到该型号的公开参数")
    )
    if _remaining_time(deadline) == 0 and budget_seconds is not None:
        reason = f"{reason}；本次公开查询已用尽 {budget_seconds:g} 秒预算"
    add_to_worklist(raw, reason)
    index = load_panel_index()
    pages_done = max(
        [int(value or 0) for value in (index.get("progress") or {}).values()]
        + [int(index.get("last_page") or 0)]
        + [0]
    )
    return {
        "status": "unknown_model",
        "model": raw,
        "reason": reason,
        "index_coverage": {
            "entries": len(index.get("entries") or []),
            "pages_done": pages_done,
            "pages_total": index.get("total_pages"),
        },
    }
