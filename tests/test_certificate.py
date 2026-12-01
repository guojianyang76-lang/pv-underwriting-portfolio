"""备案证通道自测：只测确定性部分，不消耗 API 额度。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from vision.certificate import (  # noqa: E402
    REJECT_KEYWORDS,
    _consistency,
    find_reject_keywords,
    same_address,
    same_group,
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

    # 精确命中：模型读对了字，代码必须拦住
    hit = find_reject_keywords(["盐城市大丰区三龙镇渔光互补光伏电站项目"])
    check("渔光互补 -> 精确命中", hit["exact"], ["渔光"])

    hit = find_reject_keywords(["XX 县 20MW 集中式光伏电站"])
    check("集中式 -> 精确命中", hit["exact"], ["集中式"])

    hit = find_reject_keywords(["XX 县滩涂光伏发电项目"])
    check("滩涂 -> 精确命中", hit["exact"], ["滩涂"])

    # 语义近似：字面不同但业务等价，必须转人工复核而不是放行
    hit = find_reject_keywords(["XX 县鱼塘光伏发电项目"])
    check("鱼塘光伏 -> 语义命中", list(hit["alias"]), ["渔光"])

    # 合规标的不能误伤
    hit = find_reject_keywords(["苏州晨光精密制造有限公司 1.2MW 屋顶分布式光伏发电项目"])
    check("合规项目 -> 无命中", hit["exact"], [])
    check("合规项目 -> 无语义命中", hit["alias"], {})

    # 每个禁投词都能被拦住（漏检是底线问题），遍历词表以便新增词自动纳入回归
    for word in REJECT_KEYWORDS:
        hit = find_reject_keywords([f"某项目包含{word}字样"])
        check(f"关键词 {word} 必须命中", hit["exact"], [word])

    check("禁投词表覆盖农光", "农光" in REJECT_KEYWORDS, True)
    check("禁投词表覆盖海上", "海上" in REJECT_KEYWORDS, True)

    # 交叉验证
    check("单位一致", _consistency("苏州晨光精密制造有限公司", "苏州晨光精密制造有限公司")[0], True)
    check("单位包含关系", _consistency("大丰新能发电有限公司", "大丰新能发电有限公司（分公司）")[0], True)
    check("单位不一致", _consistency("宁波恒隆橡塑制品有限公司", "宁波恒隆新材料有限公司")[0], False)
    check("缺信息不判不一致", _consistency("", "某某公司")[0], True)

    # M5-2 业务复核人口径：要比"是否属同一集团"，不是比字符串；
    # 第二轮复核明确"判定为同一集团也要提示，不能直接通过"——所以是三态而不是布尔
    check(
        "同一主体：名称相同 -> same（直接通过）",
        same_group("苏州晨光精密制造有限公司", "苏州晨光精密制造有限公司")[0],
        "same",
    )
    check(
        "同一主体：名称包含 -> same（直接通过）",
        same_group("大丰新能发电有限公司", "大丰新能发电有限公司（分公司）")[0],
        "same",
    )
    check(
        "疑似同集团：子公司核心字号一致 -> related（只提示）",
        same_group("宁波恒隆橡塑制品有限公司", "宁波恒隆新材料有限公司")[0],
        "related",
    )
    check(
        "疑似同集团：投保材料显式声明关联关系 -> related（只提示）",
        same_group(
            "苏州晨光精密制造有限公司",
            "晨光新能源科技（苏州）有限公司",
            {"related_parties": ["晨光新能源科技（苏州）有限公司"]},
        )[0],
        "related",
    )
    check(
        "不同集团：核心字号不同 -> different（预警）",
        same_group("苏州晨光精密制造有限公司", "宁波恒隆新材料有限公司")[0],
        "different",
    )
    check(
        "一方缺信息不判不一致",
        same_group("", "宁波恒隆新材料有限公司")[0],
        "same",
    )
    check(
        "疑似同集团的说明里给出权威核验渠道",
        "国家企业信用信息公示系统"
        in same_group("宁波恒隆橡塑制品有限公司", "宁波恒隆新材料有限公司")[1],
        True,
    )

    # M5-3 业务复核人口径：地址看包含关系
    check(
        "地址包含关系即通过",
        same_address("江苏省苏州市吴中区木渎镇金枫路 128 号", "苏州市吴中区木渎镇金枫路128号")[0],
        True,
    )
    check(
        "地址无包含关系则预警",
        same_address("江苏省苏州市吴中区金枫路 128 号", "浙江省宁波市北仑区工业区 66 号")[0],
        False,
    )
    check(
        "地址只写到市也能判定包含",
        same_address("苏州市", "江苏省苏州市吴中区木渎镇金枫路 128 号")[0],
        True,
    )

    print()
    if failures:
        print(f"{failures} 项未通过")
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
