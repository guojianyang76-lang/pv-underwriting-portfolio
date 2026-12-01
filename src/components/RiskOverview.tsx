"use client";

import { useState } from "react";
import { Activity, ArrowRight, ChevronDown, CircleCheck } from "lucide-react";

import type { Report, RiskPoint } from "@/lib/report-types";
import StatusBadge from "./StatusBadge";
import SectionLabel from "./SectionLabel";

const NEUTRAL = /^(通过|不适用|承保优惠|未评估)$/;
const DECISIVE = /拒保|不承保|拦截|加费|附加条件/;

interface UnhitItem {
  materialId: string;
  checkId: string;
  name: string;
  reason: string;
}

function collectUnhit(report: Report): UnhitItem[] {
  const items: UnhitItem[] = [];
  for (const material of report.materials) {
    for (const check of material.checks) {
      if (NEUTRAL.test(check.decision)) {
        items.push({
          materialId: material.material_id,
          checkId: check.check_id,
          name: check.name,
          reason: check.reason || check.decision,
        });
      }
    }
  }
  return items;
}

function RiskRow({
  point,
  onJump,
  decisive,
}: {
  point: RiskPoint;
  onJump: (materialId: string, checkId: string) => void;
  decisive: boolean;
}) {
  const label = point.decision_label ?? point.decision;
  return (
    <li>
      <button
        type="button"
        onClick={() => onJump(point.material_id, point.check_id)}
        className={`group flex w-full items-center gap-3 rounded-card border bg-white px-4 py-3 text-left shadow-xs transition hover:shadow-sm ${
          decisive ? "border-red-200/70 hover:border-red-300/70" : "border-line hover:border-accent/50"
        }`}
      >
        <StatusBadge decision={label} />
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[13.5px] font-semibold tracking-tight text-ink">
            {point.check}
          </span>
          <span className="mt-0.5 flex items-center gap-1.5 text-[11px] text-ink-subtle">
            <span className="truncate">{point.material}</span>
            <span className="font-mono">· {point.rule_ref}</span>
          </span>
        </span>
        <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-accent-soft px-2.5 py-1 text-[11px] font-medium text-accent">
          查看证据
          <ArrowRight
            className="h-3 w-3 transition-transform group-hover:translate-x-0.5"
            strokeWidth={2.2}
          />
        </span>
      </button>
    </li>
  );
}

export default function RiskOverview({
  report,
  onJump,
}: {
  report: Report;
  onJump: (materialId: string, checkId: string) => void;
}) {
  const hits = report.overall.risk_points ?? [];
  const moreInfo = report.overall.more_info_items ?? [];
  const lowConfidence = report.overall.low_confidence_items ?? [];
  const decisivePoints = hits.filter((point) =>
    DECISIVE.test(point.decision_label ?? point.decision),
  );
  const generalPoints = hits.filter(
    (point) => !DECISIVE.test(point.decision_label ?? point.decision),
  );
  const pendingRows = [
    ...moreInfo.map((item) => ({
      material_id: item.material_id,
      material: item.material,
      check_id: item.check_id,
      check: item.check,
      decision: item.decision,
      note: item.reason,
    })),
    ...lowConfidence.map((item) => ({
      material_id: item.material_id,
      material: item.material,
      check_id: item.check_id ?? "",
      check: item.check,
      decision: "待人工复核",
      note:
        item.confidence === null
          ? `识别置信度不足，需补拍或人工核实${
              item.blocking === false ? "（可选材料，不影响本次结论）" : ""
            }`
          : `识别置信度 ${item.confidence.toFixed(2)}，低于规则阈值，需补拍或人工核实${
              item.blocking === false ? "（可选材料，不影响本次结论）" : ""
            }`,
    })),
  ];
  const decisiveTotal = decisivePoints.length;
  const pendingTotal = pendingRows.length;
  const pendingMaterials = new Set(pendingRows.map((item) => item.material_id)).size;
  const checks = report.overall.counts.checks ?? 0;
  const [showGeneral, setShowGeneral] = useState(() => decisiveTotal === 0);
  const [showPassed, setShowPassed] = useState(false);
  const unhit = collectUnhit(report);

  return (
    <section className="flex flex-col gap-4">
      <SectionLabel
        title="风险点总览"
        labelEn="RISK OVERVIEW"
        icon={Activity}
        hint="决定性风险与一般风险分开，命中项可一键跳转到完整证据链"
      />

      <div className="rounded-panel bg-surface p-5 shadow-xs">
        {hits.length === 0 && pendingTotal === 0 ? (
          <div className="flex items-center gap-3 rounded-card bg-emerald-50/70 px-4 py-3 ring-1 ring-inset ring-emerald-200/60">
            <CircleCheck className="h-4 w-4 shrink-0 text-emerald-600" strokeWidth={2} />
            <p className="text-[12.5px] leading-relaxed text-emerald-900">
              {checks} 项检查中未命中任何硬性拒保风险，可按标准条款承保。
            </p>
          </div>
        ) : (
          <>
            <div className="flex items-center justify-between gap-2">
              <p className="flex items-center gap-2 text-[12px] font-semibold text-red-700">
                <span className="h-2 w-2 rounded-full bg-red-500" />
                {report.decision === "建议补材"
                  ? `影响本次结论的材料缺口 · ${pendingMaterials} 类 / ${pendingTotal} 项`
                  : decisiveTotal > 0
                    ? `决定本次结论的风险 · ${decisiveTotal} 项`
                    : "硬性拒保风险 · 0 项（已排除）"}
              </p>
              {generalPoints.length > 0 ? (
                <span className="text-[11px] text-ink-subtle">
                  其他提示 {generalPoints.length} 项
                </span>
              ) : null}
            </div>

            <ul className="mt-2.5 flex flex-col gap-2">
              {decisivePoints.map((point) => (
                <RiskRow
                  key={`hit-${point.material_id}-${point.check_id}`}
                  point={point}
                  onJump={onJump}
                  decisive
                />
              ))}
            </ul>

            {pendingRows.length > 0 ? (
              <div className="mt-3 border-t border-dashed border-line pt-3">
                <p className="text-[11.5px] font-medium text-ink-muted">
                  {report.decision === "建议补材"
                    ? "补齐 / 核实后重出结论"
                    : `不改变当前结论、但仍需补齐 / 核实 · ${pendingTotal} 项`}
                </p>
                <ul className="mt-2 flex flex-col gap-2">
                  {pendingRows.map((item, index) => {
                    const fallbackCheck =
                      report.materials.find(
                        (material) => material.material_id === item.material_id,
                      )?.checks[0]?.check_id ?? "";
                    return (
                      <li key={`pending-${item.material_id}-${item.check_id}-${index}`}>
                        <button
                          type="button"
                          onClick={() =>
                            onJump(item.material_id, item.check_id || fallbackCheck)
                          }
                          className="group flex w-full items-center gap-3 rounded-card border border-dashed border-line-strong bg-white px-4 py-3 text-left shadow-xs transition hover:border-accent/50 hover:shadow-sm"
                        >
                          <StatusBadge decision={item.decision} />
                          <span className="min-w-0 flex-1">
                            <span className="block truncate text-[13.5px] font-semibold tracking-tight text-ink">
                              {item.check}
                            </span>
                            <span className="mt-0.5 block truncate text-[11px] text-ink-subtle">
                              {item.material} · {item.note}
                            </span>
                          </span>
                          <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-surface-sunken px-2.5 py-1 text-[11px] font-medium text-ink-muted">
                            查看该检查项
                            <ArrowRight
                              className="h-3 w-3 transition-transform group-hover:translate-x-0.5"
                              strokeWidth={2.2}
                            />
                          </span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </div>
            ) : null}
          </>
        )}

        {generalPoints.length > 0 ? (
          <div className="mt-3 border-t border-line pt-3">
            <button
              type="button"
              onClick={() => setShowGeneral((value) => !value)}
              aria-expanded={showGeneral}
              className="flex w-full items-center justify-between gap-2 rounded-card px-3 py-2 text-left transition hover:bg-surface-sunken"
            >
              <span className="text-[12px] font-medium text-ink-muted">
                其他风险提示 · {generalPoints.length} 项
                <span className="ml-2 text-[11px] font-normal text-ink-subtle">
                  不单独改变本次结论，点击展开
                </span>
              </span>
              <ChevronDown
                className={`h-4 w-4 shrink-0 text-ink-subtle transition-transform duration-300 ${
                  showGeneral ? "rotate-180" : ""
                }`}
                strokeWidth={2}
              />
            </button>
            {showGeneral ? (
              <ul className="mt-2 flex flex-col gap-2">
                {generalPoints.map((point) => (
                  <RiskRow
                    key={`general-${point.material_id}-${point.check_id}`}
                    point={point}
                    onJump={onJump}
                    decisive={false}
                  />
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}

        {unhit.length > 0 ? (
          <div className="mt-3 border-t border-line pt-3">
            <button
              type="button"
              onClick={() => setShowPassed((value) => !value)}
              aria-expanded={showPassed}
              className="flex w-full items-center justify-between gap-2 rounded-card px-3 py-2 text-left transition hover:bg-surface-sunken"
            >
              <span className="text-[12px] font-medium text-ink-muted">
                未命中的检查项 {unhit.length} 项
                <span className="ml-2 text-[11px] font-normal text-ink-subtle">
                  折叠中，展开可查看每项未命中的原因
                </span>
              </span>
              <ChevronDown
                className={`h-4 w-4 shrink-0 text-ink-subtle transition-transform duration-300 ${
                  showPassed ? "rotate-180" : ""
                }`}
                strokeWidth={2}
              />
            </button>

            {showPassed ? (
              <ul className="mt-1.5 flex flex-col">
                {unhit.map((item) => (
                  <li
                    key={`pass-${item.materialId}-${item.checkId}`}
                    className="flex items-baseline gap-3 border-t border-line px-3 py-2 first:border-t-0"
                  >
                    <span className="w-[92px] shrink-0 font-mono text-[10px] text-ink-subtle">
                      {item.checkId}
                    </span>
                    <span className="min-w-0 flex-1 text-[12px] text-ink">
                      {item.name}
                    </span>
                    <span className="w-1/2 min-w-0 shrink-0 text-right text-[11px] leading-relaxed text-ink-subtle sm:w-[42%]">
                      {item.reason}
                    </span>
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}
      </div>
    </section>
  );
}
