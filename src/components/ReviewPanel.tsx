"use client";

import { useEffect, useRef, useState } from "react";
import {
  Ban,
  Check,
  ClipboardCheck,
  FilePlus2,
  PanelRightOpen,
  PencilLine,
  ShieldCheck,
  UserRoundSearch,
  X,
} from "lucide-react";

import type { Report } from "@/lib/report-types";
import { loadReview, saveReview, type ReviewRecord } from "@/lib/review-store";
import ReviewChecklist from "./ReviewChecklist";
import SectionLabel from "./SectionLabel";
import StatusBadge from "./StatusBadge";

const ACTIONS = [
  { key: "同意承保", icon: ShieldCheck },
  { key: "拒保", icon: Ban },
  { key: "补材后重审", icon: FilePlus2 },
  { key: "转人工复核", icon: UserRoundSearch },
] as const;

export default function ReviewPanel({ report }: { report: Report }) {
  const [record, setRecord] = useState<ReviewRecord | null>(null);
  const [decision, setDecision] = useState("");
  const [comment, setComment] = useState("");
  const [reviewer, setReviewer] = useState("");
  const [editing, setEditing] = useState(false);
  const [open, setOpen] = useState(false);
  const hoveringRef = useRef(false);
  const closeTimerRef = useRef<number | null>(null);
  const panelRef = useRef<HTMLDivElement>(null);

  // 本地留痕在服务端渲染时不存在，首帧之后加载，避免水合不一致
  useEffect(() => {
    const timer = window.setTimeout(() => {
      const stored = loadReview(report.case_id);
      if (!stored) return;
      setRecord(stored);
      setDecision(stored.decision);
      setComment(stored.comment);
      setReviewer(stored.reviewer);
    }, 0);
    return () => window.clearTimeout(timer);
  }, [report.case_id]);

  useEffect(
    () => () => {
      if (closeTimerRef.current !== null) {
        window.clearTimeout(closeTimerRef.current);
      }
    },
    [],
  );

  const cancelClose = () => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  };

  const scheduleClose = (delay: number) => {
    cancelClose();
    closeTimerRef.current = window.setTimeout(() => {
      // 焦点还在面板里（正在填意见）时不收回，否则打字打到一半面板就没了
      if (panelRef.current?.contains(document.activeElement)) return;
      setOpen(false);
    }, delay);
  };

  const openPanel = () => {
    cancelClose();
    setOpen(true);
  };

  const submit = () => {
    if (!decision) return;
    const next: ReviewRecord = {
      decision,
      comment: comment.trim(),
      reviewer: reviewer.trim(),
      submittedAt: new Date().toLocaleString("zh-CN", { hour12: false }),
    };
    saveReview(report.case_id, next);
    setRecord(next);
    setEditing(false);

    // 核保人推翻了 AI 初步意见时，把这次纠正沉淀进反馈库，供下一次材料输入套用。
    if (decision !== report.decision) {
      const caseName =
        (report.applicant as { insured_name?: string } | undefined)?.insured_name ??
        report.case_id;
      const hardRisk = /拒保|预警|加费|附加条件|拦截|不承保/;
      const riskPointIds = [
        ...(report.overall.environment_rejects ?? []),
        ...(report.overall.other_rejects ?? []),
        ...(report.overall.risk_points ?? []),
      ]
        .filter((point) => hardRisk.test(point.decision_label ?? point.decision))
        .map((point) => point.check_id);
      void fetch("/api/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          case: caseName,
          category: "人工复核纠正",
          ai_decision: report.decision,
          human_decision: decision,
          risk_points: riskPointIds,
          note: `AI「${report.decision}」→ 核保人「${decision}」${
            comment.trim() ? `：${comment.trim()}` : ""
          }`,
        }),
      }).catch(() => {
        // 记录失败不阻塞审核流程
      });
    }
  };

  const form = (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between gap-3">
        <p className="text-[11.5px] text-ink-subtle">平台综合建议</p>
        <StatusBadge decision={report.decision} />
      </div>

      {record && !editing ? (
        <div className="rounded-card bg-surface-sunken/70 p-4">
          <div className="flex items-center justify-between gap-2">
            <p className="text-[11.5px] text-ink-subtle">本次审核结果</p>
            <button
              type="button"
              onClick={() => setEditing(true)}
              className="inline-flex items-center gap-1 rounded-full px-2 py-1 text-[11px] font-medium text-accent transition hover:bg-accent-soft"
            >
              <PencilLine className="h-3 w-3" strokeWidth={2} />
              修改
            </button>
          </div>
          <div className="mt-2.5">
            <StatusBadge decision={record.decision} size="md" />
          </div>
          <dl className="mt-3 flex flex-col gap-1 text-[11.5px] leading-relaxed text-ink-muted">
            {record.reviewer ? (
              <div className="flex gap-2">
                <dt className="shrink-0 text-ink-subtle">核保人</dt>
                <dd>{record.reviewer}</dd>
              </div>
            ) : null}
            <div className="flex gap-2">
              <dt className="shrink-0 text-ink-subtle">提交时间</dt>
              <dd className="tnum">{record.submittedAt}</dd>
            </div>
          </dl>
          {record.comment ? (
            <p className="mt-2.5 border-t border-line pt-2.5 text-[12px] leading-relaxed text-ink">
              {record.comment}
            </p>
          ) : null}
        </div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-2">
            {ACTIONS.map(({ key, icon: Icon }) => {
              const selected = decision === key;
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => setDecision(key)}
                  aria-pressed={selected}
                  className={`inline-flex items-center justify-center gap-1.5 rounded-card px-3 py-2.5 text-[12px] font-medium transition ${
                    selected
                      ? "bg-navy text-white shadow-sm"
                      : "bg-surface-sunken text-ink-muted hover:bg-surface-muted hover:text-ink"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" strokeWidth={2} />
                  {key}
                </button>
              );
            })}
          </div>

          <label className="block">
            <span className="text-[11px] text-ink-subtle">核保人（选填）</span>
            <input
              value={reviewer}
              onChange={(event) => setReviewer(event.target.value)}
              placeholder="姓名或工号"
              className="mt-1.5 w-full rounded-card border border-line bg-surface px-3 py-2 text-[12.5px] text-ink outline-none transition placeholder:text-ink-subtle focus:border-accent/60"
            />
          </label>

          <label className="block">
            <span className="text-[11px] text-ink-subtle">审核意见（选填）</span>
            <textarea
              value={comment}
              onChange={(event) => setComment(event.target.value)}
              rows={3}
              placeholder="记录核保判断、补充依据或需要跟进的事项"
              className="mt-1.5 w-full resize-y rounded-card border border-line bg-surface px-3 py-2 text-[12.5px] leading-relaxed text-ink outline-none transition placeholder:text-ink-subtle focus:border-accent/60"
            />
          </label>

          <button
            type="button"
            onClick={submit}
            disabled={!decision}
            className="inline-flex w-full items-center justify-center gap-1.5 rounded-full bg-navy px-4 py-2.5 text-[12.5px] font-medium text-white transition hover:bg-navy-hover disabled:cursor-not-allowed disabled:bg-line-strong disabled:text-ink-subtle"
          >
            <Check className="h-3.5 w-3.5" strokeWidth={2.4} />
            提交审核意见
          </button>
        </>
      )}
    </div>
  );

  return (
    <div
      ref={panelRef}
      onMouseEnter={() => {
        hoveringRef.current = true;
        cancelClose();
      }}
      onMouseLeave={() => {
        hoveringRef.current = false;
        if (!panelRef.current?.contains(document.activeElement)) {
          scheduleClose(650);
        }
      }}
      onBlur={() => {
        if (!hoveringRef.current) scheduleClose(400);
      }}
      className="fixed right-0 top-1/2 z-40 -translate-y-1/2"
    >
      {open ? (
        <section
          role="dialog"
          aria-label="核保人审核区"
          className="flex w-[340px] max-w-[86vw] flex-col rounded-l-panel border border-r-0 border-line bg-surface shadow-lg"
        >
          <header className="flex items-center justify-between gap-3 border-b border-line px-5 py-3.5">
            <SectionLabel
              title="核保人审核区"
              labelEn="UNDERWRITER REVIEW"
              icon={ClipboardCheck}
            />
            <button
              type="button"
              onClick={() => setOpen(false)}
              aria-label="收起核保人审核区"
              className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-ink-subtle transition hover:bg-surface-sunken hover:text-ink"
            >
              <X className="h-4 w-4" strokeWidth={2.2} />
            </button>
          </header>
          <p className="border-b border-line px-5 py-2 text-[10.5px] text-ink-subtle">
            对平台建议进行人工复核，审核结果留存在本机浏览器；鼠标移开自动收起
          </p>
          <div className="max-h-[58vh] overflow-y-auto p-5">
            <div className="mb-4 border-b border-line pb-4">
              <ReviewChecklist report={report} />
            </div>
            {form}
          </div>
        </section>
      ) : (
        <button
          type="button"
          onClick={openPanel}
          aria-label="展开核保人审核区"
          title="核保人审核区"
          className="relative flex flex-col items-center gap-2 rounded-l-card bg-navy px-2.5 py-4 text-white shadow-lg transition hover:bg-navy-hover"
        >
          <PanelRightOpen className="h-4 w-4" strokeWidth={2} />
          <span className="text-[12px] font-medium [writing-mode:vertical-rl]">
            核保人审核区
          </span>
          {record ? (
            <span className="absolute right-1 top-1 h-2 w-2 rounded-full bg-emerald-400 ring-2 ring-navy" />
          ) : null}
        </button>
      )}
    </div>
  );
}
