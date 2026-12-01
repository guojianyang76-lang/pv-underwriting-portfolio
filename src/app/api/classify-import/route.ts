import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import fs from "node:fs/promises";
import path from "node:path";
import { promisify } from "node:util";

import { NextResponse } from "next/server";

export const runtime = "nodejs";
export const maxDuration = 300;

const execFileAsync = promisify(execFile);

const IMAGE_RE = /\.(jpe?g|png|webp|bmp)$/i;
const MAX_FILE_BYTES = 20 * 1024 * 1024;

function hasModelKey(): boolean {
  if (
    process.env.OPENCODE_API_KEY ||
    process.env.OPENCODE_CLI ||
    process.env.VLM_API_KEY ||
    process.env.GLM_API_KEY
  ) {
    return true;
  }
  try {
    return existsSync(path.join(process.cwd(), ".env.local"));
  } catch {
    return false;
  }
}

/**
 * 一键导入的"内容分类"兜底：文件名认不出归属时，把图片交给视觉模型看内容，
 * 返回 文件名 → 材料编号（M1-M8 或 null） 的映射。只做分类，不做核保。
 */
export async function POST(request: Request) {
  let form: FormData;
  try {
    form = await request.formData();
  } catch {
    return NextResponse.json({ error: "请求格式不正确" }, { status: 400 });
  }

  const files = (form.getAll("files") as File[]).filter((file) =>
    IMAGE_RE.test(file.name),
  );
  if (files.length === 0) {
    return NextResponse.json({ result: {} });
  }

  if (!hasModelKey()) {
    return NextResponse.json(
      {
        error:
          "本机没有配置模型密钥，无法按图片内容自动分类。分不出的文件可在「未识别归类」区手动拖动到对应板块。",
      },
      { status: 503 },
    );
  }

  const batchId = `import-${Date.now().toString(36)}`;
  const dir = path.join(process.cwd(), "tmp", "import-classify", batchId);

  try {
    await fs.mkdir(dir, { recursive: true });
    for (const file of files) {
      if (file.size > MAX_FILE_BYTES) continue;
      const safeName = path.basename(file.name) || "photo";
      await fs.writeFile(
        path.join(dir, safeName),
        Buffer.from(await file.arrayBuffer()),
      );
    }

    const python = process.env.PYTHON_BIN || "python";
    const { stdout } = await execFileAsync(
      python,
      [
        path.join(process.cwd(), "scripts", "classify_import.py"),
        dir,
        "--tier",
        "fast",
      ],
      {
        cwd: process.cwd(),
        timeout: 10 * 60 * 1000,
        windowsHide: true,
        env: { ...process.env },
      },
    );

    const result = JSON.parse(stdout) as Record<string, string | null>;
    return NextResponse.json({ result });
  } catch (error) {
    const detail = error instanceof Error ? error.message : String(error);
    return NextResponse.json(
      { error: `内容分类失败：${detail.slice(0, 200)}` },
      { status: 500 },
    );
  } finally {
    await fs.rm(dir, { recursive: true, force: true }).catch(() => {});
  }
}
