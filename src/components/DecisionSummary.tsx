import type { Report } from "@/lib/report-types";

interface SummaryItem {
  label: string;
  value: string;
  tone: "red" | "amber" | "sky" | "ink";
}

export default function DecisionSummary({ report }: { report: Report }) {
  const overall = report.overall;
  const rejects = (overall.environment_rejects ?? []).length + (overall.other_rejects ?? []).length;
  const gaps =
    (overall.more_info_items ?? []).length + (overall.missing_materials ?? []).length;
  const improve = overall.risk_points.filter(
    (point) => !/拒保|不承保|拦截/.test(point.decision),
  ).length;

  const action =
    rejects > 0
      ? "拒绝承保（决定性风险）"
      : gaps > 0
        ? "先补充材料，暂不出结论"
        : improve > 0
          ? "有条件承保（提示 / 加费 / 整改）"
          : "按标准条款承保";

  const items: SummaryItem[] = [
    { label: "决定性风险", value: `${rejects} 项`, tone: rejects > 0 ? "red" : "ink" },
    { label: "材料缺口", value: `${gaps} 项`, tone: gaps > 0 ? "amber" : "ink" },
    { label: "风险改善项", value: `${improve} 项`, tone: improve > 0 ? "sky" : "ink" },
    { label: "建议处置", value: action, tone: rejects > 0 ? "red" : gaps > 0 ? "amber" : "ink" },
  ];

  return (
    <section className="rounded-panel bg-surface p-5 shadow-xs">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <span className="text-[11px] font-semibold uppercase tracking-[0.16em] text-ink-subtle">
            核保意见摘要
          </span>
          <span className="text-[12px] text-ink-muted">
            AI 初步意见：{report.decision}（最终以核保人确认意见为准）
          </span>
        </div>
      </div>
      <dl className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
        {items.map((item) => (
          <div
            key={item.label}
            className="rounded-card bg-surface-sunken/70 px-3.5 py-2.5"
          >
            <dt className="text-[10.5px] text-ink-subtle">{item.label}</dt>
            <dd
              className={`mt-1 text-[13.5px] font-semibold leading-snug ${
                item.tone === "red"
                  ? "text-red-700"
                  : item.tone === "amber"
                    ? "text-amber-700"
                    : item.tone === "sky"
                      ? "text-sky-700"
                      : "text-ink"
              }`}
            >
              {item.value}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
