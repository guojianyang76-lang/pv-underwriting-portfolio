"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ImageOff } from "lucide-react";

import type { PhotoMark } from "@/lib/report-types";
import {
  MEANING_LABELS,
  drawRectFor,
  markRectFor,
  photoUrl,
  type DrawRect,
} from "@/lib/photo-utils";

/**
 * 把 <img> 的真实尺寸量出来，交给 photo-utils 里的纯函数算绘制矩形。
 * 坐标换算本身（含 object-cover 裁切、object-contain 留白）在
 * `src/lib/photo-utils.ts` 的 `drawRectFor` / `markRectFor`，
 * 由 `tests/test_photo_mark_math.mjs` 单独验证。
 */
function useDrawRect(fit: "cover" | "contain") {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const imgRef = useRef<HTMLImageElement | null>(null);
  const [rect, setRect] = useState<DrawRect | null>(null);

  const measure = useCallback(() => {
    const container = containerRef.current;
    const img = imgRef.current;
    if (!container || !img) return;
    const next = drawRectFor(
      fit,
      container.clientWidth,
      container.clientHeight,
      img.naturalWidth,
      img.naturalHeight,
    );
    if (next) setRect(next);
  }, [fit]);

  useEffect(() => {
    measure();
    const container = containerRef.current;
    if (!container || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => measure());
    observer.observe(container);
    return () => observer.disconnect();
  }, [measure]);

  return { containerRef, imgRef, rect, measure };
}

/**
 * 照片 + 标注框。所有标注都按照片的真实显示尺寸定位，缩放、裁切、换尺寸都不会错位。
 */
export function MarkedImage({
  path,
  name,
  marks,
  fit,
  onFailed,
  showLabels = false,
  eager = false,
}: {
  path: string;
  name: string;
  marks: PhotoMark[];
  fit: "cover" | "contain";
  onFailed: () => void;
  showLabels?: boolean;
  eager?: boolean;
}) {
  const { containerRef, imgRef, rect, measure } = useDrawRect(fit);

  return (
    <div ref={containerRef} className="absolute inset-0 overflow-hidden">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        ref={imgRef}
        src={photoUrl(path)}
        alt={name}
        loading={eager ? "eager" : "lazy"}
        onLoad={measure}
        onError={onFailed}
        className={`h-full w-full ${
          fit === "cover" ? "object-cover" : "object-contain"
        }`}
      />

      {rect
        ? marks.map((mark, index) => {
            const box = markRectFor(mark.bbox, rect);
            if (!box) return null;
            const { left, top, width, height } = box;
            // 框贴到容器上沿时标签放不下，改放框内，避免被裁掉
            const labelInside = top < 20;
            // 框贴到右侧时标签左对齐会溢出，改为贴框右侧
            const labelRight = left + width > rect.cw - 62;

            return (
              <span
                key={`${mark.meaning}-${index}`}
                style={{ left, top, width, height }}
                className={`pointer-events-none absolute ${
                  showLabels
                    ? "rounded-[3px] border-2 border-accent bg-accent/20"
                    : "rounded-[2px] border border-accent/90 bg-accent/20"
                }`}
              >
                {showLabels ? (
                  <span
                    className={`absolute whitespace-nowrap rounded-[5px] bg-accent px-1.5 py-[1px] text-[9.5px] font-medium leading-[14px] text-white ${
                      labelInside ? "top-[1px]" : "-top-[16px]"
                    } ${labelRight ? "right-0" : "left-0"}`}
                  >
                    {MEANING_LABELS[mark.meaning] ?? mark.type ?? "信息"}
                  </span>
                ) : null}
              </span>
            );
          })
        : null}
    </div>
  );
}

interface Props {
  /** 相对项目根的文件路径，用于向后端取图 */
  path: string;
  name: string;
  marks: PhotoMark[];
  badge?: string;
  className?: string;
  onOpen?: () => void;
  /** 缺图时的说明文案（预置样例案件没有真实照片） */
  missingHint?: string;
  /** 后端已确认这个文件不存在：直接显示占位，不必等图片加载失败 */
  knownMissing?: boolean;
}

/**
 * 照片缩略图：加载失败时显示占位说明，而不是留一个黑框。
 *
 * 预置的规则样例案件（套 A/B/C/D）只有文件名、没有真实照片；
 * 纯静态演示版也没有后端取图接口。这两种情况都必须给出可读的提示。
 */
export default function PhotoThumb({
  path,
  name,
  marks,
  badge,
  className = "",
  onOpen,
  missingHint = "该案件未附原始照片",
  knownMissing = false,
}: Props) {
  const [failed, setFailed] = useState(false);
  // 后端已确认缺图，或图片加载失败 —— 两种情况都显示占位说明
  const broken = failed || knownMissing;

  const content = broken ? (
    <span className="flex h-full w-full flex-col items-center justify-center gap-1.5 bg-surface-sunken px-2 text-center">
      <ImageOff className="h-4 w-4 text-ink-subtle" strokeWidth={1.8} />
      <span className="text-[9.5px] leading-tight text-ink-subtle">{missingHint}</span>
    </span>
  ) : (
    <>
      <MarkedImage
        path={path}
        name={name}
        marks={marks}
        fit="cover"
        onFailed={() => setFailed(true)}
      />
      <span className="pointer-events-none absolute inset-0 bg-black/[0.04] transition group-hover:bg-transparent" />
    </>
  );

  const body = (
    <>
      {content}
      <span className="pointer-events-none absolute inset-x-0 bottom-0 flex items-center justify-between gap-1 bg-gradient-to-t from-black/75 to-transparent px-1.5 py-1">
        <span className="truncate font-mono text-[8.5px] text-white/85">{name}</span>
        {badge ? (
          <span className="shrink-0 rounded-full bg-white/15 px-1.5 py-[1px] text-[8.5px] text-white/90">
            {badge}
          </span>
        ) : null}
      </span>
    </>
  );

  if (!onOpen) {
    return (
      <span
        title={path}
        className={`relative block overflow-hidden rounded-[10px] bg-[#0d0d0f] ${className}`}
      >
        {body}
      </span>
    );
  }

  return (
    <button
      type="button"
      title={path}
      onClick={onOpen}
      className={`group relative block overflow-hidden rounded-[12px] bg-[#0d0d0f] text-left ${className}`}
    >
      {body}
    </button>
  );
}

/** 放大视图里的照片：同样处理缺图情况，标注框带文字标签 */
export function PhotoFull({
  path,
  name,
  marks,
  knownMissing = false,
}: {
  path: string;
  name: string;
  marks: PhotoMark[];
  knownMissing?: boolean;
}) {
  const [failed, setFailed] = useState(false);

  if (failed || knownMissing) {
    return (
      <div className="flex h-[46vh] flex-col items-center justify-center gap-3 bg-surface-sunken px-6 text-center">
        <ImageOff className="h-6 w-6 text-ink-subtle" strokeWidth={1.8} />
        <p className="text-[13px] text-ink-muted">这个案件没有附原始照片，只有文件名。</p>
        <p className="font-mono text-[11px] text-ink-subtle">{name}</p>
      </div>
    );
  }

  return (
    <div className="relative h-[74vh] w-full">
      <MarkedImage
        path={path}
        name={name}
        marks={marks}
        fit="contain"
        eager
        showLabels
        onFailed={() => setFailed(true)}
      />
    </div>
  );
}
