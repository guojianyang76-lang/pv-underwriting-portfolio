"use client";

import { useMemo, useState } from "react";
import { FilePlus2, Loader, X } from "lucide-react";

import type { MaterialCatalogItem } from "@/lib/material-types";
import type { Report } from "@/lib/report-types";

interface ApplicantField {
  key: keyof Report["applicant"];
  label: string;
  type: "text" | "date";
  placeholder?: string;
}

const APPLICANT_FIELDS: ApplicantField[] = [
  {
    key: "insured_name",
    label: "投保人 / 被保人",
    type: "text",
    placeholder: "例如：苏州晨光精密制造有限公司",
  },
  {
    key: "insured_address",
    label: "被保险地址",
    type: "text",
    placeholder: "例如：江苏省苏州市吴中区木渎镇金枫路 128 号",
  },
  { key: "province", label: "安装省份", type: "text", placeholder: "江苏省" },
  { key: "city", label: "安装城市", type: "text", placeholder: "苏州市" },
  {
    key: "industry",
    label: "企业行业 / 类型",
    type: "text",
    placeholder: "例如：金属制品加工、塑料制品",
  },
  {
    key: "capacity_kw",
    label: "装机容量",
    type: "text",
    placeholder: "例如：1.2MW 或 1200kW",
  },
  {
    key: "insured_amount_wan",
    label: "保额（万元）",
    type: "text",
    placeholder: "例如：360",
  },
  { key: "grid_date", label: "并网时间", type: "date" },
  {
    key: "installer",
    label: "安装商",
    type: "text",
    placeholder: "例如：某某新能源工程有限公司",
  },
  {
    key: "operator",
    label: "运维商",
    type: "text",
    placeholder: "例如：某某运维服务有限公司",
  },
  {
    key: "claim_history",
    label: "近 5 年出险情况",
    type: "text",
    placeholder: "例如：无出险；或：2024 年因大风导致组件损坏，赔付 1.8 万元",
  },
];

export default function SupplementUpload({
  source,
  materials,
  report,
  onDone,
  onClose,
}: {
  source: string;
  materials: MaterialCatalogItem[];
  report: Report;
  onDone: (report: Report) => void;
  onClose: () => void;
}) {
  const [material, setMaterial] = useState("M5");
  const [files, setFiles] = useState<File[]>([]);
  const [applicantPatch, setApplicantPatch] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const missingFields = useMemo(() => {
    const applicant = report.applicant ?? {};
    return APPLICANT_FIELDS.filter(
      (field) => !(applicant[field.key] ?? "").trim(),
    );
  }, [report]);

  const patchHasValue = Object.values(applicantPatch).some((value) =>
    value.trim(),
  );

  const addFiles = (incoming: FileList | null) => {
    if (!incoming || incoming.length === 0) return;
    const list = Array.from(incoming);
    setFiles((prev) => [...prev, ...list]);
  };

  const setPatch = (key: string) => (value: string) =>
    setApplicantPatch((prev) => ({ ...prev, [key]: value }));

  const submit = async () => {
    if (files.length === 0 && !patchHasValue) return;
    setBusy(true);
    setError("");
    const form = new FormData();
    form.append("source", source);
    form.append("material", material);
    form.append("applicant", JSON.stringify(applicantPatch));
    for (const file of files) form.append("files", file);
    try {
      const response = await fetch("/api/underwrite/supplement", {
        method: "POST",
        body: form,
      });
      const data = (await response.json()) as Report & { error?: string };
      if (!response.ok || data.error) {
        throw new Error(data.error ?? "补传失败");
      }
      onDone(data);
    } catch (submitError) {
      const message = submitError instanceof Error ? submitError.message : "";
      const isNetworkError = /fetch|network|failed to fetch|load failed|拒绝连接|ECONNREFUSED/i.test(
        message,
      );
      setError(
        isNetworkError
          ? "连不上后端服务，请确认系统已启动（浏览器能打开 http://localhost:3000）后再试。"
          : message || "补传失败",
      );
      setBusy(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink/30 px-4 backdrop-blur-sm"
      onClick={busy ? undefined : onClose}
    >
      <section
        role="dialog"
        aria-label="补充材料与投保信息"
        className="max-h-[88vh] w-full max-w-xl overflow-y-auto rounded-panel bg-surface p-6 shadow-lg"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-center justify-between gap-3">
          <h2 className="text-[15px] font-semibold tracking-tight text-ink">
            补充材料 / 投保信息
          </h2>
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            aria-label="关闭"
            className="flex h-7 w-7 items-center justify-center rounded-full text-ink-subtle transition hover:bg-surface-sunken hover:text-ink"
          >
            <X className="h-4 w-4" strokeWidth={2.2} />
          </button>
        </div>

        <div className="mt-4">
          <span className="text-[11px] text-ink-subtle">
            材料类型（仅在上传文件时使用）
          </span>
          <div className="mt-1.5 grid grid-cols-2 gap-1.5">
            {materials.map((item) => {
              const active = material === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setMaterial(item.id)}
                  disabled={busy}
                  className={`rounded-card border px-2.5 py-2 text-left text-[12px] transition ${
                    active
                      ? "border-accent bg-accent-soft text-accent"
                      : "border-line bg-surface text-ink-muted hover:bg-surface-muted"
                  }`}
                >
                  <span className="font-mono text-[10.5px]">{item.id}</span>
                  <span className="ml-1 font-medium">{item.name}</span>
                </button>
              );
            })}
          </div>
        </div>

        <div className="mt-3 rounded-card border border-dashed border-line-strong px-3 py-3">
          <div className="flex items-center gap-2">
            <input
              type="file"
              multiple
              disabled={busy}
              className="block w-full text-[12px] text-ink-muted file:mr-3 file:rounded-full file:border-0 file:bg-navy file:px-4 file:py-2 file:text-[12px] file:font-medium file:text-white"
              onChange={(event) => addFiles(event.target.files)}
            />
          </div>
          <p className="mt-2 text-[11px] text-ink-subtle">
            {files.length > 0
              ? `已选 ${files.length} 个文件，可继续添加`
              : "选择照片或文件，可多选（支持图片、PDF、Excel 等）"}
          </p>
        </div>

        {files.length > 0 ? (
          <ul className="mt-2 flex flex-wrap gap-1.5">
            {files.map((file, index) => (
              <li
                key={`${file.name}-${index}`}
                className="flex items-center gap-1.5 rounded-full bg-surface-sunken py-1 pl-2.5 pr-1 text-[10.5px] text-ink-muted"
              >
                <span className="max-w-[200px] truncate">{file.name}</span>
                <button
                  type="button"
                  onClick={() =>
                    setFiles((prev) => prev.filter((_, i) => i !== index))
                  }
                  disabled={busy}
                  aria-label={`移除 ${file.name}`}
                  className="rounded-full p-0.5 text-ink-subtle hover:bg-line hover:text-ink"
                >
                  <X className="h-3 w-3" strokeWidth={2.2} />
                </button>
              </li>
            ))}
          </ul>
        ) : null}

        {missingFields.length > 0 ? (
          <div className="mt-5 border-t border-line pt-4">
            <div className="flex items-center gap-2">
              <FilePlus2 className="h-4 w-4 text-accent" strokeWidth={2} />
              <h3 className="text-[12.5px] font-semibold text-ink">
                需要补充的投保信息（选填）
              </h3>
            </div>
            <p className="mt-1 text-[11px] leading-relaxed text-ink-subtle">
              以下是在新建核保时未填写的信息，请按实际情况选择性补充；行业信息会用于火灾高风险行业校验。
            </p>

            <div className="mt-3 flex flex-col gap-3">
              {missingFields.map((field) => (
                <label key={field.key} className="flex flex-col gap-1.5">
                  <span
                    className={`text-[11.5px] font-medium ${
                      field.key === "industry" ? "text-accent" : "text-ink"
                    }`}
                  >
                    {field.label}
                    {field.key === "industry" ? (
                      <span className="ml-1.5 rounded-full bg-accent-soft px-1.5 py-[1px] text-[9.5px] text-accent">
                        重要
                      </span>
                    ) : null}
                  </span>
                  <input
                    type={field.type}
                    value={applicantPatch[field.key] ?? ""}
                    placeholder={field.placeholder}
                    onChange={(event) => setPatch(field.key)(event.target.value)}
                    disabled={busy}
                    className="rounded-[12px] bg-white px-3.5 py-2.5 text-[13px] text-ink shadow-xs outline-none transition placeholder:text-ink-subtle focus:shadow-sm"
                  />
                </label>
              ))}
            </div>
          </div>
        ) : null}

        {error ? (
          <p className="mt-3 rounded-card bg-red-50 px-3 py-2 text-[11.5px] text-red-700 ring-1 ring-inset ring-red-200/70">
            {error}
          </p>
        ) : null}

        <button
          type="button"
          onClick={submit}
          disabled={busy || (files.length === 0 && !patchHasValue)}
          className="mt-4 inline-flex w-full items-center justify-center gap-1.5 rounded-full bg-navy px-4 py-2.5 text-[12.5px] font-medium text-white transition hover:bg-navy-hover disabled:cursor-not-allowed disabled:bg-line-strong disabled:text-ink-subtle"
        >
          {busy ? (
            <Loader className="h-4 w-4 animate-spin" strokeWidth={2.2} />
          ) : null}
          {busy
            ? "补充并重新核保中…"
            : files.length > 0
              ? "补充材料并重新核保"
              : "补填投保信息并重新核保"}
        </button>
      </section>
    </div>
  );
}
