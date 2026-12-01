"use client";

import { useState } from "react";
import { BarChart3, Pencil, Plus, Trash2 } from "lucide-react";

import type { CaseIndexItem } from "@/lib/report-types";
import { buildCaseLabels } from "@/lib/case-label";
import { STATUS_ORDER, type CaseStatus } from "@/lib/case-status";
import { toneOf, toneRule } from "@/lib/decision-tone";
import StatusBadge from "./StatusBadge";

interface CaseSidebarProps {
  cases: CaseIndexItem[];
  activeId: string;
  onSelect: (id: string) => void;
  onNewCase: () => void;
  onDataAssets: () => void;
  showNewCase?: boolean;
  renames?: Record<string, string>;
  onRename?: (id: string, name: string) => void;
  onDelete?: (id: string) => void;
  highlightId?: string | null;
  statuses?: Record<string, CaseStatus>;
}

const STATUS_STYLE: Record<CaseStatus, string> = {
  待人工复核: "bg-red-50 text-red-700 ring-red-200/70",
  待补材: "bg-amber-50 text-amber-800 ring-amber-200/70",
  待审核: "bg-sky-50 text-sky-800 ring-sky-200/70",
  已完成: "bg-emerald-50 text-emerald-800 ring-emerald-200/70",
};

export default function CaseSidebar({
  cases,
  activeId,
  onSelect,
  onNewCase,
  onDataAssets,
  showNewCase = true,
  renames = {},
  onRename,
  onDelete,
  highlightId = null,
  statuses = {},
}: CaseSidebarProps) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<string | null>(null);
  const [filter, setFilter] = useState<"全部" | CaseStatus>("全部");
  const labels = buildCaseLabels(cases, renames);

  const counts = new Map<CaseStatus, number>();
  for (const item of cases) {
    const status = statuses[item.id] ?? "待审核";
    counts.set(status, (counts.get(status) ?? 0) + 1);
  }
  const pending = cases.length - (counts.get("已完成") ?? 0);
  const visible =
    filter === "全部"
      ? cases
      : cases.filter((item) => (statuses[item.id] ?? "待审核") === filter);

  const commitRename = (id: string) => {
    const next = draft.trim();
    if (next) onRename?.(id, next);
    setEditingId(null);
  };

  return (
    <div className="flex h-full flex-col">
      <div className="px-6 pb-6 pt-7">
        <div className="flex items-center gap-3">
          <span className="flex h-10 w-10 items-center justify-center rounded-[12px] bg-gradient-to-br from-[#0b2545] to-[#173d68] text-[15px] font-semibold text-white shadow-sm">
            核
          </span>
          <div className="min-w-0">
            <p className="truncate text-[14px] font-semibold tracking-tight text-ink">
              光伏财产险核保工作台
            </p>
            <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-ink-subtle">
              OPEN-AI-01
            </p>
          </div>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-4 pb-4">
        {showNewCase ? (
          <button
            type="button"
            onClick={onNewCase}
            className="mb-3 flex w-full items-center justify-center gap-2 rounded-[12px] bg-navy px-3 py-2.5 text-[12.5px] font-medium text-white shadow-sm transition hover:bg-navy-hover"
          >
            <Plus className="h-4 w-4" strokeWidth={2.2} />
            新建核保
          </button>
        ) : (
          <p className="mb-3 rounded-[12px] bg-navy-soft px-3 py-2.5 text-[11px] leading-relaxed text-ink-muted">
            线上演示版：展示预置案件。材料上传与识别需在本地运行。
          </p>
        )}
        <button
          type="button"
          onClick={onDataAssets}
          className="mb-3 flex w-full items-center justify-center gap-2 rounded-[12px] border border-line bg-surface px-3 py-2.5 text-[12.5px] font-medium text-ink transition hover:bg-surface-muted"
        >
          <BarChart3 className="h-4 w-4" strokeWidth={2.2} />
          数据资产看板
        </button>

        <div className="mb-2.5 flex items-center justify-between px-2">
          <div className="flex items-center gap-1.5">
            <p className="text-[11px] font-medium tracking-wide text-ink-subtle">
              案件总览
            </p>
            <span className="rounded-full bg-surface-sunken px-1.5 py-[1px] text-[9px] text-ink-subtle">
              最新在上
            </span>
          </div>
          {pending > 0 ? (
            <span className="flex h-4 min-w-4 items-center justify-center rounded-full bg-red-500 px-1 text-[9.5px] font-semibold leading-none text-white">
              {pending}
            </span>
          ) : null}
        </div>

        <div className="mb-3 flex flex-wrap gap-1.5 px-2">
          {(["全部", ...STATUS_ORDER] as const).map((item) => {
            const count =
              item === "全部"
                ? cases.length
                : (counts.get(item as CaseStatus) ?? 0);
            const active = filter === item;
            return (
              <button
                key={item}
                type="button"
                onClick={() => setFilter(item)}
                className={`rounded-full px-2 py-1 text-[10.5px] font-medium transition ${
                  active
                    ? "bg-navy text-white"
                    : "bg-surface-sunken text-ink-muted hover:bg-surface-muted hover:text-ink"
                }`}
              >
                {item}
                <span
                  className={`ml-1 font-mono ${
                    active ? "text-white/70" : "text-ink-subtle"
                  }`}
                >
                  {count}
                </span>
              </button>
            );
          })}
        </div>

        <ul className="flex flex-col gap-1.5">
          {visible.map((item) => {
            const active = item.id === activeId;
            const tone = toneOf(item.decision);
            const label = labels.get(item.id) ?? item.label;
            const highlighted = item.id === highlightId;
            const status = statuses[item.id] ?? "待审核";
            return (
              <li key={item.id}>
                <button
                  type="button"
                  onClick={() => onSelect(item.id)}
                  className={`group relative w-full overflow-hidden rounded-[14px] px-3.5 py-3 text-left transition duration-300 ease-out ${
                    active
                      ? "bg-white shadow-sm"
                      : "hover:bg-white/70"
                  } ${highlighted ? "case-pulse" : ""}`}
                >
                  {active ? (
                    <span
                      className={`absolute bottom-3 left-0 top-3 w-[3px] rounded-full ${toneRule(tone)}`}
                    />
                  ) : null}
                  <div className="flex items-center justify-between gap-2 pl-1.5">
                    {editingId === item.id ? (
                      <input
                        value={draft}
                        autoFocus
                        onChange={(event) => setDraft(event.target.value)}
                        onKeyDown={(event) => {
                          if (event.key === "Enter") commitRename(item.id);
                          if (event.key === "Escape") setEditingId(null);
                        }}
                        onBlur={() => commitRename(item.id)}
                        onClick={(event) => event.stopPropagation()}
                        className="min-w-0 flex-1 rounded-[8px] border border-accent/50 bg-surface px-2 py-1 text-[13px] font-medium text-ink outline-none"
                      />
                    ) : (
                      <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-ink">
                        {label}
                      </span>
                    )}
                    <span className="flex shrink-0 items-center gap-1.5">
                      <span
                        role="button"
                        tabIndex={0}
                        aria-label={`重命名 ${label}`}
                        onClick={(event) => {
                          event.stopPropagation();
                          setDraft(label);
                          setEditingId(item.id);
                        }}
                        onKeyDown={(event) => {
                          if (event.key === "Enter") {
                            event.stopPropagation();
                            setDraft(label);
                            setEditingId(item.id);
                          }
                        }}
                        className="flex h-6 w-6 items-center justify-center rounded-full text-ink-subtle opacity-55 transition hover:bg-surface-sunken hover:text-ink group-hover:opacity-100"
                      >
                        <Pencil className="h-3 w-3" strokeWidth={2} />
                      </span>
                      <span
                        role="button"
                        tabIndex={0}
                        aria-label={`删除 ${label}`}
                        onClick={(event) => {
                          event.stopPropagation();
                          setDeleteTarget(item.id);
                        }}
                        onKeyDown={(event) => {
                          if (event.key === "Enter") {
                            event.stopPropagation();
                            setDeleteTarget(item.id);
                          }
                        }}
                        className="flex h-6 w-6 items-center justify-center rounded-full text-ink-subtle opacity-55 transition hover:bg-red-50 hover:text-red-600 group-hover:opacity-100"
                      >
                        <Trash2 className="h-3 w-3" strokeWidth={2} />
                      </span>
                      <StatusBadge decision={item.decision} />
                    </span>
                  </div>
                  <p className="mt-1.5 truncate pl-1.5 text-[11.5px] text-ink-muted">
                    {item.insured_name || "—"}
                  </p>
                  <p className="mt-1 pl-1.5 font-mono text-[10px] tnum text-ink-subtle">
                    材料 {item.materials} · 检查 {item.checks} · 风险点{" "}
                    {item.risk_points}
                  </p>
                  <span
                    className={`mt-1.5 inline-flex rounded-full px-1.5 py-[1px] text-[9px] font-medium ring-1 ring-inset ${STATUS_STYLE[status]}`}
                  >
                    {status}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      </div>

      {deleteTarget ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 px-4 backdrop-blur-sm"
          onClick={() => setDeleteTarget(null)}
        >
          <div
            className="w-full max-w-sm rounded-panel bg-surface p-6 shadow-lg"
            onClick={(event) => event.stopPropagation()}
          >
            <h3 className="text-[15px] font-semibold tracking-tight text-ink">
              删除核保项目
            </h3>
            <p className="mt-2 text-[12.5px] leading-relaxed text-ink-muted">
              确定要完全删除「{labels.get(deleteTarget) ?? deleteTarget}」吗？
              本地上传的项目会一并删除其材料文件，删除后不可恢复。
            </p>
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setDeleteTarget(null)}
                className="rounded-full bg-surface-sunken px-4 py-2 text-[12px] font-medium text-ink transition hover:bg-surface-muted"
              >
                取消
              </button>
              <button
                type="button"
                onClick={() => {
                  onDelete?.(deleteTarget);
                  setDeleteTarget(null);
                }}
                className="rounded-full bg-red-600 px-4 py-2 text-[12px] font-medium text-white transition hover:bg-red-700"
              >
                确认删除
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
