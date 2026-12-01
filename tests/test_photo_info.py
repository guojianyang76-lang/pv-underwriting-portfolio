"""照片信息提取通道自测：只测确定性部分（地址拆分、坐标归一、地区推断），不联网、不消耗 API 额度。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from vision.photo_info import (  # noqa: E402
    _normalize_bbox,
    infer_region,
    split_address_and_company,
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

    # 评审材料包 A 的实测水印串：地址 + 公司名连在一起，且中间有"机械实业"这种
    # 会先命中"实业"后缀的陷阱（旧实现会把地址截成"广东省佛山市高"）
    gaoda = "广东省佛山市高明区蓬山路82号示例新能源科技有限公司"
    check(
        "地址+公司名拆分（机械实业陷阱）",
        split_address_and_company(gaoda),
        ("广东省佛山市高明区蓬山路82号", "示例新能源科技有限公司"),
    )
    check(
        "地址与公司名之间有空格",
        split_address_and_company(
            "广东省佛山市高明区蓬山路82号 示例新能源科技有限公司"
        ),
        ("广东省佛山市高明区蓬山路82号", "示例新能源科技有限公司"),
    )
    check(
        "只有公司名时不产生假地址",
        split_address_and_company("晶科能源股份有限公司"),
        ("", "晶科能源股份有限公司"),
    )
    check(
        "只有地址时不误判成公司名",
        split_address_and_company("山东省烟台市牟平区通海路1号"),
        ("山东省烟台市牟平区通海路1号", ""),
    )
    check(
        "集团结尾的公司名",
        split_address_and_company("山东力诺集团"),
        ("", "山东力诺集团"),
    )
    check("空值", split_address_and_company(""), ("", ""))

    # 坐标归一：模型两种格式都出现过，必须收敛成统一的角点格式 [x0, y0, x1, y1]
    check("角点格式原样保留", _normalize_bbox([0.0, 0.57, 0.3, 0.62]), [0.0, 0.57, 0.3, 0.62])
    check(
        "[x,y,宽,高] 换算成角点",
        _normalize_bbox([0.07, 0.22, 0.5, 0.03]),
        [0.07, 0.22, 0.57, 0.25],
    )
    check(
        "右下角水印（宽高格式）",
        _normalize_bbox([0.7, 0.9, 0.28, 0.08]),
        [0.7, 0.9, 0.98, 0.98],
    )
    check(
        "越界坐标被夹回 [0,1]",
        _normalize_bbox([-0.1, 0.5, 0.5, 1.2]),
        [0.0, 0.5, 0.5, 1.0],
    )
    check("像素坐标不可用则丢弃", _normalize_bbox([120, 300, 400, 340]), None)
    check("长度不是 4 则丢弃", _normalize_bbox([1, 2]), None)
    check("非数字则丢弃", _normalize_bbox(["a", 0.1, 0.2, 0.3]), None)
    check("宽高为 0 的空框则丢弃", _normalize_bbox([0.5, 0.5, 0, 0]), None)
    check("小于千分之四的框则丢弃", _normalize_bbox([0.3, 0.3, 0.001, 0.001]), None)

    # 地区推断：照片水印只写到区时也要能推出省市，否则查不到气象数据
    check(
        "广东省佛山市高明区",
        infer_region("广东省佛山市高明区蓬山路82号"),
        {"province": "广东省", "city": "佛山市", "district": "高明区"},
    )
    check(
        "山东省烟台市牟平区",
        infer_region("山东省烟台市牟平区通海路1号"),
        {"province": "山东省", "city": "烟台市", "district": "牟平区"},
    )
    check("没有省市信息", infer_region("光伏电站全景照片"), {})

    print()
    if failures:
        print(f"{failures} 项未通过")
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
