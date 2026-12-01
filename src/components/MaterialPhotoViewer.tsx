"use client";

import { useState } from "react";
import { ChevronLeft, ChevronRight, Image as ImageIcon } from "lucide-react";

import type { MaterialResult, PhotoInfo } from "@/lib/report-types";
import { IMAGE_EXT, baseName, marksByFile, photoUrl } from "@/lib/photo-utils";
import { MarkedImage } from "./PhotoThumb";

export default function MaterialPhotoViewer({
  material,
  photoInfo,
}: {
  material: MaterialResult | null;
  photoInfo?: PhotoInfo;
}) {
  const [index, setIndex] = useState(0);
  const grouped = marksByFile(photoInfo?.marks);

  if (!material) {
    return (
      <div className="flex h-full min-h-[320px] items-center justify-center rounded-panel bg-surface p-6 text-center shadow-xs">
        <p className="text-[12.5px] text-ink-subtle">
          点击左侧某类材料，在这里查看大图与识别标注。
        </p>
      </div>
    );
  }

  const files = material.files ?? [];
  const images = files.filter((file) => IMAGE_EXT.test(baseName(file)));
  const otherFiles = files.filter((file) => !IMAGE_EXT.test(baseName(file)));

  if (images.length === 0 && otherFiles.length === 0) {
    return (
      <div className="flex min-h-[320px] flex-col items-center justify-center gap-2 rounded-panel bg-surface p-6 text-center shadow-xs">
        <ImageIcon className="h-5 w-5 text-ink-subtle" strokeWidth={1.8} />
        <p className="text-[12.5px] text-ink-muted">该材料未提供照片或文件</p>
      </div>
    );
  }

  if (images.length === 0) return null;

  const active = images[Math.min(index, images.length - 1)];
  const name = baseName(active);

  return (
    <div className="flex flex-col gap-3">
      <div className="relative h-[420px] overflow-hidden rounded-panel bg-[#0d0d0f] shadow-xs">
        <MarkedImage
          path={active}
          name={name}
          marks={grouped[name] ?? []}
          fit="contain"
          eager
          showLabels
          onFailed={() => {}}
        />

        {images.length > 1 ? (
          <>
            <button
              type="button"
              onClick={() => setIndex((index - 1 + images.length) % images.length)}
              aria-label="上一张"
              className="absolute left-2 top-1/2 flex h-9 w-9 -translate-y-1/2 items-center justify-center rounded-full bg-black/50 text-white transition hover:bg-black/70"
            >
              <ChevronLeft className="h-5 w-5" strokeWidth={2.2} />
            </button>
            <button
              type="button"
              onClick={() => setIndex((index + 1) % images.length)}
              aria-label="下一张"
              className="absolute right-2 top-1/2 flex h-9 w-9 -translate-y-1/2 items-center justify-center rounded-full bg-black/50 text-white transition hover:bg-black/70"
            >
              <ChevronRight className="h-5 w-5" strokeWidth={2.2} />
            </button>
          </>
        ) : null}
      </div>

      <div className="flex items-center justify-between gap-2">
        <span className="truncate font-mono text-[10.5px] text-ink-subtle">
          {name}
          {images.length > 1 ? `（${index + 1} / ${images.length}）` : ""}
        </span>
      </div>

      {images.length > 1 ? (
        <div className="flex gap-2 overflow-x-auto pb-1">
          {images.map((file, i) => (
            <button
              key={file}
              type="button"
              onClick={() => setIndex(i)}
              className={`relative h-14 w-20 shrink-0 overflow-hidden rounded-[8px] border-2 transition ${
                i === index ? "border-accent" : "border-transparent"
              }`}
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={photoUrl(file)}
                alt={baseName(file)}
                className="h-full w-full object-cover"
              />
            </button>
          ))}
        </div>
      ) : null}

    </div>
  );
}
