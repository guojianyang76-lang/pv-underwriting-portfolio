"""生成演示用的四张图：系统架构图、核保流水线流程图、量化链路图、数据资产图。

为什么自己画：参赛材料的图必须和系统真实结构一致，通用制图工具的模板容易画成
"看起来对但不准"。这里把结构写进代码，图与代码同源，改了架构重跑一次即可。

输出：PNG（2 倍分辨率，可直接放进 PPT 或 Word）。
用法：python -X utf8 scripts/build_diagrams.py --out "<输出目录>"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SCALE = 2  # 2 倍分辨率，缩放进 PPT 不糊

ROOT = Path(__file__).resolve().parents[1]
RECOGNITION_CACHE = ROOT / "data" / "cache" / "recognitions"


def recognitions_count() -> int:
    """照片识别缓存现在有多少份。

    这个数字会随着处理过的材料增加（做过一次 499 → 632 的修正），
    所以从磁盘上数，不写死，避免图里的数字和实际包内容对不上。
    """
    try:
        return len(list(RECOGNITION_CACHE.glob("*.json")))
    except OSError:
        return 0


NAVY = "#1F3864"
NAVY_SOFT = "#E8EDF6"
SKY = "#0EA5E9"
SKY_SOFT = "#E0F2FE"
INK = "#111827"
MUTED = "#4B5563"
SUBTLE = "#9CA3AF"
LINE = "#D9D9D9"
AMBER = "#D97706"
AMBER_SOFT = "#FEF3C7"
GREEN = "#059669"
GREEN_SOFT = "#DCFCE7"
RED = "#DC2626"
RED_SOFT = "#FEE2E2"
SURFACE = "#F9FAFB"

FONT_REGULAR = r"C:\Windows\Fonts\msyh.ttc"
FONT_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    path = FONT_BOLD if bold else FONT_REGULAR
    try:
        return ImageFont.truetype(path, size * SCALE, index=0)
    except OSError:
        return ImageFont.truetype(FONT_REGULAR, size * SCALE, index=0)


def canvas(width: int, height: int) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    image = Image.new("RGB", (width * SCALE, height * SCALE), "white")
    return image, ImageDraw.Draw(image)


def text_width(draw: ImageDraw.ImageDraw, value: str, use_font) -> int:
    box = draw.textbbox((0, 0), value, font=use_font)
    return box[2] - box[0]


def centered_text(
    draw: ImageDraw.ImageDraw,
    box_coords: tuple[int, int, int, int],
    value: str,
    use_font,
    color: str = INK,
) -> None:
    x0, y0, x1, y1 = [item * SCALE for item in box_coords]
    width = text_width(draw, value, use_font)
    height = draw.textbbox((0, 0), value, font=use_font)[3]
    draw.text(
        ((x0 + x1 - width) / 2, (y0 + y1 - height) / 2),
        value,
        font=use_font,
        fill=color,
    )


def left_text(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    value: str,
    use_font,
    color: str = INK,
) -> None:
    draw.text((x * SCALE, y * SCALE), value, font=use_font, fill=color)


def box(
    draw: ImageDraw.ImageDraw,
    rect: tuple[int, int, int, int],
    fill: str = "white",
    border: str = LINE,
    radius: int = 10,
    width: int = 2,
) -> None:
    x0, y0, x1, y1 = [item * SCALE for item in rect]
    draw.rounded_rectangle(
        (x0, y0, x1, y1),
        radius=radius * SCALE,
        fill=fill,
        outline=border,
        width=width * SCALE,
    )


def arrow(
    draw: ImageDraw.ImageDraw,
    start: tuple[int, int] | tuple[int, int, int, int],
    end: tuple[int, int] | None = None,
    color: str = SUBTLE,
    width: int = 3,
    head: int = 11,
) -> None:
    # 允许两种写法：arrow(draw, (x0, y0), (x1, y1)) 或 arrow(draw, (x0, y0, x1, y1), 颜色, 线宽)
    if len(start) == 4 and (end is None or isinstance(end, str)):
        if isinstance(end, str):
            color, width = end, color if isinstance(color, int) else width
        start, end = (start[0], start[1]), (start[2], start[3])
    x0, y0 = [item * SCALE for item in start]
    x1, y1 = [item * SCALE for item in end]
    draw.line((x0, y0, x1, y1), fill=color, width=width * SCALE)
    if abs(x1 - x0) >= abs(y1 - y0):
        direction = 1 if x1 > x0 else -1
        points = [
            (x1, y1),
            (x1 - direction * head * SCALE, y1 - head * SCALE * 0.6),
            (x1 - direction * head * SCALE, y1 + head * SCALE * 0.6),
        ]
    else:
        direction = 1 if y1 > y0 else -1
        points = [
            (x1, y1),
            (x1 - head * SCALE * 0.6, y1 - direction * head * SCALE),
            (x1 + head * SCALE * 0.6, y1 - direction * head * SCALE),
        ]
    draw.polygon(points, fill=color)


def title_block(draw: ImageDraw.ImageDraw, width: int, title: str, subtitle: str) -> None:
    left_text(draw, 60, 44, title, font(30, bold=True), NAVY)
    left_text(draw, 60, 92, subtitle, font(17), MUTED)
    draw.line(
        (60 * SCALE, 128 * SCALE, (width - 60) * SCALE, 128 * SCALE),
        fill=LINE,
        width=2 * SCALE,
    )


def build_architecture(out_dir: Path) -> Path:
    width, height = 1600, 1000
    image, draw = canvas(width, height)
    title_block(
        draw,
        width,
        "分布式光伏财产险 AI 智能核保 · 系统架构",
        "四层分工：模型只做抽取、规则只做判定、报告只做呈现，任一层都不越界替代下一层",
    )

    box(draw, (60, 168, 300, 690), fill=SURFACE, border=LINE)
    centered_text(draw, (60, 182, 300, 216), "输入材料（8 类）", font(19, bold=True), NAVY)
    materials = [
        "M1 电站全景照",
        "M2 屋顶连接处",
        "M3 女儿墙",
        "M4 屋顶下车间",
        "M5 备案证 / 设备清单",
        "M6 电气与防雷接地",
        "M7 逆变器与汇流箱",
        "M8 监控区域",
    ]
    for index, item in enumerate(materials):
        left_text(draw, 82, 246 + index * 52, item, font(16), MUTED)

    layers = [
        (
            "决策与报告层",
            "汇总环境风险 + 设备抗灾能力 + 气象风险",
            "网页工作台（交互核对）｜PDF 报告（归档阅读）",
            SKY_SOFT,
            SKY,
        ),
        (
            "规则引擎层",
            "把识别结果匹配核保规则，输出每项材料的审核结论",
            "YAML 规则表驱动｜8 类材料 32 项检查项｜结论优先级链",
            NAVY_SOFT,
            NAVY,
        ),
        (
            "多通道识别层",
            "提取事实：环境标签、安装类型、遮挡、通道、铭牌、证件字段",
            "多模态模型交叉验证 + 自动降级｜只采信能被描述印证的结论",
            SKY_SOFT,
            SKY,
        ),
        (
            "材料解析层",
            "照片 / PDF / Excel 统一成可识别的输入",
            "按 8 类材料分目录归一化｜图片规范化为页图｜表格兼容多种表头",
            SURFACE,
            LINE,
        ),
    ]
    top = 168
    layer_height = 122
    gap = 18
    for index, (name, duty, design, fill, border) in enumerate(layers):
        y0 = top + index * (layer_height + gap)
        box(draw, (340, y0, 1240, y0 + layer_height), fill=fill, border=border)
        left_text(draw, 372, y0 + 20, name, font(22, bold=True), NAVY)
        left_text(draw, 372, y0 + 58, duty, font(17), INK)
        left_text(draw, 372, y0 + 88, design, font(15), MUTED)
        if index > 0:
            arrow(draw, (790, y0 - gap, 790, y0 - 4), SUBTLE, 3)

    arrow(draw, (300, 420, 338, 420), SUBTLE, 3)
    arrow(draw, (1240, 420, 1278, 420), SUBTLE, 3)

    box(draw, (1280, 168, 1540, 690), fill=SURFACE, border=LINE)
    centered_text(draw, (1280, 182, 1540, 216), "输出", font(19, bold=True), NAVY)
    outputs = [
        "综合核保意见",
        "（承保 / 拒保 /",
        "　加费 / 附加条件）",
        "",
        "逐项材料结论",
        "风险点清单",
        "照片识别定位",
        "自然灾害风险量化",
        "处置建议",
        "PDF 报告 + 网页工作台",
    ]
    for index, item in enumerate(outputs):
        left_text(draw, 1302, 246 + index * 40, item, font(16), MUTED)

    box(draw, (60, 720, 1540, 940), fill="white", border=NAVY)
    centered_text(draw, (60, 736, 1540, 774), "三条贯穿原则", font(20, bold=True), NAVY)
    principles = [
        ("原则一", "模型只做抽取不做判定", "识别层不产出「建议拒保」这类结论，只回答「画面里有没有水面」"),
        ("原则二", "规则由业务配置、由代码执行", "业务方直接改 YAML 规则表，两轮复核共 17 条修改只动规则表"),
        ("原则三", "置信度是一等公民", "结论都带着可信程度输出；低于阈值转「建议补材」，不强出结论"),
    ]
    for index, (tag, head, detail) in enumerate(principles):
        y = 796 + index * 46
        left_text(draw, 92, y, tag, font(16, bold=True), SKY)
        left_text(draw, 188, y, head, font(17, bold=True), INK)
        left_text(draw, 522, y + 2, detail, font(15), MUTED)

    target = out_dir / "01-系统架构图.png"
    image.save(target)
    return target


def build_pipeline(out_dir: Path) -> Path:
    width, height = 1600, 900
    image, draw = canvas(width, height)
    title_block(
        draw,
        width,
        "核保流水线 · 从材料上传到核保意见",
        "五步流水线，每一步都有明确产出与验证方式；拒保结论优先于「建议补材」",
    )

    steps = [
        ("① 材料解析", "照片 / PDF / Excel", "统一成可识别输入", "分目录归一化"),
        ("② 多模态识别", "多模型交叉验证", "抽事实，带位置与置信度", "自动降级 + 缓存"),
        ("③ 规则匹配", "YAML 规则表", "32 项检查项逐条出结论", "结论优先级链"),
        ("④ 风险量化", "型号 → 参数 → 气象", "抗击能力与出险风险等级", "支架折减 + 加费幅度"),
        ("⑤ 报告输出", "网页 + PDF", "核保人可直接使用", "每条结论可追溯"),
    ]
    box_width = 268
    gap = 24
    top = 190
    for index, (name, tool, output, detail) in enumerate(steps):
        x0 = 60 + index * (box_width + gap)
        box(draw, (x0, top, x0 + box_width, top + 250), fill="white", border=NAVY)
        centered_text(draw, (x0, top + 16, x0 + box_width, top + 58), name, font(21, bold=True), NAVY)
        left_text(draw, x0 + 20, top + 82, "手段：" + tool, font(16), INK)
        left_text(draw, x0 + 20, top + 122, "产出：" + output, font(16), INK)
        left_text(draw, x0 + 20, top + 162, "特点：" + detail, font(15), MUTED)
        if index < len(steps) - 1:
            arrow(draw, (x0 + box_width, top + 125, x0 + box_width + gap - 4, top + 125), SUBTLE, 3)

    box(draw, (60, 486, 1540, 636), fill=SURFACE, border=LINE)
    centered_text(draw, (60, 498, 1540, 534), "对应官方三层目标", font(19, bold=True), NAVY)
    goals = [
        ("L1 识别层（30%）", "不少于 4 类材料自动解析与风险识别", "实测：89 张真实照片回测，拒保场景漏检 0 张"),
        ("L2 规则层（30%）", "识别结果匹配规则，输出每项材料结论", "32 项检查项，按结论优先级链归因并留痕"),
        ("L3 决策层（40%）", "汇总输出综合核保意见 + 结构化报告", "网页工作台 + PDF 报告，逐条可追溯"),
    ]
    for index, (tag, duty, evidence) in enumerate(goals):
        y = 548 + index * 30
        left_text(draw, 92, y, tag, font(16, bold=True), SKY)
        left_text(draw, 320, y, duty, font(15), INK)
        left_text(draw, 800, y, evidence, font(15), MUTED)

    box(draw, (60, 666, 1540, 846), fill="white", border=LINE)
    centered_text(draw, (60, 678, 1540, 714), "两条关键分支", font(19, bold=True), NAVY)
    branches = [
        ("命中拒保场景", "涉水、农业、滩涂、山地、沙漠化、非屋顶类安装 → 直接拒保", RED, RED_SOFT),
        ("置信度不足 / 材料不全", "看不清、拍不全、水印不合规 → 建议补材，写明补拍什么", AMBER, AMBER_SOFT),
    ]
    for index, (head, detail, color, fill) in enumerate(branches):
        x0 = 92 + index * 716
        box(draw, (x0, 726, x0 + 690, 820), fill=fill, border=color)
        left_text(draw, x0 + 22, 742, head, font(18, bold=True), color)
        left_text(draw, x0 + 22, 778, detail, font(15), INK)

    target = out_dir / "02-核保流水线流程图.png"
    image.save(target)
    return target


def build_quant_chain(out_dir: Path) -> Path:
    width, height = 1600, 820
    image, draw = canvas(width, height)
    title_block(
        draw,
        width,
        "组件抗灾能力 → 出险风险等级 · 量化链路",
        "命题点名的核心差异化能力：把「看照片判风险」升级为「环境 + 设备抗灾 + 气象 = 出险等级」",
    )

    steps = [
        ("① 取型号", "铭牌 / 设备清单 / 备案证", ["LR7-72HVD-640M"], "按型号特征区分组件与逆变器"),
        ("② 配参数", "厂商公开数据表", ["抗风压 2400Pa", "雪荷载 5400Pa", "抗冰雹 25mm"], "图片型 PDF：模型抄原文、代码抽数值"),
        ("③ 取气象", "GB 50009 表 E.5", ["风压 0.45 kN/m²", "→ 设计风速 27.1 m/s"], "覆盖 589 个台站 / 34 个省级行政区"),
        ("④ 算比值", "组件实际能力 ÷ 当地需求", ["叠加支架折减", "0.85 / 0.90 / 1.00"], "按最薄弱环节定级"),
    ]
    box_width = 330
    gap = 26
    for index, (name, source, values, note) in enumerate(steps):
        x0 = 60 + index * (box_width + gap)
        box(draw, (x0, 176, x0 + box_width, 456), fill="white", border=NAVY)
        centered_text(draw, (x0, 190, x0 + box_width, 230), name, font(21, bold=True), NAVY)
        left_text(draw, x0 + 22, 248, source, font(15), MUTED)
        for value_index, row in enumerate(values):
            left_text(draw, x0 + 22, 292 + value_index * 34, row, font(19, bold=True), INK)
        left_text(draw, x0 + 22, 410, note, font(14), MUTED)
        if index < len(steps) - 1:
            arrow(draw, (x0 + box_width, 316, x0 + box_width + gap - 4, 316), SUBTLE, 3)

    box(draw, (60, 496, 1540, 776), fill=SURFACE, border=LINE)
    centered_text(
        draw,
        (60, 510, 1540, 548),
        "⑤ 按比值分档（加费线 0.8、免责线 0.6 由业务复核人确认）",
        font(19, bold=True),
        NAVY,
    )
    bands = [
        ("比值 ≥ 1.0", "充足", ["按标准条件承保"], GREEN, GREEN_SOFT),
        ("0.8 ~ 1.0", "临界", ["记录并提示，不加费"], SKY, SKY_SOFT),
        ("0.7 ~ 0.8", "不足", ["建议加费 +10%"], AMBER, AMBER_SOFT),
        ("0.6 ~ 0.7", "不足", ["建议加费 +20%"], AMBER, AMBER_SOFT),
        ("< 0.6", "明显不足", ["建议加费 +30%", "并附加免责条款"], RED, RED_SOFT),
    ]
    band_width = 284
    for index, (ratio, level, actions, color, fill) in enumerate(bands):
        x0 = 88 + index * (band_width + 8)
        box(draw, (x0, 572, x0 + band_width, 748), fill=fill, border=color)
        centered_text(draw, (x0, 586, x0 + band_width, 620), ratio, font(18, bold=True), color)
        centered_text(draw, (x0, 622, x0 + band_width, 652), level, font(16), INK)
        for action_index, row in enumerate(actions):
            centered_text(
                draw,
                (x0 + 8, 676 + action_index * 28, x0 + band_width - 8, 700 + action_index * 28),
                row,
                font(15),
                MUTED,
            )

    target = out_dir / "03-量化链路图.png"
    image.save(target)
    return target


def build_data_assets(out_dir: Path) -> Path:
    width, height = 1600, 880
    image, draw = canvas(width, height)
    title_block(
        draw,
        width,
        "数据资产 · 来源、规模与去向",
        "结论的可信度取决于数据从哪来；查不到就如实标注「需人工核验」，不填一个看起来合理的数字",
    )

    columns = [
        (
            "数据来源",
            [
                ("厂商公开数据表", "主流品牌产品页 / 数据表 PDF"),
                ("GB 50009-2012 表 E.5", "全国各城市雪压、风压、气温"),
                ("公开组件库", "型号 → 产品页 索引"),
                ("命题方材料与规则", "材料清单 / 审核规则 / 支架知识"),
                ("团队实测数据", "89 张真实光伏照片人工核验"),
            ],
        ),
        (
            "本地数据资产",
            [
                ("组件型号索引 4025 条", "覆盖 ENF 202 / 548 页，含产品页链接与型号主干"),
                ("本地参数库 12 个型号", "人工核验，判定优先级最高"),
                ("气象台站 589 个", "34 个省级行政区，断网可用"),
                (f"照片识别缓存 {recognitions_count()} 份", "含模型、耗时与原始输出"),
                ("核保规则表 v0.4.0", "8 类材料 32 项检查项"),
            ],
        ),
        (
            "在系统里怎么用",
            [
                ("量化链路", "型号匹配参数，与当地气象比对定级"),
                ("规则引擎", "每条结论都带依据条款与证据原文"),
                ("报告可追溯", "标明来源链接与匹配层级"),
                ("可复现", "断网、无密钥也能跑出同样结论"),
                ("可扩展", "按厂商批量补数，按省扩气象覆盖"),
            ],
        ),
    ]
    column_width = 460
    gap = 40
    for index, (name, rows) in enumerate(columns):
        x0 = 60 + index * (column_width + gap)
        box(draw, (x0, 176, x0 + column_width, 664), fill="white", border=NAVY)
        centered_text(draw, (x0, 190, x0 + column_width, 232), name, font(21, bold=True), NAVY)
        for row_index, (head, detail) in enumerate(rows):
            y = 252 + row_index * 80
            box(
                draw,
                (x0 + 20, y, x0 + column_width - 20, y + 66),
                fill=SURFACE,
                border=LINE,
                radius=8,
                width=1,
            )
            left_text(draw, x0 + 38, y + 12, head, font(16, bold=True), INK)
            left_text(draw, x0 + 38, y + 40, detail, font(14), MUTED)
        if index < len(columns) - 1:
            arrow(draw, (x0 + column_width, 420, x0 + column_width + gap - 6, 420), SUBTLE, 4)

    box(draw, (60, 694, 1540, 834), fill=AMBER_SOFT, border=AMBER)
    centered_text(
        draw, (60, 708, 1540, 744), "可信度分级（报告里会逐条标注）", font(19, bold=True), AMBER
    )
    notes = [
        "已人工核验：厂商数据表核对后录入，优先级最高",
        "联网查到（同型号）：保留公开链接，可逐条复核",
        "同系列推断：功率档不同但主干一致，标注需人工核验",
        "代理站：该市无独立台站，用同省省会站代理并标注口径",
        "待采集：查不到就如实登记，不猜数值",
    ]
    for index, item in enumerate(notes):
        y = 758 + (index % 3) * 28
        x = 92 + (index // 3) * 740
        left_text(draw, x, y, "· " + item, font(15), INK)

    target = out_dir / "04-数据资产图.png"
    image.save(target)
    return target


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    for builder in (build_architecture, build_pipeline, build_quant_chain, build_data_assets):
        target = builder(out_dir)
        print(f"已生成 {target.name}（{target.stat().st_size / 1024:.0f} KB）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
