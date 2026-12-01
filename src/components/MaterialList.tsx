"use client";

import { useEffect } from "react";
import {
  Check,
  CircleAlert,
  Info,
  ShieldAlert,
  TrendingUp,
  Upload,
} from "lucide-react";

import type { CheckResult, MaterialResult } from "@/lib/report-types";
import { toneOf, toneText } from "@/lib/decision-tone";
import { humanizeQuote } from "@/lib/quote-text";
import { materialIcon } from "./icons";
import StatusBadge from "./StatusBadge";

/** 从风险点总览跳转到具体检查项：token 变化即重新触发定位。 */
export interface FocusRequest {
  materialId: string;
  checkId: string;
  token: number;
}

const SEVERITY: Record<string, number> = {
  拒保: 6,
  不承保: 6,
  拦截: 6,
  加费: 5,
  附加条件: 4,
  建议补材: 3,
  预警: 2,
  提示: 1,
  待确认: 1,
};

function severityOf(decision: string): number {
  for (const [keyword, value] of Object.entries(SEVERITY)) {
    if (decision.includes(keyword)) return value;
  }
  return 0;
}

/** 由照片事实提炼一句话结论，而不是整段贴官方规则。 */
function factSummary(check: CheckResult): string {
  const decision = check.decision;
  // 水印校验即使是“通过”，也要把日期和 15 日窗口讲清楚；
  // 否则核保人只看到“未发现风险”，不知道到底校验了什么。
  if (check.check_id === "M1-4") {
    const note = typeof check.evidence?.note === "string"
      ? check.evidence.note
      : "";
    if (note) return note;
    const quote = typeof check.evidence?.quote === "string"
      ? check.evidence.quote
      : "";
    if (quote) return quote;
  }
  if (decision === "通过") return "未发现风险";
  if (decision === "不适用") return "按优先级跳过，本项不重复出结论";
  if (decision === "未评估") return "未取得识别结果，本项未参与判定";

  const quote = typeof check.evidence?.quote === "string"
    ? check.evidence.quote
    : "";
  if (quote) {
    const humanized = humanizeQuote(quote);
    if (quote.includes("抽取字段")) return humanized;
    const cleaned = humanized.replace(/^[^：:]{1,14}[：:]\s*/, "").trim();
    const first = cleaned.split(/[。；]/)[0].trim();
    return first.length > 96 ? `${first.slice(0, 96)}…` : first;
  }
  const reason = humanizeQuote(check.reason ?? "");
  const first = reason.split(/[。；]/)[0].trim();
  return first.length > 96 ? `${first.slice(0, 96)}…` : first;
}

function adviceFor(decision: string): string {
  if (/拒保|不承保|拦截/.test(decision)) return "拒绝承保";
  if (decision.includes("加费")) return "建议加费承保";
  if (decision.includes("附加条件")) return "附加免责条款后承保";
  if (decision.includes("预警")) return "请核保人重点核实";
  if (decision.includes("提示")) return "请客户整改后再核保";
  if (decision === "建议补材") return "补充材料后重新提交";
  if (decision === "通过") return "无需处理";
  if (decision === "不适用") return "不适用";
  return "需人工补拍或核实";
}

function evidenceAdequacy(check: CheckResult): string {
  if (check.evidence?.quote) return "有照片证据";
  if (typeof check.confidence === "number" && check.confidence < 0.7) return "证据不足";
  return "规则判定（无照片证据）";
}

function ConfidenceBar({ value }: { value: number }) {
  const percent = Math.round(Math.min(Math.max(value, 0), 1) * 100);
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className="h-[3px] w-10 overflow-hidden rounded-full bg-line-strong">
        <span
          className={`block h-full rounded-full ${
            percent >= 60 ? "bg-emerald-500/80" : "bg-amber-500/80"
          }`}
          style={{ width: `${percent}%` }}
        />
      </span>
      <span className="font-mono text-[10px] tnum text-ink-subtle">
        {value.toFixed(2)}
      </span>
    </span>
  );
}

function statusDot(decision: string): string {
  if (/拒保|不承保|拦截/.test(decision)) return "bg-red-500";
  if (decision.includes("加费") || decision.includes("附加条件")) return "bg-amber-500";
  if (decision === "建议补材") return "bg-cyan-500";
  if (/预警|提示|待确认/.test(decision)) return "bg-sky-500";
  if (decision === "通过") return "bg-emerald-500";
  return "bg-slate-400";
}

export default function MaterialList({
  materials,
  selectedId,
  onSelect,
  focus,
  onFocusHandled,
}: {
  materials: MaterialResult[];
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  focus?: FocusRequest | null;
  onFocusHandled?: () => void;
}) {
  const selected =
    materials.find((material) => material.material_id === selectedId) ?? materials[0] ?? null;

  useEffect(() => {
    if (!focus) return;
    const anchorId = `check-${focus.materialId}-${focus.checkId}`;
    const target = document.getElementById(anchorId);

    const flash = (element: HTMLElement) => {
      element.scrollIntoView({ behavior: "smooth", block: "center" });
      element.classList.remove("check-flash");
      void element.offsetWidth;
      element.classList.add("check-flash");
      window.setTimeout(() => element.classList.remove("check-flash"), 1700);
    };

    if (target && target.getBoundingClientRect().height > 0) {
      flash(target);
      onFocusHandled?.();
      return;
    }

    const timer = window.setTimeout(() => {
      onSelect(focus.materialId);
      const element = document.getElementById(anchorId);
      if (element) flash(element);
      onFocusHandled?.();
    }, 360);
    return () => window.clearTimeout(timer);
  }, [focus, onSelect, onFocusHandled]);

  return (
    <div className="flex flex-col gap-3">
      <div className="flex gap-2 overflow-x-auto pb-1">
        {materials.map((material) => {
          const active = selected?.material_id === material.material_id;
          const risky = material.decision !== "通过" && material.decision !== "不适用";
          const attention = material.checks.filter((check) => {
            const tone = toneOf(check.decision);
            return tone !== "pass" && tone !== "muted";
          }).length;
          const Icon = materialIcon(material.material_id);
          return (
            <button
              key={material.material_id}
              type="button"
              onClick={() => onSelect(material.material_id)}
              className={`flex shrink-0 items-center gap-2 rounded-card border px-3 py-2 text-left transition ${
                active
                  ? "border-accent bg-accent-soft/60 shadow-sm"
                  : "border-line bg-surface hover:bg-surface-muted"
              }`}
            >
              <span
                className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-[9px] ${
                  risky ? "bg-navy-soft text-navy" : "bg-surface-sunken text-ink-subtle"
                }`}
              >
                <Icon className="h-3.5 w-3.5" strokeWidth={1.9} />
              </span>
              <span className="min-w-0">
                <span className="flex items-center gap-1.5">
                  <span className="font-mono text-[10px] text-ink-subtle">
                    {material.material_id}
                  </span>
                  <span className={`h-1.5 w-1.5 rounded-full ${statusDot(material.decision)}`} />
                </span>
                <span className="mt-0.5 block text-[11px] font-medium text-ink">
                  {material.name}
                </span>
                <span className="font-mono text-[9.5px] tnum text-ink-subtle">
                  {material.provided ? `${material.file_count} 份` : "未提供"}
                  {attention > 0 ? ` · ${attention} 项关注` : ""}
                </span>
              </span>
            </button>
          );
        })}
      </div>

      {selected ? (
        <div className="rounded-panel bg-surface p-5 shadow-xs">
          <div className="flex items-center justify-between gap-3">
            <p className="text-[13px] font-semibold text-ink">
              {selected.material_id} · {selected.name}
            </p>
            <StatusBadge decision={selected.decision} />
          </div>

          {selected.issue ? (
            <p className="mt-3 rounded-card bg-amber-50 px-3 py-2 text-[12px] text-amber-800 ring-1 ring-inset ring-amber-200/70">
              {selected.issue}
            </p>
          ) : null}

          <ul className="mt-3 flex flex-col">
            {[...selected.checks]
              .sort((a, b) => severityOf(b.decision) - severityOf(a.decision))
              .map((check) => {
                const tone = toneOf(check.decision);
                const Icon =
                  severityOf(check.decision) >= 5
                    ? ShieldAlert
                    : severityOf(check.decision) >= 3
                      ? TrendingUp
                      : check.decision === "通过"
                        ? Check
                        : check.decision === "未评估"
                          ? CircleAlert
                          : Info;
                return (
                  <li
                    key={check.check_id}
                    id={`check-${selected.material_id}-${check.check_id}`}
                    className="scroll-mt-28 border-t border-line py-3.5 first:border-t-0 first:pt-0"
                  >
                    <div className="flex items-start justify-between gap-3">
                      <p className="flex items-center gap-2 text-[13px] font-semibold text-ink">
                        <Icon className="h-3.5 w-3.5 shrink-0 text-ink-subtle" strokeWidth={2} />
                        {check.name}
                      </p>
                      <StatusBadge decision={check.decision} size="md" />
                    </div>

                    <p className={`mt-1.5 text-[12.5px] leading-relaxed ${toneText(tone)}`}>
                      识别结果：{factSummary(check)}
                    </p>

                    <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-ink-muted">
                      <span className="flex items-center gap-1.5">
                        置信度
                        {typeof check.confidence === "number" ? (
                          <ConfidenceBar value={check.confidence} />
                        ) : (
                          <span className="text-ink-subtle">—</span>
                        )}
                      </span>
                      <span className="font-mono text-ink-subtle">
                        命中规则：{check.rule_ref}
                      </span>
                      <span>证据充分性：{evidenceAdequacy(check)}</span>
                    </div>

                    <p className="mt-1.5 flex items-center gap-1.5 text-[11.5px] text-ink">
                      <Upload className="h-3.5 w-3.5 text-ink-subtle" strokeWidth={2} />
                      核保建议：{adviceFor(check.decision)}
                    </p>
                  </li>
                );
              })}
          </ul>
        </div>
      ) : (
        <p className="rounded-panel bg-surface p-6 text-center text-[12.5px] text-ink-subtle shadow-xs">
          点击上方任意版块查看该材料的详细审核结论。
        </p>
      )}
    </div>
  );
}
