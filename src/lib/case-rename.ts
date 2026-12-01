/** 案件列表的自定义命名：只存在本机浏览器，键是案件 id。 */

const KEY = "pv-underwriting:renames";

export function loadRenames(): Record<string, string> {
  if (typeof window === "undefined") return {};
  try {
    const raw = window.localStorage.getItem(KEY);
    const parsed = raw ? (JSON.parse(raw) as unknown) : {};
    return parsed && typeof parsed === "object" ? (parsed as Record<string, string>) : {};
  } catch {
    return {};
  }
}

export function saveRenames(renames: Record<string, string>): void {
  try {
    window.localStorage.setItem(KEY, JSON.stringify(renames));
  } catch {
    // 存储不可用时静默降级：命名只影响展示，不阻塞流程
  }
}
