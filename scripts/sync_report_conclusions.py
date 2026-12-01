"""给已跑好的报告补写 conclusion 摘要，并同步网页左侧案件索引。

只读 report.json 里的现有结论，不重跑照片识别、不调用大模型。
用途：规则文案或结论摘要逻辑更新后，让历史案件、网页列表和 PDF 一起刷新。

运行：
    python -X utf8 scripts/sync_report_conclusions.py
    python -X utf8 scripts/sync_report_conclusions.py --force
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.conclusion import build_conclusion  # noqa: E402
from engine.evaluator import (  # noqa: E402
    DECISION_SEVERITY,
    ENVIRONMENT_REJECT_CHECKS,
    OVERALL_BY_SEVERITY,
)
from engine.pipeline import apply_hard_reject_guard, build_consistency_alert  # noqa: E402
from vision.photo_info import _is_identity_file  # noqa: E402


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def stamp_of(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime).astimezone().strftime(
        "%Y-%m-%d %H:%M"
    )


def repair_photo_identity(report: dict[str, Any]) -> bool:
    """清掉“把逆变器厂商/施工队水印当成另一家投保企业”的误报。

    被保人身份只认 M1 全景照和 M5 备案证/并网许可；M7 铭牌上的华为、阳光电源，
    M2/M3/M4 上的施工队/相册水印，都不能拿来和投保单做一致性比对。
    """

    photo = report.get("photo_info") or {}
    if not photo:
        return False

    identity_files = {
        Path(str(file_text)).name
        for material in report.get("materials") or []
        if str(material.get("material_id") or "") in {"M1", "M5"}
        for file_text in material.get("files") or []
    }
    file_material = {
        Path(str(file_text)).name: str(material.get("material_id") or "")
        for material in report.get("materials") or []
        for file_text in material.get("files") or []
    }

    # 旧报告的 marks 没带 material_id，这里按材料文件回填，避免把 M5 备案证
    # （文件名常叫"电网备案证.png"）误当成非身份材料过滤掉。
    for mark in photo.get("marks") or []:
        if not mark.get("material_id"):
            material_id = file_material.get(Path(str(mark.get("file") or "")).name)
            if material_id:
                mark["material_id"] = material_id
    for item in photo.get("cross_check") or []:
        if not item.get("material_id"):
            material_id = file_material.get(Path(str(item.get("file") or "")).name)
            if material_id:
                item["material_id"] = material_id

    def is_identity(item: dict[str, Any]) -> bool:
        return bool(
            str(item.get("material_id") or "") in {"M1", "M5"}
            or Path(str(item.get("file") or "")).name in identity_files
            or _is_identity_file(item.get("file"), item.get("material_id"))
        )

    changed = False
    suggested = photo.get("suggested") or {}
    insured = suggested.get("insured_name") or {}
    if insured and not is_identity(insured):
        suggested.pop("insured_name", None)
        changed = True
    autofilled = photo.get("autofilled") or {}
    for field in list(autofilled):
        if not is_identity(autofilled[field] or {}):
            autofilled.pop(field, None)
            changed = True
    cross = photo.get("cross_check") or []
    kept = [item for item in cross if is_identity(item)]
    if len(kept) != len(cross):
        photo["cross_check"] = kept
        changed = True

    overall = report.get("overall") or {}
    old_alert = overall.pop("consistency_alert", None)
    alert = build_consistency_alert(report, photo)
    if alert:
        overall["consistency_alert"] = alert
    if old_alert or alert:
        changed = True

    notes = [
        str(note)
        for note in (overall.get("notes") or [])
        if "【材料一致性】" not in str(note)
        and "【高优先级·材料一致性】" not in str(note)
    ]
    if alert:
        prefix = (
            "【高优先级·材料一致性】"
            if alert.get("severity") == "high"
            else "【材料一致性】"
        )
        notes.insert(
            0,
            f"{prefix}{alert.get('title')}："
            f"{'；'.join(alert.get('reasons') or [])}。"
            "请核保人核对是否误将多家企业的材料混投、或材料与照片不匹配。",
        )
    overall["notes"] = notes
    return changed


def repair_material_files(
    report: dict[str, Any], report_path: Path | None = None
) -> bool:
    """按案件目录重建每类材料的文件清单，补回旧报告漏掉的 PDF/Word/Excel。"""

    source = str(report.get("source") or "").replace("\\", "/").strip()
    if source:
        case_dir = Path(source)
        if not case_dir.is_absolute():
            case_dir = ROOT / case_dir
    elif report_path is not None:
        # 本地上传报告的 report.json 本身不写 source，目录就是它的父目录。
        case_dir = report_path.parent
    else:
        return False
    if not case_dir.is_dir():
        return False

    changed = False
    for material in report.get("materials") or []:
        material_id = str(material.get("material_id") or "")
        folder = case_dir / material_id
        if not material_id or not folder.is_dir():
            continue
        files = [
            str(path)
            for path in sorted(folder.iterdir())
            if path.is_file() and not path.name.startswith(".")
        ]
        if not files:
            continue
        if material.get("files") != files or material.get("file_count") != len(files):
            material["files"] = files
            material["file_count"] = len(files)
            material["provided"] = True
            changed = True
    return changed


def repair_watermark_reason(report: dict[str, Any]) -> bool:
    """把 M1-4 的通用规则文字换成“这一张照片到底为什么不过”。"""

    changed = False
    for material in report.get("materials") or []:
        for check in material.get("checks") or []:
            if str(check.get("check_id") or "") != "M1-4":
                continue
            evidence = check.setdefault("evidence", {})
            quote = str(evidence.get("quote") or "").strip()
            decision = str(check.get("decision") or "")
            note = str(evidence.get("note") or "").strip()
            if not note:
                if "按规则转建议补材" in quote:
                    note = quote.split("；按规则", 1)[0]
                elif "未带日期" in quote or "缺少" in quote:
                    note = quote
                elif "经纬度 -,-" in quote:
                    note = "水印缺少经纬度，且没有读到可定位的地址"
                elif decision == "通过":
                    date_part = quote.split("，", 1)[0] if quote else "水印日期"
                    note = f"{date_part}，在起保前 15 日内"
            if note:
                evidence["note"] = note
                check["reason"] = note
                changed = True
    return changed


def repair_spurious_learned_downgrades(report: dict[str, Any]) -> bool:
    """修复旧版反馈计数把同一案件重复算两次造成的错误降级。

    只有“理由里明确写着自动降级、且原规则标签仍是硬性拒保”的检查项才会被恢复；
    正常人工复核保留的提示不会被改动。
    """

    overall = report.get("overall") or {}
    labels = {
        (str(point.get("material_id") or ""), str(point.get("check_id") or "")): str(
            point.get("decision_label") or ""
        )
        for point in overall.get("risk_points") or []
    }
    changed = False
    for material in report.get("materials") or []:
        for check in material.get("checks") or []:
            key = (
                str(material.get("material_id") or ""),
                str(check.get("check_id") or ""),
            )
            reason = str(check.get("reason") or "")
            original = labels.get(key, "")
            if (
                str(check.get("decision") or "") == "提示"
                and "自动降级为提示" in reason
                and DECISION_SEVERITY.get(original, 0) >= 5
            ):
                check["decision"] = original
                check["reason"] = reason.replace(
                    "；该检查项已被核保人 2 次以更宽松结论推翻，自动降级为提示，请人工复核",
                    "；该检查项曾有复核分歧，本次按原规则判定并请人工重点复核",
                )
                changed = True
    if not changed:
        return False

    # 用恢复后的单项结论重算汇总，避免“上面拒保、下面提示”的自相矛盾。
    checks = [
        check
        for material in report.get("materials") or []
        for check in material.get("checks") or []
    ]
    for point in overall.get("risk_points") or []:
        key = (str(point.get("material_id") or ""), str(point.get("check_id") or ""))
        for material in report.get("materials") or []:
            if str(material.get("material_id") or "") != key[0]:
                continue
            for check in material.get("checks") or []:
                if str(check.get("check_id") or "") == key[1]:
                    point["decision"] = check.get("decision")
                    point["decision_label"] = check.get("decision")
                    break

    risk_points = overall.get("risk_points") or []
    risk_points.sort(
        key=lambda item: DECISION_SEVERITY.get(str(item.get("decision") or ""), 0),
        reverse=True,
    )
    max_severity = max(
        (DECISION_SEVERITY.get(str(check.get("decision") or ""), 0) for check in checks),
        default=0,
    )
    more_info = overall.get("more_info_items") or []
    requires_more = bool(
        overall.get("missing_materials")
        or overall.get("low_confidence_items")
        or more_info
    )
    if max_severity >= 5:
        decision = "拒保"
    elif requires_more:
        decision = "建议补材"
    else:
        decision = OVERALL_BY_SEVERITY.get(max_severity, "承保")
    report["decision"] = decision
    overall["decision"] = decision
    overall["max_severity"] = max_severity
    overall["requires_more_material"] = requires_more
    environment = [
        point
        for point in risk_points
        if DECISION_SEVERITY.get(str(point.get("decision") or ""), 0) >= 5
        and str(point.get("check_id") or "") in ENVIRONMENT_REJECT_CHECKS
    ]
    other = [
        point
        for point in risk_points
        if DECISION_SEVERITY.get(str(point.get("decision") or ""), 0) >= 5
        and str(point.get("check_id") or "") not in ENVIRONMENT_REJECT_CHECKS
    ]
    overall["environment_rejects"] = environment
    overall["other_rejects"] = other
    counts = overall.setdefault("counts", {})
    counts["risk_points"] = len(risk_points)
    counts["environment_rejects"] = len(environment)
    counts["other_rejects"] = len(other)
    return True


def normalize_decision_impact(report: dict[str, Any]) -> bool:
    """按“关键缺口才影响结论”的口径重算综合意见。

    新跑的案件由 evaluator 直接产出 blocking 标记；历史报告在这里补齐。
    目的：可选材料（M2/M3/M4/M6/M7/M8）的单项低置信度只做人工复核提示，
    不再把本来可以承保的案件压成“建议补材”。
    """

    overall = report.get("overall") or {}
    low = overall.get("low_confidence_items") or []
    changed = False
    for item in low:
        material_id = str(item.get("material_id") or "")
        check_id = str(item.get("check_id") or "")
        blocking = bool(
            material_id in {"M1", "M5"}
            or check_id in {"M1-1", "M2-1", "M2-2"}
        )
        if item.get("blocking") != blocking:
            item["blocking"] = blocking
            changed = True

    blocking_low = [item for item in low if item.get("blocking")]
    more_info = overall.get("more_info_items") or []
    missing = overall.get("missing_materials") or []
    high_consistency = (
        (overall.get("consistency_alert") or {}).get("severity") == "high"
    )
    requires_more = (
        bool(missing)
        or bool(more_info)
        or bool(blocking_low)
        or high_consistency
    )
    max_severity = max(
        (
            DECISION_SEVERITY.get(
                str(check.get("decision") or ""), 0
            )
            for material in report.get("materials") or []
            for check in material.get("checks") or []
        ),
        default=0,
    )
    if max_severity >= 5:
        decision = "拒保"
    elif requires_more:
        decision = "建议补材"
    else:
        decision = OVERALL_BY_SEVERITY.get(max_severity, "承保")

    if (
        report.get("decision") != decision
        or overall.get("decision") != decision
        or bool(overall.get("requires_more_material")) != requires_more
    ):
        changed = True
    report["decision"] = decision
    overall["decision"] = decision
    overall["requires_more_material"] = requires_more
    counts = overall.setdefault("counts", {})
    counts["low_confidence_items"] = len(low)
    counts["blocking_low_confidence"] = len(blocking_low)

    # 只替换自动生成的结论句，保留材料一致性和人工反馈说明。
    stale_markers = (
        "存在缺失材料或低置信度识别结果",
        "存在缺失材料或关键识别结果置信度不足",
        "未发现拒保场景",
        "本案同时存在材料缺失",
        "拒保项中包含低置信度",
        "项可选材料识别置信度不足",
    )
    notes = [
        str(note)
        for note in (overall.get("notes") or [])
        if not any(marker in str(note) for marker in stale_markers)
    ]
    if decision == "拒保":
        notes.append(
            "结论优先级：环境 / 业务范围拒保 > 其他明确拒保 > 材料不全或模糊（建议补材）> 一般提示。"
            "本案存在硬性拒保风险点，按命题要求不做变通"
        )
    elif decision == "建议补材":
        notes.append(
            "存在缺失材料或关键识别结果置信度不足，按命题要求不出具承保结论"
        )
    else:
        notes.append("未发现拒保场景，可按下列风险点执行核保动作")
        if low:
            notes.append(
                f"{len(low)} 项可选材料识别置信度不足，已标注人工复核，不改变本次结论"
            )
    # 反复同步时同一条自动结论会被再次追加；按原顺序去重，避免 PDF 里出现一长串重复。
    overall["notes"] = list(dict.fromkeys(note for note in notes if note.strip()))
    return changed


def sync_report(path: Path, force: bool) -> bool:
    report = read_json(path)
    files_repaired = repair_material_files(report, path)
    identity_repaired = repair_photo_identity(report)
    watermark_repaired = repair_watermark_reason(report)
    repaired = repair_spurious_learned_downgrades(report)
    normalized = normalize_decision_impact(report)
    guarded = apply_hard_reject_guard(report, report.get("photo_info") or {})
    if report.get("conclusion") and not force:
        if files_repaired or identity_repaired or watermark_repaired or repaired or normalized or guarded:
            write_json(path, report)
        return files_repaired or identity_repaired or watermark_repaired or repaired or normalized or guarded
    report["conclusion"] = build_conclusion(report, generated_at=stamp_of(path))
    write_json(path, report)
    return True


def sync_public_reports(force: bool) -> tuple[int, dict[str, dict[str, Any]]]:
    reports_dir = ROOT / "public" / "reports"
    if not reports_dir.exists():
        return 0, {}

    index_file = reports_dir / "index.json"
    index = read_json(index_file) if index_file.exists() else {"cases": []}
    order = [str(item.get("id") or "") for item in index.get("cases") or []]
    loaded: dict[str, dict[str, Any]] = {}
    changed = 0

    files = sorted(reports_dir.glob("*.json"))
    files = [path for path in files if path.name != "index.json"]
    files.sort(key=lambda path: order.index(path.stem) if path.stem in order else 999)

    for path in files:
        report = read_json(path)
        source = str(report.get("source") or "").replace("\\", "/").strip("/")
        source_report = ROOT / source / "report.json" if source else None
        if source_report and source_report.exists():
            # 预置案件必须和材料包里的 report.json 完全同源；否则材料包重跑后，
            # 网页仍可能展示旧结论（这正是“界面文字没更新”的根因）。
            fresh = read_json(source_report)
            fresh["label"] = report.get("label") or fresh.get("label")
            fresh["source"] = report.get("source") or source
            report = fresh
        repair_material_files(report, path)
        repair_material_files(report)
        repair_photo_identity(report)
        repair_watermark_reason(report)
        repair_spurious_learned_downgrades(report)
        normalize_decision_impact(report)
        apply_hard_reject_guard(report, report.get("photo_info") or {})
        if not report.get("conclusion") or force:
            report["conclusion"] = build_conclusion(
                report, generated_at=stamp_of(path)
            )
        write_json(path, report)
        changed += 1
        loaded[path.stem] = report

    cases: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in index.get("cases") or []:
        key = str(item.get("id") or "")
        report = loaded.get(key)
        if not report:
            continue
        seen.add(key)
        counts = (report.get("overall") or {}).get("counts") or {}
        applicant = report.get("applicant") or {}
        digest = report.get("conclusion") or {}
        cases.append(
            {
                "id": key,
                "label": report.get("label") or item.get("label") or key,
                "case_id": report.get("case_id") or item.get("case_id"),
                "decision": report.get("decision"),
                "insured_name": applicant.get("insured_name", ""),
                "insured_address": applicant.get("insured_address", ""),
                "materials": counts.get("materials", 0),
                "checks": counts.get("checks", 0),
                "risk_points": counts.get("risk_points", 0),
                "requires_more_material": bool(
                    (report.get("overall") or {}).get("requires_more_material")
                ),
                "consistency_alert": bool(
                    (report.get("overall") or {}).get("consistency_alert")
                ),
                "data_version": digest.get("version", ""),
                "generated_at": digest.get("generated_at", ""),
            }
        )
    for key, report in loaded.items():
        if key in seen:
            continue
        counts = (report.get("overall") or {}).get("counts") or {}
        applicant = report.get("applicant") or {}
        digest = report.get("conclusion") or {}
        cases.append(
            {
                "id": key,
                "label": report.get("label") or key,
                "case_id": report.get("case_id"),
                "decision": report.get("decision"),
                "insured_name": applicant.get("insured_name", ""),
                "insured_address": applicant.get("insured_address", ""),
                "materials": counts.get("materials", 0),
                "checks": counts.get("checks", 0),
                "risk_points": counts.get("risk_points", 0),
                "requires_more_material": bool(
                    (report.get("overall") or {}).get("requires_more_material")
                ),
                "consistency_alert": bool(
                    (report.get("overall") or {}).get("consistency_alert")
                ),
                "data_version": digest.get("version", ""),
                "generated_at": digest.get("generated_at", ""),
            }
        )
    write_json(index_file, {"cases": cases})
    return changed, loaded


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--force",
        action="store_true",
        help="已存在 conclusion 也重新生成（改摘要文案后用）",
    )
    args = parser.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    local_changed = 0
    for folder in ("eval", "uploads"):
        base = ROOT / "tmp" / folder
        if not base.exists():
            continue
        for path in sorted(base.glob("*/report.json")):
            if sync_report(path, args.force):
                local_changed += 1
                print(f"本地报告已同步：{path.relative_to(ROOT)}")

    public_changed, reports = sync_public_reports(args.force)
    for key, report in reports.items():
        digest = report.get("conclusion") or {}
        print(f"{key}: {report.get('decision')} · {digest.get('version')} · {digest.get('generated_at')}")

    print(
        f"\n完成：本地 {local_changed} 份，网页预置 {public_changed} 份，"
        f"案件索引已按报告重新同步（{len(reports)} 个项目）"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
