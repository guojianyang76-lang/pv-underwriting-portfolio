"""在线查询模块自测：只测确定性部分（名称归一、站点匹配、单位换算），不联网。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.lookup import (  # noqa: E402
    city_from_district,
    match_city,
    normalize_province,
    resolve_station,
    wind_speed_from_pressure,
)


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    failures = 0

    def check(name: str, actual, expected) -> None:
        nonlocal failures
        ok = actual == expected
        if not ok:
            failures += 1
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {actual!r}")

    # 省份名归一：接口只认简称，传全称会查不到任何城市
    check("山东省 -> 山东", normalize_province("山东省"), "山东")
    check("北京市 -> 北京", normalize_province("北京市"), "北京")
    check("内蒙古自治区 -> 内蒙古", normalize_province("内蒙古自治区"), "内蒙古")
    check("广西壮族自治区 -> 广西", normalize_province("广西壮族自治区"), "广西")
    check("宁夏回族自治区 -> 宁夏", normalize_province("宁夏回族自治区"), "宁夏")
    check("新疆维吾尔自治区 -> 新疆", normalize_province("新疆维吾尔自治区"), "新疆")
    check("已是简称则不变", normalize_province("江苏"), "江苏")

    # 站点匹配：规范里是气象站点名，与行政区名常不一致
    jiangsu = ["南京市", "无锡", "吴县东山", "启东县吕泗", "淮阳市"]
    check("完全同名", match_city(jiangsu, "无锡")[0], "无锡")
    check("去掉“市”后匹配", match_city(jiangsu, "南京")[0], "南京市")
    check("别名：苏州 -> 吴县东山", match_city(jiangsu, "苏州")[0], "吴县东山")
    check("包含匹配", match_city(jiangsu, "启东")[0], "启东县吕泗")
    check("匹配不上返回 None", match_city(jiangsu, "宿迁")[0], None)
    check(
        "匹配不上时回传候选列表",
        match_city(jiangsu, "宿迁")[1],
        jiangsu,
    )

    # 邻近站点代理：GB50009-2012 的台站密度远低于行政区密度。
    # 广东只有 25 个台站，佛山、东莞、中山、珠海全都没有台站，
    # 直接放弃就查不到当地风压——这是评审材料包 A（佛山高明）踩到的坑。
    guangdong = [
        "广州市", "南雄", "连县", "韶关", "佛岗", "连平", "梅县", "广宁", "高要",
        "河源", "惠阳", "五华", "汕头市", "惠来", "南澳", "信宜", "罗定", "台山",
        "深圳市", "汕尾", "湛江市", "阳江", "电白", "台山县上川岛", "徐闻",
    ]
    check("同名台站不算代理：广州", resolve_station(guangdong, "广州市"), ("广州市", False))
    # 惠州本身没有台站，规范里只有市内的惠阳台站——算代理，报告里要标注口径
    check("市内台站代理：惠州 -> 惠阳", resolve_station(guangdong, "惠州"), ("惠阳", True))
    check("无台站城市走邻近代理：佛山", resolve_station(guangdong, "佛山"), ("高要", True))
    check("无台站城市走邻近代理：东莞", resolve_station(guangdong, "东莞"), ("广州市", True))
    check("完全无依据时返回 None，不猜", resolve_station(guangdong, "拉萨"), (None, False))

    # 地址只写到区时补出地级市（照片水印常只写到区）
    check("高明区 -> 佛山市", city_from_district("高明区"), "佛山市")
    check("南海区 -> 佛山市", city_from_district("南海区"), "佛山市")
    check("没有对应关系返回空串", city_from_district("不存在区"), "")

    # 单位换算：v = sqrt(2000 * w / 1.225)
    check("0.45 kN/m² -> 27.1 m/s", round(wind_speed_from_pressure(0.45), 1), 27.1)
    check("0.40 kN/m² -> 25.6 m/s", round(wind_speed_from_pressure(0.40), 1), 25.6)
    check("0.55 kN/m² -> 30.0 m/s", round(wind_speed_from_pressure(0.55), 1), 30.0)
    check("0.50 kN/m² -> 28.6 m/s", round(wind_speed_from_pressure(0.50), 1), 28.6)

    print()
    if failures:
        print(f"{failures} 项未通过")
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
