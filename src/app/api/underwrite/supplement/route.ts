import { execFile } from "node:child_process";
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

/** 只允许补充本机案件目录（新建上传或预置决赛案件），不接受任意路径。 */
function resolveCaseDir(source: string): string | null {
  if (!/^tmp\/(uploads|eval)\/[^/]+$/.test(source)) return null;
  const normalized = source.replace(/\\/g, "/");
  if (normalized.includes("..")) return null;
  return path.join(process.cwd(), normalized);
}

/** 预置决赛案件的报告在 public/reports 里，补传后要把新报告同步回去。 */
async function syncPublicReport(source: string, report: Record<string, unknown>): Promise<void> {
  const publicDir = path.join(process.cwd(), "public", "reports");
  const indexFile = path.join(publicDir, "index.json");
  let names: string[];
  try {
    names = await fs.readdir(publicDir);
  } catch {
    return;
  }
  for (const name of names) {
    if (name === "index.json" || !name.endsWith(".json")) continue;
    const file = path.join(publicDir, name);
    try {
      const existing = JSON.parse(await fs.readFile(file, "utf-8")) as Record<string, unknown>;
      if (String(existing.source ?? "").replace(/\\/g, "/") !== source) continue;
      await fs.writeFile(file, JSON.stringify(report, null, 2), "utf-8");
      const id = name.slice(0, -5);
      const index = JSON.parse(await fs.readFile(indexFile, "utf-8")) as {
        cases?: Array<Record<string, unknown>>;
      };
      const item = (index.cases ?? []).find((entry) => entry.id === id);
      const overall = (report.overall ?? {}) as Record<string, unknown>;
      const counts = (overall.counts ?? {}) as Record<string, unknown>;
      const conclusion = (report.conclusion ?? {}) as Record<string, unknown>;
      const applicant = (report.applicant ?? {}) as Record<string, unknown>;
      if (item) {
        item.decision = report.decision;
        item.materials = counts.materials;
        item.checks = counts.checks;
        item.risk_points = counts.risk_points;
        item.requires_more_material = overall.requires_more_material;
        item.consistency_alert = Boolean(overall.consistency_alert);
        item.data_version = conclusion.version;
        item.generated_at = conclusion.generated_at;
        item.insured_name = applicant.insured_name ?? "";
        item.insured_address = applicant.insured_address ?? "";
        await fs.writeFile(indexFile, JSON.stringify(index, null, 2), "utf-8");
      }
      return;
    } catch {
      continue;
    }
  }
}

export async function POST(request: Request) {
  let form: FormData;
  try {
    form = await request.formData();
  } catch {
    return NextResponse.json({ error: "请求格式不正确" }, { status: 400 });
  }

  const source = String(form.get("source") ?? "");
  const material = String(form.get("material") ?? "").toUpperCase();
  const files = form.getAll("files") as File[];
  let applicantPatch: Record<string, string> = {};
  try {
    applicantPatch = JSON.parse(
      String(form.get("applicant") ?? "{}"),
    ) as Record<string, string>;
  } catch {
    applicantPatch = {};
  }

  if (!ALLOWED_MATERIALS.has(material)) {
    return NextResponse.json({ error: `未知的材料编号：${material}` }, { status: 400 });
  }
  if (files.length === 0 && Object.keys(applicantPatch).length === 0) {
    return NextResponse.json(
      { error: "还没有选择要补充的文件，也没有填写需要补充的投保信息" },
      { status: 400 },
    );
  }

  const caseDir = resolveCaseDir(source);
  if (!caseDir) {
    return NextResponse.json({ error: "只能补充本机上传过的案件" }, { status: 400 });
  }

  try {
    await fs.stat(path.join(caseDir, "case.json"));
  } catch {
    return NextResponse.json({ error: "该案件不存在或已清理" }, { status: 404 });
  }

  try {
    // 更新投保信息（只更新非空字段，不覆盖已有内容）
    if (Object.keys(applicantPatch).length > 0) {
      const caseFile = path.join(caseDir, "case.json");
      const caseMeta = JSON.parse(await fs.readFile(caseFile, "utf-8")) as {
        applicant?: Record<string, string>;
      };
      const current = caseMeta.applicant ?? {};
      for (const [key, value] of Object.entries(applicantPatch)) {
        const text = String(value ?? "").trim();
        if (text) current[key] = text;
      }
      caseMeta.applicant = current;
      await fs.writeFile(caseFile, JSON.stringify(caseMeta, null, 2), "utf-8");
    }

    if (files.length > 0) {
      const materialDir = path.join(caseDir, material);
      await fs.mkdir(materialDir, { recursive: true });
      const existing = (await fs.readdir(materialDir)).filter(
        (name) => !name.startsWith("."),
      );
      let counter = existing.length;

      for (const file of files) {
        if (file.size > MAX_FILE_BYTES) {
          return NextResponse.json(
            { error: `${file.name} 超过 20MB，请压缩后再上传` },
            { status: 413 },
          );
        }
        counter += 1;
        const extension = path.extname(file.name).toLowerCase();
        const safeName = `${material}-${String(counter).padStart(2, "0")}-${
          MATERIAL_SHORT[material] ?? material
        }${extension}`;
        await fs.writeFile(
          path.join(materialDir, safeName),
          Buffer.from(await file.arrayBuffer()),
        );
      }
    }

    const reportPath = path.join(caseDir, "report.json");
    const python = process.env.PYTHON_BIN || "python";
    try {
      await execFileAsync(
        python,
        [
          path.join(process.cwd(), "scripts", "run_case.py"),
          caseDir,
          "--out",
          reportPath,
        ],
        { cwd: process.cwd(), timeout: 10 * 60 * 1000, windowsHide: true },
      );
    } catch (error) {
      const detail = error instanceof Error ? error.message : String(error);
      return NextResponse.json(
        { error: `补传后重新核保失败：${detail.slice(0, 300)}` },
        { status: 500 },
      );
    }

    const report = JSON.parse(await fs.readFile(reportPath, "utf-8")) as Record<
      string,
      unknown
    >;
    report.source = source;
    if (source.startsWith("tmp/eval/")) {
      await syncPublicReport(source, report);
    }
    return NextResponse.json(report);
  } catch (error) {
    const detail = error instanceof Error ? error.message : String(error);
    return NextResponse.json(
      { error: `补传处理失败：${detail.slice(0, 300)}` },
      { status: 500 },
    );
  }
}
