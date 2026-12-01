"use client";

import { FileText } from "lucide-react";

import type { MaterialResult } from "@/lib/report-types";
import { IMAGE_EXT, baseName, photoUrl } from "@/lib/photo-utils";

/** 逐项材料区上方的统一附件清单：不区分 PDF / Word / Excel，全部可下载。 */
export default function MaterialAttachments({
  materials,
}: {
  materials: MaterialResult[];
}) {
  const groups = materials
    .map((material) => ({
      material,
      files: (material.files ?? []).filter(
        (file) => !IMAGE_EXT.test(baseName(file)),
      ),
    }))
    .filter((group) => group.files.length > 0);

  if (groups.length === 0) return null;

  return (
    <div className="rounded-panel bg-surface p-4 shadow-xs">
      <p className="text-[10.5px] font-medium uppercase tracking-[0.14em] text-ink-subtle">
        材料附件（PDF / Word / Excel，点击下载）
      </p>
      <div className="mt-3 flex flex-col gap-2">
        {groups.map(({ material, files }) => (
          <div
            key={material.material_id}
            className="flex flex-col gap-1.5 rounded-card bg-surface-sunken/70 px-3 py-2.5 sm:flex-row sm:items-center sm:gap-3"
          >
            <span className="shrink-0 font-mono text-[10.5px] font-medium text-accent">
              {material.material_id}
            </span>
            <span className="shrink-0 text-[11.5px] text-ink-muted">
              {material.name}
            </span>
            <div className="flex min-w-0 flex-wrap gap-1.5">
              {files.map((file) => (
                <a
                  key={file}
                  href={`${photoUrl(file)}&download=1`}
                  download={baseName(file)}
                  title={`下载 ${baseName(file)}`}
                  className="inline-flex max-w-full items-center gap-1.5 rounded-full bg-white px-2.5 py-1.5 font-mono text-[10.5px] text-ink ring-1 ring-inset ring-line transition hover:bg-accent-soft hover:text-accent"
                >
                  <FileText className="h-3 w-3 shrink-0" strokeWidth={2} />
                  <span className="truncate">{baseName(file)}</span>
                </a>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
