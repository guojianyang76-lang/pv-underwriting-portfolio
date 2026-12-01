"use client";

import { useEffect, useState } from "react";
import { CircleCheck, CircleX, Loader, X } from "lucide-react";

export interface TaskInfo {
  id: string;
  title: string;
  startedAt: number;
  status: "running" | "done" | "error";
  resultId?: string;
}

function stageOf(elapsed: number): string {
  if (elapsed < 8) return "上传与排队";
  if (elapsed < 150) return "多通道模型识别中";
  return "规则判定与报告生成";
}

function formatElapsed(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

export default function ProcessingPanel({
  tasks,
  onOpenCase,
  onRetry,
  onDismiss,
}: {
  tasks: TaskInfo[];
  onOpenCase: (id: string) => void;
  onRetry: () => void;
  onDismiss: (id: string) => void;
}) {
  const [now, setNow] = useState<number | null>(null);

  useEffect(() => {
    if (!tasks.some((task) => task.status === "running")) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [tasks]);

  if (tasks.length === 0) return null;

  return (
    <aside
      aria-label="解析任务"
      className="fixed bottom-5 right-5 z-50 flex w-[320px] max-w-[86vw] flex-col gap-2"
    >
      {tasks.map((task) => {
        const elapsed = Math.max(
          0,
          Math.floor(((now ?? task.startedAt) - task.startedAt) / 1000),
        );
        return (
          <div
            key={task.id}
            className={`overflow-hidden rounded-card border bg-white shadow-lg transition ${
              task.status === "done"
                ? "border-emerald-200/80"
                : task.status === "error"
                  ? "border-red-200/80"
                  : "border-line"
            }`}
          >
            <div className="flex items-center gap-3 px-4 py-3">
              {task.status === "running" ? (
                <Loader className="h-4 w-4 shrink-0 animate-spin text-accent" strokeWidth={2.2} />
              ) : task.status === "done" ? (
                <CircleCheck className="h-4 w-4 shrink-0 text-emerald-600" strokeWidth={2.2} />
              ) : (
                <CircleX className="h-4 w-4 shrink-0 text-red-600" strokeWidth={2.2} />
              )}

              <div className="min-w-0 flex-1">
                <p className="truncate text-[12.5px] font-medium text-ink">{task.title}</p>
                <p className="mt-0.5 text-[11px] text-ink-subtle">
                  {task.status === "running"
                    ? `${stageOf(elapsed)} · ${formatElapsed(elapsed)}`
                    : task.status === "done"
                      ? "解析完成，点击查看报告"
                      : "解析中断，请点击重试；材料本身没问题时通常是模型通道瞬时失败"}
                </p>
              </div>

              {task.status === "running" ? (
                <span className="shrink-0 font-mono text-[10.5px] tnum text-ink-subtle">
                  {formatElapsed(elapsed)}
                </span>
              ) : (
                <button
                  type="button"
                  onClick={() => {
                    if (task.status === "done" && task.resultId) {
                      onOpenCase(task.resultId);
                      onDismiss(task.id);
                    } else if (task.status === "error") {
                      onRetry();
                    }
                  }}
                  className={`shrink-0 rounded-full px-2.5 py-1 text-[11px] font-medium transition ${
                    task.status === "done"
                      ? "bg-emerald-50 text-emerald-700 hover:bg-emerald-100"
                      : "bg-red-50 text-red-700 hover:bg-red-100"
                  }`}
                >
                  {task.status === "done" ? "查看" : "重试"}
                </button>
              )}

              <button
                type="button"
                onClick={() => onDismiss(task.id)}
                aria-label="关闭解析提示"
                className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-ink-subtle transition hover:bg-surface-sunken hover:text-ink"
              >
                <X className="h-3.5 w-3.5" strokeWidth={2.2} />
              </button>
            </div>

            {task.status === "running" ? (
              <div className="h-1 w-full overflow-hidden rounded-full bg-surface-sunken">
                <div
                  className="h-full bg-accent transition-all duration-1000"
                  style={{
                    width: `${Math.min(96, 6 + (elapsed / 165) * 90).toFixed(1)}%`,
                  }}
                />
              </div>
            ) : null}
          </div>
        );
      })}
    </aside>
  );
}
