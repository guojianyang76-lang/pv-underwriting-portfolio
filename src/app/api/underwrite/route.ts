import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import fs from "node:fs/promises";
import path from "node:path";
import { promisify } from "node:util";

import { NextResponse } from "next/server";

export const runtime = "nodejs";
export const maxDuration = 300;

const execFileAsync = promisify(execFile);

const ALLOWED_MATERIALS = new Set([
  "M1",
  "M2",
  "M3",
  "M4",
  "M5",
  "M6",
  "M7",
  "M8",
]);
const MAX_FILE_BYTES = 20 * 1024 * 1024;
// 上传后按材料归位命名：M{编号}-{序号}-{材料名}，序号补零保证顺位排序
const MATERIAL_SHORT: Record<string, string> = {
  M1: "电站全景照",
  M2: "屋顶连接处",
  M3: "女儿墙照片",
  M4: "屋顶下车间",
  M5: "备案证与并网许可",
  M6: "电气系统与防雷接地",
  M7: "逆变器及汇流箱",
  M8: "监控区域照片",
};
// 一次上传要现场识别，给足时间：10 张全新照片实测 175 秒，
// 手机原图或张数多的时候会更久；给短了会在半路被掐断，白等一场
const UNDERWRITE_TIMEOUT_MS = 10 * 60 * 1000;
// 官方单套材料 ≤ 3 分钟：留 15 秒给规则判定与报告组装。
// 到点未识别完的照片按缺失材料处理、结论降为「建议补材」，绝不无限等模型。
const CASE_DEADLINE_SECONDS = 165;
// 全新照片超过这个数时换快速档并提高并发，保证 3 分钟内出完整结论
const FAST_TIER_PHOTO_THRESHOLD = 8;

/**
 * 本机有没有可用的模型密钥。
 *
 * 为什么要提前问：材料包按规范不带密钥，包内那份程序只挂着
 * 「本机 OpenCode 客户端」这条免费通道——一张没识别过的照片要磨 90 秒，
 * 九张能拖到七分钟以上，最后还会被超时掐掉。与其让人对着转圈干等，
 * 不如一开始就说清楚该怎么办。
 */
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

interface ManifestItem {
  material: string;
  name: string;
}

export async function POST(request: Request) {
  let form: FormData;
  try {
    form = await request.formData();
  } catch {
    return NextResponse.json({ error: "请求格式不正确" }, { status: 400 });
  }

  const applicant = JSON.parse(String(form.get("applicant") ?? "{}")) as Record<
    string,
    string
  >;
  const manifest = JSON.parse(String(form.get("manifest") ?? "[]")) as ManifestItem[];
  const files = form.getAll("files") as File[];

  if (files.length === 0) {
    return NextResponse.json({ error: "还没有上传任何材料" }, { status: 400 });
  }
  if (files.length !== manifest.length) {
    return NextResponse.json(
      { error: "文件与材料清单数量不匹配" },
      { status: 400 },
    );
  }
  if (!hasModelKey()) {
    return NextResponse.json(
      {
        error:
          "这份程序里没有配置模型密钥，无法识别刚上传的全新材料。三种办法任选一种：" +
          "① 把仓库根目录的 .env.local 复制到本程序的 01-源代码 目录，重启后再传；" +
          "② 改用仓库那份程序启动（仓库里有 .env.local）；" +
          "③ 先用左侧预置的四套案件演示——它走随包提供的识别缓存，不需要密钥。",
      },
      { status: 503 },
    );
  }

  const caseId = `case-${Date.now().toString(36)}`;
  const caseDir = path.join(process.cwd(), "tmp", "uploads", caseId);

  try {
    await fs.mkdir(caseDir, { recursive: true });
    const counters: Record<string, number> = {};

    for (let index = 0; index < files.length; index += 1) {
      const item = manifest[index];
      const file = files[index];

      if (!item || !ALLOWED_MATERIALS.has(item.material)) {
        return NextResponse.json(
          { error: `未知的材料编号：${item?.material ?? "空"}` },
          { status: 400 },
        );
      }
      if (file.size > MAX_FILE_BYTES) {
        return NextResponse.json(
          { error: `${file.name} 超过 20MB，请压缩后再上传` },
          { status: 413 },
        );
      }

      // 归位命名：编号 + 序号 + 材料名，不采用用户原始文件名（可能带路径或不规范）
      counters[item.material] = (counters[item.material] ?? 0) + 1;
      const sequence = String(counters[item.material]).padStart(2, "0");
      const extension = path.extname(file.name).toLowerCase();
      const safeName = `${item.material}-${sequence}-${
        MATERIAL_SHORT[item.material] ?? item.material
      }${extension}`;
      const target = path.join(caseDir, item.material, safeName);
      await fs.mkdir(path.dirname(target), { recursive: true });
      await fs.writeFile(target, Buffer.from(await file.arrayBuffer()));
    }

    const title = applicant.insured_name
      ? `${applicant.insured_name}（本次提交）`
      : `本次提交 ${caseId}`;
    await fs.writeFile(
      path.join(caseDir, "case.json"),
      JSON.stringify({ case_id: title, applicant }, null, 2),
      "utf-8",
    );

    const reportPath = path.join(caseDir, "report.json");
    const python = process.env.PYTHON_BIN || "python";
    const photoCount = files.filter((file) =>
      /\.(jpe?g|png|webp|bmp)$/i.test(file.name),
    ).length;
    const fastTier = photoCount > FAST_TIER_PHOTO_THRESHOLD;

    try {
      await execFileAsync(
        python,
        [
          path.join(process.cwd(), "scripts", "run_case.py"),
          caseDir,
          "--out",
          reportPath,
          "--tier",
          fastTier ? "fast" : "balanced",
          "--deadline",
          String(CASE_DEADLINE_SECONDS),
        ],
        {
          cwd: process.cwd(),
          timeout: UNDERWRITE_TIMEOUT_MS,
          windowsHide: true,
          env: {
            ...process.env,
            // 照片多时放开并发闸门；默认 5 是为防限流设的保守值
            MODEL_MAX_CONCURRENCY: fastTier ? "8" : "5",
          },
        },
      );
    } catch (error) {
      const detail =
        error instanceof Error ? error.message : String(error);
      const missingPython = detail.includes("ENOENT");
      const timedOut = /timed? ?out|killed|ETIMEDOUT/i.test(detail);
      return NextResponse.json(
        {
          error: missingPython
            ? "服务器上找不到 python 命令，无法执行识别流水线"
            : timedOut
              ? "识别超过 10 分钟没有跑完，已中止。全新照片识别本来就要一两分钟，如果照片特别大或张数多，建议分两批上传；已经识别过的照片下次会直接走缓存。"
              : `识别流水线执行失败：${detail.slice(0, 300)}`,
        },
        { status: 500 },
      );
    }

    const report = JSON.parse(await fs.readFile(reportPath, "utf-8")) as Record<
      string,
      unknown
    >;
    report.label = "本次提交";
    report.source = path.join("tmp/uploads", caseId);
    report.case_id = title;

    return NextResponse.json(report);
  } catch (error) {
    const detail = error instanceof Error ? error.message : String(error);
    return NextResponse.json(
      { error: `处理失败：${detail.slice(0, 300)}` },
      { status: 500 },
    );
  }
}
