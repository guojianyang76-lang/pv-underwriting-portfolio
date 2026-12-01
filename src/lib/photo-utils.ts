import type { MaterialResult, PhotoMark } from "@/lib/report-types";

export const IMAGE_EXT = /\.(jpe?g|png|webp|bmp)$/i;

export const FIELD_LABELS: Record<string, string> = {
  insured_name: "被保人名称",
  insured_address: "被保险地址",
  photo_datetime: "拍摄时间",
  photo_coordinates: "经纬度坐标",
  equipment_model: "设备型号",
  equipment_brand: "设备品牌",
  capacity: "装机容量",
};

export const MEANING_LABELS: Record<string, string> = {
  company_name: "公司名称",
  address: "地址",
  datetime: "拍摄时间",
  coordinates: "经纬度",
  equipment_brand: "设备品牌",
  equipment_model: "设备型号",
  capacity: "装机容量",
  other: "其他文字",
};

export function baseName(file: string): string {
  return file.split(/[\\/]/).pop() ?? file;
}

/** 归一化角点 [x0, y0, x1, y1]，越界会被夹回 [0,1] */
export function boxNumbers(
  bbox?: number[] | null,
): [number, number, number, number] | null {
  if (!bbox || bbox.length !== 4) return null;
  const values = bbox.map((item) => Number(item));
  if (values.some((item) => !Number.isFinite(item))) return null;
  let [x0, y0, x1, y1] = values;
  if (x1 < x0) [x0, x1] = [x1, x0];
  if (y1 < y0) [y0, y1] = [y1, y0];
  const clamp = (value: number) => Math.min(Math.max(value, 0), 1);
  x0 = clamp(x0);
  y0 = clamp(y0);
  x1 = clamp(x1);
  y1 = clamp(y1);
  if (x1 - x0 < 0.002 || y1 - y0 < 0.002) return null;
  return [x0, y0, x1, y1];
}

export function boxStyle(bbox?: number[] | null) {
  const numbers = boxNumbers(bbox);
  if (!numbers) return null;
  const [x0, y0, x1, y1] = numbers;
  return {
    left: `${x0 * 100}%`,
    top: `${y0 * 100}%`,
    width: `${(x1 - x0) * 100}%`,
    height: `${(y1 - y0) * 100}%`,
  };
}

/** 照片在容器里真正画出来的矩形（像素，相对容器左上角） */
export interface DrawRect {
  x: number;
  y: number;
  w: number;
  h: number;
  cw: number;
  ch: number;
}

/**
 * 算出照片在容器里的真实显示矩形。
 *
 * 这一条是标注框能不能对齐的关键。标注的 bbox 是**相对照片**的归一化坐标，
 * 而 `object-cover` 会把照片裁掉一部分再放大、`object-contain` 会留白居中，
 * 两种情况下照片都不等于容器。直接拿 bbox 乘容器尺寸必然错位。
 * 先算出照片画在哪、多大，再映射坐标才是对的。
 */
export function drawRectFor(
  fit: "cover" | "contain",
  cw: number,
  ch: number,
  iw: number,
  ih: number,
): DrawRect | null {
  if (!cw || !ch || !iw || !ih) return null;
  const scale = fit === "cover" ? Math.max(cw / iw, ch / ih) : Math.min(cw / iw, ch / ih);
  const w = iw * scale;
  const h = ih * scale;
  return { x: (cw - w) / 2, y: (ch - h) / 2, w, h, cw, ch };
}

/** 归一化角点 → 容器内的像素矩形 */
export function markRectFor(bbox: number[] | null | undefined, rect: DrawRect) {
  const numbers = boxNumbers(bbox);
  if (!numbers) return null;
  const [x0, y0, x1, y1] = numbers;
  return {
    left: rect.x + x0 * rect.w,
    top: rect.y + y0 * rect.h,
    width: (x1 - x0) * rect.w,
    height: (y1 - y0) * rect.h,
  };
}

/** 用大白话描述位置，核保人不看坐标也能对上 */
export function positionText(bbox?: number[] | null): string {
  const numbers = boxNumbers(bbox);
  if (!numbers) return "位置未记录";
  const [x0, y0, x1, y1] = numbers;
  const horizontal = (x0 + x1) / 2 < 0.34 ? "左" : (x0 + x1) / 2 > 0.66 ? "右" : "中";
  const vertical = (y0 + y1) / 2 < 0.34 ? "上" : (y0 + y1) / 2 > 0.66 ? "下" : "中";
  return `${vertical}${horizontal} · 横 ${Math.round(x0 * 100)}%–${Math.round(x1 * 100)}% / 纵 ${Math.round(y0 * 100)}%–${Math.round(y1 * 100)}%`;
}

/** 照片文件名 → 相对项目根的路径（后端据此取图） */
export function buildPhotoIndex(materials: MaterialResult[]): Record<string, string> {
  const index: Record<string, string> = {};
  for (const material of materials) {
    for (const file of material.files ?? []) {
      const base = baseName(file);
      if (IMAGE_EXT.test(base)) index[base] = file;
    }
  }
  return index;
}

export function photoUrl(relativePath: string): string {
  return `/api/case-file?path=${encodeURIComponent(relativePath)}`;
}

/** 按照片文件名归并识别信息 */
export function marksByFile(marks: PhotoMark[] | undefined): Record<string, PhotoMark[]> {
  const grouped: Record<string, PhotoMark[]> = {};
  for (const mark of marks ?? []) {
    const name = baseName(mark.file);
    (grouped[name] ??= []).push(mark);
  }
  return grouped;
}

export function confidenceText(value?: number | null): string {
  return typeof value === "number" ? `${Math.round(value * 100)}%` : "—";
}
