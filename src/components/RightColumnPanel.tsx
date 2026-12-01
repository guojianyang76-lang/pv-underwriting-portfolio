"use client";

import { useState } from "react";
import {
  Activity,
  ChevronDown,
  ClipboardList,
  CloudSun,
  Radar,
  ScrollText,
} from "lucide-react";

import type { PhotoInfo, Report } from "@/lib/report-types";
import AuditTrail from "./AuditTrail";
import ClimatePanel from "./ClimatePanel";
import DispositionList from "./DispositionList";
import QuantDecisionChain from "./QuantDecisionChain";
import QuantPanel from "./QuantPanel";
import RiskPointTable from "./RiskPointTable";

const SECTIONS = [
  { key: "risk", label: "风险点清单", icon: Activity },
  { key: "quant", label: "自然灾害风险量化", icon: Radar },
  { key: "climate", label: "地区气象数据（自动查询）", icon: CloudSun },
  { key: "actions", label: "核保处置清单", icon: ClipboardList },
  { key: "audit", label: "审核记录与规则追溯", icon: ScrollText },
] as const;

type SectionKey = (typeof SECTIONS)[number]["key"];

export default function RightColumnPanel({
  report,
  photoInfo,
}: {
  report: Report;
  photoInfo?: PhotoInfo;
}) {
  const [open, setOpen] = useState<SectionKey>("risk");

  return (
    <div className="flex flex-col gap-2 rounded-panel bg-surface p-3 shadow-xs">
      {SECTIONS.map((section) => {
        const Icon = section.icon;
        const active = open === section.key;
        return (
          <div
            key={section.key}
            className={`overflow-hidden rounded-card border transition ${
              active ? "border-accent/40 bg-white" : "border-line"
            }`}
          >
            <button
              type="button"
              onClick={() => setOpen(active ? "risk" : section.key)}
              aria-expanded={active}
              className="flex w-full items-center gap-2.5 px-3.5 py-3 text-left"
            >
              <Icon
                className={`h-4 w-4 shrink-0 ${active ? "text-accent" : "text-ink-subtle"}`}
                strokeWidth={2}
              />
              <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-ink">
                {section.label}
              </span>
              <ChevronDown
                className={`h-4 w-4 shrink-0 text-ink-subtle transition-transform duration-300 ${
                  active ? "rotate-180" : ""
                }`}
                strokeWidth={2}
              />
            </button>

            {active ? (
              <div className="border-t border-line px-3.5 py-3">
                {section.key === "risk" ? (
                  <RiskPointTable
                    points={report.overall.risk_points}
                    photoInfo={photoInfo}
                  />
                ) : null}
                {section.key === "quant" ? (
                  <div className="flex flex-col gap-4">
                    <QuantPanel quant={report.quant} />
                    <QuantDecisionChain report={report} />
                  </div>
                ) : null}
                {section.key === "climate" ? (
                  <ClimatePanel climate={report.climate} />
                ) : null}
                {section.key === "actions" ? (
                  <DispositionList report={report} />
                ) : null}
                {section.key === "audit" ? (
                  <AuditTrail report={report} />
                ) : null}
              </div>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}
