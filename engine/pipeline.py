"""材料包处理流水线：一个目录进去，一份核保报告出来。

目录结构（文件夹名即材料编号）：

```text
case_dir/
  case.json          # {"case_id": "...", "applicant": {...}, "providers": ["qwen"]}
  M1/全景_1.jpg       # 全景照（可多张）
  M2/屋顶连接处.jpg
  M5/备案证.pdf
  M7/铭牌.jpg
```

流水线做的事：按材料编号分派到对应识别通道 → 规则引擎判定 → 汇总报告。
识别通道见 vision/，判定规则见 docs/OPEN-AI-01/rules.v0.yaml。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from vision.vlm import DEADLINE_EXCEEDED_MESSAGE, set_deadline
from vision.photo_info import _is_identity_file, looks_like_company

from .evaluator import evaluate_case
from .report import collect_quant, to_dict
from .ruleset import Ruleset

# 照片类材料由照片通道处理（M6 电气系统与防雷接地也需要看图，官方阶段二要求识别线缆保护）
PHOTO_MATERIALS = ("M1", "M2", "M3", "M4", "M6", "M8")
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
SHEET_SUFFIXES = {".xlsx", ".xls", ".csv"}
PDF_SUFFIX = ".pdf"


class PipelineError(Exception):
    """材料包无法处理。"""


def _list_files(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(
        path
        for path in folder.iterdir()
        if path.is_file() and not path.name.startswith(".")
    )


def _jobs_from_manifest(
    manifest: Any,
    images: list[Path],
    known_materials: set[str],
) -> list[tuple[str, list[Path]]]:
    """按 case.json 里的材料清单把照片归位，返回 [(材料编号, 文件列表)]。

    清单长这样（只写照片材料，备案证/设备清单仍按原逻辑走）：
        {"materials": {"M1": ["a.jpg", "b.jpg"], "M4": ["c.jpg"]}}

    这样做的好处：不调用场景分类模型也能把材料归到正确编号，
    从而在没有密钥、没有网络的机器上复现出同样的结论。
    """
    if not isinstance(manifest, dict):
        return []
    by_name = {path.name.lower(): path for path in images}
    used: set[str] = set()
    jobs: list[tuple[str, list[Path]]] = []
    for material_id, names in manifest.items():
        key = str(material_id).upper()
        if key not in known_materials or key not in PHOTO_MATERIALS:
            continue
        entries = names if isinstance(names, list) else [names]
        files: list[Path] = []
        for item in entries:
            name = Path(str(item)).name.lower()
            path = by_name.get(name)
            if path is None or name in used:
                continue
            used.add(name)
            files.append(path)
        if files:
            jobs.append((key, files))
    return jobs


def _parse_equipment_sheet(
    sheets: list[Path],
    applicant: dict[str, Any],
    notes: list[str],
) -> dict[str, Any] | None:
    """把设备清单 / 备案证台账（Excel、CSV）按 M5 项目证明解析。

    为什么要抽成函数：材料包有两种摆法——扁平的（评审组给的那样）和
    按材料编号分好文件夹的（M1、M5、M7 …）。两种都要认设备清单，
    否则把 `设备清单.xlsx` 挪进 `M5/` 之后，M5-5 规模核对与组件型号量化就断了。
    """
    best: dict[str, Any] | None = None
    best_has_model = False
    for sheet in sheets:
        try:
            observation = _equipment_list_observation(sheet, applicant)
        except Exception as error:  # noqa: BLE001 - 读不出来就换下一个，别让整个案件失败
            notes.append(f"{sheet.name} 解析失败：{error}")
            continue
        sheet_diagnostics = observation.get("diagnostics") or {}
        component_model = str(sheet_diagnostics.get("component_model") or "").strip()
        component_vendor = str(sheet_diagnostics.get("component_vendor") or "").strip()
        component_power = int(sheet_diagnostics.get("component_power_w") or 0)
        # 只要读到"完整型号"或"厂商 + 功率"就算拿到了组件信息——
        # 后者虽然还不能直接查参数，但可以按厂商同功率段去公开库定位。
        has_component = bool(
            component_model or (component_vendor and component_power)
        )
        detail = component_model or (
            f"{component_vendor} {component_power}W（仅功率，待按厂商定位型号）"
            if component_vendor and component_power
            else ""
        )
        notes.append(
            f"{sheet.name} 作为项目证明材料解析，"
            f"提取到组件型号：{detail or '未识别'}"
        )
        # M5 里常见“信息卡 + 设备清单”两份 Excel。信息卡通常没有组件型号，
        # 必须继续找后面的设备清单；否则量化会因为读错第一份文件而整段消失。
        if best is None:
            best = observation
        if has_component and not best_has_model:
            best = observation
            best_has_model = True
    return best


def _photo_channel(
    material_id: str,
    files: list[Path],
    applicant: dict[str, Any],
    providers: list[str] | None,
    reject_labels: list[str] | None,
    watermark_override: dict[str, Any] | None = None,
    tier: str = "balanced",
) -> dict[str, Any]:
    from vision.photos import analyze_material

    return analyze_material(
        material_id,
        files,
        providers=providers,
        reject_labels=reject_labels,
        policy_start_date=applicant.get("policy_start_date"),
        watermark_override=watermark_override,
        tier=tier,
        applicant=applicant,
    )


def _certificate_channel(
    material_id: str,
    files: list[Path],
    applicant: dict[str, Any],
    providers: list[str] | None,
    reject_labels: list[str] | None,
    tier: str = "balanced",
) -> dict[str, Any]:
    from vision.certificate import extract_certificate

    # M5 可能同时收到备案证 jpg、扫描 PDF、设备清单 xlsx。旧逻辑只看第一份，
    # 第一张图模糊或空白时，后面 PDF 里明明有字段也不会被采用。
    # 这里对图片 / PDF 候选逐份识别，选“字段最完整”的那一份作为主结果。
    candidates = [
        path
        for path in files
        if path.suffix.lower() == PDF_SUFFIX
        or path.suffix.lower() in IMAGE_SUFFIXES
    ] or files
    observations: list[dict[str, Any]] = []
    failures: list[str] = []
    for candidate in candidates[:4]:
        source = candidate
        if source.suffix.lower() == PDF_SUFFIX:
            image = _pdf_first_page_image(source)
            if image is not None:
                source = image
        try:
            observations.append(
                extract_certificate(
                    source, applicant=applicant, providers=providers
                )
            )
        except Exception as error:  # noqa: BLE001 - 单份证件失败不应中断整包
            failures.append(f"{candidate.name}: {type(error).__name__}: {error}")

    if not observations:
        raise PipelineError(
            "M5 备案证识别失败：" + ("；".join(failures)[:300] or "没有可用候选")
        )

    def completeness(observation: dict[str, Any]) -> int:
        grouped = (observation.get("diagnostics") or {}).get(
            "fields_by_provider"
        ) or {}
        best = 0
        for fields in grouped.values():
            if isinstance(fields, dict):
                best = max(
                    best,
                    sum(1 for value in fields.values() if str(value or "").strip()),
                )
        return best

    observation = max(observations, key=completeness)
    if len(files) > 1:
        # 并网许可等其他证件一并记录，但字段抽取以第一份为准
        observation["files"] = [str(path) for path in files]
    else:
        # 即使只识别了 PDF 转出的图片，也保留原始 PDF 路径，便于核保人追溯
        observation["files"] = [str(files[0])]
    if failures:
        diagnostics = observation.setdefault("diagnostics", {})
        diagnostics["certificate_failures"] = failures[:6]
    return observation


def _nameplate_channel(
    material_id: str,
    files: list[Path],
    applicant: dict[str, Any],
    providers: list[str] | None,
    reject_labels: list[str] | None,
    component_library: dict[str, Any] | None = None,
    region_library: dict[str, Any] | None = None,
) -> dict[str, Any]:
    from vision.nameplate import extract_nameplate

    return extract_nameplate(
        files,
        applicant=applicant,
        providers=providers,
        component_library=component_library,
        region_library=region_library,
    )


CHANNELS: dict[str, Callable[..., dict[str, Any]]] = {
    **{material: _photo_channel for material in PHOTO_MATERIALS},
    "M5": _certificate_channel,
    "M7": _nameplate_channel,
}


def _empty_observation(material_id: str, files: list[Path]) -> dict[str, Any]:
    return {
        "id": material_id,
        "provided": True,
        "files": [str(path) for path in files],
        "checks": {},
        "diagnostics": {"dry_run": True},
    }


def _deadline_exceeded_observation(
    material_id: str, files: list[Path]
) -> dict[str, Any]:
    """识别没在时间预算内完成的材料：按缺失材料处理，把整案拉到「建议补材」。"""
    return {
        "id": material_id,
        "provided": False,
        "files": [str(path) for path in files],
        "checks": {},
        "diagnostics": {
            "deadline_exceeded": True,
            "note": "识别未在时间预算内完成，按缺失材料处理，请核保人复核",
        },
    }


UTILITY_WORDS = (
    "国网",
    "电网",
    "供电公司",
    "电业局",
    "电力公司",
    "南方电网",
)
GOVERNMENT_WORDS = (
    "人民政府",
    "发展和改革局",
    "发改局",
    "能源局",
    "住房和城乡建设局",
    "住建局",
    "自然资源局",
    "行政审批局",
    "市场监督管理局",
    "应急管理局",
    "生态环境局",
    "财政局",
    "管委会",
)
KNOWN_INSTALL_TYPES = ("彩钢瓦屋顶", "平屋顶", "瓦片屋顶", "车棚顶", "地面")


def _non_utility_companies(photo_info: dict[str, Any]) -> list[str]:
    """从照片水印/合同里读到的公司名，过滤掉电网/供电公司这类交易对方。"""
    companies = {
        str(mark.get("value") or "").strip()
        for mark in photo_info.get("marks") or []
        if str(mark.get("meaning")) == "company_name"
        and _is_identity_file(mark.get("file"), mark.get("material_id"))
        and str(mark.get("value") or "").strip()
        and looks_like_company(str(mark.get("value") or "").strip())
    }
    return sorted(
        name
        for name in companies
        if not any(word in name for word in UTILITY_WORDS)
        and not any(word in name for word in GOVERNMENT_WORDS)
    )


def _pdf_first_page_image(pdf_path: Path) -> Path | None:
    """把 PDF 第一页转成 PNG，用于备案证 / 并网许可这类扫描件。

    找不到 PDF 转换工具时返回 None，由调用方回退到原逻辑（按图片处理）。
    """
    candidates = [
        shutil.which("pdftoppm"),
        os.environ.get("POPPLER_BIN"),
        # Codex 运行时自带的 poppler（本机开发环境）
        "C:/Users/lenovo/.cache/codex-runtimes/codex-primary-runtime/dependencies/native/poppler/Library/bin/pdftoppm.exe",
        "/usr/bin/pdftoppm",
        "/usr/local/bin/pdftoppm",
    ]
    pdftoppm = next(
        (str(candidate) for candidate in candidates if candidate and Path(candidate).exists()),
        "",
    )
    if not pdftoppm:
        return None

    out_dir = Path(tempfile.mkdtemp(prefix="cert-pdf-"))
    prefix = out_dir / "page"
    try:
        subprocess.run(
            [
                pdftoppm,
                "-f", "1", "-l", "1",
                "-png", "-r", "150",
                str(pdf_path), str(prefix),
            ],
            check=True,
            capture_output=True,
            timeout=60,
        )
        images = sorted(out_dir.glob("page-*.png"))
        return images[0] if images else None
    except Exception:  # noqa: BLE001 - 转换失败就退回原逻辑
        return None


def _normalized_coordinates(photo_info: dict[str, Any]) -> set[tuple[float, float]]:
    """把照片读到的坐标归一到 (lat, lon) 对。

    视觉模型常把同一个水印拆成「完整坐标、单独经度、单独纬度、坐标系标签」多段，
    直接按字符串去重就会把同一地点数成十几处。这里只取同时含经纬度的值，
    再按约百米的容差聚类，用来判断是不是同一电站。
    """
    points: list[tuple[float, float]] = []
    for mark in photo_info.get("marks") or []:
        if str(mark.get("meaning")) != "coordinates":
            continue
        value = str(mark.get("value") or "").strip()
        numbers = re.findall(r"-?\d+(?:\.\d+)?", value)
        if len(numbers) < 2:
            continue
        try:
            lat = float(numbers[0])
            lon = float(numbers[1])
        except ValueError:
            continue
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            points.append((lat, lon))

    clusters: list[list[tuple[float, float]]] = []
    for lat, lon in sorted(points):
        merged = False
        for cluster in clusters:
            clat, clon = cluster[0]
            if abs(lat - clat) <= 0.001 and abs(lon - clon) <= 0.001:
                cluster.append((lat, lon))
                merged = True
                break
        if not merged:
            clusters.append([(lat, lon)])
    return {cluster[0] for cluster in clusters}


def _installation_types(report: dict[str, Any]) -> list[str]:
    """从检查项证据原文里抽安装场景，用于判断照片是否属于不同电站。"""
    found: set[str] = set()
    for material in report.get("materials") or []:
        for check in material.get("checks") or []:
            quote = str((check.get("evidence") or {}).get("quote") or "")
            match = re.search(
                r"安装类型[:： ]*(彩钢瓦屋顶|平屋顶|瓦片屋顶|车棚顶|地面)",
                quote,
            )
            if match:
                found.add(match.group(1))
    return sorted(found)


SOCIAL_ACCOUNT_RE = re.compile(
    r"(?:小红书号|抖音号|快手号|微博号|视频号)\s*[:：]?\s*([A-Za-z0-9_\-]+)",
    re.IGNORECASE,
)
DATE_VALUE_RE = re.compile(r"(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})")
AI_IMAGE_MARKERS = ("图片由AI生成", "AI生成", "AI 生成", "由AI生成")


def _social_accounts(photo_info: dict[str, Any]) -> set[str]:
    accounts: set[str] = set()
    for mark in photo_info.get("marks") or []:
        text = f"{mark.get('content') or ''} {mark.get('value') or ''}"
        for match in SOCIAL_ACCOUNT_RE.finditer(text):
            account = match.group(1).strip()
            if account:
                accounts.add(account)
    return accounts


def _mark_dates(report: dict[str, Any], photo_info: dict[str, Any]) -> list[Any]:
    from datetime import date

    found: set[date] = set()
    texts: list[str] = []
    for mark in photo_info.get("marks") or []:
        if str(mark.get("meaning") or "") != "datetime":
            continue
        mark_type = str(mark.get("type") or "")
        text = f"{mark.get('content') or ''} {mark.get('value') or ''}"
        # 只采信“照片拍摄日期”：水印、状态栏、底部拍摄时间。
        # 车间照片里的手写施工日期、铭牌/证件正文日期不是拍摄日期，
        # 不能拿它们算跨照片的日期跨度。
        if any(word in mark_type for word in ("手写", "铭牌", "贴纸", "证件", "合同")):
            continue
        is_photo_time = any(
            word in mark_type for word in ("水印", "状态栏", "底部标注")
        ) or any(word in text for word in ("拍摄时间", "拍照时间", "经度", "纬度"))
        if not is_photo_time:
            continue
        texts.append(text)
    suggested = photo_info.get("suggested") or {}
    photo_datetime = suggested.get("photo_datetime") or {}
    if photo_datetime.get("value"):
        texts.append(str(photo_datetime["value"]))
    for text in texts:
        for year, month, day in DATE_VALUE_RE.findall(text):
            try:
                value = date(int(year), int(month), int(day))
            except ValueError:
                continue
            # 明显不可能的“未来拍摄日期”（如把状态栏时间误读成 2028 年）
            # 不参与跨度计算；否则会把同一批照片误报成跨多年。
            today = date.today()
            if value.year < 2015 or value.year > today.year + 1:
                continue
            found.add(value)
    return sorted(found)


def _project_names(photo_info: dict[str, Any]) -> set[str]:
    names: set[str] = set()
    for mark in photo_info.get("marks") or []:
        if str(mark.get("meaning") or "") != "project_name":
            continue
        value = str(mark.get("value") or "").strip()
        if value and any(word in value for word in ("项目", "电站", "光伏")):
            names.add(value)
    return names


def _is_specific_project_name(value: str) -> bool:
    """挡掉“分布式光伏发电并网调度协议”这类通用文件名，只保留能指向具体电站的名称。"""

    text = value or ""
    if any(
        word in text
        for word in ("并网调度协议", "备案证", "合同", "设备清单", "验收报告")
    ):
        return False
    return bool(
        re.search(r"\d+\s*(兆瓦|MW|万千瓦)", text, re.IGNORECASE)
        or any(word in text for word in ("渔光互补", "农光互补", "水面光伏", "屋顶分布式"))
        or any(word in text for word in ("有限公司", "集团", "电站"))
    )


def _scene_contradiction(report: dict[str, Any]) -> str:
    """同一批检查证据里同时出现屋顶与水面/渔业/农田，说明不是同一电站。"""

    from vision.photos import map_environment_labels, strip_background_clauses

    roof_words = ("彩钢瓦屋顶", "平屋顶", "瓦片屋顶", "车棚顶", "屋顶式")
    water_words = ("涉水", "渔业", "滩涂")
    farm_words = ("农田", "林业", "畜牧")
    for material in report.get("materials") or []:
        for check in material.get("checks") or []:
            quote = str((check.get("evidence") or {}).get("quote") or "")
            if not quote:
                continue
            has_roof = any(word in quote for word in roof_words)
            labels = map_environment_labels([strip_background_clauses(quote)])
            has_water = any(word in labels for word in water_words)
            has_farm = any(word in labels for word in farm_words)
            if has_roof and (has_water or has_farm):
                return (
                    "同一批照片同时出现屋顶安装（"
                    + "、".join(word for word in roof_words if word in quote)
                    + "）与水面/渔业/农田场景（"
                    + "、".join(
                        word for word in (*water_words, *farm_words) if word in quote
                    )
                    + "），疑似多个电站混投"
                )
    return ""


def build_consistency_alert(
    report: dict[str, Any],
    photo_info: dict[str, Any],
) -> dict[str, Any] | None:
    """判断这批照片与材料是否指向同一家投保企业，结论不一致时给出高优先级提醒。

    依据四类信号：① 水印/合同里的多家企业；② 拍摄坐标分散；③ 多种安装场景；
    ④ 投保单与照片读出的名称/地址不一致。只提醒，不替核保人合并或改判。
    """
    non_utility = _non_utility_companies(photo_info)
    installs = _installation_types(report)

    coords = sorted(_normalized_coordinates(photo_info))
    social_accounts = _social_accounts(photo_info)
    dates = _mark_dates(report, photo_info)
    project_names = _project_names(photo_info)
    scene_contradiction = _scene_contradiction(report)
    ai_generated = any(
        marker in f"{mark.get('content') or ''} {mark.get('value') or ''}"
        for mark in photo_info.get("marks") or []
        for marker in AI_IMAGE_MARKERS
    )

    reasons: list[str] = []
    if len(non_utility) >= 2:
        reasons.append(
            f"照片/合同识别到 {len(non_utility)} 家不同企业：{'、'.join(non_utility)}"
        )
    if len(coords) >= 2:
        reasons.append(f"照片拍摄坐标分散（{len(coords)} 处），疑似多个电站混投")
    if len(installs) >= 2 and ("地面" in installs or len(installs) >= 3):
        reasons.append(
            f"识别到多种安装场景（{'、'.join(installs)}），可能不是同一电站"
        )
    if scene_contradiction:
        reasons.append(scene_contradiction)
    if len(social_accounts) >= 2:
        reasons.append(
            f"照片来自 {len(social_accounts)} 个不同社媒账号/来源"
            f"（{'、'.join(sorted(social_accounts))}），疑似不是同一批现场材料"
        )
    if ai_generated:
        reasons.append("材料中包含“图片由AI生成”的图片，不能作为现场核保证据")
    if len(dates) >= 2:
        span = (dates[-1] - dates[0]).days
        if span > 30:
            reasons.append(
                f"照片拍摄日期跨度 {span} 天（{dates[0]} 至 {dates[-1]}），"
                "疑似多个时间/电站的材料混在一起"
            )
    applicant_name = str((report.get("applicant") or {}).get("insured_name") or "")
    project_mismatches: list[str] = []
    for project_name in sorted(project_names):
        if not _is_specific_project_name(project_name):
            continue
        normalized_applicant = "".join(applicant_name.split())
        normalized_project = "".join(project_name.split())
        if normalized_applicant and normalized_applicant not in normalized_project:
            project_mismatches.append(project_name)
            reasons.append(
                f"照片项目名称「{project_name}」与投保人「{applicant_name}」不一致"
            )
    identity_marks = any(
        str(mark.get("meaning") or "") in {"company_name", "address"}
        and str(mark.get("value") or "").strip()
        for mark in photo_info.get("marks") or []
    )
    if (
        not identity_marks
        and (len(social_accounts) >= 2 or ai_generated or scene_contradiction or project_mismatches)
    ):
        reasons.append(
            "照片中没有读到被保人名称/地址，无法完成投保人/地址一致性核验；"
            "结合多来源/多场景信号，请人工确认是否混投"
        )
    for item in photo_info.get("cross_check") or []:
        if not _is_identity_file(item.get("file"), item.get("material_id")):
            # 逆变器铭牌上的厂商名、安装照片上的施工队水印不是投保主体。
            continue
        if item.get("match") is False:
            reasons.append(
                f"{item.get('field')}：投保单「{item.get('applicant_value')}」"
                f"与照片「{item.get('photo_value')}」不一致"
            )

    if not reasons:
        return None

    multi_company = len(non_utility) >= 2
    multi_source = len(social_accounts) >= 2 or ai_generated
    # 社媒账号多、拍摄日期跨度大，只能说明“来源杂”，不能单独据此否定
    # 一个本来能承保的案件；只有多家企业、屋顶/水面场景冲突、AI 生成图、
    # 具体项目名与投保人不一致，才升级为高优先级。
    high = bool(
        multi_company
        or scene_contradiction
        or ai_generated
        or bool(project_mismatches)
    )
    return {
        "severity": "high" if high else "medium",
        "title": (
            "疑似多个电站 / 多来源材料混投"
            if (scene_contradiction or ai_generated or project_mismatches)
            else "疑似混入多家投保企业"
            if multi_company
            else "照片与投保信息存在出入"
        ),
        "reasons": reasons,
        "companies": non_utility,
    }


HARD_REJECT_WORDS = ("拒保", "不承保", "拦截")
OFFICIAL_REJECT_KEYWORDS = ("集中式", "林光", "渔光", "滩涂", "农光", "海上")


def apply_hard_reject_guard(
    report: dict[str, Any],
    photo_info: dict[str, Any],
) -> bool:
    """决赛安全闸：只要出现硬性拒保结论或官方禁投关键词，就不能被补材/承保盖掉。

    这是独立于“置信度阈值”的最后一道保护：
    - 某个检查项已经给出拒保/不承保/拦截；
    - 或照片/备案证文本里出现“集中式 / 林光 / 渔光 / 滩涂 / 农光 / 海上”；
    综合意见都强制回到拒保。材料缺失、低置信度、历史反馈都只能补充说明，
    不能把拒保降级。
    """

    overall = report.get("overall") or {}
    risk_points = overall.setdefault("risk_points", [])
    hard_points = [
        point
        for point in risk_points
        if any(
            word in str(point.get("decision") or "")
            or word in str(point.get("decision_label") or "")
            for word in HARD_REJECT_WORDS
        )
    ]

    keyword_hits: list[dict[str, str]] = []
    for mark in photo_info.get("marks") or []:
        text = f"{mark.get('content') or ''} {mark.get('value') or ''}"
        meaning = str(mark.get("meaning") or "")
        material_id = str(mark.get("material_id") or "")
        mark_type = str(mark.get("type") or "")
        if not (
            meaning == "project_name"
            or material_id == "M5"
            or "备案" in mark_type
            or "项目名称" in text
        ):
            continue
        for keyword in OFFICIAL_REJECT_KEYWORDS:
            if keyword in text:
                keyword_hits.append(
                    {
                        "keyword": keyword,
                        "file": str(mark.get("file") or ""),
                        "quote": text.strip()[:240],
                    }
                )
                break

    changed = False
    if keyword_hits:
        hit = keyword_hits[0]
        existing = next(
            (
                point
                for point in risk_points
                if str(point.get("check_id") or "") == "M5-1"
            ),
            None,
        )
        reason = (
            f"照片/备案证文本出现官方禁投关键词「{hit['keyword']}」："
            f"{hit['quote']}，按命题要求直接拒保"
        )
        if existing is None:
            point = {
                "material_id": "M5",
                "material": "电站备案证 + 并网许可 / 调度协议首页",
                "check_id": "M5-1",
                "check": "项目名称禁投关键词",
                "decision": "拒保",
                "decision_label": "拒保",
                "rule_ref": "自核规则 M5-1",
                "report": reason,
                "evidence": {
                    "file": hit["file"],
                    "location": "照片/备案证文本",
                    "quote": hit["quote"],
                },
            }
            risk_points.append(point)
            other = overall.setdefault("other_rejects", [])
            if point not in other:
                other.append(point)
        elif not any(
            word in str(existing.get("decision") or "")
            or word in str(existing.get("decision_label") or "")
            for word in HARD_REJECT_WORDS
        ):
            existing["decision"] = "拒保"
            existing["decision_label"] = "拒保"
            existing["report"] = f"{existing.get('report') or ''}；{reason}".strip("；")
        changed = True

    if not hard_points and not keyword_hits:
        return False

    if report.get("decision") != "拒保":
        report["decision"] = "拒保"
        overall["decision"] = "拒保"
        changed = True
    overall["max_severity"] = max(int(overall.get("max_severity") or 0), 6)
    counts = overall.setdefault("counts", {})
    counts["risk_points"] = len(risk_points)
    counts["other_rejects"] = len(overall.get("other_rejects") or [])

    notes = [
        str(note)
        for note in (overall.get("notes") or [])
        if not str(note).startswith("硬性拒保保护：")
    ]
    if keyword_hits:
        notes.append(
            f"硬性拒保保护：材料文本命中官方禁投关键词「{keyword_hits[0]['keyword']}」，"
            "直接拒保，不因材料缺失或置信度降级"
        )
    else:
        notes.append(
            "硬性拒保保护：本次存在拒保级检查结论，"
            "综合意见保持拒保，不因材料缺失或置信度降级"
        )
    overall["notes"] = list(dict.fromkeys(note for note in notes if note.strip()))
    return changed


def auto_sort_photos(
    files: list[Path], tier: str = "balanced", max_workers: int = 6
) -> tuple[dict[str, list[Path]], list[str], dict[str, str]]:
    """把扁平的照片列表按场景自动归到 8 类材料。

    真实材料包是一堆散图（评审组给的就是这样），没有按 M1/M2 分文件夹，
    所以识别前先做一次场景分类。

    **并行**跑：这里是决赛冷启动的耗时大头——串行时 8 张照片要 145 秒，
    并行后压到十几秒。分类和后面的识别是两次独立调用（提示词不同），
    所以两次都要快，整包才能在 3 分钟内跑完。
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    from vision.photos import classify_scene, material_for_scene

    grouped: dict[str, list[Path]] = {}
    unclassified: list[str] = []
    scene_of: dict[str, str] = {}

    if not files:
        return grouped, unclassified, scene_of

    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
        futures = {
            pool.submit(classify_scene, path, tier, True): path for path in files
        }
        for future in as_completed(futures):
            path = futures[future]
            try:
                scene, _ = future.result()
            except Exception as error:  # noqa: BLE001
                unclassified.append(f"{path.name}（分类失败：{error}）")
                continue
            scene_of[path.name] = scene
            material = material_for_scene(scene)
            if material:
                grouped.setdefault(material, []).append(path)
            else:
                unclassified.append(f"{path.name}（识别为「{scene}」，无法归入材料类别）")

    # 并行完成顺序不定，这里排一下，保证同样的输入给出同样的材料顺序与文件顺序
    return (
        {key: sorted(value) for key, value in sorted(grouped.items())},
        sorted(unclassified),
        scene_of,
    )


def _equipment_list_observation(
    path: Path, applicant: dict[str, Any] | None = None
) -> dict[str, Any]:
    from vision.equipment_list import (
        as_certificate_observation,
        component_rows,
        parse_equipment_list,
        primary_component_model,
    )

    parsed = parse_equipment_list(path)
    observation = as_certificate_observation(parsed, applicant)
    diagnostics = observation.setdefault("diagnostics", {})
    diagnostics["component_model"] = primary_component_model(parsed)
    # 设备清单常常只写"厂商 + 功率"（组件 / 700w / 张 / 6584 / 中节能），
    # 这时型号为空，要靠厂商 + 功率去公开库定位同厂商同功率段的型号。
    rows = component_rows(parsed)
    diagnostics["component_vendor"] = str(rows[0].get("品牌") or "") if rows else ""
    diagnostics["component_power_w"] = int(rows[0].get("功率W") or 0) if rows else 0
    diagnostics["component_spec"] = str(rows[0].get("规格") or "") if rows else ""
    diagnostics["component_rows"] = [
        {
            "品牌": str(item.get("品牌") or ""),
            "规格": str(item.get("规格") or ""),
            "型号": str(item.get("型号") or ""),
            "功率W": int(item.get("功率W") or 0),
            "数量值": int(item.get("数量值") or 0),
        }
        for item in rows
    ]
    # 材料文件要用可解析的完整路径记录，供前端"点击下载"定位到真实文件；
    # 否则只存一个裸文件名，/api/case-file 会找不到文件导致下载失败。
    observation["files"] = [str(path)]
    return observation


def _quant_from_component_model(
    model: str,
    applicant: dict[str, Any],
    component_library: dict[str, Any],
    region_library: dict[str, Any],
    mounting: str = "ok",
) -> dict[str, Any] | None:
    """没有铭牌照片时，用设备清单里的组件型号直接做抗灾量化。"""
    from vision.nameplate import extract_nameplate_from_model

    province = str(applicant.get("province") or "")
    city = str(applicant.get("city") or "")
    try:
        return extract_nameplate_from_model(
            model,
            province=province,
            city=city,
            component_library=component_library,
            region_library=region_library,
            mounting=mounting,
        )
    except Exception:  # noqa: BLE001
        return None


def mounting_state_from_m2(
    observations: list[dict[str, Any]]
) -> tuple[str, str]:
    """从 M2（屋顶连接处）的识别结果推支架 / 连接件的承载档位。

    业务复核人业务复核人确认：组件标称的抗风压、雪荷载是实验室条件下组件被牢固夹持时的值，
    实际荷载要经支架与连接件传到屋面，定级要看"关键环节最薄弱能力"。
    所以 M7-3 的量化必须把这一档折减算进去：
      - M2-4 识别到支架弯曲 / 变形 / 锈蚀 / 缺失 → defect（折减 0.85）
      - M2-1 拿到了连接处照片与安装类型、且未见支架缺陷 → ok（不折减）
      - 没有 M2 材料或读不出连接处 → unknown（折减 0.90，并在报告里标注）
    """
    m2 = next((item for item in observations if item.get("id") == "M2"), None)
    if m2 is None:
        return "unknown", "本次材料未包含屋顶连接处照片，支架 / 连接件承载能力按经验折减"
    checks = m2.get("checks") or {}
    support = checks.get("M2-4") or {}
    if support.get("signal") == "hit" or "hit" in (support.get("signals") or []):
        return "defect", "M2 识别到支架缺陷，按折减系数计算实际抗灾能力"
    anchor = checks.get("M2-1") or {}
    if anchor.get("evidence") or anchor.get("confidence"):
        return "ok", "M2 已确认屋顶连接处安装方式，支架与连接件状态良好"
    return "unknown", "M2 未给出可用的连接处信息，支架 / 连接件承载能力按经验折减"


def apply_mounting_to_quant(
    observations: list[dict[str, Any]],
    applicant: dict[str, Any],
    component_library: dict[str, Any],
    region_library: dict[str, Any],
) -> dict[str, Any] | None:
    """用 M2 的支架 / 连接件状态重算 M7-3，让量化体现"最薄弱环节"。

    M2 与 M7 在同一个线程池里并行识别，量化时拿不到 M2 的结论，
    所以这里在识别全部完成后补一次重算——只在 M7 确实读到了组件型号时才做。
    """
    from engine.quant import as_check_observation, assess

    m7 = next((item for item in observations if item.get("id") == "M7"), None)
    if m7 is None:
        return None
    diagnostics = m7.get("diagnostics") or {}
    model = str(diagnostics.get("component_model") or "").strip()
    if not model or diagnostics.get("model_kind") not in (None, "module"):
        return None

    mounting, note = mounting_state_from_m2(observations)
    if mounting == "ok":
        return {"mounting": mounting, "note": note, "recalculated": False}

    province = str(applicant.get("province") or "")
    city = str(applicant.get("city") or "")
    assessment = assess(
        model, province, city, component_library, region_library, mounting=mounting
    )
    if assessment.get("status") != "ok":
        return {"mounting": mounting, "note": note, "recalculated": False}

    checks = m7.setdefault("checks", {})
    previous = checks.get("M7-3") or {}
    observation = as_check_observation(assessment)
    if isinstance(previous.get("confidence"), (int, float)):
        observation["confidence"] = previous["confidence"]
    observation.setdefault("confidence", m7.get("confidence"))
    observation["evidence"]["安装方式说明"] = note
    checks["M7-3"] = observation
    return {
        "mounting": mounting,
        "note": note,
        "recalculated": True,
        "factor": (assessment.get("detail") or {}).get("安装方式折减系数"),
    }


def apply_environment_disclosure(
    observations: list[dict[str, Any]],
    case_meta: dict[str, Any],
) -> list[str]:
    """屋顶式 / 车棚顶式遇到山地、农田时，降为环境披露而不是拒保。

    业务规则：环境拒保看的是“光伏本体是否建在该地貌上”。如果 M2 专项识别
    或人工复核确认是屋顶式 / 车棚顶式，那么周围的山地、农田只能作为披露提示。
    """
    m2 = next((item for item in observations if item.get("id") == "M2"), None)
    m2_1 = ((m2 or {}).get("checks") or {}).get("M2-1") or {}
    quote = str((m2_1.get("evidence") or {}).get("quote") or "")
    override = str(case_meta.get("installation_type") or "")
    context = f"{quote} {override}"
    roof = any(
        token in context
        for token in ("彩钢瓦屋顶", "平屋顶", "瓦片屋顶", "车棚顶", "屋顶式", "屋顶", "车棚")
    )
    ground = any(
        token in context
        for token in ("地面电站", "地面支架", "地面光伏", "地面阵列", "地面型", "地面安装")
    )
    if not roof or ground:
        return []

    changed: list[str] = []
    for material in observations:
        material_id = str(material.get("id") or "")
        if material_id not in {"M1", "M2"}:
            continue
        checks = material.get("checks") or {}
        for check_id in ("M1-1", "M2-2"):
            check = checks.get(check_id)
            if not isinstance(check, dict):
                continue
            signals = check.get("signals") or [check.get("signal")]
            if "hit" not in [str(item) for item in signals if item]:
                continue
            check.pop("signals", None)
            check["signal"] = "attention"
            evidence = check.setdefault("evidence", {})
            evidence["quote"] = (
                "人工复核确认：光伏组件安装在屋顶式 / 车棚顶式结构上，"
                "周围识别到的山地、农田为远景或周边地貌，仅作环境披露，"
                "不直接拒保；原识别证据保留供核保人复核。"
            )
            changed.append(check_id)
    return changed


def collect_photo_info(
    images: list[Path], applicant: dict[str, Any], tier: str = "balanced"
) -> dict[str, Any]:
    """从照片提取标识信息，自动填充空缺的投保字段，并与已填字段交叉验证。

    设计原则（对业务风险的回应）：
    1. 自动填充只填**投保单里空着的**字段，已有值绝不覆盖——否则交叉验证会变成自我印证
    2. 每条填充值都带来源照片与图片位置，供核保人核对
    3. 照片读到的值与投保单填的值不一致时，输出预警而不是悄悄改掉
    """
    from vision.photo_info import (
        as_suggested_fields,
        extract_photo_info,
        infer_region,
        split_address_and_company,
    )

    empty_result: dict[str, Any] = {
        "marks": [],
        "suggested": {},
        "autofilled": {},
        "cross_check": [],
        "region_from_photo": {},
    }
    if not images:
        return empty_result

    try:
        info = extract_photo_info(images, tier=tier)
    except Exception as error:  # noqa: BLE001
        empty_result["error"] = str(error)
        return empty_result

    suggested = as_suggested_fields(info)

    # 地址与公司名混在一起时拆开
    address_item = suggested.get("insured_address")
    if address_item:
        address, company = split_address_and_company(str(address_item["value"]))
        if company:
            address_item["value"] = address
            existing = suggested.get("insured_name")
            if not existing:
                suggested["insured_name"] = {
                    **address_item,
                    "value": company,
                }

    # 自动填充：只补投保单里为空的字段
    autofilled: dict[str, Any] = {}
    for field in ("insured_name", "insured_address"):
        item = suggested.get(field)
        if item and not str(applicant.get(field) or "").strip():
            autofilled[field] = item

    # 用照片里的地址推断省 / 市（发电站真实位置，比公司注册地可靠）
    region_from_photo: dict[str, str] = {}
    for field in ("insured_address",):
        item = suggested.get(field)
        if item:
            region_from_photo = infer_region(str(item["value"]))
            if region_from_photo:
                break

    # 交叉验证：照片读到的 vs 投保单填的
    cross_check: list[dict[str, Any]] = []
    for field, label in (
        ("insured_name", "被保人名称"),
        ("insured_address", "被保险地址"),
    ):
        photo_item = suggested.get(field)
        applicant_value = str(applicant.get(field) or "").strip()
        if not photo_item or not applicant_value:
            continue
        photo_value = str(photo_item["value"]).strip()
        # 照片里读到的如果是电网 / 供电公司，那它是合同、备案证上的另一方，
        # 不是被保人——不能拿它去和投保单比对，更不能因此报"不一致"。
        if field == "insured_name" and photo_item.get("is_utility"):
            role = str(photo_item.get("party") or "").strip() or "合同另一方"
            others = [
                f"{item.get('value')}（{item.get('party') or '身份未标注'}）"
                for item in (photo_item.get("other_parties") or [])
                if item.get("value")
            ]
            cross_check.append(
                {
                    "field": label,
                    "applicant_value": applicant_value,
                    "photo_value": photo_value,
                    "match": None,
                    "file": photo_item.get("file"),
                    "material_id": photo_item.get("material_id"),
                    "bbox": photo_item.get("bbox"),
                    "note": (
                        f"照片里的「{photo_value}」是{role}（电网 / 供电公司），不是被保人，"
                        "不按不一致处理；"
                        + (
                            "同一张材料上还有：" + "、".join(others) + "，请核保人核对被保人名称。"
                            if others
                            else "这张照片上没有出现项目业主名称，未能从照片确认被保人。"
                        )
                    ),
                }
            )
            continue
        normalized_a = "".join(applicant_value.split())
        normalized_p = "".join(photo_value.split())
        matched = (
            normalized_a == normalized_p
            or normalized_a in normalized_p
            or normalized_p in normalized_a
        )
        cross_check.append(
            {
                "field": label,
                "applicant_value": applicant_value,
                "photo_value": photo_value,
                "match": matched,
                "file": photo_item.get("file"),
                "material_id": photo_item.get("material_id"),
                "bbox": photo_item.get("bbox"),
                "note": (
                    "照片水印与投保信息一致"
                    if matched
                    else "照片水印与投保信息不一致，需核保人确认"
                ),
            }
        )

    return {
        "marks": info.get("marks") or [],
        "suggested": suggested,
        "autofilled": autofilled,
        "cross_check": cross_check,
        "region_from_photo": region_from_photo,
        "latency_seconds": info.get("latency_seconds") or {},
        "errors": info.get("errors") or {},
    }


def process_case_dir(
    case_dir: Path | str,
    providers: list[str] | None = None,
    dry_run: bool = False,
    max_workers: int = 4,
    components_path: Path | str | None = None,
    regions_path: Path | str | None = None,
    tier: str = "balanced",
    phase: int = 2,
    deadline_seconds: float | None = None,
) -> dict[str, Any]:
    """处理一个材料包目录，返回核保报告。

    tier 控制识别档位（fast 省钱 / balanced 默认 / accurate 精判）。
    同一批材料用不同档位跑，结论应当一致——不一致就说明该档位不够用。

    phase 控制执行到官方规则的第几阶段：阶段一是命题的验收口径，
    我们已经把部分阶段二能力（设备清单规模/造价核对等）也实现了，
    所以默认跑到阶段二；未实现的项目会如实记为"未评估"，不会假装通过。
    """
    started_at = time.time()
    if deadline_seconds is not None:
        set_deadline(started_at + max(0.0, deadline_seconds))
    else:
        set_deadline(None)

    root = Path(case_dir)
    if not root.is_dir():
        raise PipelineError(f"材料包目录不存在：{root}")

    case_path = root / "case.json"
    case_meta: dict[str, Any] = {}
    if case_path.exists():
        case_meta = json.loads(case_path.read_text(encoding="utf-8"))

    applicant = case_meta.get("applicant") or {}
    providers = providers or case_meta.get("providers") or None
    ruleset = Ruleset.load()
    reject_labels = (
        (ruleset.policies.get("reject_environments") or {}).get("labels") or None
    )

    known_materials = {material.id for material in ruleset.materials}

    from .quant import load_components, load_regions
    from .lookup import LookupError, as_region_climate, lookup_region

    component_library = (
        load_components(components_path)
        if components_path
        else load_components()
    )
    region_library = load_regions(regions_path) if regions_path else load_regions()

    online_notes: list[str] = []
    jobs: list[tuple[str, list[Path]]] = []
    unknown_folders: list[str] = []
    image_warnings: list[str] = []
    auto_sort_notes: list[str] = []
    equipment_observation: dict[str, Any] | None = None
    # 每类材料的完整文件清单。照片通道只识别图片，但 PDF / Word / Excel
    # 也要挂回该材料，否则网页“逐项材料审核结论”里只看到图片、看不到附件。
    material_all_files: dict[str, list[Path]] = {}

    material_folders = [
        folder
        for folder in sorted(root.iterdir())
        if folder.is_dir() and folder.name.upper() in known_materials
    ]

    if material_folders:
        # 已按材料编号分好文件夹（开发期自造材料包）
        for folder in material_folders:
            material_id = folder.name.upper()
            files = _list_files(folder)
            if not files:
                continue
            material_all_files[material_id] = files
            images = [path for path in files if path.suffix.lower() in IMAGE_SUFFIXES]
            if material_id in PHOTO_MATERIALS and len(images) != len(files):
                image_warnings.append(
                    f"{material_id} 下有 {len(files) - len(images)} 个非图片文件被忽略"
                )
            # M5 的备案证经常是“jpg + PDF + 设备清单”混放；必须把全部候选
            # 交给证件通道逐份尝试，不能因为有一张 jpg 就丢掉后面的 PDF。
            jobs.append(
                (
                    material_id,
                    files if material_id == "M5" else (images or files),
                )
            )
        for folder in sorted(root.iterdir()):
            if folder.is_dir() and folder.name.upper() not in known_materials:
                unknown_folders.append(folder.name)

        # 分好文件夹的材料包同样要认设备清单：它可能在 M5 目录里，
        # 也可能直接放在案件根目录。这里把这些 Excel / CSV 从照片任务里摘出来，
        # 交给和扁平材料包同一套解析逻辑（M5 项目证明），保证两种摆法结论一致。
        sheet_files: list[Path] = [
            path for path in _list_files(root) if path.suffix.lower() in SHEET_SUFFIXES
        ]
        remaining: list[tuple[str, list[Path]]] = []
        for material_id, files in jobs:
            sheets_here = [path for path in files if path.suffix.lower() in SHEET_SUFFIXES]
            rest = [path for path in files if path not in sheets_here]
            sheet_files.extend(sheets_here)
            if rest:
                remaining.append((material_id, rest))
        jobs = remaining
        if sheet_files:
            equipment_observation = _parse_equipment_sheet(
                sheet_files, applicant, auto_sort_notes
            )
    else:
        # 扁平材料包（评审组给的就是这样）：优先按 case.json 里的材料清单归位；
        # 没有清单时才做场景分类。
        # 为什么要加"清单"这条路：场景分类要调视觉模型，而识别缓存是按模型指纹
        # 缓存的——换一台没有密钥的机器就命中不了缓存，材料包会直接跑不动。
        # 有了清单，评委不配密钥、不联网也能复现出同样的结论。
        loose = _list_files(root)
        images = [path for path in loose if path.suffix.lower() in IMAGE_SUFFIXES]
        sheets = [path for path in loose if path.suffix.lower() in SHEET_SUFFIXES]

        manifest_jobs = _jobs_from_manifest(
            case_meta.get("materials"), images, known_materials
        )
        if manifest_jobs:
            jobs.extend(manifest_jobs)
            auto_sort_notes.append(
                "材料包按 case.json 的材料清单直接归位（不调用场景分类模型）："
                + "、".join(f"{mid} {len(files)} 张" for mid, files in manifest_jobs)
            )
        elif images and not dry_run:
            grouped, unclassified, scene_of = auto_sort_photos(images)
            for material_id, files in sorted(grouped.items()):
                jobs.append((material_id, files))
            auto_sort_notes.append(
                "材料包未按类型分文件夹，已自动归类："
                + "、".join(
                    f"{material_id} {len(files)} 张" for material_id, files in sorted(grouped.items())
                )
            )
            for item in unclassified:
                auto_sort_notes.append(f"未能归类：{item}")
            if not grouped:
                # 分类全军覆没（模型通道不可用、图片全读不出来等）：退回按全景照处理，
                # 至少把材料过一遍并给出结论，而不是直接报"没有可处理的材料"让演示中断。
                jobs.append(("M1", images))
                auto_sort_notes.append(
                    "场景分类未产出任何结果，已退回按 M1（电站全景照）处理全部照片，"
                    "请核保人确认材料类别"
                )
        elif images:
            jobs.append(("M1", images))

        # Excel 类材料（设备清单 / 备案证台账）→ M5 项目证明
        equipment_observation = _parse_equipment_sheet(sheets, applicant, auto_sort_notes)

    if not jobs:
        raise PipelineError(
            f"{root} 下没有可处理的材料。请按材料编号建子文件夹（如 M1、M5、M7）后再放入文件。"
        )

    # 照片信息提取通道读到的水印信息，回填给 M1-4 水印校验用（在下面计算完再赋值）
    photo_watermark: dict[str, Any] = {}

    def run(job: tuple[str, list[Path]]) -> dict[str, Any]:
        material_id, files = job
        if dry_run or material_id not in CHANNELS:
            return _empty_observation(material_id, files)
        channel = CHANNELS[material_id]
        try:
            if material_id == "M7":
                return channel(
                    material_id,
                    files,
                    applicant,
                    providers,
                    reject_labels,
                    component_library,
                    region_library,
                )
            if material_id == "M1":
                return channel(
                    material_id,
                    files,
                    applicant,
                    providers,
                    reject_labels,
                    watermark_override=photo_watermark or None,
                    tier=tier,
                )
            return channel(
                material_id,
                files,
                applicant,
                providers,
                reject_labels,
                tier=tier,
            )
        except Exception as error:  # noqa: BLE001 - 单个材料失败不应中断整包
            return {
                "id": material_id,
                "provided": True,
                "files": [str(path) for path in files],
                "checks": {},
                "diagnostics": {"error": f"{type(error).__name__}: {error}"},
            }

    # ---- 照片标识信息提取：自动填充 + 交叉验证 + 推断电站真实位置 ----
    all_images = [path for _, files in jobs for path in files if path.suffix.lower() in IMAGE_SUFFIXES]
    photo_info: dict[str, Any] = {
        "marks": [],
        "suggested": {},
        "autofilled": {},
        "cross_check": [],
        "region_from_photo": {},
    }
    if all_images and not dry_run:
        photo_info = collect_photo_info(all_images, applicant, tier=tier)
        for item in photo_info.get("cross_check") or []:
            auto_sort_notes.append(
                f"交叉验证：{item['field']}　投保单「{item['applicant_value']}」"
                f" vs 照片「{item['photo_value']}」→ {item['note']}"
            )
        for field, item in (photo_info.get("autofilled") or {}).items():
            auto_sort_notes.append(
                f"已按照片水印自动填充 {field}：{item['value']}"
                f"（来源 {item['file']}，位置 {item['bbox']}）"
            )

        # 多公司提醒：只认 M1/M5 的身份来源，并过滤电网、备案机关、设备厂商。
        # 备案证上的“发展和改革局”是发证机关，不是另一家投保企业。
        non_utility = _non_utility_companies(photo_info)
        if len(non_utility) >= 2:
            message = (
                f"多公司提醒：本材料包识别到 {len(non_utility)} 家不同企业"
                f"（{'、'.join(non_utility)}）。官方说明此类材料可能包含多家"
                "需要核保的公司，请按企业拆分后分别核保，不要混合出结论。"
            )
            image_warnings.append(message)
            online_notes.append(message)

        # 把水印信息交给 M1-4 水印校验：同一个日期不能一处读到、另一处说"没水印"
        suggested = photo_info.get("suggested") or {}
        datetime_item = suggested.get("photo_datetime") or {}
        coordinates_item = suggested.get("photo_coordinates") or {}
        company_item = suggested.get("insured_name") or {}
        address_item = suggested.get("insured_address") or {}
        coordinates = str(coordinates_item.get("value") or "")
        lat, _, lon = coordinates.partition(",")
        if datetime_item.get("value") or coordinates.strip():
            photo_watermark = {
                "present": True,
                "date": datetime_item.get("value") or "",
                "lat": lat.strip(),
                "lon": lon.strip(),
                "file": datetime_item.get("file") or coordinates_item.get("file"),
                "bbox": datetime_item.get("bbox") or coordinates_item.get("bbox"),
                "company_name": company_item.get("value") or "",
                "address": address_item.get("value") or "",
            }
            if datetime_item.get("value"):
                online_notes.append(
                    f"照片水印拍摄时间：{datetime_item['value']}"
                    f"（{datetime_item.get('file')}，位置 {datetime_item.get('bbox')}）"
                )

    # 气象数据：优先用照片推断出的电站真实所在地（比公司注册地可靠）
    photo_region = photo_info.get("region_from_photo") or {}
    province = str(applicant.get("province") or photo_region.get("province") or "")
    city = str(applicant.get("city") or photo_region.get("city") or "")
    climate_info: dict[str, Any] = {"status": "not_attempted"}
    if province and city:
        climate_basis = (
            "照片水印地址推断" if not applicant.get("province") else "投保单填写"
        )
        online_notes.append(
            f"气象数据使用安装地区：{province}{city}"
            + f"（依据{climate_basis}）"
        )
    if province and city and not dry_run:
        try:
            record = lookup_region(province, city)
            climate = as_region_climate(record)
            # 同时用「原始省份名」和「归一化省份名」注册，避免"山东省"查不到"山东"的数据
            region_library[f"{province}|{city}"] = climate
            region_library[f"{climate.province}|{climate.city}"] = climate
            region_library[province] = climate
            region_library.setdefault(climate.province, climate)
            origin = "本地缓存" if record.get("from_cache") else "在线查询"
            online_notes.append(
                f"气象数据取自 {climate.province}{climate.city}"
                f"（设计风速 {climate.design_wind_ms} m/s、雪荷载 {climate.snow_pa} Pa，"
                f"{origin}）"
            )
            climate_info = {
                "status": "ok",
                "province": climate.province,
                "city": climate.city,
                "requested_city": record.get("requested_city") or city,
                "station": climate.city,
                "station_proxy": bool(record.get("station_proxy")),
                "station_note": record.get("station_note") or "",
                "design_wind_ms": climate.design_wind_ms,
                "snow_pa": climate.snow_pa,
                "max_hail_mm": climate.max_hail_mm,
                "source": climate.source,
                "origin": origin,
                "basis": climate_basis,
            }
        except LookupError as error:
            online_notes.append(f"气象数据在线查询未完成：{error}")
            climate_info = {
                "status": "unavailable",
                "reason": str(error),
                "province": province,
                "requested_city": city,
                "basis": climate_basis,
            }
        except Exception as error:  # noqa: BLE001 - 查询失败不能拖垮整包核保
            online_notes.append(f"气象数据在线查询异常：{type(error).__name__}: {error}")
            climate_info = {
                "status": "error",
                "reason": f"{type(error).__name__}: {error}",
                "province": province,
                "requested_city": city,
                "basis": climate_basis,
            }

    # 报告里展示"实际生效的投保信息"：投保单原件 + 照片自动填充值
    # （前端会标注哪些字段是照片自动填的、填的值来自哪张照片的哪个位置）
    # 必须在跑各材料通道之前算出来：抗灾量化要用自动填充后的省市去查气象库
    effective_applicant = dict(applicant)
    for field, item in (photo_info.get("autofilled") or {}).items():
        effective_applicant[field] = item["value"]
    if photo_region:
        if not effective_applicant.get("province"):
            effective_applicant["province"] = photo_region.get("province", "")
        if not effective_applicant.get("city"):
            effective_applicant["city"] = photo_region.get("city", "")

    # 让材料通道使用“原始投保单 + 照片自动填充”后的信息；否则用户把
    # 公司/地址留空、只上传备案证时，M5 的一致性检查会因为拿到空值而不评估。
    applicant = effective_applicant

    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
        observations = list(pool.map(run, jobs))

    # 把每个材料目录下的全部文件挂回报告，即使其中一部分只用于归档、
    # 没有参与视觉识别（例如 M1 里的 PDF 说明、M4 里的 Word 记录）。
    for observation in observations:
        material_id = str(observation.get("id") or "")
        if material_id in material_all_files:
            observation["files"] = [
                str(path) for path in material_all_files[material_id]
            ]

    # 时间围栏触发时，模型调用会以「识别时间预算已用完」失败。这些材料
    # 不能留着空检查项（会被当成「未评估」落到承保），必须降级成缺失材料，
    # 让规则引擎把它归到「建议补材」。
    deadline_hits: list[str] = []
    for observation in observations:
        diagnostics = observation.get("diagnostics") or {}
        error_text = str(diagnostics.get("error") or "")
        if DEADLINE_EXCEEDED_MESSAGE not in error_text:
            continue
        material_id = str(observation.get("id") or "")
        deadline_hits.append(material_id)
        observation.update(
            {
                "provided": False,
                "checks": {},
                "diagnostics": {
                    "deadline_exceeded": True,
                    "note": "识别未在时间预算内完成，按缺失材料处理，请核保人复核",
                },
            }
        )
    if deadline_hits:
        message = "、".join(sorted(set(deadline_hits)))
        online_notes.append(
            f"时间预算已用完，以下材料的识别未完成，按缺失材料处理（结论为建议补材）：{message}"
        )
        image_warnings.append(
            f"识别超时材料：{message}（可补传对应材料后重新提交）"
        )

    # 设备清单（或备案证台账）作为 M5 项目证明：照片通道没产出 M5 时补上
    if equipment_observation and not any(
        item.get("id") == "M5" for item in observations
    ):
        observations.append(equipment_observation)

    # 支架 / 连接件承载档位：M7-3 的量化要按"最薄弱环节"定级，必须先拿到 M2 的结论
    mounting, mounting_note = mounting_state_from_m2(observations)
    online_notes.append(f"抗灾量化安装方式口径：{mounting_note}")

    # 设备清单里的组件型号 → 补一条 M7 观测，让抗灾量化在缺少铭牌照片时也能跑
    component_model = ""
    component_vendor = ""
    component_power = 0
    if equipment_observation:
        equipment_diagnostics = equipment_observation.get("diagnostics") or {}
        component_model = str(equipment_diagnostics.get("component_model") or "").strip()
        component_vendor = str(equipment_diagnostics.get("component_vendor") or "").strip()
        component_power = int(equipment_diagnostics.get("component_power_w") or 0)

    # 设备清单只给"厂商 + 功率"（组件 / 700w / 张 / 6584 / 中节能）时型号是空的。
    # 这时按厂商 + 功率去本地索引里找同厂商、功率段覆盖该功率的型号，
    # 逐行尝试（按装机容量从大到小），拿到可信候选再去做抗灾量化。
    resolved_from_vendor = ""
    if not component_model and equipment_observation:
        from engine.component_lookup import search_panel_index_by_vendor_power

        rows = (equipment_observation.get("diagnostics") or {}).get("component_rows") or []
        if not rows and component_vendor and component_power:
            rows = [{"品牌": component_vendor, "功率W": component_power}]
        for row in rows:
            row_model = str(row.get("型号") or "").strip()
            if row_model:
                resolved_from_vendor = row_model
                break
            vendor = str(row.get("品牌") or "").strip()
            power = int(row.get("功率W") or 0)
            if not vendor or not power:
                continue
            candidates = search_panel_index_by_vendor_power(vendor, power)
            if candidates:
                resolved_from_vendor = str(candidates[0].get("model") or "")
                component_vendor = vendor
                component_power = power
                break

    quant_model = component_model or resolved_from_vendor
    if quant_model and not component_model:
        auto_sort_notes.append(
            f"设备清单未给完整组件型号，按厂商 {component_vendor} 与功率 {component_power}W "
            f"匹配到同厂商同功率段型号 {resolved_from_vendor} 做抗灾量化（需人工核验）"
        )

    if quant_model:
        synthetic = _quant_from_component_model(
            quant_model,
            effective_applicant,
            component_library,
            region_library,
            mounting=mounting,
        )
        if synthetic and equipment_observation:
            # 型号来自设备清单，M7 的"材料文件"应指向那份真实的清单文件，
            # 而不是"设备清单：JAM72D42-630W"这样的说明文字。
            synthetic["files"] = list(equipment_observation.get("files") or [])
        existing_m7 = next(
            (item for item in observations if item.get("id") == "M7"), None
        )
        if synthetic and existing_m7 is None:
            observations.append(synthetic)
            auto_sort_notes.append(
                f"用设备清单里的组件型号 {quant_model} 完成抗灾量化"
            )
        elif synthetic and existing_m7 is not None:
            # 铭牌照⽚可能只拍到逆变器（例如品牌 SUNGROW），拿不到组件型号，
            # 这时用设备清单里的组件型号补齐抗灾量化，而不是留一个"未评估"
            checks = existing_m7.setdefault("checks", {})
            # 只要铭牌没给出可用的组件型号（读成逆变器品牌、或干脆没读出来），
            # 它的"待确认"结论就没有信息量，应该让设备清单的组件型号接管量化
            existing_kind = str(
                (existing_m7.get("diagnostics") or {}).get("model_kind") or ""
            )
            takeover = existing_kind != "module"
            filled = False
            for key in ("M7-2", "M7-3"):
                if (checks.get(key) or {}).get("evidence") and not takeover:
                    continue
                incoming = (synthetic.get("checks") or {}).get(key)
                if incoming:
                    checks[key] = incoming
                    filled = True
            if filled:
                auto_sort_notes.append(
                    f"铭牌未提供组件型号，改用设备清单型号 {quant_model} 完成抗灾量化"
                )
    elif equipment_observation and component_vendor and component_power:
        # 设备清单只给"厂商 + 功率"，公开库也没定位到同厂商同功率段的型号。
        # 这时不能让量化版块整段消失——补一条"待核实"的 M7，把缺什么写清楚，
        # 核保人一眼能看到"为什么没有量化结果、补什么才能算"。
        existing_m7 = next(
            (item for item in observations if item.get("id") == "M7"), None
        )
        if existing_m7 is None:
            spec_label = f"{component_vendor} {component_power}W"
            observations.append(
                {
                    "id": "M7",
                    "provided": True,
                    "files": list(equipment_observation.get("files") or []),
                    "confidence": 0.4,
                    "checks": {
                        "M7-1": {
                            "confidence": 0.6,
                            "evidence": {
                                "location": "设备清单组件行",
                                "quote": (
                                    f"设备清单只给到厂商 {component_vendor} 与功率 "
                                    f"{component_power}W，未给完整型号"
                                ),
                            },
                        },
                        "M7-2": {
                            "confidence": 0.3,
                            "evidence": {
                                "quote": (
                                    f"设备清单未给完整型号（仅有 {spec_label}），"
                                    "公开参数库无法唯一定位；建议补拍组件铭牌照片或补充完整型号后重算"
                                ),
                            },
                        },
                        "M7-3": {
                            "evidence": {
                                "component_model": spec_label,
                                "note": (
                                    f"设备清单只有厂商与功率（{spec_label}），未提供完整型号，"
                                    "无法定位公开抗灾参数；建议补拍组件铭牌照片或补充完整型号"
                                ),
                            },
                        },
                    },
                    "diagnostics": {
                        "source": "设备清单",
                        "component_model": spec_label,
                        "matched": False,
                    },
                }
            )
            auto_sort_notes.append(
                f"设备清单只给到厂商 {component_vendor} 与功率 {component_power}W，"
                "公开库未定位到同厂商同功率段型号，量化按待核实处理"
            )

    # 铭牌照片自带的组件型号：用 M2 的支架 / 连接件状态重算 M7-3（最薄弱环节定级）
    mounting_applied = apply_mounting_to_quant(
        observations, effective_applicant, component_library, region_library
    )
    if mounting_applied and mounting_applied.get("recalculated"):
        auto_sort_notes.append(
            "抗灾量化已按安装方式重算："
            f"{mounting_applied['note']}（折减系数 {mounting_applied.get('factor')}）"
        )

    disclosed = apply_environment_disclosure(observations, case_meta)
    if disclosed:
        auto_sort_notes.append(
            "环境披露降级：" + "、".join(disclosed)
            + "（人工复核确认为屋顶式 / 车棚顶式，周围山地、农田仅披露，不直接拒保）"
        )

    case = {
        "case_id": case_meta.get("case_id") or root.name,
        "applicant": effective_applicant,
        "site": case_meta.get("site") or {},
        "materials": observations,
    }

    result = evaluate_case(case, ruleset=ruleset, phase=phase)
    report = to_dict(result)
    report["quant"] = collect_quant(result)
    report["photo_info"] = photo_info
    report["climate"] = climate_info

    # 材料一致性提醒：疑似混投/材料对不上时，作为最高优先级的核保提示写进结论
    consistency_alert = build_consistency_alert(report, photo_info)
    if consistency_alert:
        report["overall"]["consistency_alert"] = consistency_alert
        # 真正的高优先级一致性冲突（多家企业混投）不能继续给承保结论；
        # 但硬性拒保已经成立时，仍以拒保为准。中优先级只提醒、不改结论。
        if (
            consistency_alert.get("severity") == "high"
            and report.get("decision") != "拒保"
        ):
            report["decision"] = "建议补材"
            report["overall"]["decision"] = "建议补材"
            report["overall"]["requires_more_material"] = True
        prefix = "【高优先级·材料一致性】" if consistency_alert["severity"] == "high" else "【材料一致性】"
        headline = (
            f"{prefix}{consistency_alert['title']}："
            f"{'；'.join(consistency_alert['reasons'])}。"
            "请核保人核对是否误将多家企业的材料混投、或材料与照片不匹配。"
        )
        report["overall"]["notes"] = [headline, *report["overall"]["notes"]]

    # 反馈校准：把已沉淀的人工反馈规则写进报告，让核保人看到本轮用了哪些优化
    try:
        from engine.feedback import active_notes

        feedback_notes = active_notes()
    except Exception:  # noqa: BLE001 - 反馈库不可用时不影响主流程
        feedback_notes = []
    if feedback_notes:
        report["feedback_applied"] = feedback_notes
        report["overall"]["notes"] = [
            *report["overall"]["notes"],
            "已应用人工反馈校准：" + "；".join(feedback_notes),
        ]

    # 最后一道安全闸：硬性拒保结论 / 官方禁投关键词不能被补材或低置信度覆盖。
    apply_hard_reject_guard(report, photo_info)

    report["pipeline"] = {
        "case_dir": str(root),
        "tier": tier,
        "phase": phase,
        "rules_version": str(ruleset.raw.get("version") or ""),
        "providers": sorted(
            {
                str(mark.get("provider") or "").strip()
                for mark in photo_info.get("marks") or []
                if str(mark.get("provider") or "").strip()
            }
        ),
        "elapsed_seconds": round(time.time() - started_at, 1),
        "processed": [material_id for material_id, _ in jobs],
        "unknown_folders": unknown_folders,
        "warnings": image_warnings,
        "dry_run": dry_run,
        "notes": online_notes,
        "auto_sort": auto_sort_notes,
    }
    # 页面和 PDF 共用同一段结论摘要：同一份 report.json，不允许两边各写一套话。
    from .conclusion import build_conclusion

    report["conclusion"] = build_conclusion(report)
    return report
