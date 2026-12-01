import fs from "node:fs";
import path from "node:path";

import Workbench from "@/components/Workbench";
import { toIndexItem } from "@/lib/case-index";
import type { MaterialCatalogItem } from "@/lib/material-types";
import type { CaseIndexItem, Report } from "@/lib/report-types";

/**
 * 首页读取规则引擎生成的数据（public/reports/ 与 public/rules-materials.json）。
 * 数据由 `python scripts/build_reports.py` 生成，前端只做展示与上传，
 * 判定逻辑全部在 Python 侧的规则引擎里。
 */

// 本地案件（tmp 下的材料包）是运行时才跑出来的，页面必须按请求实时读取目录，
// 不能在构建时固化，否则新跑完的案件刷新也看不到。
// 线上静态演示版没有运行时服务，`node scripts/build_static_demo.mjs` 会在构建期间
// 把这一行临时换成 force-static（静态导出不接受 force-dynamic）。
export const dynamic = "force-dynamic";

function readJson<T>(file: string): T | null {
  try {
    return JSON.parse(fs.readFileSync(file, "utf8")) as T;
  } catch (error) {
    console.error(`[data] 读取失败：${file}`, error);
    return null;
  }
}

/**
 * 收集本机跑过的材料包报告：tmp/eval/<包名>/report.json 与 tmp/uploads/<案件>/report.json。
 *
 * 这样演示时不用在现场重新上传识别一遍——先本地跑好，打开网页就能看到
 * 带照片定位的完整报告。照片仍留在 tmp 下，不进入 public/，不随静态演示版外发。
 */
function loadLocalCase(
  dir: string,
  entry: string,
): { id: string; report: Report; created_at: number } | null {
  const reportFile = path.join(dir, entry, "report.json");
  if (!fs.existsSync(reportFile)) return null;
  const report = readJson<Report>(reportFile);
  if (!report) return null;
  // 用 case.json 的创建时间，而不是 report.json 的修改时间。
  // 同步/重跑会重写 report.json，拿它排序会把所有案件的时间刷成同一刻，
  // 新项目就会掉到列表中间；case.json 在上传时写入，之后不再改。
  let created_at = 0;
  const caseFile = path.join(dir, entry, "case.json");
  for (const candidate of [caseFile, reportFile]) {
    try {
      created_at = fs.statSync(candidate).mtimeMs;
      break;
    } catch {
      // 继续尝试下一个时间来源
    }
  }

  const isEval = path.basename(dir) === "eval";
  const applicant = report.applicant ?? {};
  const company = String(applicant.insured_name ?? "").trim();
  // 本机新建核保案件优先显示投保公司名称，找不到才退回案件编号。
  report.label = isEval
    ? `评审材料包 ${entry}`
    : company || report.case_id || entry;
  report.source = path.join(path.basename(path.dirname(dir)), path.basename(dir), entry);
  return { id: `local-${path.basename(dir)}-${entry}`, report, created_at };
}

function loadLocalCases(): { cases: CaseIndexItem[]; reports: Record<string, Report> } {
  const cases: CaseIndexItem[] = [];
  const reports: Record<string, Report> = {};

  for (const folder of ["eval", "uploads"]) {
    const dir = path.join(process.cwd(), "tmp", folder);
    if (!fs.existsSync(dir)) continue;
    for (const entry of fs.readdirSync(dir)) {
      // 决赛材料案件已经注册在 public/reports/index.json 里，
      // 跳过 tmp/eval/final-*，避免左侧列表出现同名重复项。
      if (entry.startsWith("final-")) continue;
      const loaded = loadLocalCase(dir, entry);
      if (!loaded) continue;
      reports[loaded.id] = loaded.report;
      cases.push({
        ...toIndexItem(loaded.id, loaded.report, loaded.created_at),
        label: loaded.report.label ?? entry,
      });
    }
  }

  return { cases, reports };
}

function loadData(): {
  cases: CaseIndexItem[];
  reports: Record<string, Report>;
  materials: MaterialCatalogItem[];
} {
  const publicDir = path.join(process.cwd(), "public");
  const indexFile = path.join(publicDir, "reports", "index.json");

  const index = fs.existsSync(indexFile)
    ? readJson<{ cases?: CaseIndexItem[] }>(indexFile)
    : null;
  const cases = Array.isArray(index?.cases) ? index.cases : [];

  const reports: Record<string, Report> = {};
  for (const item of cases) {
    const file = path.join(publicDir, "reports", `${item.id}.json`);
    if (!fs.existsSync(file)) continue;
    const report = readJson<Report>(file);
    if (report) {
      reports[item.id] = report;
      // 预置案件没有真实“新建时间”，不要拿同步脚本刚写过的 report.json
      // mtime 来排，否则预置案件会排到新上传案件前面。没有显式时间就按 0。
      item.created_at = item.created_at ?? 0;
    }
  }

  const catalog = readJson<{ materials?: MaterialCatalogItem[] }>(
    path.join(publicDir, "rules-materials.json"),
  );
  const local = loadLocalCases();

  // 预置的四套材料包同时也放在 tmp/eval 下（网页按相对路径取照片要读那里），
  // 本地扫描会再扫到一遍，这里按 case_id 去重，避免左侧列表里出现两份。
  const presetCaseIds = new Set(cases.map((item) => item.case_id));
  const localCases = local.cases.filter((item) => !presetCaseIds.has(item.case_id));
  const localIds = new Set(localCases.map((item) => item.id));
  const localReports = Object.fromEntries(
    Object.entries(local.reports).filter(([key]) => localIds.has(key)),
  );

  return {
    cases: [...localCases, ...cases],
    reports: { ...reports, ...localReports },
    materials: Array.isArray(catalog?.materials) ? catalog.materials : [],
  };
}

export default function Home() {
  const { cases, reports, materials } = loadData();
  return (
    <Workbench
      cases={cases}
      reports={reports}
      materials={materials}
    />
  );
}
