import fs from "node:fs/promises";
import path from "node:path";

import { NextResponse } from "next/server";

export const runtime = "nodejs";

/**
 * 删除一个本地上传的案件目录（tmp/uploads/<id>），用于侧边栏的"完全删除项目"。
 * 只接受 tmp/uploads 下的一层目录，且拒绝 .. 越界。
 */
export async function POST(request: Request) {
  let body: { source?: string };
  try {
    body = (await request.json()) as { source?: string };
  } catch {
    return NextResponse.json({ error: "请求格式不正确" }, { status: 400 });
  }

  const source = (body.source ?? "").replace(/\\/g, "/");
  if (!/^tmp\/uploads\/[^/]+$/.test(source) || source.includes("..")) {
    return NextResponse.json(
      { error: "只允许删除本地上传的案件目录" },
      { status: 400 },
    );
  }

  const allowedRoot = path.join(process.cwd(), "tmp", "uploads");
  const dir = path.resolve(process.cwd(), source);
  if (dir !== allowedRoot && !dir.startsWith(allowedRoot + path.sep)) {
    return NextResponse.json({ error: "非法目录" }, { status: 400 });
  }

  try {
    await fs.rm(dir, { recursive: true, force: true });
    return NextResponse.json({ ok: true });
  } catch (error) {
    const detail = error instanceof Error ? error.message : String(error);
    return NextResponse.json(
      { error: `删除失败：${detail.slice(0, 200)}` },
      { status: 500 },
    );
  }
}
