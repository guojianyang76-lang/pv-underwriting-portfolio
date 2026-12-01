"use client";

import { useEffect, useState } from "react";
import { ScrollText } from "lucide-react";

import type { Report } from "@/lib/report-types";
import { loadVerdicts } from "@/lib/review-checklist";
import { loadReview, type ReviewRecord } from "@/lib/review-store";
import SectionLabel from "./SectionLabel";

export default function AuditTrail({ report }: { report: Report }) {
  const pipeline = report.pipeline ?? {};
  const [review, setReview] = useState<ReviewRecord | null>(null);
  const [verdicts, setVerdicts] = useState<Record<string, string>>({});

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setReview(loadReview(report.case_id));
      setVerdicts(loadVerdicts(report.case_id));
    }, 0);
    return () => window.clearTimeout(timer);
  }, [report.case_id]);

  const confirmed = Object.values(verdicts).filter((v) => v === "确认").length;
  const rejected = Object.values(verdicts).filter((v) => v === "驳回").length;
  const providers = pipeline.providers ?? [];
  const digest = report.conclusion;

  return (
    <section className="flex flex-col gap-4">
      <SectionLabel
        title="审核记录与规则追溯"
        labelEn="AUDIT TRAIL"
        icon={ScrollText}
        hint="规则版本、识别模型与人工审核留痕，便于复核与审计"
      />

      <div className="rounded-panel bg-surface p-5 shadow-xs">
        <dl className="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2">
          <div>
            <dt className="text-[10px] font-medium uppercase tracking-[0.12em] text-ink-subtle">
              规则版本
            </dt>
            <dd className="mt-1 font-mono text-[11.5px] text-ink">
              rules.v0.yaml · v{pipeline.rules_version || "—"}
            </dd>
          </div>
          <div>
            <dt className="text-[10px] font-medium uppercase tracking-[0.12em] text-ink-subtle">
              识别档位与模型
            </dt>
            <dd className="mt-1 text-[11.5px] text-ink">
              {pipeline.tier || "—"} 档
              {providers.length > 0 ? (
                <span className="text-ink-muted">
                  {" "}
                  · {providers.join(" / ")}
                </span>
              ) : (
                <span className="text-ink-subtle">（无照片识别记录）</span>
              )}
            </dd>
          </div>
          <div>
            <dt className="text-[10px] font-medium uppercase tracking-[0.12em] text-ink-subtle">
              报告版本
            </dt>
            <dd className="mt-1 font-mono text-[11.5px] text-ink">
              {digest
                ? `${digest.version} · 生成 ${digest.generated_at}`
                : `规则 v${pipeline.rules_version || "—"} · 阶段${pipeline.phase ?? 1}`}
            </dd>
          </div>
          <div>
            <dt className="text-[10px] font-medium uppercase tracking-[0.12em] text-ink-subtle">
              单套耗时
            </dt>
            <dd className="mt-1 font-mono text-[11.5px] tnum text-ink">
              {pipeline.elapsed_seconds ?? "—"} 秒
            </dd>
          </div>
        </dl>

        <div className="mt-4 border-t border-line pt-3">
          <p className="text-[10px] font-medium uppercase tracking-[0.12em] text-ink-subtle">
            人工审核留痕
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-x-5 gap-y-1.5 text-[12px] text-ink-muted">
            <span>
              AI 初步意见：
              <span className="font-medium text-ink">{report.decision}</span>
            </span>
            <span>
              审核后结论：
              <span className="font-medium text-ink">
                {review?.decision ?? "待审核"}
              </span>
            </span>
            {review?.reviewer ? <span>审核人：{review.reviewer}</span> : null}
            {review?.submittedAt ? (
              <span className="font-mono text-[11px]">{review.submittedAt}</span>
            ) : null}
          </div>
          {review?.comment ? (
            <p className="mt-2 text-[12px] leading-relaxed text-ink-muted">
              修改原因：{review.comment}
            </p>
          ) : null}
          {confirmed > 0 || rejected > 0 ? (
            <p className="mt-2 text-[11.5px] text-ink-subtle">
              复核清单：确认 {confirmed} 项 · 驳回 {rejected} 项
            </p>
          ) : null}
        </div>

        <p className="mt-3 text-[10.5px] leading-relaxed text-ink-subtle">
          同一输入 + 同一规则版本可复现出相同结论；人工审核意见只记录于本机浏览器，
          不上传、不改变规则引擎判定。
        </p>
      </div>
    </section>
  );
}
