"""Build the report index consumed by the web workbench.

Scans ``tmp/eval`` and ``tmp/uploads`` for case folders that already contain a
``report.json`` and writes ``public/reports/index.json`` plus one JSON file per
case. Nothing is hard-coded: drop any material package under ``tmp/eval`` and
re-run this script.

Run:
    python -X utf8 scripts/build_reports.py
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_REPORTS = ROOT / "public" / "reports"


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _case_label(report: dict, directory: Path) -> str:
    applicant = report.get("applicant") or {}
    return str(
        report.get("label")
        or applicant.get("insured_name")
        or report.get("case_id")
        or directory.name
    )


def _created_at(directory: Path) -> int:
    for name in ("case.json", "report.json"):
        candidate = directory / name
        try:
            return int(candidate.stat().st_mtime * 1000)
        except OSError:
            continue
    return 0


def collect_cases() -> list[tuple[Path, dict]]:
    cases: list[tuple[Path, dict]] = []
    for folder in ("eval", "uploads"):
        base = ROOT / "tmp" / folder
        if not base.is_dir():
            continue
        for directory in sorted(base.iterdir()):
            if not directory.is_dir() or directory.name.startswith("."):
                continue
            report = _read_json(directory / "report.json")
            if report is None:
                continue
            cases.append((directory, report))
    return cases


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

    PUBLIC_REPORTS.mkdir(parents=True, exist_ok=True)
    cases = collect_cases()
    if not cases:
        print("No cases found under tmp/eval or tmp/uploads. Add a material package first.")
        return 0

    index: list[dict] = []
    for order, (directory, report) in enumerate(cases):
        case_id = f"case-{order + 1:02d}-{directory.name}"
        case_id = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in case_id)
        report["label"] = _case_label(report, directory)
        report["source"] = str(directory.relative_to(ROOT)).replace("\\", "/")

        (PUBLIC_REPORTS / f"{case_id}.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        overall = report.get("overall") or {}
        counts = overall.get("counts") or {}
        applicant = report.get("applicant") or {}
        index.append(
            {
                "id": case_id,
                "label": report["label"],
                "case_id": report.get("case_id") or directory.name,
                "decision": report.get("decision") or overall.get("decision") or "",
                "insured_name": applicant.get("insured_name") or "",
                "insured_address": applicant.get("insured_address") or "",
                "materials": counts.get("materials", 0),
                "checks": counts.get("checks", 0),
                "risk_points": counts.get("risk_points", 0),
                "requires_more_material": bool(overall.get("requires_more_material")),
                "consistency_alert": bool(overall.get("consistency_alert")),
                "data_version": report.get("data_version") or "",
                "generated_at": report.get("generated_at")
                or time.strftime("%Y-%m-%d %H:%M"),
                "created_at": _created_at(directory),
            }
        )

    index.sort(key=lambda item: item.get("created_at") or 0, reverse=True)
    (PUBLIC_REPORTS / "index.json").write_text(
        json.dumps({"cases": index}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"Wrote {len(index)} case(s) to {PUBLIC_REPORTS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
