"""照片通道自测：只测确定性部分（标签归一、水印校验、聚合），不消耗 API 额度。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from vision.photos import (  # noqa: E402
    ENVIRONMENT_LABELS,
    _reject_hits,
    _bool_votes,
    _collect_list,
    _worst_obstruction,
    map_environment_labels,
    merge_environment,
    normalize_installation_type,
    site_type_from_texts,
    strip_background_clauses,
    watermark_within_days,
)


def _models(*pairs):
    """构造 per_image 结构：pairs 为 (模型名, 标签列表, 描述) 三元组。"""
    return [
        (Path("x.jpg"), {name: {"environment_labels": labels, "summary": summary} for name, labels, summary in pairs})
    ]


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

    # 结构化标签
    check("鱼塘 -> 涉水 + 渔业", sorted(map_environment_labels(["鱼塘"])), ["涉水", "渔业"])
    check("稻田 -> 农田", list(map_environment_labels(["稻田"])), ["农田"])
    check("养殖场 -> 畜牧", sorted(map_environment_labels(["养殖场"])), ["畜牧"])
    check("滩地 -> 滩涂", list(map_environment_labels(["滩地"])), ["滩涂"])
    check("山坡 -> 山地", list(map_environment_labels(["山坡"])), ["山地"])
    check("戈壁 -> 沙漠化", list(map_environment_labels(["戈壁"])), ["沙漠化"])

    # 合规场景不能误伤
    check("彩钢瓦厂房 -> 无风险环境", map_environment_labels(["彩钢瓦屋顶厂房，周边为工业园区"]), {})
    check("平屋顶 -> 无风险环境", map_environment_labels(["水泥平屋顶，周边是办公楼"]), {})

    # 关键兜底：模型标签留空，但描述里写了风险，代码必须捞出来
    check(
        "标签留空但描述提到鱼塘",
        sorted(map_environment_labels(["", "照片左侧是鱼塘水面，远处是农田"])),
        ["农田", "涉水", "渔业"],
    )

    # 每个拒保环境都必须能被识别（漏检是底线问题）
    for label in ENVIRONMENT_LABELS:
        hits = map_environment_labels([label])
        check(f"环境标签 {label} 必须命中", label in hits, True)

    # 拒保标签过滤
    hits = map_environment_labels(["鱼塘", "彩钢瓦"])
    check("拒保过滤保留涉水渔业", sorted(_reject_hits(hits, ENVIRONMENT_LABELS)), ["涉水", "渔业"])
    check("拒保过滤可裁剪标签", _reject_hits(hits, ("农机",)), {})

    # 遮挡程度取最严重
    per_image = [
        (Path("a.jpg"), {"qwen": {"array_obstruction": "minor"}}),
        (Path("b.jpg"), {"qwen": {"array_obstruction": "severe"}}),
    ]
    check("遮挡取最严重", _worst_obstruction(per_image)[0], "severe")

    # 阶段二字段：多模型多照片的列表字段要合并去重，布尔字段要能收集投票
    stage2 = [
        (
            Path("a.jpg"),
            {
                "qwen": {
                    "storage_goods": ["塑料粒子", "纸箱"],
                    "structure_defects": [],
                    "fire_equipment_present": True,
                },
                "glm": {
                    "storage_goods": ["纸箱", "成品家具"],
                    "structure_defects": ["梁柱裂缝"],
                    "fire_equipment_present": False,
                },
            },
        )
    ]
    check(
        "阶段二列表字段合并去重",
        _collect_list(stage2, "storage_goods"),
        ["塑料粒子", "纸箱", "成品家具"],
    )
    check("阶段二列表字段可空", _collect_list(stage2, "hazardous_process"), [])
    check("阶段二布尔投票", _bool_votes(stage2, "fire_equipment_present"), [True, False])
    per_image = [(Path("a.jpg"), {"qwen": {"array_obstruction": "none"}})]
    check("无遮挡", _worst_obstruction(per_image)[0], "none")

    # 水印日期校验
    check("起保前 7 天", watermark_within_days("2026年10月18日", "2026-10-25"), True)
    check("起保前 40 天", watermark_within_days("2026-09-15", "2026-10-25"), False)
    check("起保当天", watermark_within_days("2026/10/25", "2026-10-25"), True)
    check("缺日期不判定", watermark_within_days("", "2026-10-25"), None)

    # 安装类型归一
    check("彩钢板 -> 彩钢瓦屋顶", normalize_installation_type("彩钢板厂房"), "彩钢瓦屋顶")
    check("水泥平顶 -> 平屋顶", normalize_installation_type("水泥平顶"), "平屋顶")
    check("坡屋顶 -> 瓦片屋顶", normalize_installation_type("坡屋顶"), "瓦片屋顶")
    check("光伏车棚 -> 车棚顶", normalize_installation_type("光伏车棚"), "车棚顶")
    check("地面电站 -> 地面", normalize_installation_type("地面电站"), "地面")
    check("水面光伏 -> 其他", normalize_installation_type("水面"), "其他")
    check("空值 -> 空", normalize_installation_type(""), "")
    check("枚举内的值保持", normalize_installation_type("彩钢瓦屋顶"), "彩钢瓦屋顶")

    # 场地类型判断：描述里能否看出地面电站 / 屋面电站
    check(
        "描述含地面电站 -> ground",
        site_type_from_texts(["大型地面光伏电站"]),
        "ground",
    )
    check(
        "描述含屋顶 -> roof",
        site_type_from_texts(["屋顶光伏阵列及逆变器设备实景"]),
        "roof",
    )
    check("描述无场地线索 -> unknown", site_type_from_texts(["一片太阳能电池板"]), "unknown")

    # 三层判断：文字支撑、双模型一致、场地类型校验
    # 否定句不能当风险证据：接入 OpenCode 免费模型后真实踩到——模型爱把否定结论写全
    # （"无涉水、农田等地貌""未见农田、林地、水域等任何地貌特征"），
    # 关键词匹配会把里面的"农田/林地/水域"当成命中，直接造成误拒保。
    check("句首否定不成证据", strip_background_clauses("无涉水、农田等地貌"), "")
    check("否定列表不成证据", strip_background_clauses("未见农田、林地、水域等任何地貌特征"), "")
    check(
        "肯定句照常保留",
        strip_background_clauses("照片显示太阳能电池板建在水面之上"),
        "照片显示太阳能电池板建在水面之上",
    )
    check(
        "否定描述不产生风险标签",
        set(merge_environment(_models(("qwen", [], "未见农田、林地、水域等任何地貌特征；厂房屋顶光伏")))),
        set(),
    )

    check(
        "描述直接提到涉水 -> 采信",
        set(merge_environment(_models(("qwen", [], "水面上的光伏电站")))),
        {"涉水"},
    )
    check(
        "双模型一致给出滩涂（地面电站）-> 采信",
        set(merge_environment(_models(("qwen", ["滩涂"], "大型地面光伏电站"), ("glm", ["滩涂"], "大型地面光伏电站")))),
        {"滩涂"},
    )
    check(
        "地面电站 + 单模型标签 -> 采信",
        set(merge_environment(_models(("qwen", ["沙漠化"], "地面光伏阵列航拍图"), ("glm", ["平原"], "航拍图")))),
        {"沙漠化"},
    )
    check(
        "屋面电站 + 地貌标签无描述支撑 -> 不采信",
        set(merge_environment(_models(("qwen", ["山地"], "红色彩钢瓦屋顶及空调外机"), ("glm", ["山地"], "红色厂房的屋顶连接处")))),
        set(),
    )
    # 业务复核人第二轮明确：山坡地上的屋顶电站算山地风险，拒保
    check(
        "山坡地上的屋顶电站 -> 采信为山地（拒保）",
        set(merge_environment(_models(("qwen", ["山地"], "山坡地上的屋顶光伏电站"), ("glm", ["山地"], "山坡地屋顶电站")))),
        {"山地"},
    )
    check(
        "模型没给标签但描述写明山坡 -> 仍采信为山地",
        set(merge_environment(_models(("qwen", [], "建设在山坡上的厂房屋顶光伏电站"), ("glm", [], "屋面光伏，位于丘陵地带")))),
        {"山地"},
    )
    check(
        "屋面电站 + 背景景物描述 -> 不采信",
        set(merge_environment(_models(("qwen", ["农田"], "农村民居屋顶安装光伏板，背景为梯田山地"), ("glm", ["农田"], "白色建筑顶部安装有太阳能电池板")))),
        set(),
    )
    check(
        "描述无法判断场地 + 单模型标签 -> 不采信",
        set(merge_environment(_models(("qwen", [], "一片太阳能电池板"), ("glm", ["林业"], "太阳能电池板排列整齐")))),
        set(),
    )

    print()
    if failures:
        print(f"{failures} 项未通过")
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
