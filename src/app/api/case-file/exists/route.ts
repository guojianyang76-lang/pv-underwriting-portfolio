import fs from "node:fs/promises";

import { NextResponse } from "next/server";

import { ALLOWED_ROOT, resolveCaseFile } from "@/lib/case-file-path";

export const runtime = "nodejs";

/**
 * 批量判断材料文件是否真的存在。
 *
 * 为什么需要它：照片缩略图用懒加载，没滚动到的图片根本不会发起请求，
 * 于是"文件不存在"这件事只能等到加载失败才被发现，用户看到的是一片黑框。
 * 预置的规则样例案件（套 A/B/C/D）只有文件名、没有真实照片，正好踩这个坑。
 * 前端开局问一次，不存在的直接显示占位说明。
 */
export async function POST(request: Request) {
  let paths: unknown;
  try {
    paths = (await request.json())?.paths;
  } catch {
    return NextResponse.json({ error: "请求体不是合法 JSON" }, { status: 400 });
  }
  if (!Array.isArray(paths)) {
    return NextResponse.json({ error: "缺少 paths 数组" }, { status: 400 });
  }

  const exists: Record<string, boolean> = {};
  for (const item of paths.slice(0, 300)) {
    const raw = String(item);
    const resolved = resolveCaseFile(raw);
    if (!resolved) {
      exists[raw] = false;
      continue;
    }
    try {
      const stat = await fs.stat(resolved);
      exists[raw] = stat.isFile();
    } catch {
      exists[raw] = false;
    }
  }
  return NextResponse.json({ exists, root: ALLOWED_ROOT });
}
