"""把核保报告 JSON 渲染成一份可直接阅读的 PDF 报告。

为什么要有它：网页工作台适合交互（点开看细节），但核保人需要一份**能直接打印、
按固定顺序从头看到尾**的正式报告。这个脚本不依赖浏览器，直接生成 PDF。

用法：
    python -X utf8 scripts/build_pdf_report.py <报告.json> [--out 输出.pdf]
    python -X utf8 scripts/build_pdf_report.py --all --out-dir output/pdf

报告固定按下面的顺序编排（框架固定，便于逐页核对）：
    封面与核保结论 → 一、投保信息 → 二、结论依据（结论优先级链）
    → 三、风险点清单 → 四、照片证据与识别定位 → 五、逐项材料审核结论
    → 六、自然灾害风险量化 → 七、处置建议 → 附录：验收指标与执行口径

照片部分会把识别到的信息位置**按照片的真实显示尺寸重新换算**后画上去，
保证标注框和照片上的文字是对齐的。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from reportlab.lib import colors  # noqa: E402
from reportlab.lib.enums import TA_CENTER  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet  # noqa: E402
from reportlab.lib.units import mm  # noqa: E402
from reportlab.lib.utils import ImageReader  # noqa: E402
from reportlab.pdfbase import pdfmetrics  # noqa: E402
from reportlab.pdfbase.ttfonts import TTFont  # noqa: E402
from reportlab.platypus import (  # noqa: E402
    Flowable,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

CJK_FONT = "ReportCJK"
CJK_BOLD = "ReportCJKBold"

FONT_CANDIDATES: tuple[tuple[str, str, int], ...] = (
    ("Microsoft YaHei", r"C:\Windows\Fonts\msyh.ttc", 0),
    ("Microsoft YaHei Bold", r"C:\Windows\Fonts\msyhbd.ttc", 0),
    ("SimHei", r"C:\Windows\Fonts\simhei.ttf", 0),
    ("SimSun", r"C:\Windows\Fonts\simsun.ttc", 0),
    ("Noto Sans CJK", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0),
)


def register_fonts() -> tuple[str, str]:
    """注册中文字体（常规 + 加粗）；找不到就退回内置字体并提示。"""
    regular = bold = None
    for path, target in (
        (FONT_CANDIDATES[0][1], "regular"),
        (FONT_CANDIDATES[1][1], "bold"),
    ):
        if not Path(path).exists():
            continue
        try:
            if target == "regular":
                pdfmetrics.registerFont(TTFont(CJK_FONT, path, subfontIndex=0))
                regular = CJK_FONT
            else:
                pdfmetrics.registerFont(TTFont(CJK_BOLD, path, subfontIndex=0))
                bold = CJK_BOLD
        except Exception:  # noqa: BLE001 - 字体文件异常时继续找下一个
            continue
    for name, path, index in FONT_CANDIDATES[2:]:
        if regular and bold:
            break
        if not Path(path).exists():
            continue
        try:
            if regular is None:
                pdfmetrics.registerFont(TTFont(CJK_FONT, path, subfontIndex=index))
                regular = CJK_FONT
            elif bold is None:
                pdfmetrics.registerFont(TTFont(CJK_BOLD, path, subfontIndex=index))
                bold = CJK_BOLD
        except Exception:  # noqa: BLE001
            continue
    if regular is None:
        print("[警告] 没有找到中文字体，PDF 里的中文可能显示为方块")
        regular = bold = "Helvetica"
    elif bold is None:
        bold = regular
    return regular, bold


INK = colors.HexColor("#111827")
INK_MUTED = colors.HexColor("#4B5563")
INK_SUBTLE = colors.HexColor("#9CA3AF")
LINE = colors.HexColor("#E5E7EB")
SURFACE = colors.HexColor("#F9FAFB")
NAVY = colors.HexColor("#1F3864")
ACCENT = colors.HexColor("#0EA5E9")
AMBER = colors.HexColor("#92400E")
AMBER_SOFT = colors.HexColor("#FEF3C7")

MEANING_LABELS = {
    "company_name": "公司名称",
    "address": "地址",
    "datetime": "拍摄时间",
    "coordinates": "经纬度",
    "equipment_brand": "设备品牌",
    "equipment_model": "设备型号",
    "capacity": "装机容量",
    "other": "其他文字",
}

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def decision_color(decision: str) -> colors.Color:
    text = decision or ""
    if any(key in text for key in ("拒保", "不承保", "拦截")):
        return colors.HexColor("#DC2626")
    if any(key in text for key in ("加费", "附加条件")):
        return colors.HexColor("#D97706")
    if any(key in text for key in ("建议补材", "待确认")):
        return colors.HexColor("#0891B2")
    if "预警" in text:
        return colors.HexColor("#EA580C")
    if "提示" in text:
        return colors.HexColor("#0284C7")
    if any(key in text for key in ("承保", "通过")):
        return colors.HexColor("#059669")
    return INK_MUTED


STRUCTURED_FIELD_LABELS = {
    "project_name": "项目名称",
    "project_unit": "项目单位",
    "project_address": "项目地址",
    "capacity": "装机容量",
}


def humanize_quote(value: Any) -> str:
    """把模型原始字典和英文词换成核保人可读的中文。"""

    text = str(value or "")
    text = re.sub(r"\bcombustibles\b", "可燃物", text, flags=re.IGNORECASE)
    text = re.sub(r"\bnone\b", "无", text, flags=re.IGNORECASE)
    text = re.sub(r"\bminor\b", "轻微", text, flags=re.IGNORECASE)
    text = re.sub(r"\bsevere\b", "严重", text, flags=re.IGNORECASE)
    structured = re.search(r"抽取字段[：:]\s*\{(.*)\}", text, flags=re.DOTALL)
    if structured:
        parts = [
            f"{STRUCTURED_FIELD_LABELS.get(key, key)}：{item.strip()}"
            for key, item in re.findall(r"'([^']+)'\s*:\s*'([^']*)'", structured.group(1))
            if item.strip()
        ]
        return "；".join(parts) if parts else "备案证字段未抽取到（需人工核验）"
    return text


def build_styles(regular: str, bold: str) -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "title", parent=base["Title"], fontName=bold, fontSize=19, leading=25,
            textColor=INK, spaceAfter=2,
        ),
        "subtitle": ParagraphStyle(
            "subtitle", fontName=regular, fontSize=10, leading=15, textColor=INK_MUTED,
        ),
        "h1": ParagraphStyle(
            "h1", fontName=bold, fontSize=14, leading=20, textColor=NAVY,
            spaceBefore=14, spaceAfter=6,
        ),
        "h2": ParagraphStyle(
            "h2", fontName=bold, fontSize=11.5, leading=16, textColor=INK,
            spaceBefore=8, spaceAfter=4,
        ),
        "body": ParagraphStyle(
            "body", fontName=regular, fontSize=9.5, leading=14.5, textColor=INK_MUTED,
        ),
        "small": ParagraphStyle(
            "small", fontName=regular, fontSize=8.2, leading=12, textColor=INK_SUBTLE,
        ),
        "warn": ParagraphStyle(
            "warn",
            fontName=regular,
            fontSize=9,
            leading=13.5,
            textColor=AMBER,
            backColor=AMBER_SOFT,
            borderPadding=(3, 5, 3, 5),
            spaceBefore=2,
            spaceAfter=2,
        ),
        "cell": ParagraphStyle(
            "cell", fontName=regular, fontSize=8.5, leading=12.5, textColor=INK,
            wordWrap="CJK",
        ),
        "cellMuted": ParagraphStyle(
            "cellMuted", fontName=regular, fontSize=8.2, leading=12, textColor=INK_MUTED,
            wordWrap="CJK",
        ),
        "cellHead": ParagraphStyle(
            "cellHead", fontName=bold, fontSize=8.5, leading=12.5, textColor=NAVY,
            wordWrap="CJK",
        ),
        "decision": ParagraphStyle(
            "decision", fontName=bold, fontSize=23, leading=29, textColor=INK,
            alignment=TA_CENTER,
        ),
        "center": ParagraphStyle(
            "center", fontName=regular, fontSize=8.5, leading=12.5, textColor=INK_SUBTLE,
            alignment=TA_CENTER,
        ),
    }


def cell(text: Any, style: ParagraphStyle) -> Paragraph:
    value = "" if text is None else str(text)
    value = value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return Paragraph(value, style)


def normalized_box(bbox: Any) -> tuple[float, float, float, float] | None:
    """归一化角点 [x0,y0,x1,y1]（左上为原点），越界夹回 [0,1]。"""
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return None
    try:
        x0, y0, x1, y1 = (float(item) for item in bbox)
    except (TypeError, ValueError):
        return None
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    x0, y0 = min(max(x0, 0.0), 1.0), min(max(y0, 0.0), 1.0)
    x1, y1 = min(max(x1, 0.0), 1.0), min(max(y1, 0.0), 1.0)
    if x1 - x0 < 0.002 or y1 - y0 < 0.002:
        return None
    return x0, y0, x1, y1


def position_text(bbox: Any) -> str:
    rect = normalized_box(bbox)
    if rect is None:
        return "位置未记录"
    x0, y0, x1, y1 = rect
    mid_x, mid_y = (x0 + x1) / 2, (y0 + y1) / 2
    horizontal = "左" if mid_x < 0.34 else "右" if mid_x > 0.66 else "中"
    vertical = "上" if mid_y < 0.34 else "下" if mid_y > 0.66 else "中"
    return f"{vertical}{horizontal}（横 {round(x0 * 100)}%-{round(x1 * 100)}% / 纵 {round(y0 * 100)}%-{round(y1 * 100)}%）"


class PhotoWithMarks(Flowable):
    """一张照片 + 按真实显示尺寸映射的识别位置框。

    关键点：先按原始像素宽高比把照片缩放进给定框，记下**实际绘制尺寸**，
    再把归一化坐标映射到该尺寸上。这样标注框一定压在照片对应位置，
    不会出现"按容器百分比摆框、但照片被裁切或缩放"导致的对不齐。
    """

    def __init__(
        self,
        image_path: Path,
        marks: list[dict[str, Any]],
        max_width: float,
        max_height: float,
        regular: str,
    ) -> None:
        super().__init__()
        self.image_path = image_path
        self.marks = marks
        self.regular = regular
        self.caption_height = 15.0
        try:
            self.image = ImageReader(str(image_path))
            self.image_width, self.image_height = self.image.getSize()
        except Exception:  # noqa: BLE001 - 图读不了就画占位框
            self.image = None
            self.image_width, self.image_height = 4.0, 3.0
        scale = min(max_width / self.image_width, max_height / self.image_height)
        self.draw_width = self.image_width * scale
        self.draw_height = self.image_height * scale

    def wrap(self, availWidth: float, availHeight: float) -> tuple[float, float]:
        self.width = self.draw_width
        self.height = self.draw_height + self.caption_height
        return self.width, self.height

    def draw(self) -> None:
        canvas = self.canv
        origin_y = self.caption_height
        if self.image is not None:
            canvas.drawImage(
                self.image, 0, origin_y,
                width=self.draw_width, height=self.draw_height, mask=None,
            )
        else:
            canvas.setStrokeColor(LINE)
            canvas.setFillColor(SURFACE)
            canvas.rect(0, origin_y, self.draw_width, self.draw_height, stroke=1, fill=1)
            canvas.setFillColor(INK_SUBTLE)
            canvas.setFont(self.regular, 8)
            canvas.drawCentredString(
                self.draw_width / 2, origin_y + self.draw_height / 2, "照片文件不可读"
            )

        for mark in self.marks:
            rect = normalized_box(mark.get("bbox"))
            if rect is None:
                continue
            x0, y0, x1, y1 = rect
            left = x0 * self.draw_width
            bottom = origin_y + (1 - y1) * self.draw_height
            width = (x1 - x0) * self.draw_width
            height = (y1 - y0) * self.draw_height

            canvas.setStrokeColor(ACCENT)
            canvas.setLineWidth(1.1)
            canvas.setFillColor(ACCENT, alpha=0.13)
            canvas.rect(left, bottom, width, height, stroke=1, fill=1)

            label = MEANING_LABELS.get(str(mark.get("meaning")), "信息")
            canvas.setFont(self.regular, 6.6)
            text_width = canvas.stringWidth(label, self.regular, 6.6)
            tag_y = min(bottom + height + 1.5, origin_y + self.draw_height - 8.5)
            canvas.setFillColor(ACCENT)
            canvas.rect(left, tag_y, text_width + 5, 8.2, stroke=0, fill=1)
            canvas.setFillColor(colors.white)
            canvas.drawString(left + 2.5, tag_y + 1.7, label)

        canvas.setFillColor(INK_SUBTLE)
        canvas.setFont(self.regular, 7.0)
        canvas.drawString(0, 3, f"{self.image_path.name}（{len(self.marks)} 处标注）")


def overall_of(report: dict[str, Any]) -> dict[str, Any]:
    return report.get("overall") or {}


ENVIRONMENT_REJECT_CHECKS = {"M1-1", "M2-1", "M2-2"}
REJECT_WORDS = ("拒保", "不承保", "拦截")


def effective_reject_points(
    report: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """返回（环境/业务范围拒保, 其他明确拒保）。

    历史报告里存在 environment_rejects / other_rejects 为空、但 risk_points 的
    decision_label 已标成“拒保”的情况。这里按同一口径补回，避免 PDF 的
    “本档归因”和结论优先级链跟最终意见互相打架。
    """

    overall = overall_of(report)
    environment = list(overall.get("environment_rejects") or [])
    other = list(overall.get("other_rejects") or [])
    if environment or other:
        return environment, other

    for point in overall.get("risk_points") or []:
        label = str(point.get("decision_label") or point.get("decision") or "")
        if not any(word in label for word in REJECT_WORDS):
            continue
        if str(point.get("check_id") or "") in ENVIRONMENT_REJECT_CHECKS:
            environment.append(point)
        else:
            other.append(point)
    return environment, other


def priority_tiers(report: dict[str, Any]) -> list[dict[str, Any]]:
    overall = overall_of(report)
    environment, other = effective_reject_points(report)
    more = overall.get("more_info_items") or []
    low = overall.get("low_confidence_items") or []
    rejected_ids = {item.get("check_id") for item in environment + other}
    hints = [
        point
        for point in (overall.get("risk_points") or [])
        if point.get("check_id") not in rejected_ids
    ]
    tiers = [
        {
            "order": "1", "title": "环境 / 业务范围风险", "outcome": "直接拒保",
            "description": "涉水、农业、滩涂、山地、沙漠化，或非屋顶 / 车棚类安装",
            "checks": [item.get("check_id") for item in environment],
        },
        {
            "order": "2", "title": "其他明确拒保风险", "outcome": "拒保",
            "description": "禁投关键词、火灾高风险行业未加费且三条同时成立等",
            "checks": [item.get("check_id") for item in other],
        },
        {
            "order": "3", "title": "材料不全 / 识别不清", "outcome": "建议补材",
            "description": "水印不满足要求、图片模糊过远、置信度低于阈值",
            "checks": [
                item.get("check_id") for item in [*more, *low] if item.get("check_id")
            ],
        },
        {
            "order": "4", "title": "一般风险提示", "outcome": "提示 / 加费",
            "description": "在可承保区间内记录的风险点，按条款要求加费或整改",
            "checks": [item.get("check_id") for item in hints],
        },
    ]
    decided = str(report.get("decision") or "")
    if "拒保" in decided:
        deciding = 0 if tiers[0]["checks"] else 1
    elif decided == "建议补材":
        deciding = 2
    elif hints:
        deciding = 3
    else:
        deciding = None
    for index, tier in enumerate(tiers):
        tier["active"] = bool(tier["checks"])
        tier["deciding"] = index == deciding
    return tiers


def resolve_photo(path_text: str, extra_roots: list[Path]) -> Path | None:
    if not path_text:
        return None
    candidate = Path(path_text)
    if candidate.is_absolute() and candidate.exists():
        return candidate
    for root in extra_roots:
        for attempt in (root / candidate, root / candidate.name):
            if attempt.exists():
                return attempt
    return candidate if candidate.exists() else None


# 嵌入 PDF 前把照片压到合适尺寸：原图动辄几 MB，直接嵌会让报告变成几十 MB。
PHOTO_MAX_EDGE = 1600
PHOTO_MAX_BYTES = 500 * 1024


def prepare_photo(path: Path, cache_dir: Path) -> Path:
    """把照片缩到最长边 PHOTO_MAX_EDGE 并转 JPEG，返回可直接嵌入的文件路径。

    标注框是按**归一化坐标**画的，缩放不影响对齐。
    """
    try:
        from PIL import Image
    except ImportError:  # pragma: no cover - 没装 Pillow 就用原图
        return path

    if path.stat().st_size <= PHOTO_MAX_BYTES:
        try:
            with Image.open(path) as probe:
                if max(probe.size) <= PHOTO_MAX_EDGE:
                    return path
        except Exception:  # noqa: BLE001
            return path

    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / f"{path.stem}-{path.stat().st_mtime_ns}.jpg"
    if target.exists():
        return target
    try:
        with Image.open(path) as image:
            image = image.convert("RGB")
            scale = PHOTO_MAX_EDGE / max(image.size)
            if scale < 1:
                image = image.resize(
                    (max(1, round(image.width * scale)), max(1, round(image.height * scale))),
                    Image.LANCZOS,
                )
            image.save(target, "JPEG", quality=82, optimize=True)
        return target
    except Exception:  # noqa: BLE001 - 压缩失败就退回原图
        return path


def _data_table_style(header: bool = True) -> TableStyle:
    commands: list[tuple] = [
        ("GRID", (0, 0), (-1, -1), 0.4, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    if header:
        commands.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EEF2F9")))
    return TableStyle(commands)


def two_column_table(
    rows: list[tuple[Any, Any]], styles: dict[str, ParagraphStyle], width: float
) -> Table:
    table = Table(
        [[cell(key, styles["cellHead"]), cell(value, styles["cell"])] for key, value in rows],
        colWidths=[width * 0.22, width * 0.78],
    )
    table.setStyle(_data_table_style(header=False))
    return table


def consistency_alert_block(
    alert: dict[str, Any], styles: dict[str, ParagraphStyle], width: float
) -> Table:
    """把材料一致性提醒渲染成醒目的彩色警示框（最高优先级提示核保人）。"""
    is_high = str(alert.get("severity") or "medium") == "high"
    border = colors.HexColor("#DC2626" if is_high else "#D97706")
    bg = colors.HexColor("#FEF2F2" if is_high else "#FFFBEB")
    strong = colors.HexColor("#B91C1C" if is_high else "#92400E")

    heading_style = ParagraphStyle(
        "alertHead",
        fontName=styles["h2"].fontName,
        fontSize=11.5,
        leading=16,
        textColor=strong,
        spaceAfter=3,
    )
    body_style = ParagraphStyle(
        "alertBody",
        fontName=styles["body"].fontName,
        fontSize=9.3,
        leading=14,
        textColor=strong,
        spaceAfter=1,
    )
    parts: list[Any] = [Paragraph("材料一致性提醒（最高优先级）", heading_style)]
    title = str(alert.get("title") or "")
    if title:
        parts.append(Paragraph(title, body_style))
    for reason in alert.get("reasons") or []:
        parts.append(Paragraph(f"· {reason}", body_style))
    companies = [str(item) for item in (alert.get("companies") or []) if item]
    if companies:
        parts.append(Paragraph(f"涉及企业：{'、'.join(companies)}", body_style))
    parts.append(
        Paragraph("请核保人核对是否误将多家企业的材料混投、或材料与照片不匹配。", body_style)
    )
    table = Table([[parts]], colWidths=[width])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), bg),
        ("BOX", (0, 0), (-1, -1), 1.2, border),
        ("LINEBEFORE", (0, 0), (0, -1), 5, border),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    return table


def conclusion_summary_block(
    digest: dict[str, Any], styles: dict[str, ParagraphStyle], width: float
) -> list[Any]:
    """页面顶部“综合核保意见”在 PDF 里的同源版本。

    摘要由规则引擎写入 report.json 的 conclusion 字段生成，PDF 只做排版，
    不再按风险点自行组织一套结论，保证网页与导出文件逐条能对上。
    """

    decision = str(digest.get("decision") or "")
    accent = decision_color(decision)
    headline_style = ParagraphStyle(
        "conclusionHeadline",
        fontName=styles["h2"].fontName,
        fontSize=10.8,
        leading=16,
        textColor=accent,
        spaceAfter=4,
    )
    reason_style = ParagraphStyle(
        "conclusionReason",
        fontName=styles["body"].fontName,
        fontSize=9.2,
        leading=14,
        textColor=INK,
        leftIndent=8,
        spaceAfter=2,
    )
    meta_style = ParagraphStyle(
        "conclusionMeta",
        fontName=styles["small"].fontName,
        fontSize=8.0,
        leading=12,
        textColor=INK_SUBTLE,
        spaceBefore=4,
    )

    parts: list[Any] = [
        Paragraph("核保意见摘要（与网页工作台同源）", styles["h2"]),
        Paragraph(str(digest.get("headline") or ""), headline_style),
    ]
    for reason in digest.get("reasons") or []:
        parts.append(Paragraph(f"· {reason}", reason_style))
    next_action = str(digest.get("next_action") or "").strip()
    if next_action:
        parts.append(Paragraph(f"建议动作：{next_action}", reason_style))

    box = Table([[parts]], colWidths=[width])
    box.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), SURFACE),
        ("BOX", (0, 0), (-1, -1), 0.8, LINE),
        ("LINEBEFORE", (0, 0), (0, -1), 4, accent),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    out: list[Any] = [box]

    decisive = digest.get("decisive") or []
    if decisive:
        rows = [[
            cell("决定性风险", styles["cellHead"]),
            cell("材料 / 检查项", styles["cellHead"]),
            cell("证据原文", styles["cellHead"]),
        ]]
        for point in decisive:
            detail = " ".join(
                str(item)
                for item in (point.get("evidence_file"), point.get("evidence_quote"))
                if item
            )
            rows.append([
                cell(point.get("decision") or "拒保", styles["cell"]),
                cell(f"{point.get('material') or '-'} · {point.get('check') or '-'}", styles["cell"]),
                cell(detail or "见风险点清单", styles["cellMuted"]),
            ])
        table = Table(rows, colWidths=[width * 0.14, width * 0.34, width * 0.52])
        table.setStyle(_data_table_style())
        out.extend([Spacer(1, 4), table])

    out.append(
        Paragraph(
            f"结果版本 {digest.get('version') or '-'}　|　生成时间 "
            f"{digest.get('generated_at') or '-'}　|　页面与 PDF 使用同一份报告数据",
            meta_style,
        )
    )
    return out


def collect_photos(
    report: dict[str, Any], photo_roots: list[Path]
) -> list[tuple[str, str, Path, list[dict[str, Any]]]]:
    photo_info = report.get("photo_info") or {}
    marks_by_file: dict[str, list[dict[str, Any]]] = {}
    for mark in photo_info.get("marks") or []:
        marks_by_file.setdefault(Path(str(mark.get("file") or "")).name, []).append(mark)

    out: list[tuple[str, str, Path, list[dict[str, Any]]]] = []
    for material in report.get("materials") or []:
        for file_text in material.get("files") or []:
            if Path(str(file_text)).suffix.lower() not in IMAGE_SUFFIXES:
                continue
            resolved = resolve_photo(str(file_text), photo_roots)
            if resolved is None:
                continue
            file_marks = [
                mark
                for mark in marks_by_file.get(resolved.name, [])
                if normalized_box(mark.get("bbox"))
            ]
            out.append(
                (
                    str(material.get("material_id") or ""),
                    str(material.get("name") or ""),
                    prepare_photo(resolved, ROOT / "tmp" / "pdf-photos"),
                    file_marks,
                )
            )
    return out


def build_story(
    report: dict[str, Any],
    styles: dict[str, ParagraphStyle],
    width: float,
    photo_roots: list[Path],
    regular: str,
    review: dict[str, Any] | None = None,
) -> list[Any]:
    story: list[Any] = []
    overall = overall_of(report)
    applicant = report.get("applicant") or {}
    counts = overall.get("counts") or {}
    decision = str(report.get("decision") or "-")
    digest = report.get("conclusion") or {}

    # ---------------- 封面与核保结论 ----------------
    story.append(Paragraph("分布式光伏财产险 · 智能核保报告", styles["title"]))
    story.append(
        Paragraph(
            f"案件编号 {report.get('case_id') or '-'}"
            f"　|　生成时间 {digest.get('generated_at') or datetime.now().strftime('%Y-%m-%d %H:%M')}"
            f"　|　结果版本 {digest.get('version') or '-'}"
            f"　|　命题 OPEN-AI-01",
            styles["subtitle"],
        )
    )
    story.append(Spacer(1, 10))
    story.append(
        Table(
            [[Paragraph(
                f'<font color="{decision_color(decision).hexval()}">{decision}</font>',
                styles["decision"],
            )]],
            colWidths=[width],
            style=TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), SURFACE),
                ("BOX", (0, 0), (-1, -1), 0.8, LINE),
                ("TOPPADDING", (0, 0), (-1, -1), 14),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 14),
            ]),
        )
    )
    story.append(Spacer(1, 4))
    story.append(
        Paragraph(
            f"被保人 {applicant.get('insured_name') or '-'}"
            f"　|　安装地址 {applicant.get('insured_address') or '-'}"
            f"　|　拟起保 {applicant.get('policy_start_date') or '-'}",
            styles["center"],
        )
    )
    story.append(Spacer(1, 12))
    effective_environment, effective_other = effective_reject_points(report)
    story.append(
        two_column_table(
            [
                ("审核范围", f"{counts.get('materials', 0)} 类材料 / {counts.get('checks', 0)} 项检查"),
                ("命中风险点", f"{counts.get('risk_points', 0)} 项"),
                ("本档归因", f"环境 / 业务范围 {len(effective_environment)} 项，"
                             f"其他明确拒保 {len(effective_other)} 项，"
                             f"需补材料 / 待核实 "
                             f"{len(overall.get('more_info_items') or []) + len(overall.get('low_confidence_items') or []) + len(overall.get('missing_materials') or [])} 项"),
                ("单套分析耗时", f"{(report.get('pipeline') or {}).get('elapsed_seconds', '-')} 秒"
                                 "（官方要求不超过 3 分钟）"),
            ],
            styles,
            width,
        )
    )

    # 结论依据速览：页面顶部显示什么，PDF 就显示什么。
    if digest:
        story.append(Spacer(1, 10))
        story.extend(conclusion_summary_block(digest, styles, width))
    else:
        # 兼容旧报告：没有 conclusion 字段时，退回按风险点直接列。
        risk_points = overall.get("risk_points") or []
        if risk_points:
            story.append(Spacer(1, 10))
            story.append(Paragraph("结论依据速览", styles["h2"]))
            summary_rows = [[
                cell("风险结论", styles["cellHead"]),
                cell("材料 / 检查项", styles["cellHead"]),
                cell("证据与依据", styles["cellHead"]),
            ]]
            for point in risk_points:
                evidence = point.get("evidence") or {}
                location = " ".join(
                    str(item) for item in (evidence.get("file"), evidence.get("location")) if item
                )
                quote = humanize_quote(evidence.get("quote"))
                detail = f"{location}：{quote}" if location and quote else (quote or location or "见证据说明")
                rule_ref = str(point.get("rule_ref") or "").strip()
                if rule_ref:
                    detail = f"{detail}　[依据 {rule_ref}]"
                summary_rows.append([
                    cell(point.get("decision_label") or point.get("decision") or "-", styles["cell"]),
                    cell(f"{point.get('material') or '-'} · {point.get('check') or '-'}", styles["cell"]),
                    cell(detail, styles["cellMuted"]),
                ])
            summary_table = Table(
                summary_rows,
                colWidths=[width * 0.16, width * 0.30, width * 0.54],
            )
            summary_table.setStyle(_data_table_style())
            story.append(summary_table)

    # ---------------- 一、投保信息 ----------------
    story.append(Paragraph("一、投保信息", styles["h1"]))
    insured_amount_raw = str(applicant.get("insured_amount_wan") or "").strip()
    insured_amount_text = (
        insured_amount_raw
        if insured_amount_raw.endswith(("万元", "万"))
        else (f"{insured_amount_raw} 万元" if insured_amount_raw else "")
    )
    policy_rows = [
        ("被保人名称", applicant.get("insured_name")),
        ("被保险地址", applicant.get("insured_address")),
        ("电站类型", applicant.get("project_type")),
        ("企业行业", applicant.get("industry")),
        ("装机容量", applicant.get("capacity_kw")),
        ("保额", insured_amount_text),
        ("拟起保日期", applicant.get("policy_start_date")),
        ("并网时间", applicant.get("grid_date")),
        ("安装地区", " ".join(filter(None, [applicant.get("province"), applicant.get("city")]))),
        ("安装商", applicant.get("installer")),
        ("运维商", applicant.get("operator")),
        ("近 5 年出险", applicant.get("claim_history")),
    ]
    filled = [(key, value) for key, value in policy_rows if value]
    if filled:
        pairs = []
        for index in range(0, len(filled), 2):
            row: list[Any] = []
            for key, value in filled[index : index + 2]:
                row.extend([cell(key, styles["cellHead"]), cell(value, styles["cell"])])
            if len(row) == 2:
                row.extend(["", ""])
            pairs.append(row)
        table = Table(pairs, colWidths=[width * 0.16, width * 0.34] * 2)
        table.setStyle(_data_table_style(header=False))
        story.append(table)
    else:
        story.append(Paragraph("（投保信息未填写）", styles["body"]))

    autofilled = (report.get("photo_info") or {}).get("autofilled") or {}
    if autofilled:
        items = "；".join(
            f"{key} 由照片填为 {value.get('value')}"
            f"（{Path(str(value.get('file') or '')).name}，位置 {value.get('bbox')}）"
            for key, value in autofilled.items()
        )
        story.append(Spacer(1, 6))
        story.append(Paragraph(f"其中以下字段由照片水印自动填入：{items}", styles["small"]))

    # ---------------- 二、结论依据：结论优先级链 ----------------
    story.append(Paragraph("二、结论依据：结论优先级链", styles["h1"]))
    consistency = overall.get("consistency_alert")
    if consistency:
        story.append(consistency_alert_block(consistency, styles, width))
        story.append(Spacer(1, 6))
    story.append(
        Paragraph(
            "结论不是风险点求和，而是按固定优先级从上一档往下判；"
            "上一档成立，下一档就不再重复出结论。",
            styles["body"],
        )
    )
    story.append(Spacer(1, 6))
    tier_rows = [[
        cell("顺序", styles["cellHead"]),
        cell("档次", styles["cellHead"]),
        cell("对应结论", styles["cellHead"]),
        cell("命中检查项", styles["cellHead"]),
        cell("状态", styles["cellHead"]),
    ]]
    for tier in priority_tiers(report):
        state = "本档决定本次结论" if tier["deciding"] else ("命中" if tier["active"] else "未命中")
        tier_rows.append([
            cell(tier["order"], styles["cell"]),
            cell(f"{tier['title']}（{tier['description']}）", styles["cell"]),
            cell(tier["outcome"], styles["cell"]),
            cell("、".join(item for item in tier["checks"] if item) or "-", styles["cellMuted"]),
            cell(state, styles["cell"]),
        ])
    table = Table(
        tier_rows,
        colWidths=[width * 0.06, width * 0.36, width * 0.12, width * 0.26, width * 0.20],
    )
    table.setStyle(_data_table_style())
    story.append(table)
    seen_notes: set[str] = set()
    for note in overall.get("notes") or []:
        text_note = str(note)
        if text_note in seen_notes:
            continue
        seen_notes.add(text_note)
        # 这三类笔记在上面已经以彩色警示框 / 优先级链表格的形式出现过，这里不再重复
        if text_note.startswith(
            (
                "【材料一致性】",
                "【高优先级·材料一致性】",
                "结论优先级：",
                "本案同时存在材料缺失",
                "存在缺失材料或关键识别结果置信度不足",
                "存在缺失材料或低置信度识别结果",
                "未发现拒保场景",
            )
        ):
            continue
        story.append(Spacer(1, 4))
        story.append(Paragraph(f"· {text_note}", styles["body"]))

    # ---------------- 三、风险点清单 ----------------
    story.append(Paragraph("三、风险点清单", styles["h1"]))
    risk_points = overall.get("risk_points") or []
    if risk_points:
        rows = [[
            cell("结论", styles["cellHead"]),
            cell("材料", styles["cellHead"]),
            cell("检查项", styles["cellHead"]),
            cell("依据", styles["cellHead"]),
            cell("位置与证据", styles["cellHead"]),
        ]]
        for point in risk_points:
            evidence = point.get("evidence") or {}
            location = " ".join(
                str(item) for item in (evidence.get("file"), evidence.get("location")) if item
            )
            quote = humanize_quote(evidence.get("quote"))
            detail = f"{location}：{quote}" if location and quote else (quote or location or "见证据说明")
            rows.append([
                cell(point.get("decision_label") or point.get("decision"), styles["cell"]),
                cell(point.get("material"), styles["cell"]),
                cell(f"{point.get('check')}（{point.get('check_id')}）", styles["cell"]),
                cell(point.get("rule_ref"), styles["cellMuted"]),
                cell(detail, styles["cellMuted"]),
            ])
        table = Table(rows, colWidths=[
            width * 0.11, width * 0.15, width * 0.19, width * 0.13, width * 0.42
        ])
        table.setStyle(_data_table_style())
        story.append(table)
    else:
        story.append(Paragraph("未发现风险点，可按标准条款承保。", styles["body"]))

    # ---------------- 四、照片证据与识别定位 ----------------
    story.append(Paragraph("四、照片证据与识别定位", styles["h1"]))
    photos = collect_photos(report, photo_roots)
    if photos:
        story.append(
            Paragraph(
                "每张照片上的蓝框就是系统识别到的信息位置，框上方标注识别类型；"
                "框按照片的真实显示尺寸换算，与照片上的文字对齐。",
                styles["body"],
            )
        )
        story.append(Spacer(1, 6))
        box_width = width / 2 - 6
        box_height = box_width * 0.7
        for index in range(0, len(photos), 2):
            chunk = photos[index : index + 2]
            cells = [
                PhotoWithMarks(path, marks, box_width, box_height, regular)
                for _, _, path, marks in chunk
            ]
            # 必须包成 Paragraph：直接放字符串的话表格会用默认的 Helvetica 画，
            # 中文字符会变成方块/乱码（这也是之前报告"看着乱"的原因之一）。
            labels = [
                cell(f"{material_id}　{material_name}", styles["cellMuted"])
                for material_id, material_name, _, _ in chunk
            ]
            row = Table([cells, labels], colWidths=[box_width + 6] * len(chunk))
            row.setStyle(TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
            ]))
            story.append(KeepTogether(row))

        marks = (report.get("photo_info") or {}).get("marks") or []
        if marks:
            story.append(Spacer(1, 6))
            story.append(Paragraph("照片读出的信息明细", styles["h2"]))
            rows = [[
                cell("信息类型", styles["cellHead"]),
                cell("读出内容", styles["cellHead"]),
                cell("来源照片", styles["cellHead"]),
                cell("位置", styles["cellHead"]),
            ]]
            for mark in marks:
                rows.append([
                    cell(MEANING_LABELS.get(str(mark.get("meaning")), mark.get("type") or "信息"), styles["cell"]),
                    cell(mark.get("value") or mark.get("content"), styles["cell"]),
                    cell(Path(str(mark.get("file") or "")).name, styles["cellMuted"]),
                    cell(position_text(mark.get("bbox")), styles["cellMuted"]),
                ])
            table = Table(rows, colWidths=[width * 0.14, width * 0.36, width * 0.2, width * 0.3])
            table.setStyle(_data_table_style())
            story.append(table)
    else:
        story.append(
            Paragraph(
                "本案件没有可读取的原始照片文件（预置规则样例只保留文件名），"
                "照片识别与标注信息见网页工作台。",
                styles["body"],
            )
        )

    story.append(PageBreak())

    # ---------------- 五、逐项材料审核结论 ----------------
    story.append(Paragraph("五、逐项材料审核结论", styles["h1"]))
    story.append(
        Paragraph(
            "按官方 8 类材料逐项列出结论、依据条款与识别证据；"
            "未提供的可选补充材料记为「不适用」；必需材料缺失或关键识别不清会转「建议补材」，"
            "补齐后重新核保，再根据新证据出承保 / 拒保结论。",
            styles["body"],
        )
    )
    story.append(Spacer(1, 6))
    for material in report.get("materials") or []:
        state = material.get("decision") or ""
        if material.get("issue"):
            state = f"{state}（{material.get('issue')}）"
        confidence_text = (
            f"　|　整体置信度 {round(float(material['confidence']) * 100)}%"
            if isinstance(material.get("confidence"), (int, float))
            else ""
        )
        story.append(Paragraph(
            f"{material.get('material_id')}　{material.get('name')}", styles["h2"]
        ))
        story.append(Paragraph(
            f"结论：{state}　|　{'已提供' if material.get('provided') else '未提供'}"
            f"　|　文件数 {len(material.get('files') or [])}{confidence_text}",
            styles["small"],
        ))
        checks = material.get("checks") or []
        if checks:
            rows = [[
                cell("检查项", styles["cellHead"]),
                cell("结论", styles["cellHead"]),
                cell("依据", styles["cellHead"]),
                cell("识别证据", styles["cellHead"]),
            ]]
            for check in checks:
                evidence = check.get("evidence") or {}
                quote = humanize_quote(evidence.get("quote"))
                note = str(evidence.get("note") or "")
                if str(check.get("check_id") or "") == "M1-4" and note:
                    detail_parts = [note]
                else:
                    detail_parts = [quote] if quote else []
                    if note and note not in quote:
                        detail_parts.append(note)
                detail = "；".join(item for item in detail_parts if item) or "-"
                label = check.get("decision") or ""
                if check.get("skipped_by"):
                    label = f"{label}（{'；'.join(check['skipped_by'])}）"
                rows.append([
                    cell(f"{check.get('name')}（{check.get('check_id')}）", styles["cell"]),
                    cell(label, styles["cell"]),
                    cell(check.get("source") or check.get("rule_ref") or "", styles["cellMuted"]),
                    cell(detail, styles["cellMuted"]),
                ])
            table = Table(rows, colWidths=[
                width * 0.24, width * 0.12, width * 0.21, width * 0.43
            ])
            table.setStyle(_data_table_style())
            story.append(table)
        story.append(Spacer(1, 10))

    # ---------------- 六、自然灾害风险量化 ----------------
    story.append(Paragraph("六、自然灾害风险量化", styles["h1"]))
    quant = report.get("quant") or {}
    if quant:
        story.append(
            Paragraph(
                "组件抗灾参数是组件型号自身的固有参数，同一型号在不同项目会相同；"
                "项目之间的差异看“组件能力 ÷ 当地需求”的比值，而不是只看绝对值。"
                "抗冰雹 25mm 多为 IEC 61215 标准试验口径，不代表各地冰雹风险相同。",
                styles["body"],
            )
        )
        story.append(Spacer(1, 6))
        component_rows = [
            ("组件型号", quant.get("量化_component_model") or quant.get("参数_quote")),
            ("厂商", quant.get("量化_vendor")),
            ("抗冰雹等级", quant.get("参数_抗冰雹等级")),
            ("抗风压等级", quant.get("参数_抗风压等级")),
            ("雪荷载等级", quant.get("参数_雪荷载等级")),
            ("匹配层级", quant.get("参数_匹配层级")),
            ("需人工核验", "是" if quant.get("参数_需人工核验") else ""),
            ("需核验原因", quant.get("参数_核验原因")),
            ("参数来源等级", quant.get("参数_参数来源等级")),
            ("公开页面原文", quant.get("参数_公开页面原文")),
            ("来源链接", quant.get("参数_来源链接")),
        ]
        component_rows = [(key, value) for key, value in component_rows if value]
        if component_rows:
            story.append(two_column_table(component_rows, styles, width))
            story.append(Spacer(1, 8))

        chain = quant.get("量化_决策链")
        chain = chain if isinstance(chain, dict) else {}
        comparisons = quant.get("量化_comparisons") or chain.get("comparisons")
        if isinstance(comparisons, dict) and comparisons:
            story.append(Paragraph("逐项对比（组件能力 ÷ 当地需求，取最薄弱环节定级）", styles["h2"]))
            rows = [[
                cell("灾害项", styles["cellHead"]),
                cell("组件标称能力", styles["cellHead"]),
                cell("支架折减后实际能力", styles["cellHead"]),
                cell("当地需求", styles["cellHead"]),
                cell("比值", styles["cellHead"]),
            ]]
            for name, item in comparisons.items():
                if not isinstance(item, dict):
                    continue
                nominal = item.get("标称能力", item.get("组件能力"))
                actual = item.get("组件能力")
                required = item.get("当地需求")
                unit = item.get("单位", "")
                ratio = item.get("比值")
                rows.append([
                    cell(name, styles["cell"]),
                    cell(f"{nominal}{unit}" if nominal is not None else "-", styles["cell"]),
                    cell(
                        f"{actual}{unit}" if item.get("标称能力") and actual is not None else "-",
                        styles["cell"],
                    ),
                    cell(f"{required}{unit}" if required is not None else "-", styles["cell"]),
                    cell(f"{ratio:.2f}" if isinstance(ratio, (int, float)) else "-", styles["cell"]),
                ])
            table = Table(rows, colWidths=[
                width * 0.16, width * 0.22, width * 0.24, width * 0.2, width * 0.18
            ])
            table.setStyle(_data_table_style())
            story.append(table)
            story.append(Spacer(1, 8))

        summary_rows = [
            ("抗灾能力等级", quant.get("量化_抗灾能力等级")),
            ("预期出险风险等级", quant.get("量化_预期出险风险等级")),
            ("安装方式折减系数", quant.get("量化_安装方式折减系数")),
            ("建议加费幅度", quant.get("量化_建议加费幅度")),
            ("量化结论", quant.get("量化_结论")),
            ("分析说明", quant.get("量化_note")),
            ("行业出险参考", quant.get("量化_行业出险参考")),
        ]
        summary_rows = [(key, value) for key, value in summary_rows if value]
        if summary_rows:
            story.append(two_column_table(summary_rows, styles, width))
            story.append(Spacer(1, 8))

        sources = quant.get("量化_数据来源")
        if isinstance(sources, dict) and sources:
            story.append(Paragraph("数据来源", styles["h2"]))
            story.append(two_column_table(list(sources.items()), styles, width))
    else:
        story.append(Paragraph(
            "本案件未产生抗灾量化结果（缺少组件型号或当地气象数据）。", styles["body"]
        ))

    # ---------------- 七、处置建议 ----------------
    story.append(Paragraph("七、处置建议", styles["h1"]))
    suggestions = overall.get("suggestions") or []
    if suggestions:
        rows = [[cell("序号", styles["cellHead"]), cell("建议", styles["cellHead"])]]
        for index, item in enumerate(suggestions, start=1):
            rows.append([cell(index, styles["cell"]), cell(item, styles["cell"])])
        table = Table(rows, colWidths=[width * 0.07, width * 0.93])
        table.setStyle(_data_table_style())
        story.append(table)
    else:
        story.append(Paragraph("无附加条件，按标准条款承保。", styles["body"]))

    # ---------------- 附录 ----------------
    story.append(Paragraph("附录：官方验收指标与执行口径", styles["h1"]))
    pipeline = report.get("pipeline") or {}
    appendix = [
        ("执行阶段", f"官方规则第 {pipeline.get('phase', '-')} 阶段"),
        ("识别档位", pipeline.get("tier", "-")),
        ("单套分析耗时", f"{pipeline.get('elapsed_seconds', '-')} 秒（官方要求不超过 3 分钟）"),
        ("检查项总数", f"{counts.get('checks', 0)} 项（8 类材料，含官方阶段二）"),
        ("结论优先级口径", "环境 / 业务范围拒保 > 其他明确拒保 > 建议补材 > 一般风险提示"),
        ("置信度阈值", "0.70（低于阈值不出结论，转「建议补材」；先按 0.70 上线，等测试集跑完再收紧）"),
        ("加费线 / 免责线", "组件能力 ÷ 当地需求：< 0.8 加费，< 0.6 加附加免责条款"),
        ("数据来源", "组件参数来自本地参数库与公开数据表；气象数据来自 GB50009 附录 E.5"),
    ]
    story.append(two_column_table(appendix, styles, width))
    warnings = pipeline.get("warnings") or []
    if warnings:
        story.append(Spacer(1, 6))
        story.append(Paragraph("运行提醒", styles["h2"]))
        for item in warnings:
            story.append(Paragraph(item, styles["warn"]))
    story.append(Spacer(1, 8))
    story.append(Paragraph(
        "本报告每一项结论都由规则引擎按规则表逐条判定，识别结果与证据原文一并保留，"
        "可追溯、可复核。报告由系统自动生成，最终承保决定仍由核保人作出。",
        styles["small"],
    ))

    # 人工审核留痕：核保人确认/驳回后，报告版本随审核与补充材料更新
    if review:
        story.append(Paragraph("六、人工审核留痕与报告版本", styles["h1"]))
        verdicts = review.get("verdicts") or {}
        confirmed = sum(1 for value in verdicts.values() if value == "确认")
        rejected = sum(1 for value in verdicts.values() if value == "驳回")
        rows = [
            ("AI 初步意见", decision),
            ("审核后结论", str(review.get("decision") or "待审核")),
        ]
        if review.get("reviewer"):
            rows.append(("审核人", str(review["reviewer"])))
        if review.get("submittedAt"):
            rows.append(("审核时间", str(review["submittedAt"])))
        if review.get("comment"):
            rows.append(("修改原因", str(review["comment"])))
        if confirmed or rejected:
            rows.append(("复核清单", f"确认 {confirmed} 项 · 驳回 {rejected} 项"))
        if review.get("generated_at"):
            rows.append(
                (
                    "报告版本",
                    f"规则 v{pipeline.get('rules_version', '-')} · 审核于 {review['generated_at']}",
                )
            )
        story.append(two_column_table(rows, styles, width))

    return story


def build_pdf(
    report: dict[str, Any],
    out_path: Path,
    photo_roots: list[Path] | None = None,
    review: dict[str, Any] | None = None,
) -> Path:
    regular, bold = register_fonts()
    styles = build_styles(regular, bold)
    page_width, _ = A4
    margin = 15 * mm
    width = page_width - margin * 2

    out_path.parent.mkdir(parents=True, exist_ok=True)
    document = SimpleDocTemplate(
        str(out_path),
        pagesize=A4,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=13 * mm,
        bottomMargin=16 * mm,
        title=f"核保报告 {report.get('case_id') or ''}",
        author="分布式光伏财产险 AI 智能核保",
    )
    story = build_story(report, styles, width, photo_roots or [], regular, review)

    def on_page(canvas, doc) -> None:
        canvas.saveState()
        canvas.setStrokeColor(LINE)
        canvas.setLineWidth(0.5)
        canvas.line(margin, 12 * mm, page_width - margin, 12 * mm)
        canvas.setFont(regular, 7.2)
        canvas.setFillColor(INK_SUBTLE)
        canvas.drawString(
            margin, 8.5 * mm,
            f"分布式光伏财产险 AI 智能核保 · {report.get('case_id') or ''}",
        )
        canvas.drawRightString(page_width - margin, 8.5 * mm, f"第 {doc.page} 页")
        canvas.restoreState()

    document.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return out_path


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    parser = argparse.ArgumentParser()
    parser.add_argument("report", nargs="?", help="报告 JSON 路径")
    parser.add_argument("--out", help="输出 PDF 路径")
    parser.add_argument("--all", action="store_true", help="生成 public/reports 下全部案件")
    parser.add_argument("--out-dir", help="输出目录（与 --all 搭配）")
    parser.add_argument(
        "--photo-root", action="append", default=[], help="照片相对路径的查找根目录"
    )
    parser.add_argument(
        "--review-json",
        help="人工审核留痕 JSON 路径（审核意见、审核人、时间、复核清单）",
    )
    args = parser.parse_args()
    photo_roots = [Path(item) for item in args.photo_root]
    review: dict[str, Any] | None = None
    if args.review_json:
        review_path = Path(args.review_json)
        if review_path.exists():
            review = json.loads(review_path.read_text(encoding="utf-8"))

    if args.all:
        report_dir = ROOT / "public" / "reports"
        out_dir = Path(args.out_dir) if args.out_dir else ROOT / "output" / "pdf"
        index_path = report_dir / "index.json"
        if not index_path.exists():
            print("没有找到 public/reports/index.json，请先跑 scripts/build_reports.py")
            return 2
        index = json.loads(index_path.read_text(encoding="utf-8"))
        for item in index.get("cases") or []:
            source = report_dir / f"{item['id']}.json"
            if not source.exists():
                continue
            report = json.loads(source.read_text(encoding="utf-8"))
            target = build_pdf(report, out_dir / f"{item['id']}.pdf", photo_roots)
            print(f"已生成 {target}")
        return 0

    if not args.report:
        parser.print_help()
        return 2

    source = Path(args.report)
    if not source.exists():
        print(f"报告文件不存在：{source}")
        return 2
    report = json.loads(source.read_text(encoding="utf-8"))
    target = Path(args.out) if args.out else source.with_suffix(".pdf")
    build_pdf(report, target, photo_roots, review)
    print(f"已生成 {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
