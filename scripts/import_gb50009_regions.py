"""把 GB 50009-2012 表 E.5（全国各城市的雪压、风压和基本气温）导入地区气象缓存。

为什么要换成这份数据：原来用的公开查询接口（pvyuan.com）因为 ICP 备案失效被机房拦截，
HTTPS 连接被重置、HTTP 返回 403，现场取数会直接失败。表 E.5 是规范原文里的同一张表，
覆盖全国几百个气象台站，而且能离线使用。

数据来源：GB 50009-2012《建筑结构荷载规范》表 E.5，
公开全文取自 GitHub 仓库 longyu8101/GB50009 的 source/E.rst，导入时记录抓取时间。

用法：
    python -X utf8 scripts/import_gb50009_regions.py            # 导入并合并进缓存
    python -X utf8 scripts/import_gb50009_regions.py --dry-run  # 只解析，报告条数
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.lookup import (  # noqa: E402
    RECORD_VERSION,
    REGION_CACHE_FILE,
    cache_key,
    mapping_key,
    normalize_province,
    wind_speed_from_pressure,
)

SOURCE_URL = "https://raw.githubusercontent.com/longyu8101/GB50009/HEAD/source/E.rst"
RAW_CACHE = ROOT / "tmp" / "gb50009" / "E.rst"
TABLE_CACHE = ROOT / "data" / "cache" / "gb50009-e5-table.json"
SOURCE_NOTE = (
    "GB50009-2012 表E.5 全国各城市的雪压、风压和基本气温（公开全文转录，50 年重现期）"
)

# 站名与常见行政区名不一致的，补一条别名，免得用户输入"苏州市"查不到"吴县东山"
CITY_ALIASES: dict[tuple[str, str], str] = {
    ("江苏", "苏州市"): "吴县东山",
    ("江苏", "苏州"): "吴县东山",
    ("天津", "塘沽区"): "塘沽",
    ("天津", "天津市"): "天津市",
}


def fetch_source() -> str:
    if RAW_CACHE.exists() and RAW_CACHE.stat().st_size > 100_000:
        return RAW_CACHE.read_text(encoding="utf-8", errors="ignore")
    response = requests.get(
        SOURCE_URL,
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=60,
    )
    response.raise_for_status()
    text = response.content.decode("utf-8", errors="ignore")
    RAW_CACHE.parent.mkdir(parents=True, exist_ok=True)
    RAW_CACHE.write_text(text, encoding="utf-8")
    return text


def extract_table(text: str) -> str:
    """截出 E.5 那一节里的表体。"""
    start = text.find("E.5 全国各城市的雪压、风压和基本气温")
    end = text.find("E.6 全国基本雪压、风压及基本气温分布图")
    if start < 0 or end < 0:
        raise SystemExit("没找到 E.5 章节，原文结构可能变了")
    section = text[start:end]
    table_start = section.find('<table id="biaoge"')
    table_end = section.find("</table>", table_start)
    if table_start < 0 or table_end < 0:
        raise SystemExit("E.5 里没找到表格")
    return section[table_start:table_end]


def cell_text(raw: str) -> str:
    return re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", raw)).strip()


def parse_rows(table_html: str) -> list[dict[str, Any]]:
    """解析表体。省市名用了 rowspan，所以要按列数判断这一行有没有带省份。"""
    body = table_html[table_html.find("<tbody>") :]
    records: list[dict[str, Any]] = []
    province = ""
    for row_html in re.findall(r"(?s)<tr>(.*?)</tr>", body):
        cells = [
            cell_text(cell)
            for cell in re.findall(r"(?s)<td[^>]*>(.*?)</td>", row_html)
        ]
        if len(cells) == 11:  # 12 列少了省份，沿用上一行
            values = [province] + cells
        elif len(cells) == 12:
            province = cells[0]
            values = cells
        else:
            continue
        province_name, city, altitude, wind10, wind50, wind100, snow10, snow50, snow100, t_low, t_high = (
            values[0],
            values[1],
            values[2],
            values[3],
            values[4],
            values[5],
            values[6],
            values[7],
            values[8],
            values[9],
            values[10],
        )
        zone = values[11] if len(values) > 11 else "-"
        if not city:
            continue
        records.append(
            {
                "province": province_name,
                "city": city,
                "altitude_m": _number(altitude),
                "wind10": _number(wind10),
                "wind50": _number(wind50),
                "wind100": _number(wind100),
                "snow10": _number(snow10),
                "snow50": _number(snow50),
                "snow100": _number(snow100),
                "temp_low": _number(t_low),
                "temp_high": _number(t_high),
                "snow_zone": zone,
            }
        )
    return records


def _number(value: str) -> float | None:
    text = (value or "").strip().replace("−", "-")
    if text in {"", "-", "—"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def to_cache_record(row: dict[str, Any], fetched_at: str) -> dict[str, Any] | None:
    wind50 = row["wind50"]
    if wind50 is None:
        return None  # 规范里 "-" 表示该城市没有统计值，不猜
    snow50 = row["snow50"]
    snow_note = "" if snow50 is not None else "该站点规范未给雪压（当地基本不积雪）"
    return {
        "record_version": RECORD_VERSION,
        "province": row["province"],
        "city": row["city"],
        "design_wind_ms": round(wind_speed_from_pressure(wind50), 1),
        "snow_pa": round(snow50 * 1000, 1) if snow50 is not None else None,
        "snow_note": snow_note,
        "max_hail_mm": None,  # 冰雹没有标准汇总表，需另行采集
        "source": (
            f"{SOURCE_NOTE}：风压 {wind50} kN/m²、"
            f"{'雪压 ' + str(snow50) + ' kN/m²' if snow50 is not None else snow_note}；"
            "冰雹数据待核实"
        ),
        "raw": {
            "10年重现期风压(kN/m2)": row["wind10"],
            "50年重现期风压(kN/m2)": wind50,
            "100年重现期风压(kN/m2)": row["wind100"],
            "10年重现期雪压(kN/m2)": row["snow10"],
            "50年重现期雪压(kN/m2)": snow50,
            "100年重现期雪压(kN/m2)": row["snow100"],
            "海拔高度(m)": row["altitude_m"],
            "基本气温最低(℃)": row["temp_low"],
            "基本气温最高(℃)": row["temp_high"],
            "雪荷载准永久值系数分区": row["snow_zone"],
        },
        "fetched_at": fetched_at,
    }


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    text = fetch_source()
    rows = parse_rows(extract_table(text))
    usable = [row for row in rows if row["wind50"] is not None]
    with_snow = [row for row in usable if row["snow50"] is not None]
    provinces = sorted({row["province"] for row in usable})
    print(f"解析到 {len(rows)} 行；有 50 年风压的 {len(usable)} 行（覆盖 {len(provinces)} 个省级行政区）")
    print(f"其中有雪压的 {len(with_snow)} 行；无雪压（南方不积雪）{len(usable) - len(with_snow)} 行")
    print("覆盖：" + "、".join(provinces))

    if args.dry_run:
        print("\n样例：")
        for row in usable[:3]:
            print("  ", json.dumps(row, ensure_ascii=False))
        return 0

    fetched_at = time.strftime("%Y-%m-%d %H:%M:%S")
    TABLE_CACHE.write_text(
        json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    cache: dict[str, Any] = {}
    if REGION_CACHE_FILE.exists():
        cache = json.loads(REGION_CACHE_FILE.read_text(encoding="utf-8"))
    before = len(cache)

    added = updated = 0
    for row in usable:
        province = row["province"]
        city = row["city"]
        record = to_cache_record(row, fetched_at)
        if record is None:
            continue
        key = cache_key(province, city)
        if key in cache:
            updated += 1
        else:
            added += 1
        # 省的简称与全称两种键都写：查找时两种写法都会试到
        for province_form in {province, normalize_province(province)}:
            cache[cache_key(province_form, city)] = record
            cache[mapping_key(province_form, city)] = city

    # 清掉版本号过期的旧记录：它们会挡住同名的有效记录（实测踩到过）
    stale = [
        key
        for key, value in cache.items()
        if isinstance(value, dict) and value.get("record_version") != RECORD_VERSION
    ]
    for key in stale:
        cache.pop(key, None)

    for (province, alias), station in CITY_ALIASES.items():
        if cache_key(province, station) in cache:
            cache[mapping_key(province, alias)] = station
            cache[mapping_key(normalize_province(province), alias)] = station

    # 站名与日常写法的差异（规范里写"兰州""无锡"，用户会打"兰州市""无锡市"；
    # 反之规范里写"南京市"，用户可能打"南京"）——两个方向都补一条别名。
    # 只在省内有唯一对应、且不会覆盖已有站名时补，避免张冠李戴。
    per_province: dict[str, set[str]] = {}
    for row in usable:
        per_province.setdefault(row["province"], set()).add(row["city"])
    alias_count = 0
    for province, stations in per_province.items():
        for station in stations:
            candidates: list[str] = []
            if station.endswith("市"):
                candidates.append(station[:-1])
            else:
                candidates.append(station + "市")
            for alias in candidates:
                if alias in stations:
                    continue  # 省内已有同名站点，不猜
                if len(alias) < 2:
                    continue
                for province_form in {province, normalize_province(province)}:
                    key = mapping_key(province_form, alias)
                    if key in cache:
                        continue
                    cache[key] = station
                    alias_count += 1

    REGION_CACHE_FILE.write_text(
        json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"\n缓存条目 {before} → {len(cache)}"
        f"（新增 {added} 条记录、更新 {updated} 条，含站点映射 {alias_count} 条别名；"
        f"清理过期记录 {len(stale)} 条）"
    )
    print(f"解析结果留档：{TABLE_CACHE.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
