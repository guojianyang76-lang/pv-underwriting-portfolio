/**
 * 构建「线上演示版」（纯静态，可直接部署到任意静态托管）。
 *
 * 与本地版的区别：
 * - 去掉后端接口（静态托管没有 Python 运行环境，材料上传与识别只能在本地跑）
 * - 界面隐藏「新建核保」入口，只展示预置案件
 *
 * 用法：node scripts/build_static_demo.mjs
 * 产物：out/ （把整个目录上传到静态托管即可）
 */

import { execSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const root = path.resolve(import.meta.dirname, "..");
const tmpDir = path.join(root, "tmp", "static-build");
const apiDir = path.join(root, "src", "app", "api");
const apiBackup = path.join(tmpDir, "api");
const configPath = path.join(root, "next.config.ts");
const configBackup = path.join(tmpDir, "next.config.ts");
const pagePath = path.join(root, "src", "app", "page.tsx");
const pageBackup = path.join(tmpDir, "page.tsx");

/**
 * 首页按请求实时读取本地材料包目录（tmp/eval、tmp/uploads），所以本地版是
 * force-dynamic。纯静态导出没有运行时服务，不接受 force-dynamic，构建期间
 * 临时换成 force-static——静态版本来也不含照片与上传入口。
 */
const DYNAMIC_LINE = 'export const dynamic = "force-dynamic";';
const STATIC_LINE = 'export const dynamic = "force-static";';

/**
 * 部署到子路径时（例如 GitHub Pages 的 https://<用户>.github.io/<仓库>/）
 * 需要传 basePath，否则 JS/CSS 会 404。
 * 用法：node scripts/build_static_demo.mjs /仓库名
 */
const basePath = (process.argv[2] || "").replace(/\/$/, "");

const STATIC_CONFIG = `import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "export",
  images: { unoptimized: true },
  trailingSlash: true,
  ${basePath ? `basePath: "${basePath}",\n  assetPrefix: "${basePath}",` : ""}
};

export default nextConfig;
`;

function restore() {
  if (fs.existsSync(configBackup)) {
    fs.copyFileSync(configBackup, configPath);
    fs.rmSync(configBackup);
  }
  if (fs.existsSync(apiBackup)) {
    fs.rmSync(apiDir, { recursive: true, force: true });
    fs.renameSync(apiBackup, apiDir);
  }
  if (fs.existsSync(pageBackup)) {
    fs.copyFileSync(pageBackup, pagePath);
    fs.rmSync(pageBackup);
  }
}

console.log("=== 构建线上演示版 ===");

fs.mkdirSync(tmpDir, { recursive: true });

try {
  // 1. 备份并替换构建配置
  fs.copyFileSync(configPath, configBackup);
  fs.writeFileSync(configPath, STATIC_CONFIG, "utf-8");
  console.log(
    `· 已切换为静态导出配置（output: export${basePath ? `，basePath=${basePath}` : ""}）`,
  );

  // 2. 后端接口在静态托管上无法运行，构建时先挪走
  if (fs.existsSync(apiDir)) {
    fs.rmSync(apiBackup, { recursive: true, force: true });
    fs.renameSync(apiDir, apiBackup);
    console.log("· 已暂时移除后端接口目录（静态版不包含上传功能）");
  }

  // 3. 首页改为静态渲染（静态导出不接受 force-dynamic）
  const pageSource = fs.readFileSync(pagePath, "utf-8");
  if (!pageSource.includes(DYNAMIC_LINE)) {
    throw new Error(
      `没找到首页的动态渲染声明（${DYNAMIC_LINE}），请先确认 src/app/page.tsx 的写法`,
    );
  }
  fs.copyFileSync(pagePath, pageBackup);
  fs.writeFileSync(
    pagePath,
    pageSource.replace(DYNAMIC_LINE, STATIC_LINE),
    "utf-8",
  );
  console.log("· 首页已临时切换为 force-static");

  // 4. 构建
  const runner = process.env.NPM_RUNNER || "npm";
  console.log(`· 开始构建（${runner} run build）...`);
  execSync(`${runner} run build`, {
    cwd: root,
    stdio: "inherit",
    env: { ...process.env, NEXT_PUBLIC_STATIC_DEMO: "1" },
  });

  const outDir = path.join(root, "out");
  const files = fs.existsSync(outDir)
    ? fs.readdirSync(outDir)
    : [];
  console.log(`\n· 产物目录：${outDir}`);
  console.log(`· 包含：${files.join("、")}`);
  console.log("\n把 out 目录整体上传到任意静态托管（GitHub Pages / Netlify / Vercel）即可。");
} catch (error) {
  console.error("\n构建失败：", error.message);
  process.exitCode = 1;
} finally {
  restore();
  console.log("· 已恢复原来的构建配置与后端接口");
}
