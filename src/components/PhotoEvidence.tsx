"use client";

import { useMemo } from "react";
import { Camera, Crosshair, TriangleAlert } from "lucide-react";

import type { Report } from "@/lib/report-types";
import { FIELD_LABELS, baseName, confidenceText, positionText } from "@/lib/photo-utils";
import PhotoBoard from "./PhotoBoard";
import SectionLabel from "./SectionLabel";

/**
 * 材料照片与识别定位：左侧是**全部材料的照片总览**（每张图都画出识别位置，可点开放大），
 * 右侧是照片读出的字段清单与交叉验证结果。
 */
export default function PhotoEvidence({ report }: { report: Report }) {
  const photoInfo = report.photo_info;
  const materials = useMemo(() => report.materials ?? [], [report.materials]);

  const fields = useMemo(
    () =>
      Object.entries(photoInfo?.suggested ?? {}).map(([key, value]) => ({
        key,
        label: FIELD_LABELS[key] ?? key,
        ...value,
      })),
    [photoInfo],
  );

  const markCount = (photoInfo?.marks ?? []).length;
  const hasFiles = materials.some((material) => (material.files ?? []).length > 0);
  if (!hasFiles && !photoInfo) return null;

  const mismatches = (photoInfo?.cross_check ?? []).filter((item) => !item.match);

  return (
    <section className="flex flex-col gap-4">
      <SectionLabel
        title="材料照片与识别定位"
        labelEn="PHOTO EVIDENCE"
        icon={Camera}
        hint="材料包里每一份材料的照片都列在下面，图上框出识别到的信息位置，点图可放大"
      />

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
        <PhotoBoard materials={materials} photoInfo={photoInfo} />

        <div className="flex flex-col gap-3">
          <div className="rounded-panel bg-surface p-4 shadow-xs">
            <p className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.14em] text-ink-subtle">
              <Crosshair className="h-3.5 w-3.5" strokeWidth={2} />
              从照片读出的信息
            </p>

            {fields.length > 0 ? (
              <ul className="mt-3 flex flex-col">
                {fields.map((field) => {
                  const autofilled = Object.prototype.hasOwnProperty.call(
                    photoInfo?.autofilled ?? {},
                    field.key,
                  );
                  const cross = (photoInfo?.cross_check ?? []).find(
                    (item) => item.field === (FIELD_LABELS[field.key] ?? field.key),
                  );
                  return (
                    <li
                      key={field.key}
                      className="border-t border-line py-2.5 first:border-t-0 first:pt-0"
                    >
                      <span className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-[11px] text-ink-subtle">{field.label}</span>
                        <span className="flex items-center gap-1.5">
                          {autofilled ? (
                            <span className="rounded-full bg-accent px-2 py-[1px] text-[9.5px] font-medium text-white">
                              已自动填入
                            </span>
                          ) : (
                            <span className="rounded-full bg-surface-sunken px-2 py-[1px] text-[9.5px] text-ink-muted">
                              建议值
                            </span>
                          )}
                          {cross ? (
                            cross.match ? (
                              <span className="rounded-full bg-emerald-50 px-2 py-[1px] text-[9.5px] text-emerald-700 ring-1 ring-inset ring-emerald-200">
                                与投保单一致
                              </span>
                            ) : (
                              <span className="rounded-full bg-amber-50 px-2 py-[1px] text-[9.5px] text-amber-800 ring-1 ring-inset ring-amber-200">
                                与投保单不一致
                              </span>
                            )
                          ) : null}
                        </span>
                      </span>
                      <span className="mt-1 block break-words text-[12.5px] font-medium leading-relaxed text-ink">
                        {field.value || "—"}
                      </span>
                      <span className="mt-1 block font-mono text-[10px] leading-relaxed text-ink-subtle">
                        {baseName(field.file ?? "") || "—"} · {positionText(field.bbox)} · 置信度{" "}
                        {confidenceText(field.confidence)}
                        {typeof field.agreement === "number" && field.agreement > 1
                          ? ` · ${field.agreement} 处读到`
                          : ""}
                      </span>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="mt-3 text-[12px] leading-relaxed text-ink-muted">
                这些照片上没有读到公司名称、地址或拍摄时间等标识信息。
              </p>
            )}

            {markCount > 0 ? (
              <p className="mt-3 border-t border-line pt-2.5 text-[10.5px] text-ink-subtle">
                全部照片共识别到 {markCount} 条标识信息，位置标注已画在左侧缩略图上。
              </p>
            ) : null}
          </div>

          {mismatches.length > 0 ? (
            <div className="rounded-panel bg-amber-50 p-4 ring-1 ring-inset ring-amber-200/70">
              <p className="flex items-center gap-1.5 text-[11.5px] font-semibold text-amber-900">
                <TriangleAlert className="h-3.5 w-3.5" strokeWidth={2.2} />
                照片与投保单不一致
              </p>
              <ul className="mt-2 flex flex-col gap-1.5">
                {mismatches.map((item) => (
                  <li key={item.field} className="text-[11.5px] leading-relaxed text-amber-900">
                    {item.field}：投保单填「{item.applicant_value}」，照片上是「{item.photo_value}」
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {photoInfo?.error ? (
            <p className="rounded-panel bg-surface p-4 text-[11.5px] leading-relaxed text-ink-muted shadow-xs">
              部分照片未完成信息提取：{photoInfo.error}
            </p>
          ) : null}
        </div>
      </div>
    </section>
  );
}
