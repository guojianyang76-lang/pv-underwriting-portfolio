"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { CircleAlert, ListChecks, Plus } from "lucide-react";

import { toIndexItem } from "@/lib/case-index";
import { buildCaseLabels } from "@/lib/case-label";
import { loadRenames, saveRenames } from "@/lib/case-rename";
import { statusOf, type CaseStatus } from "@/lib/case-status";
import type { MaterialCatalogItem } from "@/lib/material-types";
import { IMAGE_EXT, baseName } from "@/lib/photo-utils";
import type { CaseIndexItem, Report } from "@/lib/report-types";
import { loadReviewedCaseIds } from "@/lib/review-store";
import AutoFillSummary from "./AutoFillSummary";
import CaseSidebar from "./CaseSidebar";
import DataInventoryDashboard from "./DataInventoryDashboard";
import DecisionBanner from "./DecisionBanner";
import MaterialAttachments from "./MaterialAttachments";
import MaterialList, { type FocusRequest } from "./MaterialList";
import MaterialPhotoViewer from "./MaterialPhotoViewer";
import MaterialSummaryTable from "./MaterialSummaryTable";
import NewCaseView from "./NewCaseView";
import PdfDownloadButton from "./PdfDownloadButton";
import ProcessingPanel, { type TaskInfo } from "./ProcessingPanel";
import ReviewPanel from "./ReviewPanel";
import RightColumnPanel from "./RightColumnPanel";
import RiskOverview from "./RiskOverview";
import SectionLabel from "./SectionLabel";
import SupplementList from "./SupplementList";
import SupplementUpload from "./SupplementUpload";

interface WorkbenchProps {
  cases: CaseIndexItem[];
  reports: Record<string, Report>;
  materials: MaterialCatalogItem[];
}

/** 静态演示版（部署到公网）没有后端，上传与识别需在本地运行 */
const IS_STATIC_DEMO = process.env.NEXT_PUBLIC_STATIC_DEMO === "1";

const DELETED_CASES_KEY = "pv-underwriting:deleted-cases";

function loadDeletedCaseIds(): Set<string> {
  if (typeof window === "undefined") return new Set();
  try {
    const raw = window.localStorage.getItem(DELETED_CASES_KEY);
    const parsed = raw ? (JSON.parse(raw) as unknown) : [];
    return new Set(Array.isArray(parsed) ? parsed.map(String) : []);
  } catch {
    return new Set();
  }
}

function saveDeletedCaseIds(ids: Set<string>): void {
  try {
    window.localStorage.setItem(DELETED_CASES_KEY, JSON.stringify([...ids]));
  } catch {
    // 存储不可用时静默降级：删除只影响本次会话
  }
}

export default function Workbench({
  cases,
  reports,
  materials,
}: WorkbenchProps) {
  const [activeId, setActiveId] = useState(cases[0]?.id ?? "");
  const [view, setView] = useState<"report" | "new" | "data">(
    IS_STATIC_DEMO ? "report" : "new",
  );
  const [submittedCases, setSubmittedCases] = useState<CaseIndexItem[]>([]);
  const [submittedReports, setSubmittedReports] = useState<Record<string, Report>>({});
  const [patchedCases, setPatchedCases] = useState<Record<string, CaseIndexItem>>({});
  const [patchedReports, setPatchedReports] = useState<Record<string, Report>>({});
  const [renames, setRenames] = useState<Record<string, string>>({});
  const [reviewedIds, setReviewedIds] = useState<Set<string>>(new Set());
  const [deletedIds, setDeletedIds] = useState<Set<string>>(new Set());
  const [tasks, setTasks] = useState<TaskInfo[]>([]);
  const [highlightId, setHighlightId] = useState<string | null>(null);
  const [caseListKey, setCaseListKey] = useState(0);
  const viewRef = useRef(view);
  const taskSeqRef = useRef(0);
  const lastCreatedIdRef = useRef("");

  const allCases = [...submittedCases, ...cases];
  const allReports = { ...reports, ...patchedReports, ...submittedReports };
  const displayCases = allCases
    .map((item) => patchedCases[item.id] ?? item)
    .filter((item) => !deletedIds.has(item.id))
    // 新建/最近生成的案件永远排在最上面；同一时间戳保持原顺序。
    .sort((left, right) => (right.created_at ?? 0) - (left.created_at ?? 0));
  const report = allReports[activeId];
  const statuses: Record<string, CaseStatus> = {};
  for (const item of displayCases) {
    statuses[item.id] = statusOf(item, reviewedIds);
  }

  useEffect(() => {
    viewRef.current = view;
  }, [view]);

  // 本机命名在服务端渲染时不存在，首帧之后才加载，避免水合不一致
  useEffect(() => {
    const timer = window.setTimeout(() => setRenames(loadRenames()), 0);
    return () => window.clearTimeout(timer);
  }, []);

  // 已审核案件在服务端渲染时不存在，首帧之后加载，避免水合不一致
  useEffect(() => {
    const timer = window.setTimeout(() => setReviewedIds(loadReviewedCaseIds()), 0);
    return () => window.clearTimeout(timer);
  }, []);

  // 已删除案件在服务端渲染时不存在，首帧之后加载，避免水合不一致
  useEffect(() => {
    const timer = window.setTimeout(() => setDeletedIds(loadDeletedCaseIds()), 0);
    return () => window.clearTimeout(timer);
  }, []);

  useEffect(() => {
    if (!highlightId) return;
    const timer = window.setTimeout(() => setHighlightId(null), 3800);
    return () => window.clearTimeout(timer);
  }, [highlightId]);

  const startTask = useCallback((title: string) => {
    taskSeqRef.current += 1;
    const task: TaskInfo = {
      id: `task-${taskSeqRef.current}`,
      title,
      startedAt: Date.now(),
      status: "running",
    };
    setTasks((prev) => [...prev, task]);
    return task.id;
  }, []);

  const finishTask = useCallback((taskId: string, ok: boolean) => {
    if (!taskId) return;
    setTasks((prev) =>
      prev.map((task) =>
        task.id === taskId
          ? {
              ...task,
              status: ok ? "done" : "error",
              resultId: ok ? lastCreatedIdRef.current : undefined,
            }
          : task,
      ),
    );
  }, []);

  const handleCreated = (created: Report) => {
    const id = `submitted-${Object.keys(submittedReports).length + 1}`;
    lastCreatedIdRef.current = id;
    setSubmittedReports((prev) => ({ ...prev, [id]: created }));
    setSubmittedCases((prev) => [
      toIndexItem(id, created, Date.now()),
      ...prev,
    ]);
    // 新建项目后重置左侧筛选到“全部”，保证新项目一定可见
    setCaseListKey((value) => value + 1);
    if (viewRef.current === "new") {
      setActiveId(id);
      setView("report");
    } else {
      // 解析期间核保人去了别的页面：不打断，改为完成提示 + 左侧条目高亮
      setHighlightId(id);
    }
  };

  const renameCase = useCallback((id: string, name: string) => {
    setRenames((prev) => {
      const next = { ...prev, [id]: name };
      saveRenames(next);
      return next;
    });
  }, []);

  const deleteCase = async (id: string) => {
    const source = (allReports[id]?.source ?? "").replace(/\\/g, "/");
    // 本地上传的案件：连同 tmp/uploads 下的材料目录一起删除
    if (source.startsWith("tmp/uploads/")) {
      try {
        await fetch("/api/case/delete", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ source }),
        });
      } catch {
        // 磁盘删除失败不影响界面移除，下次刷新可能重新出现
      }
    }

    setDeletedIds((prev) => {
      const next = new Set(prev);
      next.add(id);
      saveDeletedCaseIds(next);
      return next;
    });
    setSubmittedCases((prev) => prev.filter((item) => item.id !== id));
    setSubmittedReports((prev) => {
      const next = { ...prev };
      delete next[id];
      return next;
    });
    setPatchedCases((prev) => {
      const next = { ...prev };
      delete next[id];
      return next;
    });
    setPatchedReports((prev) => {
      const next = { ...prev };
      delete next[id];
      return next;
    });

    // 删除的是当前正在看的案件时，切到剩余列表里的第一个
    if (activeId === id) {
      setActiveId(displayCases.find((item) => item.id !== id)?.id ?? "");
    }
  };

  const handleSupplemented = (updated: Report) => {
    const normalized = (updated.source ?? "").replace(/\\/g, "/");
    let targetId = Object.keys(submittedReports).find(
      (id) =>
        (submittedReports[id].source ?? "").replace(/\\/g, "/") === normalized,
    );
    if (targetId) {
      const id = targetId;
      setSubmittedReports((prev) => ({ ...prev, [id]: updated }));
      setSubmittedCases((prev) =>
        prev.map((item) =>
          item.id === id ? toIndexItem(id, updated, item.created_at) : item,
        ),
      );
      setHighlightId(id);
      return;
    }
    targetId = Object.keys(reports).find(
      (id) => (reports[id].source ?? "").replace(/\\/g, "/") === normalized,
    );
    if (!targetId) return;
    const localId = targetId;
    setPatchedReports((prev) => ({ ...prev, [localId]: updated }));
    setPatchedCases((prev) => {
      const existing = prev[localId] ?? cases.find((item) => item.id === localId);
      return {
        ...prev,
        [localId]: toIndexItem(localId, updated, existing?.created_at),
      };
    });
    setHighlightId(localId);
  };

  return (
    <div className="flex min-h-screen w-full">
      <aside className="sticky top-0 hidden h-screen w-[272px] shrink-0 border-r border-line bg-white/70 backdrop-blur-xl backdrop-saturate-150 md:block">
        <CaseSidebar
          key={caseListKey}
          cases={displayCases}
          activeId={activeId}
          renames={renames}
          onRename={renameCase}
          onDelete={deleteCase}
          highlightId={highlightId}
          statuses={statuses}
          onSelect={(id) => {
            setActiveId(id);
            setView("report");
          }}
          onNewCase={() => setView("new")}
          onDataAssets={() => setView("data")}
          showNewCase={!IS_STATIC_DEMO}
        />
      </aside>

      <main className="flex min-w-0 flex-1 flex-col">
        {/*
          新建核保视图常驻挂载，只用 display 控制显隐。
          之前它跟着 view 一起被卸载，填到一半的投保信息和已选材料会全部丢掉
          （用户反馈的"点一下别处，正在新建的核保就没了"就是这个原因）。
        */}
        <div className={view === "new" ? "flex min-h-screen flex-1 flex-col" : "hidden"}>
          <NewCaseView
            materials={materials}
            onCreated={handleCreated}
            onTaskStart={startTask}
            onTaskFinish={finishTask}
          />
        </div>

        {view === "data" ? (
          <DataInventoryDashboard onBack={() => setView("report")} />
        ) : null}

        {view === "report" ? (
          report ? (
          <ReportView
            key={activeId}
            report={report}
            activeId={activeId}
            cases={displayCases}
            renames={renames}
            materials={materials}
            onSelectCase={setActiveId}
            onNewCase={() => setView("new")}
            onSupplemented={handleSupplemented}
          />
          ) : (
          <div className="flex flex-1 items-center justify-center px-6">
            <div className="w-full max-w-md rounded-panel bg-surface p-8 text-center shadow-md">
              <p className="text-[15px] font-semibold tracking-tight text-ink">
                {allCases.length > 0 ? "该案件数据缺失" : "暂无核保案件"}
              </p>
              <p className="mt-2.5 text-[12.5px] leading-relaxed text-ink-muted">
                {allCases.length > 0
                  ? "案件列表里有这个案子，但对应的报告文件没读到，请重新生成演示数据。"
                  : "可以点「新建核保」上传材料，或先运行下面的命令生成演示数据。"}
              </p>
              <p className="mt-4">
                <code className="rounded-[10px] bg-surface-sunken px-3 py-1.5 font-mono text-[11.5px] text-ink">
                  python scripts/build_reports.py
                </code>
              </p>
            </div>
          </div>
          )
        ) : null}
      </main>

      <ProcessingPanel
        tasks={tasks}
        onOpenCase={(id) => {
          setActiveId(id);
          setView("report");
        }}
        onRetry={() => setView("new")}
        onDismiss={(id) => setTasks((prev) => prev.filter((task) => task.id !== id))}
      />
    </div>
  );
}

/** 投保信息：实务询价必备字段，帮助核保人快速建立业务上下文 */
function PolicyInfoCard({ report }: { report: Report }) {
  const applicant = report.applicant ?? {};
  // 照片自动填进去的字段单独标出来，核保人一眼能分清"谁填的"
  const autofilled = new Set(
    Object.keys(report.photo_info?.autofilled ?? {}).map((key) =>
      key === "insured_name"
        ? "被保人名称"
        : key === "insured_address"
          ? "被保险地址"
          : key,
    ),
  );
  const insuredAmount = (applicant.insured_amount_wan ?? "").trim();
  // 有些旧数据已经带"万元"后缀，直接补单位会出现"520万元 万元"
  const insuredAmountText = insuredAmount
    ? /(万元|万)$/.test(insuredAmount)
      ? insuredAmount
      : `${insuredAmount} 万元`
    : "";
  const entries: [string, string][] = [
    ["被保人名称", applicant.insured_name ?? ""],
    ["被保险地址", applicant.insured_address ?? ""],
    ["电站类型", applicant.project_type ?? ""],
    ["装机容量", applicant.capacity_kw ?? ""],
    ["保额", insuredAmountText],
    ["并网时间", applicant.grid_date ?? ""],
    ["企业行业", applicant.industry ?? ""],
    [
      "安装地区",
      [applicant.province, applicant.city].filter(Boolean).join(" "),
    ],
    ["安装商", applicant.installer ?? ""],
    ["运维商", applicant.operator ?? ""],
    ["近 5 年出险", applicant.claim_history ?? ""],
  ];
  const filled = entries.filter(([, value]) => value);

  if (filled.length === 0) return null;

  return (
    <section className="rounded-card bg-surface p-5 shadow-xs">
      <SectionLabel title="投保信息" labelEn="POLICY INFO" />
      <dl className="mt-3.5 grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-3">
        {filled.map(([label, value]) => (
          <div key={label} className="min-w-0">
            <dt className="flex items-center gap-1.5 text-[10px] font-medium uppercase tracking-[0.12em] text-ink-subtle">
              {label}
              {autofilled.has(label) ? (
                <span className="rounded-full bg-accent-soft px-1.5 py-[1px] text-[9px] font-medium normal-case tracking-normal text-accent">
                  照片自动填入
                </span>
              ) : null}
            </dt>
            <dd className="mt-1 break-words text-[12.5px] leading-relaxed text-ink">
              {value}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function ReportView({
  report,
  activeId,
  cases,
  renames,
  materials,
  onSelectCase,
  onNewCase,
  onSupplemented,
}: {
  report: Report;
  activeId: string;
  cases: CaseIndexItem[];
  renames: Record<string, string>;
  materials: MaterialCatalogItem[];
  onSelectCase: (id: string) => void;
  onNewCase: () => void;
  onSupplemented: (report: Report) => void;
}) {
  const applicant = report.applicant ?? {};
  const [supplementOpen, setSupplementOpen] = useState(false);
  const sourceNormalized = (report.source ?? "").replace(/\\/g, "/");
  // 决赛材料预置案件放在 tmp/eval 下，也应该允许补传材料；
  // 之前只放开了 tmp/uploads，导致左侧 A-N 案件看不到补传入口。
  const canSupplement =
    sourceNormalized.startsWith("tmp/uploads/") ||
    sourceNormalized.startsWith("tmp/eval/");
  const [selectedMaterialId, setSelectedMaterialId] = useState<string | null>(
    () =>
      report.materials.find(
        (material) => material.decision !== "通过" && material.decision !== "不适用",
      )?.material_id ??
      report.materials[0]?.material_id ??
      null,
  );
  const selectedMaterial =
    report.materials.find(
      (material) => material.material_id === selectedMaterialId,
    ) ?? null;
  const selectedHasImages = (selectedMaterial?.files ?? []).some((file) =>
    IMAGE_EXT.test(baseName(file)),
  );
  const caseLabels = buildCaseLabels(cases, renames);
  const [focus, setFocus] = useState<FocusRequest | null>(null);
  const clearFocus = useCallback(() => setFocus(null), []);
  const consistencyAlert = report.overall.consistency_alert;
  const jumpToCheck = (materialId: string, checkId: string) => {
    setFocus((prev) => ({
      materialId,
      checkId,
      token: (prev?.token ?? 0) + 1,
    }));
  };

  return (
    <>
      <header className="sticky top-0 z-20 border-b border-line bg-white/70 backdrop-blur-xl backdrop-saturate-150">
        <div className="mx-auto flex w-full max-w-[1400px] flex-wrap items-center justify-between gap-4 px-6 py-4 lg:px-10">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2.5">
              {report.label ? (
                <span className="rounded-full bg-navy-soft px-2.5 py-1 text-[10.5px] font-medium text-navy">
                  {report.label}
                </span>
              ) : null}
              <h1 className="text-[19px] font-semibold tracking-tight text-ink">
                {report.case_id}
              </h1>
            </div>
            <p className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[12.5px] text-ink-muted">
              <span>{applicant.insured_name || "—"}</span>
              <span className="text-line-strong">·</span>
              <span>{applicant.insured_address || "—"}</span>
              <span className="text-line-strong">·</span>
              <span className="tnum">
                拟起保 {applicant.policy_start_date || "—"}
              </span>
            </p>
          </div>

          <div className="flex items-center gap-4">
            <p className="hidden font-mono text-[10.5px] text-ink-subtle lg:block">
              {report.source ?? "规则引擎输出"}
            </p>
            {IS_STATIC_DEMO ? null : (
              <PdfDownloadButton
                id={activeId}
                source={report.source}
                caseId={report.case_id}
              />
            )}
            {IS_STATIC_DEMO
              ? null
              : canSupplement && (
                  <button
                    type="button"
                    onClick={() => setSupplementOpen(true)}
                    className="inline-flex items-center gap-1.5 rounded-full border border-line bg-surface px-3.5 py-2 text-[12px] font-medium text-ink transition hover:bg-surface-muted"
                  >
                    <Plus className="h-3.5 w-3.5" strokeWidth={2.2} />
                    补传材料 / 一键补材
                  </button>
                )}
            {IS_STATIC_DEMO ? null : (
              <button
                type="button"
                onClick={onNewCase}
                className="inline-flex items-center gap-1.5 rounded-full bg-navy px-3.5 py-2 text-[12px] font-medium text-white transition hover:bg-navy-hover md:hidden"
              >
                <Plus className="h-3.5 w-3.5" strokeWidth={2.2} />
                新建核保
              </button>
            )}
            <label className="flex items-center gap-2 md:hidden">
              <span className="text-[11.5px] text-ink-muted">案件</span>
              <select
                value={activeId}
                onChange={(event) => onSelectCase(event.target.value)}
                className="rounded-[10px] bg-surface px-2.5 py-1.5 text-[12.5px] text-ink shadow-xs"
              >
                {cases.map((item) => (
                  <option key={item.id} value={item.id}>
                    {caseLabels.get(item.id) ?? item.label}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </div>
      </header>

      <div className="mx-auto flex w-full max-w-[1400px] flex-1 flex-col px-6 py-8 lg:px-10 lg:py-10">
        <div className="mb-6">
          <DecisionBanner report={report} />
        </div>

        {consistencyAlert ? (
          <div
            className={`mb-6 flex items-start gap-2.5 rounded-card px-4 py-3 ring-1 ring-inset ${
              consistencyAlert.severity === "high"
                ? "bg-red-50 ring-red-200/70"
                : "bg-amber-50 ring-amber-200/70"
            }`}
          >
            <CircleAlert
              className={`mt-[2px] h-4 w-4 shrink-0 ${
                consistencyAlert.severity === "high"
                  ? "text-red-600"
                  : "text-amber-600"
              }`}
              strokeWidth={2}
            />
            <div className="min-w-0">
              <p
                className={`text-[12.5px] font-medium leading-relaxed ${
                  consistencyAlert.severity === "high"
                    ? "text-red-900"
                    : "text-amber-900"
                }`}
              >
                材料一致性提醒 · {consistencyAlert.title}
              </p>
              <ul className="mt-1 flex flex-col gap-0.5">
                {consistencyAlert.reasons.map((reason) => (
                  <li
                    key={reason}
                    className={`text-[12px] leading-relaxed ${
                      consistencyAlert.severity === "high"
                        ? "text-red-800"
                        : "text-amber-800"
                    }`}
                  >
                    · {reason}
                  </li>
                ))}
              </ul>
              <p
                className={`mt-1 text-[11.5px] leading-relaxed ${
                  consistencyAlert.severity === "high"
                    ? "text-red-700"
                    : "text-amber-700"
                }`}
              >
                请核保人核对是否误将多家企业的材料混投、或材料与照片不匹配。
              </p>
            </div>
          </div>
        ) : null}

        <div className="mt-6">
          <RiskOverview report={report} onJump={jumpToCheck} />
        </div>

        <SupplementList report={report} catalog={materials} />

        <div className="mt-8 flex flex-col gap-8">
          <PolicyInfoCard report={report} />

          <AutoFillSummary report={report} />

          <RightColumnPanel report={report} photoInfo={report.photo_info} />

          <section className="flex flex-col gap-4">
            <SectionLabel
              title="逐项材料审核结论"
              labelEn="MATERIAL REVIEW"
              icon={ListChecks}
              hint="点击 M1–M8 版块查看详情：左侧大图带识别标注，右侧按严重程度给出结论与建议"
            />
            <MaterialSummaryTable materials={report.materials} />
            <MaterialAttachments materials={report.materials} />
            {selectedHasImages ? (
              <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-[minmax(320px,420px)_minmax(0,1fr)]">
                <div className="xl:sticky xl:top-[92px]">
                  <MaterialPhotoViewer
                    material={selectedMaterial}
                    photoInfo={report.photo_info}
                  />
                </div>
                <MaterialList
                  key={activeId}
                  materials={report.materials}
                  selectedId={selectedMaterialId}
                  onSelect={setSelectedMaterialId}
                  focus={focus}
                  onFocusHandled={clearFocus}
                />
              </div>
            ) : (
              <div className="flex flex-col gap-4">
                {(selectedMaterial?.files ?? []).length > 0 ? (
                  <MaterialPhotoViewer
                    material={selectedMaterial}
                    photoInfo={report.photo_info}
                  />
                ) : null}
                <MaterialList
                  key={activeId}
                  materials={report.materials}
                  selectedId={selectedMaterialId}
                  onSelect={setSelectedMaterialId}
                  focus={focus}
                  onFocusHandled={clearFocus}
                />
              </div>
            )}
          </section>
        </div>
      </div>

      <ReviewPanel report={report} />

      {supplementOpen && report.source ? (
        <SupplementUpload
          source={sourceNormalized}
          materials={materials}
          report={report}
          onDone={(updated) => {
            onSupplemented(updated);
            setSupplementOpen(false);
          }}
          onClose={() => setSupplementOpen(false)}
        />
      ) : null}
    </>
  );
}
