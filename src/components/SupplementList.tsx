"use client";

import { useMemo, useState } from "react";
import { Check, ClipboardCopy, FilePlus2, ImageUp } from "lucide-react";

import type { MaterialCatalogItem } from "@/lib/material-types";
import type { Report } from "@/lib/report-types";
import SectionLabel from "./SectionLabel";

interface SupplementRow {
  materialId: string;
  materialName: string;
  need: string;
  reason: string;
  kind: "missing" | "more_info" | "low_conf";
}

function shortCapture(text: string | undefined, max = 110): string {
  if (!text) return "按官方拍摄要求补拍对应角度的照片";
  const head = text.split(/[；。]/).slice(0, 2).join("；");
  return head.length > max ? `${head.slice(0, max)}…` : head;
}

export default function SupplementList({
  report,
  catalog,
}: {
  report: Report;
  catalog: MaterialCatalogItem[];
}) {
  const [copied, setCopied] = useState(false);

  const rows = useMemo<SupplementRow[]>(() => {
    const byId = new Map(catalog.map((item) => [item.id, item]));
    // 同一类材料可能出现多条待补项（缺材料、需补材、低置信度）。
    // 按材料合并成一条，客户才知道到底要补拍哪一类、哪几个角度。
    const grouped = new Map<
      string,
      {
        materialId: string;
        materialName: string;
        need: string;
        reasons: string[];
        kinds: Set<SupplementRow["kind"]>;
      }
    >();

    const ensure = (materialId: string, materialName: string) => {
      const spec = byId.get(materialId);
      let row = grouped.get(materialId);
      if (!row) {
        row = {
          materialId,
          materialName: spec?.name ?? materialName,
          need: shortCapture(spec?.capture),
          reasons: [],
          kinds: new Set(),
        };
        grouped.set(materialId, row);
      }
      return row;
    };

    for (const material of report.materials) {
      if (material.provided || !material.issue) continue;
      const row = ensure(material.material_id, material.name);
      row.reasons.push(material.issue);
      row.kinds.add("missing");
    }

    for (const item of report.overall.more_info_items ?? []) {
      const row = ensure(item.material_id, item.material);
      row.reasons.push(`${item.check}：${shortCapture(item.reason, 70)}`);
      row.kinds.add("more_info");
    }

    for (const item of report.overall.low_confidence_items ?? []) {
      const row = ensure(item.material_id, item.material);
      row.reasons.push(
        `${item.check}：${
          item.confidence === null
            ? "置信度不足"
            : `置信度 ${item.confidence.toFixed(2)}`
        }，${
          item.blocking === false
            ? "可选材料，建议补拍清晰照片，不影响本次结论"
            : "需补拍清晰照片"
        }`,
      );
      row.kinds.add("low_conf");
    }

    // 可选材料（M2/M3/M4/M6/M7/M8）没传时，后端已经算进 unprovided_materials，
    // 但旧逻辑没把它渲染出来，核保人看不到到底缺了哪类照片。这里补上，
    // 作为“建议补齐、不影响结论”的提醒，让补材清单不再为空。
    const byName = new Map([...byId.values()].map((item) => [item.name, item]));
    for (const name of report.overall.unprovided_materials ?? []) {
      const spec = byName.get(name);
      if (!spec) continue;
      const row = ensure(spec.id, spec.name);
      row.reasons.push("该材料未提供（可选材料，建议补齐，不影响本次结论）");
      row.kinds.add("missing");
    }

    return [...grouped.values()].map((row) => ({
      materialId: row.materialId,
      materialName: row.materialName,
      need: row.need,
      reason: [...new Set(row.reasons)].join("；"),
      kind: row.kinds.has("missing")
        ? "missing"
        : row.kinds.has("more_info")
          ? "more_info"
          : "low_conf",
    }));
  }, [report, catalog]);

  const needsSupplement =
    report.decision === "建议补材" ||
    report.overall.requires_more_material === true ||
    rows.length > 0;

  if (!needsSupplement) return null;

  const isMainDecision = report.decision === "建议补材";

  const copy = async () => {
    const date = new Date().toLocaleDateString("zh-CN");
    const lines = [
      `【分布式光伏财产险 · 补材清单】`,
      `案件：${report.case_id}`,
      `生成日期：${date}`,
      "",
      "请按以下清单补充材料后重新提交：",
      ...rows.map((row, index) => {
        const title = `${index + 1}. ${row.materialId} ${row.materialName}`;
        const need = `   - 需要补：${row.need}`;
        const reason = `   - 原因：${row.reason}`;
        return [title, need, reason].join("\n");
      }),
      "",
      "（由 AI 智能核保系统自动生成）",
    ];
    try {
      await navigator.clipboard.writeText(lines.join("\n"));
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      // 剪贴板不可用时不做任何事，用户仍可手动选中复制
    }
  };

  return (
    <section className="mt-6 flex flex-col gap-4">
      <SectionLabel
        title={isMainDecision ? "补材清单（发送给客户）" : "补充材料提醒"}
        labelEn="SUPPLEMENT LIST"
        icon={FilePlus2}
        hint={
          isMainDecision
            ? "按规则自动生成的补材清单，复制后直接发给客户，减少来回沟通"
            : "本案已按优先级出结论，以下材料仍建议补齐以便后续复核"
        }
      />

      <div
        className={`rounded-panel p-5 shadow-xs ${
          isMainDecision ? "bg-surface" : "bg-surface-muted"
        }`}
      >
        {!isMainDecision ? (
          <p className="mb-3 flex items-center gap-2 text-[11.5px] text-ink-subtle">
            本次结论为「{report.decision}」，补材项不影响结论，仅作补充提醒。
          </p>
        ) : null}

        <ol className="flex flex-col gap-2">
          {rows.map((row, index) => (
            <li
              key={`${row.kind}-${row.materialId}-${row.materialName}-${index}`}
              className="rounded-card border border-line bg-white px-4 py-3 shadow-xs"
            >
              <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
                <span className="font-mono text-[10.5px] font-medium text-accent">
                  {row.materialId}
                </span>
                <span className="text-[13px] font-semibold tracking-tight text-ink">
                  {row.materialName}
                </span>
                <span className="rounded-full bg-surface-sunken px-2 py-[1px] text-[10px] text-ink-subtle">
                  {row.kind === "missing"
                    ? "缺少材料"
                    : row.kind === "low_conf"
                      ? isMainDecision
                        ? "需重拍"
                        : "建议补拍"
                      : "需补材出结论"}
                </span>
              </div>
              <p className="mt-2 flex gap-2 text-[12px] leading-[1.7] text-ink-muted">
                <ImageUp
                  className="mt-[3px] h-3.5 w-3.5 shrink-0 text-ink-subtle"
                  strokeWidth={2}
                />
                <span>
                  <span className="font-medium text-ink">补什么：</span>
                  {row.need}
                </span>
              </p>
              <p className="mt-1 text-[11.5px] leading-[1.7] text-ink-subtle">
                原因：{row.reason}
              </p>
            </li>
          ))}
        </ol>

        <button
          type="button"
          onClick={copy}
          className={`mt-4 inline-flex items-center gap-1.5 rounded-full px-4 py-2 text-[12px] font-medium transition ${
            copied
              ? "bg-emerald-50 text-emerald-700 ring-1 ring-inset ring-emerald-200/70"
              : "bg-navy text-white hover:bg-navy-hover"
          }`}
        >
          {copied ? (
            <Check className="h-3.5 w-3.5" strokeWidth={2.4} />
          ) : (
            <ClipboardCopy className="h-3.5 w-3.5" strokeWidth={2.2} />
          )}
          {copied ? "已复制，可直接粘贴给客户" : "复制补材清单"}
        </button>
      </div>
    </section>
  );
}
