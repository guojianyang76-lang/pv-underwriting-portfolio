import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import fs from "node:fs/promises";
import path from "node:path";
import { promisify } from "node:util";

import { NextResponse } from "next/server";

export const runtime = "nodejs";
export const maxDuration = 300;

const execFileAsync = promisify(execFile);

/**
 * 导出 PDF 版核保报告。
 *
 * 网页适合交互（点开看细节），但核保人要的是一份**能直接打印、按固定顺序读完**的
 * 正式报告。这里不重写一套排版，而是直接调用 scripts/build_pdf_report.py，
 * 保证网页和 PDF 用的是同一份报告数据、同一套口径。
 */

interface Body {
  source?: string;
  id?: string;
  caseId?: string;
  review?: Record<string, unknown>;
  verdicts?: Record<string, string>;
}

/** 只接受 tmp 下"一层目录"的案件位置，杜绝用 ../ 读到别处 */
function resolveLocalCase(source: string): { report: string; roots: string[] } | null {
  const normalized = source.replace(/\\/g, "/").replace(/^\.\//, "").replace(/\/+$/, "");
  const match = /^tmp\/(eval|uploads)\/([^/]+)$/.exec(normalized);
  if (!match) return null;
  const [, folder, entry] = match;
  if (entry.includes("..") || entry.includes("/") || entry.includes("\\")) return null;
  const dir = path.join(process.cwd(), "tmp", folder, entry);
  return { report: path.join(dir, "report.json"), roots: [dir, process.cwd()] };
}

async function exists(file: string): Promise<boolean> {
  try {
    return (await fs.stat(file)).isFile();
  } catch {
    return false;
  }
}

export async function POST(request: Request) {
  let body: Body;
  try {
    body = (await request.json()) as Body;
  } catch {
    return NextResponse.json({ error: "请求体不是合法 JSON" }, { status: 400 });
  }

  let reportPath: string | null = null;
  let photoRoots: string[] = [];

  const local = body.source ? resolveLocalCase(body.source) : null;
  if (local && (await exists(local.report))) {
    reportPath = local.report;
    photoRoots = local.roots;
  } else if (body.id && /^[a-zA-Z0-9._-]+$/.test(body.id)) {
    const candidate = path.join(process.cwd(), "public", "reports", `${body.id}.json`);
    if (await exists(candidate)) reportPath = candidate;
  }

  if (!reportPath) {
    return NextResponse.json(
      { error: "这个案件没有可导出的报告文件，请先在网页上重新生成一次" },
      { status: 404 },
    );
  }

  const stamp = (await fs.stat(reportPath)).mtimeMs;
  // 生成脚本改了，旧缓存也要失效：把脚本 mtime 一并算进缓存键
  const scriptStamp = Math.round(
    (
      await fs.stat(path.join(process.cwd(), "scripts", "build_pdf_report.py"))
    ).mtimeMs,
  );
  const cacheDir = path.join(process.cwd(), "tmp", "pdf");
  const token = Buffer.from(reportPath).toString("base64url").slice(-24);
  const reviewHash =
    body.review || body.verdicts
      ? createHash("sha1")
          .update(JSON.stringify({ review: body.review, verdicts: body.verdicts }))
          .digest("hex")
          .slice(0, 12)
      : "";
  const pdfPath = path.join(
    cacheDir,
    `${token}-${Math.round(stamp)}-v${scriptStamp}${
      reviewHash ? `-${reviewHash}` : ""
    }.pdf`,
  );

  if (!(await exists(pdfPath))) {
    await fs.mkdir(cacheDir, { recursive: true });
    const python = process.env.PYTHON_BIN || "python";
    const reviewPayload =
      body.review || body.verdicts
        ? {
            ...(body.review ?? {}),
            verdicts: body.verdicts ?? {},
            generated_at: new Date().toLocaleString("zh-CN", { hour12: false }),
          }
        : null;
    const reviewFile = path.join(cacheDir, `${token}-review.json`);
    if (reviewPayload) {
      await fs.writeFile(reviewFile, JSON.stringify(reviewPayload), "utf-8");
    }
    const args = [
      path.join(process.cwd(), "scripts", "build_pdf_report.py"),
      reportPath,
      "--out",
      pdfPath,
      ...photoRoots.flatMap((root) => ["--photo-root", root]),
      ...(reviewPayload ? ["--review-json", reviewFile] : []),
    ];
    try {
      await execFileAsync(python, args, {
        cwd: process.cwd(),
        timeout: 4 * 60 * 1000,
        windowsHide: true,
      });
    } catch (error) {
      const detail = error instanceof Error ? error.message : String(error);
      const missingPython = detail.includes("ENOENT");
      return NextResponse.json(
        {
          error: missingPython
            ? "服务器上找不到 python 命令，无法生成 PDF"
            : `PDF 生成失败：${detail.slice(0, 300)}`,
        },
        { status: 500 },
      );
    }
  }

  const data = await fs.readFile(pdfPath);
  const name = `${(body.caseId || "核保报告").replace(/[\\/:*?"<>|]/g, "_")}.pdf`;
  return new NextResponse(new Uint8Array(data), {
    headers: {
      "Content-Type": "application/pdf",
      "Content-Disposition": `attachment; filename="report.pdf"; filename*=UTF-8''${encodeURIComponent(name)}`,
      "Cache-Control": "no-store",
    },
  });
}
