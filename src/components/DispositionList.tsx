import { ClipboardList } from "lucide-react";

import type { Report } from "@/lib/report-types";
import SectionLabel from "./SectionLabel";

interface ActionItem {
  title: string;
  detail: string;
  rule?: string;
}

interface ActionGroup {
  key: string;
  name: string;
  tone: string;
  items: ActionItem[];
}

export default function DispositionList({ report }: { report: Report }) {
  const overall = report.overall;

  const must: ActionItem[] = [
    ...(overall.environment_rejects ?? []),
    ...(overall.other_rejects ?? []),
  ].map((point) => ({
    title: point.check,
    detail: point.report,
    rule: point.rule_ref,
  }));

  const supplement: ActionItem[] = [
    ...(overall.more_info_items ?? []).map((item) => ({
      title: `${item.material} / ${item.check}`,
      detail: item.reason,
    })),
    ...(overall.missing_materials ?? []).map((text) => ({
      title: text,
      detail: "补齐后可重新提交并出结论",
    })),
  ];

  const improve: ActionItem[] = overall.risk_points
    .filter((point) => !/拒保|不承保|拦截/.test(point.decision))
    .map((point) => ({
      title: `${point.check}（${point.decision_label ?? point.decision}）`,
      detail: point.report,
      rule: point.rule_ref,
    }));

  const verify: ActionItem[] = [
    ...(overall.low_confidence_items ?? []).map((item) => ({
      title: `${item.material} / ${item.check}`,
      detail:
        item.confidence === null
          ? `识别置信度不足，需人工复核${
              item.blocking === false ? "（可选材料，不改变本次结论）" : ""
            }`
          : `识别置信度 ${item.confidence.toFixed(2)}，低于规则阈值，需人工复核${
              item.blocking === false ? "（可选材料，不改变本次结论）" : ""
            }`,
    })),
  ];
  if (overall.consistency_alert) {
    verify.push({
      title: overall.consistency_alert.title,
      detail: overall.consistency_alert.reasons.join("；"),
    });
  }

  const groups: ActionGroup[] = [
    { key: "must", name: "必须处理", tone: "border-red-300 bg-red-50", items: must },
    { key: "supplement", name: "补充材料", tone: "border-amber-300 bg-amber-50", items: supplement },
    { key: "improve", name: "风险改善", tone: "border-sky-300 bg-sky-50", items: improve },
    { key: "verify", name: "待核实事项", tone: "border-line-strong bg-surface-sunken", items: verify },
  ].filter((group) => group.items.length > 0);

  if (groups.length === 0) {
    return (
      <section className="flex flex-col gap-4">
        <SectionLabel title="核保处置清单" labelEn="ACTIONS" icon={ClipboardList} />
        <p className="rounded-panel bg-surface p-5 text-[12.5px] text-ink-muted shadow-xs">
          无处置事项，按标准条款承保。
        </p>
      </section>
    );
  }

  return (
    <section className="flex flex-col gap-4">
      <SectionLabel
        title="核保处置清单"
        labelEn="ACTIONS"
        icon={ClipboardList}
        hint="按业务动作归类：必须处理 / 补充材料 / 风险改善 / 待核实"
      />
      <div className="flex flex-col gap-3">
        {groups.map((group) => (
          <div
            key={group.key}
            className={`rounded-panel border p-4 ${group.tone}`}
          >
            <p className="text-[12.5px] font-semibold text-ink">{group.name}</p>
            <ul className="mt-2 flex flex-col gap-2">
              {group.items.map((item, index) => (
                <li
                  key={`${group.key}-${index}`}
                  className="rounded-card bg-white/80 px-3 py-2"
                >
                  <p className="text-[12px] font-medium text-ink">{item.title}</p>
                  {item.detail ? (
                    <p className="mt-1 text-[11.5px] leading-relaxed text-ink-muted">
                      {item.detail}
                    </p>
                  ) : null}
                  {item.rule ? (
                    <p className="mt-1 font-mono text-[10px] text-ink-subtle">
                      依据：{item.rule}
                    </p>
                  ) : null}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </section>
  );
}
