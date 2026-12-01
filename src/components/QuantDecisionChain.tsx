import { GitBranch, Radar } from "lucide-react";

import type { Report } from "@/lib/report-types";
import SectionLabel from "./SectionLabel";

interface Comparison {
  组件能力?: number | null;
  标称能力?: number | null;
  当地需求?: number | null;
  单位?: string;
  比值?: number | null;
  说明?: string;
}

interface DecisionChain {
  min_ratio?: number | null;
  瓶颈环节?: string;
  建议加费幅度?: number | null;
  安装方式折减系数?: number | null;
  安装缺陷升档?: boolean;
  缺失对比项?: string[];
  不适用项?: string[];
  comparisons?: Record<string, Comparison>;
}

function ratioBar(ratio: number | null | undefined): { width: number; tone: string } {
  if (ratio === null || ratio === undefined) return { width: 0, tone: "bg-line-strong" };
  const width = Math.min(100, Math.round(ratio * 22));
  const tone =
    ratio >= 1.5
      ? "bg-emerald-500/80"
      : ratio >= 1.0
        ? "bg-sky-500/80"
        : ratio >= 0.8
          ? "bg-amber-500/80"
          : "bg-red-500/80";
  return { width, tone };
}

export default function QuantDecisionChain({ report }: { report: Report }) {
  const quant = report.quant ?? {};
  const chain = (quant["量化_决策链"] ?? {}) as DecisionChain;
  const comparisons = chain.comparisons ?? {};
  const names = Object.keys(comparisons);

  if (names.length === 0) return null;

  const grade = String(quant["量化_抗灾能力等级"] ?? "—");
  const risk = String(quant["量化_预期出险风险等级"] ?? "—");
  const uplift = quant["量化_建议加费幅度"];
  const mounting = quant["量化_安装方式折减系数"];

  return (
    <section className="flex flex-col gap-4">
      <SectionLabel
        title="量化决策链"
        labelEn="DECISION CHAIN"
        icon={GitBranch}
        hint="三参数各自能力 ÷ 当地需求，取最薄弱环节定级"
      />

      <div className="rounded-panel bg-surface p-5 shadow-xs">
        <ul className="flex flex-col gap-2">
          {names.map((name) => {
            const item = comparisons[name] ?? {};
            const ratio = item.比值;
            const bar = ratioBar(ratio);
            const weakest = name === chain.瓶颈环节;
            const skipped = (chain.不适用项 ?? []).includes(name);
            return (
              <li
                key={name}
                className={`rounded-card border px-3.5 py-2.5 ${
                  weakest ? "border-accent/50 bg-accent-soft/60" : "border-line bg-white"
                }`}
              >
                <div className="flex items-center justify-between gap-3">
                  <span className="flex items-center gap-2 text-[12.5px] font-medium text-ink">
                    <Radar className="h-3.5 w-3.5 text-ink-subtle" strokeWidth={2} />
                    {name}
                    {weakest ? (
                      <span className="rounded-full bg-accent px-2 py-[1px] text-[9.5px] font-normal text-white">
                        最薄弱环节
                      </span>
                    ) : null}
                  </span>
                  <span className="font-mono text-[11px] tnum text-ink-subtle">
                    {item.组件能力 ?? "—"} {item.单位 ?? ""} ÷ 需求{" "}
                    {skipped ? "不适用" : item.当地需求 ?? "—"}
                  </span>
                </div>
                <div className="mt-2 flex items-center gap-2">
                  <span className="h-[5px] w-full overflow-hidden rounded-full bg-line-strong">
                    <span
                      className={`block h-full rounded-full ${bar.tone}`}
                      style={{ width: `${bar.width}%` }}
                    />
                  </span>
                  <span className="w-12 shrink-0 text-right font-mono text-[10.5px] tnum text-ink-subtle">
                    {ratio === null || ratio === undefined
                      ? skipped
                        ? "—"
                        : "缺数据"
                      : `×${ratio.toFixed(2)}`}
                  </span>
                </div>
                {item.说明 ? (
                  <p className="mt-1 text-[10.5px] text-ink-subtle">{item.说明}</p>
                ) : null}
              </li>
            );
          })}
        </ul>

        <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-line pt-3">
          <span className="text-[11.5px] text-ink-subtle">
            最薄弱环节比值
            <span className="ml-1.5 font-mono text-[13px] font-semibold text-ink">
              {chain.min_ratio ? `×${chain.min_ratio.toFixed(2)}` : "—"}
            </span>
          </span>
          <span className="text-[11.5px] text-ink-subtle">
            等级
            <span className="ml-1.5 font-mono text-[13px] font-semibold text-ink">
              {grade} / 风险 {risk}
            </span>
          </span>
          {typeof mounting === "number" ? (
            <span className="text-[11.5px] text-ink-subtle">
              支架折减
              <span className="ml-1.5 font-mono text-[13px] font-semibold text-ink">
                ×{mounting}
              </span>
            </span>
          ) : null}
          <span className="rounded-full bg-surface-sunken px-2.5 py-1 text-[11px] text-ink-muted">
            {typeof uplift === "number"
              ? `建议加费 +${Math.round(uplift * 100)}%`
              : String(uplift ?? "无需加费")}
          </span>
        </div>

        <p className="mt-2 text-[10.5px] leading-relaxed text-ink-subtle">
          分档：比值 ≥1.5 为 A（低风险），≥1.0 为 B，≥0.8 为 C，低于 0.8 为 D；
          低于 0.8 建议加费、低于 0.6 附加免责条款。
          {chain.安装缺陷升档 ? " 支架缺陷已按最薄弱环节口径上调一档。" : ""}
        </p>
      </div>
    </section>
  );
}
