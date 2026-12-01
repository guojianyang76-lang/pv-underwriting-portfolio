import { useState } from "react";
import { ArrowRight, ChevronDown, Crosshair, FileSearch, Gauge } from "lucide-react";

import type { PhotoInfo, RiskPoint } from "@/lib/report-types";
import { baseName, marksByFile } from "@/lib/photo-utils";
import { humanizeQuote } from "@/lib/quote-text";
import { toneOf, toneRule, toneText } from "@/lib/decision-tone";
import StatusBadge from "./StatusBadge";

const CATEGORIES = ["全部", "环境", "组件", "屋顶结构", "电气", "消防", "其他"] as const;

function categoryOf(point: RiskPoint): string {
  const id = point.check_id;
  if (["M1-1", "M2-1", "M2-2"].includes(id)) return "环境";
  if (["M1-2", "M1-5", "M7-1", "M7-2"].includes(id)) return "组件";
  if (id.startsWith("M3") || ["M2-3", "M2-4"].includes(id)) return "屋顶结构";
  if (id.startsWith("M6") || id === "M7-4") return "电气";
  if (id === "M1-3" || id.startsWith("M4")) return "消防";
  return "其他";
}

export default function RiskPointTable({
  points,
  photoInfo,
}: {
  points: RiskPoint[];
  photoInfo?: PhotoInfo;
}) {
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [category, setCategory] = useState<string>("全部");
  const grouped = marksByFile(photoInfo?.marks);

  const categoryCounts = new Map<string, number>();
  for (const point of points) {
    const key = categoryOf(point);
    categoryCounts.set(key, (categoryCounts.get(key) ?? 0) + 1);
  }
  const visible = category === "全部"
    ? points
    : points.filter((point) => categoryOf(point) === category);

  if (points.length === 0) {
    return (
      <div className="rounded-panel bg-surface p-5 shadow-xs">
        <p className="text-[12.5px] leading-relaxed text-ink-muted">
          未发现风险点，可按标准条款承保。
        </p>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap gap-1.5">
        {CATEGORIES.map((item) => {
          const count =
            item === "全部" ? points.length : categoryCounts.get(item) ?? 0;
          if (item !== "全部" && count === 0) return null;
          const active = category === item;
          return (
            <button
              key={item}
              type="button"
              onClick={() => setCategory(item)}
              className={`rounded-full px-2.5 py-1 text-[11px] font-medium transition ${
                active
                  ? "bg-navy text-white"
                  : "bg-surface-sunken text-ink-muted hover:bg-surface-muted hover:text-ink"
              }`}
            >
              {item}
              <span className={`ml-1 font-mono ${active ? "text-white/70" : "text-ink-subtle"}`}>
                {count}
              </span>
            </button>
          );
        })}
      </div>

      <ul className="flex flex-col gap-2.5">
      {visible.map((point) => {
        const evidence = point.evidence ?? {};
        const quote =
          typeof evidence.quote === "string" ? humanizeQuote(evidence.quote) : "";
        const location =
          typeof evidence.location === "string" ? evidence.location : "";
        const file = typeof evidence.file === "string" ? evidence.file : "";
        const where = [file, location].filter(Boolean).join(" · ");
        const tone = toneOf(point.decision_label ?? point.decision);
        const key = `${point.material_id}-${point.check_id}`;
        const open = expandedId === key;
        const fileMarks = (grouped[baseName(file)] ?? []).filter(
          (mark) => mark.content,
        );

        return (
          <li
            key={key}
            className="group relative overflow-hidden rounded-card bg-surface p-4 shadow-xs transition duration-300 ease-out hover:shadow-sm"
          >
            <span
              className={`absolute bottom-4 left-0 top-4 w-[3px] rounded-full ${toneRule(tone)}`}
            />
            <div className="pl-2">
              <button
                type="button"
                onClick={() => setExpandedId(open ? null : key)}
                aria-expanded={open}
                className="w-full text-left"
              >
                <div className="flex items-start justify-between gap-3">
                  <span className="text-[13px] font-medium text-ink">
                    {point.check}
                  </span>
                  <span className="flex items-center gap-2">
                    <StatusBadge decision={point.decision_label ?? point.decision} />
                    <ChevronDown
                      className={`h-3.5 w-3.5 text-ink-subtle transition-transform ${
                        open ? "rotate-180" : ""
                      }`}
                      strokeWidth={2}
                    />
                  </span>
                </div>
                <p className="mt-1.5 flex items-center gap-1.5 text-[11.5px] text-ink-subtle">
                  <span className={`font-medium ${toneText(tone)}`}>
                    {point.material}
                  </span>
                  <ArrowRight className="h-3 w-3 opacity-50" strokeWidth={2} />
                  <span className="font-mono">{point.rule_ref}</span>
                </p>
                {where || quote ? (
                  <p className="mt-2.5 rounded-[12px] bg-surface-sunken px-3 py-2 text-[11.5px] leading-relaxed text-ink-muted">
                    {where ? (
                      <span className="font-medium text-ink">{where}</span>
                    ) : null}
                    {where && quote ? "：" : ""}
                    {quote}
                  </p>
                ) : null}
              </button>

              {open ? (
                <div className="mt-3 flex flex-col gap-2 border-t border-line pt-3">
                  <p className="flex items-center gap-1.5 text-[11px] font-medium text-ink-subtle">
                    <FileSearch className="h-3.5 w-3.5" strokeWidth={2} />
                    证据链 · 规则条款
                  </p>
                  <p className="text-[11.5px] leading-relaxed text-ink-muted">
                    {point.report}
                  </p>

                  <p className="flex items-center gap-1.5 text-[11px] font-medium text-ink-subtle">
                    <Crosshair className="h-3.5 w-3.5" strokeWidth={2} />
                    照片定位
                  </p>
                  <p className="font-mono text-[10.5px] text-ink-muted">
                    {file} · {location || "未定位"}
                  </p>

                  <p className="flex items-center gap-1.5 text-[11px] font-medium text-ink-subtle">
                    <Gauge className="h-3.5 w-3.5" strokeWidth={2} />
                    模型识别来源（双通道交叉验证）
                  </p>
                  {fileMarks.length > 0 ? (
                    <ul className="flex flex-col gap-1">
                      {fileMarks.slice(0, 8).map((mark, index) => (
                        <li
                          key={`${mark.file}-${index}`}
                          className="flex items-center gap-2 rounded-[10px] bg-surface-sunken px-2.5 py-1.5 text-[10.5px] text-ink-muted"
                        >
                          <span className="shrink-0 font-mono text-accent">
                            {mark.provider ?? "模型"}
                          </span>
                          <span className="shrink-0 rounded-full bg-white px-1.5 py-[1px] text-[9px] text-ink-subtle">
                            {mark.meaning}
                          </span>
                          <span className="min-w-0 flex-1 truncate">
                            {mark.content}
                          </span>
                          {typeof mark.confidence === "number" ? (
                            <span className="shrink-0 font-mono tnum text-ink-subtle">
                              {mark.confidence.toFixed(2)}
                            </span>
                          ) : null}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-[11px] text-ink-subtle">
                      该结论的证据为规则文本/设备清单，无照片标注。
                    </p>
                  )}
                </div>
              ) : null}
            </div>
          </li>
        );
      })}
      </ul>
    </div>
  );
}
