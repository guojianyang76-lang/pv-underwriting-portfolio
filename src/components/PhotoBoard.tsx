"use client";

import { useState } from "react";
import { FileSpreadsheet, FileText, X } from "lucide-react";

import type { MaterialResult, PhotoInfo, PhotoMark } from "@/lib/report-types";
import {
  IMAGE_EXT,
  baseName,
  marksByFile,
} from "@/lib/photo-utils";
import { useMissingFiles } from "@/lib/use-missing-files";
import PhotoThumb, { PhotoFull } from "./PhotoThumb";

/**
 * 材料照片总览：把材料包里**每一份材料的每一张照片**都摆出来，
 * 图上画出识别到的信息位置；非图片材料（备案证 PDF、设备清单 Excel）单独列出来。
 *
 * 之前的版本只显示"读到过标识信息"的照片，导致 M2/M3/M4/M7 这些材料的照片在界面上看不到。
 */
export default function PhotoBoard({
  materials,
  photoInfo,
}: {
  materials: MaterialResult[];
  photoInfo?: PhotoInfo;
}) {
  const grouped = marksByFile(photoInfo?.marks);
  const [zoom, setZoom] = useState<{ name: string; path: string } | null>(null);
  const allFiles = materials.flatMap((material) => material.files ?? []);
  const missing = useMissingFiles(allFiles);

  const blocks = materials
    .map((material) => {
      const files = material.files ?? [];
      const images = files.filter((file) => IMAGE_EXT.test(baseName(file)));
      const others = files.filter((file) => !IMAGE_EXT.test(baseName(file)));
      return { material, images, others };
    })
    .filter((block) => block.images.length > 0 || block.others.length > 0);

  if (blocks.length === 0) return null;

  return (
    <div className="flex flex-col gap-3.5">
      {blocks.map(({ material, images, others }) => (
        <section
          key={material.material_id}
          className="rounded-card bg-surface p-4 shadow-xs"
        >
          <header className="flex flex-wrap items-baseline justify-between gap-2">
            <p className="flex items-baseline gap-2 text-[13px] font-medium tracking-tight text-ink">
              {material.name}
              <span className="font-mono text-[10px] text-ink-subtle">
                {material.material_id}
              </span>
            </p>
            <p className="font-mono text-[10.5px] text-ink-subtle">
              {images.length > 0 ? `${images.length} 张照片` : "无照片"}
              {others.length > 0 ? ` · ${others.length} 份文件` : ""}
            </p>
          </header>

          {images.length > 0 ? (
            <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
              {images.map((file) => {
                const name = baseName(file);
                const fileMarks = (grouped[name] ?? []).filter((mark) => mark.bbox);
                return (
                  <PhotoThumb
                    key={file}
                    path={file}
                    name={name}
                    marks={fileMarks}
                    className="aspect-[4/3] w-full"
                    badge={fileMarks.length > 0 ? `${fileMarks.length} 处标注` : "无标注"}
                    onOpen={() => setZoom({ name, path: file })}
                    missingHint="预置样例未附照片"
                    knownMissing={missing.has(file)}
                  />
                );
              })}
            </div>
          ) : null}

          {others.length > 0 ? (
            <ul className="mt-3 flex flex-col gap-2">
              {others.map((file) => {
                const name = baseName(file);
                const isSheet = /\.(xlsx?|csv)$/i.test(name);
                const Icon = isSheet ? FileSpreadsheet : FileText;
                return (
                  <li
                    key={file}
                    className="flex items-center gap-2 rounded-[10px] bg-surface-sunken px-3 py-2"
                  >
                    <Icon
                      className="h-3.5 w-3.5 shrink-0 text-ink-subtle"
                      strokeWidth={1.9}
                    />
                    <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-ink-muted">
                      {name}
                    </span>
                    <span className="shrink-0 text-[10px] text-ink-subtle">
                      {isSheet ? "设备清单 / 台账" : "证件类材料"}
                    </span>
                  </li>
                );
              })}
            </ul>
          ) : null}
        </section>
      ))}

      {zoom ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-6"
          role="dialog"
          aria-modal="true"
          onClick={() => setZoom(null)}
        >
          <div className="relative max-h-full w-full max-w-5xl">
            <button
              type="button"
              onClick={() => setZoom(null)}
              className="absolute -top-9 right-0 inline-flex items-center gap-1 rounded-full bg-white/15 px-3 py-1.5 text-[11.5px] text-white hover:bg-white/25"
              aria-label="关闭"
            >
              <X className="h-3.5 w-3.5" strokeWidth={2} />
              关闭
            </button>
            <div className="relative overflow-hidden rounded-card bg-black">
              <PhotoFull
                path={zoom.path}
                name={zoom.name}
                marks={(grouped[zoom.name] ?? []).filter((mark: PhotoMark) => mark.bbox)}
                knownMissing={missing.has(zoom.path)}
              />
            </div>
            <p className="mt-2.5 text-center font-mono text-[11px] text-white/70">
              {zoom.name}
            </p>
          </div>
        </div>
      ) : null}
    </div>
  );
}
