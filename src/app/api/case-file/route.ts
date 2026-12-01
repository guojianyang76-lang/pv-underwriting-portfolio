import fs from "node:fs/promises";
import path from "node:path";

import { NextResponse } from "next/server";

import { ALLOWED_ROOT, resolveCaseFile } from "@/lib/case-file-path";

export const runtime = "nodejs";

/**
 * 把案件材料里的照片发给前端，供核保人核对识别来源。
 *
 * 这是本机演示系统，材料全部落在项目的 tmp/ 下（新建核保的上传件在
 * tmp/uploads/<案件>/，评审材料包在 tmp/eval/<案件>/）。接口只允许读 tmp/ 内的文件，
 * 解析后的绝对路径必须落在该目录里，防止用 ../ 之类的路径读到项目外的文件。
 */
const CONTENT_TYPES: Record<string, string> = {
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".png": "image/png",
  ".webp": "image/webp",
  ".bmp": "image/bmp",
};

export async function GET(request: Request) {
  const requestUrl = new URL(request.url);
  const raw = requestUrl.searchParams.get("path") ?? "";
  const asDownload = requestUrl.searchParams.get("download") === "1";

  if (!raw) {
    return NextResponse.json({ error: "缺少 path 参数" }, { status: 400 });
  }

  const resolved = resolveCaseFile(raw) ?? "";
  if (resolved !== ALLOWED_ROOT && !resolved.startsWith(ALLOWED_ROOT + path.sep)) {
    return NextResponse.json(
      { error: "只允许读取本机案件目录（tmp）下的材料文件" },
      { status: 403 },
    );
  }

  try {
    const data = await fs.readFile(resolved);
    const contentType =
      CONTENT_TYPES[path.extname(resolved).toLowerCase()] ??
      "application/octet-stream";
    const headers: Record<string, string> = {
      "Content-Type": contentType,
      "Cache-Control": "private, max-age=30",
    };
    if (asDownload) {
      const filename = encodeURIComponent(path.basename(resolved));
      headers["Content-Disposition"] = `attachment; filename*=UTF-8''${filename}`;
    }
    return new NextResponse(new Uint8Array(data), {
      headers,
    });
  } catch {
    return NextResponse.json(
      { error: "文件不存在或已清理，请重新上传材料" },
      { status: 404 },
    );
  }
}
