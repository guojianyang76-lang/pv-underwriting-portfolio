import path from "node:path";

/**
 * 材料文件路径的解析规则（服务端共用）。
 *
 * `case-file` 与 `case-file/exists` 两个接口都要用同一套规则：
 * 报告里的路径有两种写法——本机材料包是相对路径（tmp/eval/A/x.jpg），
 * 网页上传的是绝对路径（C:/.../tmp/uploads/case-x/M1/x.jpg）。
 * 统一在 "tmp" 这一段之后截断，再用固定根目录拼接，路径就跑不出 tmp。
 */
export const ALLOWED_ROOT = path.join(process.cwd(), "tmp");

export function toRelativePath(raw: string): string | null {
  const normalized = raw.trim().replace(/\\/g, "/").replace(/^\/+/, "");
  const marker = "/tmp/";
  const index = normalized.toLowerCase().lastIndexOf(marker);
  if (index >= 0) return normalized.slice(index + marker.length);
  if (normalized.toLowerCase().startsWith("tmp/")) return normalized.slice(4);
  // 既没有 tmp 前缀、又带盘符的绝对路径，说明不在案件目录里
  if (/:/.test(normalized)) return null;
  return normalized;
}

export function resolveCaseFile(raw: string): string | null {
  const relative = toRelativePath(raw);
  if (relative === null) return null;
  const resolved = path.resolve(ALLOWED_ROOT, relative);
  if (resolved !== ALLOWED_ROOT && !resolved.startsWith(ALLOWED_ROOT + path.sep)) {
    return null;
  }
  return resolved;
}
