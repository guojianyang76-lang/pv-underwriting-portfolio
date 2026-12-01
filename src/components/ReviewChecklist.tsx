"use client";

import { useState } from "react";
import { Check, ClipboardCheck, X } from "lucide-react";

import type { Report, RiskPoint } from "@/lib/report-types";
import {
  loadVerdicts,
  saveVerdicts,
  type Verdict,
} from "@/lib/review-checklist";
import StatusBadge from "./StatusBadge";

interface Item {
  id: string;
  title: string;
  decision: string;
  reason: string;
  rule?: string;
}

const ENV_LABELS = [
  "涉水",
  "农田",
  "林业",
  "林地",
  "畜牧",
  "渔业",
  "滩涂",
  "山地",
  "沙漠化",
];

function environmentReason(quote: string): string | null {
  const hits = ENV_LABELS.filter((label) => quote.includes(label));
  if (hits.length === 0) return null;
  const body = hits.join("、");
  return hits.length === 1
    ? `命中${body}环境`
    : `命中${body}环境（任一即拒保）`;
}

/** 把证据原文压缩成核保人一眼能看懂的结论，不再整段贴规则。 */
function conciseReason(point: RiskPoint): string {
  const quote =
    typeof point.evidence?.quote === "string" ? point.evidence.quote : "";
  if (!quote) {
    const fallback = point.report || point.decision;
    return fallback.length > 80 ? `${fallback.slice(0, 80)}…` : fallback;
  }
  const env = environmentReason(quote);
  if (env) return env;
  if (/超出业务范围|非屋顶|地面.*电站/.test(quote)) {
    const install = quote.match(/识别为([^，。；]+)类型电站/);
    return install
      ? `安装类型超出承保范围（${install[1].trim()}）`
      : "安装类型超出承保范围（非屋顶 / 车棚顶）";
  }
  const first = quote.split(/[。；]/)[0].trim();
  return first.length > 80 ? `${first.slice(0, 80)}…` : first;
}

/** 材料一致性提醒拆成具体项，避免一长串文字只给一个确认/驳回。 */
function consistencyTitle(reason: string): string {
  if (reason.includes("坐标")) return "材料一致性 · 拍摄坐标";
  if (reason.includes("安装场景")) return "材料一致性 · 安装场景";
  if (reason.includes("公司") || reason.includes("被保人")) {
    return "材料一致性 · 公司名称";
  }
  if (reason.includes("地址")) return "材料一致性 · 地址";
  if (reason.includes("水印") || reason.includes("拍摄时间")) {
    return "材料一致性 · 拍摄时间";
  }
  return "材料一致性";
}

function buildItems(report: Report): Item[] {
  const items: Item[] = [];
  const seen = new Set<string>();

  const rejects = [
    ...(report.overall.environment_rejects ?? []),
    ...(report.overall.other_rejects ?? []),
  ];
  for (const point of rejects) {
    if (seen.has(point.check_id)) continue;
    seen.add(point.check_id);
    items.push({
      id: point.check_id,
      title: point.check,
      decision: point.decision_label ?? point.decision,
      reason: conciseReason(point),
      rule: point.rule_ref,
    });
  }

  if (report.overall.consistency_alert) {
    const alert = report.overall.consistency_alert;
    alert.reasons.forEach((reason, index) => {
      const id = `consistency-${index}`;
      if (seen.has(id)) return;
      seen.add(id);
      items.push({
        id,
        title: consistencyTitle(reason),
        decision: "待人工复核",
        reason: reason.length > 90 ? `${reason.slice(0, 90)}…` : reason,
      });
    });
  }

  for (const item of report.overall.low_confidence_items ?? []) {
    const id = `${item.material_id}-${item.check_id ?? "lowconf"}`;
    if (seen.has(id)) continue;
    seen.add(id);
    items.push({
      id,
      title: `${item.material}${item.check ? " / " + item.check : ""}`,
      decision: "待人工复核",
      reason:
        item.confidence === null
          ? "识别置信度不足，建议补拍清晰照片"
          : `识别置信度 ${item.confidence.toFixed(2)}，低于阈值，建议补拍清晰照片`,
    });
  }

  return items;
}

export default function ReviewChecklist({ report }: { report: Report }) {
  const items = buildItems(report);
  const [verdicts, setVerdicts] = useState<Record<string, Verdict>>(() =>
    loadVerdicts(report.case_id),
  );

  if (items.length === 0) {
    return (
      <p className="rounded-card bg-surface-sunken/60 px-3 py-2.5 text-[11.5px] text-ink-subtle">
        本案没有需要人工复核的事项。
      </p>
    );
  }

  const handled = items.filter((item) => verdicts[item.id]).length;

  const toggle = (id: string, verdict: Verdict) => {
    setVerdicts((prev) => {
      const next = { ...prev };
      if (next[id] === verdict) delete next[id];
      else next[id] = verdict;
      saveVerdicts(report.case_id, next);
      return next;
    });
  };

  return (
    <div className="flex flex-col gap-2.5">
      <div className="flex items-center justify-between gap-2">
        <p className="flex items-center gap-1.5 text-[11.5px] font-medium text-ink">
          <ClipboardCheck className="h-3.5 w-3.5 text-ink-subtle" strokeWidth={2} />
          人工复核清单
        </p>
        <span className="font-mono text-[10px] tnum text-ink-subtle">
          {handled} / {items.length}
        </span>
      </div>

      <div className="h-1 w-full overflow-hidden rounded-full bg-line">
        <div
          className="h-full rounded-full bg-accent transition-all"
          style={{ width: `${Math.round((handled / items.length) * 100)}%` }}
        />
      </div>

      <ul className="flex flex-col gap-2">
        {items.map((item) => {
          const verdict = verdicts[item.id];
          return (
            <li
              key={item.id}
              className="rounded-card border border-line bg-white px-3 py-2.5"
            >
              <div className="flex items-center justify-between gap-2">
                <p className="text-[12px] font-medium text-ink">{item.title}</p>
                <StatusBadge decision={item.decision} />
              </div>
              <p className="mt-1 text-[11.5px] leading-relaxed text-ink-muted">
                {item.reason}
              </p>
              {item.rule ? (
                <p className="mt-0.5 font-mono text-[10px] text-ink-subtle">
                  依据：{item.rule}
                </p>
              ) : null}
              <div className="mt-2 flex gap-1.5">
                <button
                  type="button"
                  onClick={() => toggle(item.id, "确认")}
                  className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-medium transition ${
                    verdict === "确认"
                      ? "bg-emerald-600 text-white"
                      : "bg-emerald-50 text-emerald-700 hover:bg-emerald-100"
                  }`}
                >
                  <Check className="h-3 w-3" strokeWidth={2.4} />
                  确认
                </button>
                <button
                  type="button"
                  onClick={() => toggle(item.id, "驳回")}
                  className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-medium transition ${
                    verdict === "驳回"
                      ? "bg-red-600 text-white"
                      : "bg-red-50 text-red-700 hover:bg-red-100"
                  }`}
                >
                  <X className="h-3 w-3" strokeWidth={2.4} />
                  驳回
                </button>
                {!verdict ? (
                  <span className="ml-auto self-center text-[10px] text-ink-subtle">
                    待复核
                  </span>
                ) : null}
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
