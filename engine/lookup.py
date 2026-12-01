"""在线查询公开数据源，替代部分人工采集。

已实现：地区气象数据（设计风速与雪荷载）
  · 数据来源：建筑结构荷载规范 GB50009-2012 附录 E.5
  · 查询渠道：光伏园 pvyuan.com 的公开查询接口（免费、无需登录）

设计原则：
1. 查到就缓存——同一地区只查一次，之后走本地缓存，演示时不依赖网络
2. 查不到就说清楚——返回候选站点列表，绝不猜一个值
3. 来源可追溯——每条记录都带来源说明，写进核保报告
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import requests

from .quant import AIR_DENSITY, RegionClimate

ROOT = Path(__file__).resolve().parents[1]
CACHE_DIR = ROOT / "data" / "cache"
REGION_CACHE_FILE = CACHE_DIR / "regions.json"
HAIL_OVERRIDES_FILE = ROOT / "data" / "hail_overrides.json"

BASE_URL = "https://pvyuan.com"
USER_AGENT = "pv-underwriting-workbench/1.0 (competition demo; contact: local)"

# 重现期统一用 50 年：建筑荷载规范默认口径，也是组件机械载荷认证对应的长期极端工况
RETURN_PERIOD = "50年重现期"

# 缓存记录的字段结构版本。结构变了就作废旧缓存重新查，避免旧记录缺字段
# （例如后来的 snow_note）被当成"数据缺失"，在报告里给出错误结论。
RECORD_VERSION = 2

SOURCE_NOTE = "GB50009-2012 附录E.5（经光伏园 pvyuan.com 公开查询接口获取，50年重现期）"

# 规范里用的是气象站点名，与行政区名不一致的常见情况在此映射
CITY_ALIASES: dict[str, str] = {
    "苏州": "吴县东山",
    "苏州市": "吴县东山",
    "扬州": "高邮",
    "扬州市": "高邮",
    "淮安": "淮阳市",
    "淮安市": "淮阳市",
}

# 邻近站点代理表：{地级市: (代理站点, 备用站点...)}
#
# 依据：GB50009-2012 附录 E.5 的雪压/风压是按**气象台站**给出的，台站密度远低于
# 行政区划密度。以广东为例，全省只有 25 个台站，没有佛山、东莞、中山、珠海——
# 而这些恰恰是分布式光伏投保最密集的城市。
#
# 这张表按"地理邻近 + 同气候区"指定代理站点，取值的保守方向是取偏大的风压/雪压。
# 关键约束：代理值必须在报告里**明确标注为"邻近站点代理"**，绝不能伪装成本地实测值，
# 也不能让核保人以为这就是项目所在地的规范值。查不到代理站时宁可不填。
NEIGHBOR_STATIONS: dict[str, tuple[str, ...]] = {
    # 广东（25 个台站，缺佛山/东莞/中山/珠海/肇庆/惠州/江门等）
    "佛山": ("高要", "广州市"),
    "东莞": ("广州市", "深圳市"),
    "中山": ("广州市", "台山"),
    "珠海": ("台山", "深圳市"),
    "惠州": ("惠阳",),
    "肇庆": ("高要", "广宁"),
    "江门": ("台山",),
    "茂名": ("电白", "信宜"),
    "梅州": ("梅县", "五华"),
    "清远": ("连县", "佛岗"),
    "揭阳": ("惠来",),
    "潮州": ("汕头市",),
    "云浮": ("罗定",),
    "韶关": ("韶关", "南雄"),
    "河源": ("河源", "连平"),
    "阳江": ("阳江",),
    "湛江": ("湛江市", "徐闻"),
    "汕头": ("汕头市",),
    "深圳": ("深圳市",),
    "汕尾": ("汕尾",),
    # 山东
    "聊城": ("莘县朝城",),
    "滨州": ("惠民",),
    "东营": ("寿光县羊角沟",),
    "济宁": ("兖州",),
    "枣庄": ("兖州",),
    "莱芜": ("泰安市泰山",),
    # 江苏
    "宿迁": ("盱眙", "徐州市"),
    # 浙江
    "台州": ("椒江市洪家",),
    "嘉兴": ("平湖县乍浦",),
    "绍兴": ("嵊县",),
    "湖州": ("杭州市", "平湖县乍浦"),
    # 河北
    "邯郸": ("南宫市",),
    "衡水": ("饶阳",),
    "廊坊": ("霸县",),
}

# 县/区 → 地级市：地址里只写到区、没写到市时用来补全（照片水印常出现这种情况）
DISTRICT_TO_CITY: dict[str, str] = {
    # 佛山
    "禅城区": "佛山市",
    "南海区": "佛山市",
    "顺德区": "佛山市",
    "三水区": "佛山市",
    "高明区": "佛山市",
    # 东莞 / 中山（不设区，直接是镇街，这里覆盖常见的几个）
    "长安镇": "东莞市",
    "虎门镇": "东莞市",
    "松山湖": "东莞市",
    # 珠海 / 惠州 / 江门 / 肇庆
    "香洲区": "珠海市",
    "斗门区": "珠海市",
    "金湾区": "珠海市",
    "惠阳区": "惠州市",
    "惠城区": "惠州市",
    "仲恺区": "惠州市",
    "蓬江区": "江门市",
    "台山市": "江门市",
    "新会区": "江门市",
    "端州区": "肇庆市",
    "鼎湖区": "肇庆市",
    "高要区": "肇庆市",
    # 江浙常见
    "姑苏区": "苏州市",
    "吴中区": "苏州市",
    "相城区": "苏州市",
    "昆山市": "苏州市",
    "张家港市": "苏州市",
    "常熟市": "苏州市",
    "江阴市": "无锡市",
    "宜兴市": "无锡市",
}


class LookupError(Exception):
    """在线查询失败。"""


PROVINCE_SUFFIXES = ("特别行政区", "自治区", "省", "市")
PROVINCE_ETHNIC_SUFFIXES = ("维吾尔", "壮族", "回族")


def normalize_province(name: str) -> str:
    """把"山东省"这类行政区全称归一成接口使用的简称（"山东"）。

    接口只认简称：传"山东省"会查不到任何城市，必须先去后缀。
    """
    text = (name or "").strip()
    for suffix in PROVINCE_SUFFIXES:
        if text.endswith(suffix):
            text = text[: -len(suffix)]
            break
    for suffix in PROVINCE_ETHNIC_SUFFIXES:
        if text.endswith(suffix):
            text = text[: -len(suffix)]
            break
    return text


def _get(path: str, params: dict[str, Any] | None = None, timeout: int = 20) -> dict:
    """带代理回退的 GET：本地代理偶发断连时自动改直连。"""
    url = f"{BASE_URL}{path}"
    failures: list[str] = []

    for use_proxy in (True, False):
        try:
            response = requests.get(
                url,
                params=params,
                headers={"User-Agent": USER_AGENT},
                timeout=timeout,
                proxies=None if use_proxy else {"http": None, "https": None},
            )
        except (
            requests.exceptions.ProxyError,
            requests.exceptions.ConnectionError,
            requests.exceptions.Timeout,
        ) as error:
            failures.append(f"{'系统代理' if use_proxy else '直连'}失败：{error}")
            continue
        if response.status_code != 200:
            failures.append(f"HTTP {response.status_code}")
            continue
        try:
            return response.json()
        except ValueError as error:
            raise LookupError(f"返回内容不是 JSON：{error}") from error

    raise LookupError("查询失败：" + "；".join(failures))


def list_provinces() -> list[str]:
    return list(_get("/wind_snow_query_provinces").get("provinces") or [])


def list_cities(province: str) -> list[str]:
    return list(
        _get(
            "/wind_snow_query_cities",
            {"province": normalize_province(province)},
        ).get("cities")
        or []
    )


def match_city(candidates: list[str], keyword: str) -> tuple[str | None, list[str]]:
    """把行政区名匹配到规范里的气象站点名。

    返回 (命中的站点名, 候选列表)。匹配不上时第一个元素为 None，
    由调用方决定是让用户选还是报错——不猜。
    """
    keyword = (keyword or "").strip()
    if not keyword:
        return None, candidates

    alias = CITY_ALIASES.get(keyword)
    if alias and alias in candidates:
        return alias, candidates

    normalized = keyword.rstrip("市").rstrip("县").rstrip("区")

    for name in candidates:
        if name == keyword:
            return name, candidates
    for name in candidates:
        if name.rstrip("市") == normalized:
            return name, candidates
    for name in candidates:
        if normalized and normalized in name:
            return name, candidates
    return None, candidates


def city_from_district(name: str) -> str:
    """地址只写到区/县时补出地级市名（照片水印上常见"只到区"的写法）。"""
    text = (name or "").strip()
    if not text:
        return ""
    if text in DISTRICT_TO_CITY:
        return DISTRICT_TO_CITY[text]
    normalized = text.rstrip("区").rstrip("县").rstrip("市")
    for district, city in DISTRICT_TO_CITY.items():
        if district.rstrip("区").rstrip("县").rstrip("市") == normalized:
            return city
    return ""


def resolve_station(candidates: list[str], city: str) -> tuple[str | None, bool]:
    """把行政区名解析成规范里的气象站点，返回 (站点名, 是否邻近站点代理)。

    三级策略，逐级放宽，但每一级都在报告里留下可追溯的说明：
      1. 同名 / 去后缀 / 包含匹配（规范站点名与行政区名一致的那些）
      2. 别名表 CITY_ALIASES（如 苏州 → 吴县东山）
      3. 邻近站点代理表 NEIGHBOR_STATIONS —— 命中时第二个返回值为 True，
         调用方必须标注为"代理"，不能当作项目所在地的规范值
    """
    matched, _ = match_city(candidates, city)
    if matched:
        return matched, False

    keyword = (city or "").strip().rstrip("市")
    for neighbor in NEIGHBOR_STATIONS.get(keyword, ()):
        if neighbor in candidates:
            return neighbor, True
    return None, False


def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def wind_speed_from_pressure(pressure_kn_m2: float) -> float:
    """基本风压(kN/m²) 换算设计风速(m/s)：v = sqrt(2w/ρ)，w 需换算为 Pa。"""
    return ((pressure_kn_m2 * 1000) * 2 / AIR_DENSITY) ** 0.5


def fetch_region(province: str, city: str) -> dict[str, Any]:
    """按省份与站点名查询，返回归一化后的气象数据（不读缓存、不写缓存）。"""
    province = normalize_province(province)
    data = _get("/wind_snow_query_data", {"province": province, "city": city})
    if not data or data.get("error"):
        raise LookupError(f"未查询到 {province}{city} 的数据")

    wind_pressure = _to_float(data.get(f"{RETURN_PERIOD}风压(kN/m2)"))
    snow_pressure = _to_float(data.get(f"{RETURN_PERIOD}雪压(kN/m2)"))
    if wind_pressure is None:
        raise LookupError(f"{province}{city} 缺少 50 年重现期风压数据")

    # 雪压对南方城市是空值：广东、广西等地的规范站点本来就不给雪压（当地基本不积雪）。
    # 这种情况不能当成"取数失败"整条丢弃，否则华南地区的风压也就一起没了；
    # 但也不能填 0 当成"完全无雪"，那会让雪荷载这一项失去约束力。
    # 处理办法：雪压留空，在该项检查里记为"当地无雪压数据"，只按风压与冰雹定级。
    snow_note = (
        ""
        if snow_pressure is not None
        else "该站点规范未给雪压（当地基本不积雪）"
    )

    return {
        "record_version": RECORD_VERSION,
        "province": province,
        "city": city,
        "design_wind_ms": round(wind_speed_from_pressure(wind_pressure), 1),
        "snow_pa": round(snow_pressure * 1000, 1) if snow_pressure is not None else None,
        "snow_note": snow_note,
        "max_hail_mm": None,  # 冰雹没有标准汇总表，需另行采集
        "source": (
            f"{SOURCE_NOTE}：风压 {wind_pressure} kN/m²、"
            f"{'雪压 ' + str(snow_pressure) + ' kN/m²' if snow_pressure is not None else snow_note}；"
            "冰雹数据待核实"
        ),
        "raw": data,
        "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def _load_cache() -> dict[str, Any]:
    if not REGION_CACHE_FILE.exists():
        return {}
    try:
        cache = json.loads(REGION_CACHE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}

    # 老缓存里没有"行政区 → 站点"映射（早期版本只存了记录）。
    # 这里从记录的 requested_city 反推补上，避免断网时旧缓存用不了。
    migrated = False
    for value in list(cache.values()):
        if not isinstance(value, dict):
            continue
        province = str(value.get("province") or "")
        station = str(value.get("city") or "")
        requested = str(value.get("requested_city") or "")
        if not (province and station and requested):
            continue
        key = mapping_key(province, requested)
        if cache.get(key) != station:
            cache[key] = station
            migrated = True
    if migrated:
        _save_cache(cache)
    return cache


def _save_cache(cache: dict[str, Any]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    REGION_CACHE_FILE.write_text(
        json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def cache_key(province: str, city: str) -> str:
    return f"{province}|{city}"


# 各省会/首府站点名，用于"本省代理站"回退时优先选省会
PROVINCE_CAPITALS: dict[str, str] = {
    "北京": "北京市", "天津": "天津市", "上海": "上海市", "重庆": "重庆市",
    "河北": "石家庄市", "山西": "太原市", "内蒙古": "呼和浩特市", "辽宁": "沈阳市",
    "吉林": "长春市", "黑龙江": "哈尔滨市", "江苏": "南京市", "浙江": "杭州市",
    "安徽": "合肥市", "福建": "福州市", "江西": "南昌市", "山东": "济南市",
    "河南": "郑州市", "湖北": "武汉市", "湖南": "长沙市", "广东": "广州市",
    "广西": "南宁市", "海南": "海口市", "四川": "成都市", "贵州": "贵阳市",
    "云南": "昆明市", "西藏": "拉萨市", "陕西": "西安市", "甘肃": "兰州市",
    "青海": "西宁市", "宁夏": "银川市", "新疆": "乌鲁木齐市",
}


def _province_proxy(cache: dict[str, Any], province: str) -> str | None:
    """取一个同省站点的名字作为代理：优先省会，其次该省任意一条已缓存记录。"""
    short = normalize_province(province)
    capital = PROVINCE_CAPITALS.get(short)
    if capital and cache.get(cache_key(short, capital)):
        return capital
    prefix = f"{short}|"
    for key, value in cache.items():
        if key.startswith(prefix) and isinstance(value, dict):
            if value.get("record_version") == RECORD_VERSION:
                return str(value.get("city") or key[len(prefix):])
    return None


def mapping_key(province: str, city: str) -> str:
    """行政区 → 站点 的映射缓存键。

    单独记一份，是因为"取站点列表"这一步要联网：断网时即使气象数据已经缓存过，
    没有这份映射也仍然找不回那条记录。演示现场不能依赖网络。
    """
    return f"station|{province}|{city}"


def lookup_region(
    province: str,
    city: str,
    use_cache: bool = True,
    candidates: list[str] | None = None,
) -> dict[str, Any]:
    """查询地区气象数据：先查缓存，再查在线接口，查到后写入缓存。

    - 地址只写到区/县时，先用 DISTRICT_TO_CITY 补出地级市
    - 城市名匹配不上时抛 LookupError，并在异常信息里给出该省可选站点，
      由调用方交给人工选择，不猜一个值
    - 命中邻近站点代理时，返回值里带 station_proxy=True 与说明，
      报告据此标注"代理"口径
    """
    province = (province or "").strip()
    city = (city or "").strip()
    if not province or not city:
        raise LookupError("需要同时提供省份与城市")

    # 地址里只写了区/县的情况：先补出地级市，再去找站点
    if not city.endswith(("市", "自治州", "地区", "盟")):
        derived = city_from_district(city)
        if derived:
            city = derived

    cache = _load_cache()

    # 先用"曾经解析成功的站点映射"直接命中缓存记录：断网也能复用
    if use_cache:
        # 省份写法可能不同（广东省 / 广东），两种键都试；
        # 注意要逐个键校验记录版本，不能"拿到第一个就信"——
        # 历史上出现过：全称键下留了一条旧版本记录，把简称键下的新记录挡住了。
        mapping_keys = [
            mapping_key(province, city),
            mapping_key(normalize_province(province), city),
        ]
        record_keys: list[str] = []
        for map_key in mapping_keys:
            mapped = cache.get(map_key)
            if mapped:
                record_keys.extend(
                    [
                        cache_key(province, mapped),
                        cache_key(normalize_province(province), mapped),
                    ]
                )
        # 有些记录本身就以行政区名作为站点名存下来，直接按"省|城市"再找一遍
        record_keys.extend(
            [cache_key(province, city), cache_key(normalize_province(province), city)]
        )
        for record_key in dict.fromkeys(record_keys):
            cached = cache.get(record_key)
            if cached and cached.get("record_version") == RECORD_VERSION:
                cached["from_cache"] = True
                cached.setdefault("requested_city", city)
                return cached

    if candidates is None:
        try:
            candidates = list_cities(province)
        except LookupError:
            candidates = []

    matched, is_proxy = resolve_station(candidates, city)
    if matched is None:
        # 联网取站点列表失败（比如公开接口下线）时，退到"本省代理站"：
        # 用同省已缓存的站点代表，并在报告里明确标注是代理口径，
        # 而不是整条量化链路直接断掉。
        proxy_station = _province_proxy(cache, province)
        if proxy_station:
            record = dict(cache[cache_key(normalize_province(province), proxy_station)])
            record["from_cache"] = True
            record["station_proxy"] = True
            record["requested_city"] = city
            record["source"] = (
                f"{province}{city}未在规范站点表中匹配到台站，"
                f"暂用同省 {proxy_station} 站的数值代理，需核保人确认口径；{record['source']}"
            )
            return record
        preview = "、".join(candidates[:12]) if candidates else "（未取到站点列表）"
        raise LookupError(
            f"{province}下没有匹配「{city}」的气象站点。可选站点：{preview}"
        )

    key = cache_key(province, matched)
    if use_cache:
        cached = cache.get(key)
        if cached and cached.get("record_version") == RECORD_VERSION:
            cached["from_cache"] = True
            cached.setdefault("requested_city", city)
            cached.setdefault("station_proxy", is_proxy)
            return cached

    record = fetch_region(province, matched)
    record["requested_city"] = city
    record["station_proxy"] = is_proxy
    if is_proxy:
        record["station_note"] = (
            f"{province}{city}在 GB50009-2012 附录 E.5 中没有对应气象台站，"
            f"采用该地区邻近的 {matched} 站代理，需核保人确认口径"
        )
        record["source"] = f"{record['station_note']}；{record['source']}"
    # 记下"这个行政区用哪个站点"，下次断网也能直接命中（两种省份写法都存）
    cache[mapping_key(province, city)] = matched
    cache[mapping_key(normalize_province(province), city)] = matched
    cache[key] = record
    _save_cache(cache)
    record["from_cache"] = False
    return record


def load_hail_overrides() -> dict[str, Any]:
    """读取城市级历史最大冰雹覆盖表；没有文件或格式错误时返回空表。"""

    try:
        data = json.loads(HAIL_OVERRIDES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    records = data.get("records") if isinstance(data, dict) else None
    return records if isinstance(records, dict) else {}


def apply_hail_override(record: dict[str, Any]) -> dict[str, Any]:
    """把有公开出处的城市冰雹记录合并进气象查询结果。

    覆盖表只补 `max_hail_mm`，不碰风压/雪压；来源写进 source，
    `demo=true` 的演示记录也会在报告里保留“演示用”字样。
    """

    merged = dict(record or {})
    province = str(merged.get("province") or "")
    city_candidates = [
        str(merged.get("requested_city") or "").strip(),
        str(merged.get("city") or "").strip(),
    ]
    records = load_hail_overrides()
    keys: list[str] = []
    for city in city_candidates:
        if not city:
            continue
        keys.extend(
            [
                f"{province}|{city}",
                f"{normalize_province(province)}|{city}",
                f"{normalize_province(province)}|{city.removesuffix('市')}",
            ]
        )
    for key in dict.fromkeys(keys):
        item = records.get(key)
        if not isinstance(item, dict):
            continue
        # 演示记录默认不进入正式核保；只有显式设置 HAIL_DEMO=1 才启用。
        # 这样报告不会把“命题示例 35mm”冒充成某城市真实历史记录。
        if item.get("demo") and os.environ.get("HAIL_DEMO") != "1":
            continue
        value = item.get("max_hail_mm")
        if not isinstance(value, (int, float)):
            continue
        merged["max_hail_mm"] = float(value)
        merged["hail_source"] = str(item.get("source") or "")
        merged["hail_demo"] = bool(item.get("demo"))
        base_source = (
            str(merged.get("source") or "")
            .replace("；冰雹数据待核实", "")
            .replace(";冰雹数据待核实", "")
            .replace("冰雹数据待核实", "")
        )
        suffix = (
            f"冰雹覆盖：{value:g}mm"
            + ("（演示值）" if item.get("demo") else "")
            + (f"，来源：{item.get('source')}" if item.get("source") else "")
        )
        if "冰雹覆盖：" not in base_source:
            merged["source"] = f"{base_source}；{suffix}" if base_source else suffix
        break
    return merged


def as_region_climate(record: dict[str, Any]) -> RegionClimate:
    """把查询结果转成量化模块使用的 RegionClimate。"""
    record = apply_hail_override(record)
    return RegionClimate(
        province=str(record.get("province") or ""),
        city=str(record.get("city") or ""),
        max_hail_mm=record.get("max_hail_mm"),
        design_wind_ms=record.get("design_wind_ms"),
        snow_pa=record.get("snow_pa"),
        source=str(record.get("source") or ""),
        snow_note=str(record.get("snow_note") or ""),
    )
