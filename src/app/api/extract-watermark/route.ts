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
 * 一键导入的"全景照水印抽取"：识别电站全景照水印里的公司名 / 地址，
 * 返回投保字段。只抽取、只填充，不跑核保。
 */
export async function POST(request: Request) {
  let form: FormData;
  try {
    form = await request.formData();
  } catch {
    return NextResponse.json({ error: "请求格式不正确" }, { status: 400 });
  }

  const file = form.get("file") as File | null;
  if (!file || !IMAGE_RE.test(file.name)) {
    return NextResponse.json(
      { error: "只支持 jpg / png / webp / bmp 格式的全景照" },
      { status: 400 },
    );
  }
  if (file.size > MAX_FILE_BYTES) {
    return NextResponse.json({ error: "全景照超过 20MB" }, { status: 413 });
  }
  if (!hasModelKey()) {
    return NextResponse.json(
      { error: "本机没有配置模型密钥，无法识别全景照水印，请手动填写投保信息。" },
      { status: 503 },
    );
  }

  const batchId = `wm-${Date.now().toString(36)}`;
  const dir = path.join(process.cwd(), "tmp", "import-classify", batchId);
  const target = path.join(dir, path.basename(file.name) || "panorama.jpg");

  try {
    await fs.mkdir(dir, { recursive: true });
    await fs.writeFile(target, Buffer.from(await file.arrayBuffer()));

    const python = process.env.PYTHON_BIN || "python";
    const { stdout } = await execFileAsync(
      python,
      [
        path.join(process.cwd(), "scripts", "extract_watermark_fields.py"),
        target,
      ],
      {
        cwd: process.cwd(),
        timeout: 10 * 60 * 1000,
        windowsHide: true,
        env: { ...process.env },
      },
    );

    const fields = JSON.parse(stdout) as Record<string, string>;
    return NextResponse.json({ fields });
  } catch (error) {
    const detail = error instanceof Error ? error.message : String(error);
    return NextResponse.json(
      { error: `全景照水印抽取失败：${detail.slice(0, 200)}` },
      { status: 500 },
    );
  } finally {
    await fs.rm(dir, { recursive: true, force: true }).catch(() => {});
  }
}
