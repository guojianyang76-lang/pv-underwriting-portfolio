"use client";

import { useState } from "react";
import { FileDown, Loader } from "lucide-react";

import { loadVerdicts } from "@/lib/review-checklist";
import { loadReview } from "@/lib/review-store";

/**
 * 导出 PDF 版核保报告。
 *
 * 网页是给核保人交互核对的，PDF 是给核保人**按顺序读完并归档**的，
 * 两者数据同源（都由 scripts/build_pdf_report.py 从同一份 report.json 渲染）。
 */
export default function PdfDownloadButton({
  id,
  source,
  caseId,
}: {
  id: string;
  source?: string;
  caseId?: string;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const download = async () => {
    setBusy(true);
    setError("");
    try {
      const review = loadReview(caseId ?? "");
      const verdicts = loadVerdicts(caseId ?? "");
      const response = await fetch("/api/report-pdf", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id, source, caseId, review, verdicts }),
      });
      if (!response.ok) {
        const data = (await response.json().catch(() => ({}))) as { error?: string };
        throw new Error(data.error ?? "PDF 生成失败");
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${(caseId || "核保报告").replace(/[\\/:*?"<>|]/g, "_")}.pdf`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (downloadError) {
      setError(downloadError instanceof Error ? downloadError.message : "PDF 生成失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <span className="flex items-center gap-2">
      {error ? (
        <span className="max-w-[240px] text-[11px] leading-tight text-red-600">{error}</span>
      ) : null}
      <button
        type="button"
        onClick={download}
        disabled={busy}
        title="生成并下载 PDF 版核保报告"
        className={`inline-flex items-center gap-1.5 rounded-full px-3.5 py-2 text-[12px] font-medium transition ${
          busy
            ? "cursor-wait bg-line text-ink-subtle"
            : "bg-surface text-ink shadow-xs ring-1 ring-inset ring-line-strong hover:bg-surface-muted"
        }`}
      >
        {busy ? (
          <Loader className="h-3.5 w-3.5 animate-spin" strokeWidth={2.2} />
        ) : (
          <FileDown className="h-3.5 w-3.5" strokeWidth={2.2} />
        )}
        {busy ? "正在生成…" : "下载 PDF 报告"}
      </button>
    </span>
  );
}
