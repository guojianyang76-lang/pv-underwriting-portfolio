"use client";

import { useEffect, useRef, useState } from "react";
import { CircleCheck, Eye, FileText, Loader, Sparkles, Upload, X } from "lucide-react";

import { classifyFile, isImageName } from "@/lib/file-classify";
import type { MaterialCatalogItem } from "@/lib/material-types";
import type { Report } from "@/lib/report-types";
import { materialIcon } from "./icons";

interface NewCaseViewProps {
  materials: MaterialCatalogItem[];
  onCreated: (report: Report) => void;
  onTaskStart?: (title: string) => string;
  onTaskFinish?: (taskId: string, ok: boolean, resultId?: string) => void;
}

const EMPTY_APPLICANT = {
  insured_name: "",
  insured_address: "",
  policy_start_date: "",
  province: "",
  city: "",
  project_type: "工商业分布式",
  capacity_kw: "",
  insured_amount_wan: "",
  grid_date: "",
  industry: "",
  installer: "",
  operator: "",
  claim_history: "",
};

const PROJECT_TYPES = ["工商业分布式", "户用分布式"];

/** 一键导入后没能自动归类的文件先放在这里，由核保人拖到正确板块。 */
const UNSORTED_ID = "_unsorted";

interface PreviewState {
  name: string;
  url: string;
  kind: "image" | "pdf" | "other";
}

/** 把文件名认不出的图片交给后端视觉模型按内容归类。 */
async function classifyByContent(
  files: File[],
): Promise<Record<string, string | null>> {
  const form = new FormData();
  for (const file of files) form.append("files", file);
  const response = await fetch("/api/classify-import", { method: "POST", body: form });
  const data = (await response.json().catch(() => ({}))) as {
    result?: Record<string, string | null>;
    error?: string;
  };
  if (!response.ok || data.error) {
    throw new Error(data.error ?? "内容分类失败");
  }
  return data.result ?? {};
}

/** 从备案证地址里拆出省份、城市，填入表单的省市字段。 */
function parseRegion(address: string): { province: string; city: string } {
  const text = (address ?? "").trim();
  if (!text) return { province: "", city: "" };
  const provinceMatch = text.match(/([\u4e00-\u9fa5]{2,12}?(?:省|自治区))/);
  if (provinceMatch) {
    const province = provinceMatch[1];
    const rest = text.slice((provinceMatch.index ?? 0) + provinceMatch[0].length);
    const cityMatch = rest.match(/([\u4e00-\u9fa5]{2,12}?市)/);
    return { province, city: cityMatch ? cityMatch[1] : "" };
  }
  const municipality = text.match(/(北京市|上海市|天津市|重庆市)/);
  if (municipality) {
    return { province: municipality[1], city: municipality[1] };
  }
  return { province: "", city: "" };
}

function Field({
  label,
  value,
  onChange,
  placeholder,
  hint,
  required,
  type = "text",
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  hint?: string;
  required?: boolean;
  type?: string;
}) {
  return (
    <label className="flex flex-col gap-1.5">
      <span className="text-[11.5px] font-medium text-ink">
        {label}
        {required ? <span className="ml-1 text-red-500">*</span> : null}
      </span>
      <input
        type={type}
        value={value}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
        className="rounded-[12px] bg-surface px-3.5 py-2.5 text-[13px] text-ink shadow-xs outline-none transition placeholder:text-ink-subtle focus:shadow-sm"
      />
      {hint ? <span className="text-[10.5px] text-ink-subtle">{hint}</span> : null}
    </label>
  );
}

function SelectField({
  label,
  value,
  options,
  onChange,
  hint,
}: {
  label: string;
  value: string;
  options: string[];
  onChange: (value: string) => void;
  hint?: string;
}) {
  return (
    <label className="flex flex-col gap-1.5">
      <span className="text-[11.5px] font-medium text-ink">{label}</span>
      <select
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="rounded-[12px] bg-surface px-3.5 py-2.5 text-[13px] text-ink shadow-xs outline-none transition focus:shadow-sm"
      >
        {options.map((option) => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
      </select>
      {hint ? <span className="text-[10.5px] text-ink-subtle">{hint}</span> : null}
    </label>
  );
}

function FileChip({
  file,
  onPreview,
  onRemove,
  onDragStart,
  onDragEnd,
}: {
  file: File;
  onPreview: (file: File) => void;
  onRemove: () => void;
  onDragStart: (event: React.DragEvent) => void;
  onDragEnd: () => void;
}) {
  return (
    <li
      draggable
      onDragStart={onDragStart}
      onDragEnd={onDragEnd}
      className="flex cursor-grab items-center gap-1.5 rounded-full bg-surface-sunken py-1 pl-2.5 pr-1.5 text-[10.5px] text-ink-muted active:cursor-grabbing"
    >
      {isImageName(file.name) ? (
        <Eye className="h-3 w-3 shrink-0 text-ink-subtle" strokeWidth={2} />
      ) : (
        <FileText className="h-3 w-3 shrink-0 text-ink-subtle" strokeWidth={2} />
      )}
      <button
        type="button"
        onClick={() => onPreview(file)}
        title={`预览 ${file.name}`}
        className="max-w-[230px] truncate text-left underline decoration-dotted underline-offset-2 transition hover:text-accent"
      >
        {file.name}
      </button>
      <span className="tnum text-ink-subtle">{(file.size / 1024 / 1024).toFixed(1)}MB</span>
      <button
        type="button"
        onClick={onRemove}
        className="rounded-full p-0.5 text-ink-subtle transition hover:bg-line hover:text-ink"
        aria-label={`移除 ${file.name}`}
      >
        <X className="h-3 w-3" strokeWidth={2.2} />
      </button>
    </li>
  );
}

function MaterialUploadCard({
  material,
  files,
  onAdd,
  onRemove,
  onPreview,
  onDrop,
  onChipDragStart,
  onChipDragEnd,
}: {
  material: MaterialCatalogItem;
  files: File[];
  onAdd: (files: FileList | null) => void;
  onRemove: (index: number) => void;
  onPreview: (file: File) => void;
  onDrop: (event: React.DragEvent) => void;
  onChipDragStart: (materialId: string, index: number) => (event: React.DragEvent) => void;
  onChipDragEnd: () => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const state = files.length === 0
    ? "可选"
    : "已上传";

  return (
    <li className="rounded-card bg-surface p-4 shadow-xs transition hover:shadow-sm">
      <div className="flex items-start gap-3.5">
        <span
          className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-[11px] ${
            state === "已上传" ? "bg-emerald-50 text-emerald-600" : "bg-surface-sunken text-ink-subtle"
          }`}
        >
          <MaterialGlyph id={material.id} className="h-[17px] w-[17px]" />
        </span>

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[13.5px] font-medium tracking-tight text-ink">
              {material.name}
            </span>
            <span className="font-mono text-[10px] text-ink-subtle">
              {material.id}
            </span>
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-500">
              可选
            </span>
            <span
              className={`text-[10.5px] ${
                state === "已上传" ? "text-emerald-600" : "text-ink-subtle"
              }`}
            >
              {state}
              {material.min_count > 0 ? ` · 参考 ${material.min_count} 份` : ""}
            </span>
          </div>

          {material.capture ? (
            <p className="mt-1 text-[11.5px] leading-relaxed text-ink-muted">
              {material.capture}
            </p>
          ) : null}

          <div
            onDragOver={(event) => {
              event.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(event) => {
              setDragging(false);
              onDrop(event);
            }}
            onClick={() => inputRef.current?.click()}
            className={`mt-2.5 cursor-pointer rounded-[12px] border border-dashed px-3.5 py-2.5 text-center text-[11.5px] transition ${
              dragging
                ? "border-accent bg-accent-soft text-accent"
                : "border-line-strong text-ink-subtle hover:bg-surface-muted"
            }`}
          >
            点击选择文件，或把照片拖到这里（也可从其它板块拖入）
          </div>

          <input
            ref={inputRef}
            type="file"
            multiple
            accept="image/*,.pdf,.xlsx,.xls,.csv,.doc,.docx"
            className="hidden"
            onChange={(event) => {
              onAdd(event.target.files);
              event.target.value = "";
            }}
          />

          {files.length > 0 ? (
            <ul className="mt-2.5 flex flex-wrap gap-1.5">
              {files.map((file, index) => (
                <FileChip
                  key={`${file.name}-${file.size}-${index}`}
                  file={file}
                  onPreview={onPreview}
                  onRemove={() => onRemove(index)}
                  onDragStart={onChipDragStart(material.id, index)}
                  onDragEnd={onChipDragEnd}
                />
              ))}
            </ul>
          ) : null}
        </div>
      </div>
    </li>
  );
}

function MaterialGlyph({
  id,
  className,
}: {
  id: string;
  className?: string;
}) {
  const glyph = materialIcon(id);
  return <span className="contents">{materialGlyph(glyph, className)}</span>;
}

/** 把动态图标解析放在组件外，避免在渲染期间创建组件（react-hooks/static-components） */
function materialGlyph(
  Icon: ReturnType<typeof materialIcon>,
  className?: string,
) {
  return <Icon className={className} strokeWidth={1.9} />;
}

export default function NewCaseView({
  materials,
  onCreated,
  onTaskStart,
  onTaskFinish,
}: NewCaseViewProps) {
  const [applicant, setApplicant] = useState(EMPTY_APPLICANT);
  const [files, setFiles] = useState<Record<string, File[]>>({});
  const [status, setStatus] = useState<"idle" | "submitting">("idle");
  const [error, setError] = useState("");
  const [elapsed, setElapsed] = useState(0);
  const [preview, setPreview] = useState<PreviewState | null>(null);
  const [importNote, setImportNote] = useState("");
  const [certNote, setCertNote] = useState("");
  const [classifying, setClassifying] = useState(false);
  const [unsortedDragging, setUnsortedDragging] = useState(false);
  const dragSourceRef = useRef<{ materialId: string; index: number } | null>(null);
  const bulkInputRef = useRef<HTMLInputElement>(null);
  const watermarkQueuedRef = useRef(false);

  useEffect(() => {
    if (status !== "submitting") return;
    const timer = window.setInterval(() => setElapsed((value) => value + 1), 1000);
    return () => window.clearInterval(timer);
  }, [status]);

  useEffect(() => {
    if (!importNote) return;
    const timer = window.setTimeout(() => setImportNote(""), 6000);
    return () => window.clearTimeout(timer);
  }, [importNote]);

  useEffect(() => {
    if (!certNote) return;
    const timer = window.setTimeout(() => setCertNote(""), 8000);
    return () => window.clearTimeout(timer);
  }, [certNote]);

  const totalFiles = Object.values(files).reduce((sum, list) => sum + list.length, 0);
  const unsortedCount = files[UNSORTED_ID]?.length ?? 0;
  // 投保信息和材料分类都放开为可选项；至少一个文件是系统运行的最低条件。
  const canSubmit = status === "idle" && totalFiles > 0;

  const update = (key: keyof typeof EMPTY_APPLICANT) => (value: string) =>
    setApplicant((prev) => ({ ...prev, [key]: value }));

  const addFiles = (materialId: string) => (incoming: FileList | null) => {
    if (!incoming || incoming.length === 0) return;
    const list = Array.from(incoming);
    setFiles((prev) => ({
      ...prev,
      [materialId]: [...(prev[materialId] ?? []), ...list],
    }));
  };

  const removeFile = (materialId: string) => (index: number) => {
    setFiles((prev) => {
      const next = { ...prev };
      next[materialId] = (next[materialId] ?? []).filter((_, i) => i !== index);
      if (next[materialId].length === 0) delete next[materialId];
      return next;
    });
  };

  const moveFile = (fromId: string, fromIndex: number, toId: string) => {
    if (fromId === toId) return;
    setFiles((prev) => {
      const fromList = prev[fromId] ?? [];
      const file = fromList[fromIndex];
      if (!file) return prev;
      const next = { ...prev };
      const nextFrom = fromList.filter((_, i) => i !== fromIndex);
      if (nextFrom.length === 0) delete next[fromId];
      else next[fromId] = nextFrom;
      next[toId] = [...(next[toId] ?? []), file];
      return next;
    });
  };

  const importAll = (incoming: FileList | null) => {
    if (!incoming || incoming.length === 0) return;
    watermarkQueuedRef.current = false;
    const targets = Array.from(incoming).map((file) => ({
      file,
      target: classifyFile(file.name) ?? UNSORTED_ID,
    }));
    setFiles((prev) => {
      const next = { ...prev };
      for (const { file, target } of targets) {
        next[target] = [...(next[target] ?? []), file];
      }
      return next;
    });
    const auto = targets.filter((item) => item.target !== UNSORTED_ID).length;
    const unsortedImages = targets
      .filter((item) => item.target === UNSORTED_ID && isImageName(item.file.name))
      .map((item) => item.file);
    const certFiles = targets
      .filter((item) => item.target === "M5" && isImageName(item.file.name))
      .map((item) => item.file);
    const m1Images = targets
      .filter((item) => item.target === "M1" && isImageName(item.file.name))
      .map((item) => item.file);

    const noteParts = [`已导入 ${targets.length} 个文件：自动归类 ${auto} 个`];
    if (unsortedImages.length > 0) noteParts.push("正在按图片内容识别");
    if (certFiles.length > 0) noteParts.push("正在从证件抽取投保字段");
    if (m1Images.length > 0) noteParts.push("正在识别全景照水印");
    setImportNote(`${noteParts.join("，")}…`);

    if (certFiles.length > 0) void extractCertFields(certFiles);
    if (m1Images.length > 0) queueWatermark(m1Images[0]);
    if (unsortedImages.length === 0) return;

    void (async () => {
      setClassifying(true);
      try {
        const result = await classifyByContent(unsortedImages);
        // 文件名认不出、但内容识别为电站全景照的照片，也用它来识别水印填表
        const contentM1 = unsortedImages.find(
          (file) => result[file.name] === "M1",
        );
        if (contentM1) queueWatermark(contentM1);
        const moved = unsortedImages.filter((file) => {
          const materialId = result[file.name];
          return !!materialId && materialId !== UNSORTED_ID;
        }).length;
        setFiles((prev) => {
          const next = { ...prev };
          const remaining: File[] = [];
          for (const file of next[UNSORTED_ID] ?? []) {
            const materialId = result[file.name];
            if (materialId && materialId !== UNSORTED_ID) {
              next[materialId] = [...(next[materialId] ?? []), file];
            } else {
              remaining.push(file);
            }
          }
          if (remaining.length === 0) delete next[UNSORTED_ID];
          else next[UNSORTED_ID] = remaining;
          return next;
        });
        setImportNote(
          `内容识别完成：又自动归类 ${moved} 张，仍有 ${unsortedImages.length - moved} 张请手动拖动`,
        );
      } catch (contentError) {
        setImportNote(
          `内容识别未完成（${
            contentError instanceof Error ? contentError.message : "网络或模型不可用"
          }），${unsortedImages.length} 张图请在「未识别归类」区手动拖动`,
        );
      } finally {
        setClassifying(false);
      }
    })();
  };

  const openPreview = (file: File) => {
    const url = URL.createObjectURL(file);
    const kind = isImageName(file.name)
      ? "image"
      : /\.pdf$/i.test(file.name)
        ? "pdf"
        : "other";
    setPreview({ name: file.name, url, kind });
  };

  const closePreview = () => {
    setPreview((prev) => {
      if (prev) URL.revokeObjectURL(prev.url);
      return null;
    });
  };

  const applyCertFields = (fields: Record<string, string>) => {
    const unit = (fields.project_unit ?? "").trim();
    const address = (fields.project_address ?? "").trim();
    const capacity = (fields.capacity ?? "").trim();
    const region = parseRegion(address);

    const filled: string[] = [];
    if (unit && !applicant.insured_name.trim()) filled.push("投保人 / 被保人");
    if (address && !applicant.insured_address.trim()) filled.push("被保险地址");
    if (region.province && !applicant.province.trim()) filled.push("安装省份");
    if (region.city && !applicant.city.trim()) filled.push("安装城市");
    if (capacity && !applicant.capacity_kw.trim()) filled.push("装机容量");

    setApplicant((prev) => {
      const next = { ...prev };
      if (unit && !next.insured_name.trim()) next.insured_name = unit;
      if (address && !next.insured_address.trim()) next.insured_address = address;
      if (region.province && !next.province.trim()) next.province = region.province;
      if (region.city && !next.city.trim()) next.city = region.city;
      if (capacity && !next.capacity_kw.trim()) next.capacity_kw = capacity;
      return next;
    });

    if (filled.length > 0) {
      setCertNote(`已从备案证自动填入：${filled.join("、")}，请核对后再核保`);
    }
  };

  const extractCertFields = async (files: File[]) => {
    for (const file of files) {
      try {
        const form = new FormData();
        form.append("file", file);
        const response = await fetch("/api/extract-cert", { method: "POST", body: form });
        const data = (await response.json().catch(() => ({}))) as {
          fields?: Record<string, string>;
          error?: string;
        };
        if (!response.ok || data.error || !data.fields) continue;
        applyCertFields(data.fields);
        return;
      } catch {
        // 单张失败换下一张
      }
    }
  };

  const applyWatermarkFields = (fields: Record<string, string>) => {
    const name = (fields.insured_name ?? "").trim();
    const address = (fields.insured_address ?? "").trim();
    const province = (fields.province ?? "").trim();
    const city = (fields.city ?? "").trim();

    const filled: string[] = [];
    if (name && !applicant.insured_name.trim()) filled.push("投保人 / 被保人");
    if (address && !applicant.insured_address.trim()) filled.push("被保险地址");
    if (province && !applicant.province.trim()) filled.push("安装省份");
    if (city && !applicant.city.trim()) filled.push("安装城市");

    setApplicant((prev) => {
      const next = { ...prev };
      if (name && !next.insured_name.trim()) next.insured_name = name;
      if (address && !next.insured_address.trim()) next.insured_address = address;
      if (province && !next.province.trim()) next.province = province;
      if (city && !next.city.trim()) next.city = city;
      return next;
    });

    if (filled.length > 0) {
      setCertNote(`已从电站全景照水印自动填入：${filled.join("、")}，请核对后再核保`);
    }
  };

  const extractWatermark = async (file: File) => {
    try {
      const form = new FormData();
      form.append("file", file);
      const response = await fetch("/api/extract-watermark", {
        method: "POST",
        body: form,
      });
      const data = (await response.json().catch(() => ({}))) as {
        fields?: Record<string, string>;
        error?: string;
      };
      if (!response.ok || data.error || !data.fields) return;
      applyWatermarkFields(data.fields);
    } catch {
      // 水印识别失败不阻塞导入
    }
  };

  /** 每次导入只对第一张全景照跑一次水印识别，避免重复调用模型。 */
  const queueWatermark = (file?: File) => {
    if (!file || watermarkQueuedRef.current) return;
    watermarkQueuedRef.current = true;
    void extractWatermark(file);
  };

  const chipDragStart = (materialId: string, index: number) => (event: React.DragEvent) => {
    dragSourceRef.current = { materialId, index };
    event.dataTransfer.effectAllowed = "move";
    try {
      event.dataTransfer.setData("text/plain", `${materialId}:${index}`);
    } catch {
      // 个别浏览器不允许在 dragstart 写 dataTransfer，忽略即可
    }
  };

  const chipDragEnd = () => {
    dragSourceRef.current = null;
  };

  const dropInto = (targetId: string) => (event: React.DragEvent) => {
    event.preventDefault();
    const source = dragSourceRef.current;
    if (source) {
      moveFile(source.materialId, source.index, targetId);
      dragSourceRef.current = null;
      return;
    }
    addFiles(targetId)(event.dataTransfer.files);
  };

  const submit = async () => {
    setError("");
    setElapsed(0);
    setStatus("submitting");
    const taskId =
      onTaskStart?.(applicant.insured_name.trim() || "本次提交") ?? "";

    const form = new FormData();
    form.append("applicant", JSON.stringify(applicant));
    const manifest: { material: string; name: string }[] = [];
    for (const material of materials) {
      for (const file of files[material.id] ?? []) {
        manifest.push({ material: material.id, name: file.name });
        form.append("files", file);
      }
    }
    form.append("manifest", JSON.stringify(manifest));

    try {
      const response = await fetch("/api/underwrite", { method: "POST", body: form });
      const data = (await response.json()) as Report & { error?: string };
      if (!response.ok || data.error) {
        throw new Error(data.error ?? "核保处理失败");
      }
      onCreated(data);
      onTaskFinish?.(taskId, true);
      // 报告已经生成、案件已进入左侧列表，把表单清空，
      // 下次点「新建核保」就是一张干净的空白单子。
      setApplicant(EMPTY_APPLICANT);
      setFiles({});
      setStatus("idle");
      setElapsed(0);
      setImportNote("");
    } catch (submitError) {
      onTaskFinish?.(taskId, false);
      setError(submitError instanceof Error ? submitError.message : "核保处理失败");
      setStatus("idle");
    }
  };

  return (
    <div className="mx-auto flex w-full max-w-[1000px] flex-1 flex-col px-6 py-8 lg:px-10 lg:py-10">
      <header className="mb-8">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h1 className="text-[26px] font-semibold tracking-tight text-ink">新建核保</h1>
            <p className="mt-2 max-w-[560px] text-[13px] leading-relaxed text-ink-muted">
              外行也能直接「一键导入」全部照片、表格、文档，系统先自动归类到下方板块；
              核对无误后再点「开始智能核保」。
            </p>
          </div>
          <button
            type="button"
            onClick={() => bulkInputRef.current?.click()}
            className="inline-flex items-center gap-2 rounded-full bg-accent px-5 py-2.5 text-[13px] font-medium text-white shadow-sm transition hover:brightness-110"
          >
            <Upload className="h-4 w-4" strokeWidth={2.2} />
            一键导入
          </button>
        </div>
        <input
          ref={bulkInputRef}
          type="file"
          multiple
          accept="image/*,.pdf,.xlsx,.xls,.csv,.doc,.docx,.txt"
          className="hidden"
          onChange={(event) => {
            importAll(event.target.files);
            event.target.value = "";
          }}
        />
        {importNote ? (
          <p className="mt-3 rounded-card bg-accent-soft px-3.5 py-2.5 text-[12px] text-accent">
            {importNote}
          </p>
        ) : null}
        {classifying ? (
          <p className="mt-3 flex items-center gap-1.5 text-[12px] text-ink-subtle">
            <Loader className="h-3.5 w-3.5 animate-spin" strokeWidth={2} />
            正在按图片内容自动分类…
          </p>
        ) : null}
        {certNote ? (
          <p className="mt-3 rounded-card bg-emerald-50 px-3.5 py-2.5 text-[12px] text-emerald-800 ring-1 ring-inset ring-emerald-200/70">
            {certNote}
          </p>
        ) : null}
      </header>

      <section className="rounded-panel bg-surface p-6 shadow-sm">
        <h2 className="text-[14px] font-semibold tracking-tight text-ink">投保信息</h2>
        <p className="mt-1 text-[11.5px] text-ink-subtle">
          项目单位、地址会与备案证自动交叉校验；安装地区用于测算自然灾害风险等级
        </p>
        <div className="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-2">
          <Field
            label="投保人 / 被保人"
            value={applicant.insured_name}
            onChange={update("insured_name")}
            placeholder="例如：苏州晨光精密制造有限公司"
          />
          <Field
            label="被保险地址"
            value={applicant.insured_address}
            onChange={update("insured_address")}
            placeholder="例如：江苏省苏州市吴中区木渎镇金枫路 128 号"
          />
          <SelectField
            label="电站类型"
            value={applicant.project_type}
            options={PROJECT_TYPES}
            onChange={update("project_type")}
            hint="实务只承接工商业分布式与户用分布式；渔光、农光、海上电站不予承接"
          />
          <Field
            label="企业行业 / 类型"
            value={applicant.industry}
            onChange={update("industry")}
            placeholder="例如：金属制品加工、塑料制品"
            hint="用于校验是否属于火灾高风险行业"
          />
          <Field
            label="装机容量"
            value={applicant.capacity_kw}
            onChange={update("capacity_kw")}
            placeholder="例如：1.2MW 或 1200kW"
          />
          <Field
            label="保额（万元）"
            value={applicant.insured_amount_wan}
            onChange={update("insured_amount_wan")}
            placeholder="例如：360"
          />
          <Field
            label="拟起保日期"
            value={applicant.policy_start_date}
            onChange={update("policy_start_date")}
            type="date"
            hint="用于校验照片水印日期是否在起保前 15 日内"
          />
          <Field
            label="并网时间"
            value={applicant.grid_date}
            onChange={update("grid_date")}
            type="date"
            hint="实务询价必备项，用于判断电站运行年限"
          />
          <div className="grid grid-cols-2 gap-4">
            <Field
              label="安装省份"
              value={applicant.province}
              onChange={update("province")}
              placeholder="江苏省"
            />
            <Field
              label="安装城市"
              value={applicant.city}
              onChange={update("city")}
              placeholder="苏州市"
            />
          </div>
          <Field
            label="安装商"
            value={applicant.installer}
            onChange={update("installer")}
            placeholder="例如：某某新能源工程有限公司"
          />
          <Field
            label="运维商"
            value={applicant.operator}
            onChange={update("operator")}
            placeholder="例如：某某运维服务有限公司"
          />
          <div className="sm:col-span-2">
            <Field
              label="近 5 年出险情况"
              value={applicant.claim_history}
              onChange={update("claim_history")}
              placeholder="例如：无出险；或：2024 年因大风导致组件损坏，赔付 1.8 万元"
              hint="实务询价必备项；有出险记录时核保人会重点核查"
            />
          </div>
        </div>
      </section>

      <section className="mt-8">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 className="text-[14px] font-semibold tracking-tight text-ink">上传材料</h2>
            <p className="mt-1 text-[11.5px] text-ink-subtle">
              一键导入会自动归类；分错的文件直接拖到正确板块即可，点文件名可预览。
            </p>
          </div>
          <p className="text-[11.5px] text-ink-muted">
            已选 <span className="tnum font-medium text-ink">{totalFiles}</span> 个文件
          </p>
        </div>

        {unsortedCount > 0 ? (
          <div
            onDragOver={(event) => {
              event.preventDefault();
              setUnsortedDragging(true);
            }}
            onDragLeave={() => setUnsortedDragging(false)}
            onDrop={(event) => {
              setUnsortedDragging(false);
              dropInto(UNSORTED_ID)(event);
            }}
            className={`mb-3 mt-4 rounded-card border border-dashed p-4 transition ${
              unsortedDragging
                ? "border-accent bg-accent-soft"
                : "border-amber-300 bg-amber-50/60"
            }`}
          >
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[12px] font-semibold text-amber-800">未识别归类</span>
              <span className="text-[11px] text-amber-700">
                以下 {unsortedCount} 个文件系统没认出属于哪个板块，请拖到下方对应位置
              </span>
            </div>
            <ul className="mt-2.5 flex flex-wrap gap-1.5">
              {(files[UNSORTED_ID] ?? []).map((file, index) => (
                <FileChip
                  key={`${file.name}-${file.size}-${index}`}
                  file={file}
                  onPreview={openPreview}
                  onRemove={() => removeFile(UNSORTED_ID)(index)}
                  onDragStart={chipDragStart(UNSORTED_ID, index)}
                  onDragEnd={chipDragEnd}
                />
              ))}
            </ul>
          </div>
        ) : null}

        <ul className="mt-4 flex flex-col gap-2.5">
          {materials.map((material) => (
            <MaterialUploadCard
              key={material.id}
              material={material}
              files={files[material.id] ?? []}
              onAdd={addFiles(material.id)}
              onRemove={removeFile(material.id)}
              onPreview={openPreview}
              onDrop={dropInto(material.id)}
              onChipDragStart={chipDragStart}
              onChipDragEnd={chipDragEnd}
            />
          ))}
        </ul>
      </section>

      <div className="sticky bottom-0 mt-8 border-t border-line bg-canvas/85 py-4 backdrop-blur-xl">
        {error ? (
          <p className="mb-3 rounded-card bg-red-50 px-3.5 py-2.5 text-[12px] text-red-700 ring-1 ring-inset ring-red-200/70">
            {error}
          </p>
        ) : null}

        <div className="flex flex-wrap items-center justify-between gap-4">
          <p className="text-[11.5px] leading-relaxed text-ink-subtle">
            {status === "submitting"
              ? `核保进行中，全新照片通常需要 1-3 分钟（已等待 ${elapsed} 秒）`
              : unsortedCount > 0
                ? `还有 ${unsortedCount} 个文件未归类，不会参与核保，请先拖动归类`
                : totalFiles === 0
                  ? "所有材料和投保信息均为可选；上传至少一个文件即可开始核保"
                  : "材料已选，可以开始核保"}
          </p>

          <button
            type="button"
            disabled={!canSubmit}
            onClick={submit}
            className={`inline-flex items-center gap-2 rounded-full px-6 py-3 text-[13.5px] font-medium transition ${
              canSubmit
                ? "bg-accent text-white shadow-sm hover:brightness-110"
                : "cursor-not-allowed bg-line text-ink-subtle"
            }`}
          >
            {status === "submitting" ? (
              <>
                <Loader className="h-4 w-4 animate-spin" strokeWidth={2} />
                核保中…
              </>
            ) : (
              <>
                <Sparkles className="h-4 w-4" strokeWidth={2} />
                开始智能核保
              </>
            )}
          </button>
        </div>

        {status === "submitting" ? (
          <div className="mt-3">
            <div className="flex items-center justify-between gap-4">
              <p className="text-[11.5px] font-medium text-ink">
                {elapsed < 8
                  ? "上传与排队"
                  : elapsed < 150
                    ? "多通道模型识别中"
                    : "规则判定与报告生成"}
              </p>
              <p className="font-mono text-[10.5px] tnum text-ink-subtle">
                {elapsed}s / 165s 预算
              </p>
            </div>
            <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-line">
              <div
                className="h-full rounded-full bg-accent transition-all duration-500"
                style={{
                  width: `${Math.min(94, 6 + (elapsed / 165) * 88).toFixed(1)}%`,
                }}
              />
            </div>
            <p className="mt-2 text-[11px] leading-relaxed text-ink-subtle">
              正在识别刚上传的照片，请不要刷新或关闭页面。
            </p>
          </div>
        ) : null}

        {status === "idle" && !canSubmit ? (
          <p className="mt-2 flex items-center gap-1.5 text-[11px] text-ink-subtle">
            <CircleCheck className="h-3.5 w-3.5" strokeWidth={2} />
            投保信息和材料分类都可跳过；上传至少一个文件即可开始核保
          </p>
        ) : null}
      </div>

      {preview ? (
        <div
          className="fixed inset-0 z-[70] flex items-center justify-center bg-black/60 p-6"
          onClick={closePreview}
        >
          <div
            className="flex max-h-[88vh] w-full max-w-4xl flex-col overflow-hidden rounded-panel bg-white shadow-2xl"
            onClick={(event) => event.stopPropagation()}
          >
            <header className="flex items-center justify-between gap-3 border-b border-line px-5 py-3">
              <p className="truncate text-[13px] font-medium text-ink">{preview.name}</p>
              <button
                type="button"
                onClick={closePreview}
                className="flex h-7 w-7 items-center justify-center rounded-full text-ink-subtle transition hover:bg-surface-sunken hover:text-ink"
                aria-label="关闭预览"
              >
                <X className="h-4 w-4" strokeWidth={2.2} />
              </button>
            </header>
            <div className="flex min-h-[360px] flex-1 items-center justify-center overflow-auto bg-surface-sunken p-4">
              {preview.kind === "image" ? (
                /* eslint-disable-next-line @next/next/no-img-element */
                <img
                  src={preview.url}
                  alt={preview.name}
                  className="max-h-full max-w-full object-contain"
                />
              ) : preview.kind === "pdf" ? (
                <iframe
                  src={preview.url}
                  title={preview.name}
                  className="h-[72vh] w-full rounded-card bg-white"
                />
              ) : (
                <div className="flex flex-col items-center gap-3 py-10 text-center">
                  <FileText className="h-8 w-8 text-ink-subtle" strokeWidth={1.6} />
                  <p className="text-[13px] text-ink-muted">
                    该格式浏览器无法直接预览（如 Excel / Word），可下载后查看
                  </p>
                  <a
                    href={preview.url}
                    download={preview.name}
                    className="rounded-full bg-accent px-4 py-2 text-[12.5px] font-medium text-white transition hover:brightness-110"
                  >
                    下载查看
                  </a>
                </div>
              )}
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
