/** 人工复核勾选反馈：按案件 + 复核项 id 记录"确认 / 驳回"。 */

export type Verdict = "确认" | "驳回";

const PREFIX = "pv-underwriting:checklist:";

export function loadVerdicts(caseId: string): Record<string, Verdict> {
  if (typeof window === "undefined") return {};
  try {
    const raw = window.localStorage.getItem(PREFIX + caseId);
    const parsed = raw ? (JSON.parse(raw) as unknown) : {};
    return parsed && typeof parsed === "object"
      ? (parsed as Record<string, Verdict>)
      : {};
  } catch {
    return {};
  }
}

export function saveVerdicts(
  caseId: string,
  verdicts: Record<string, Verdict>,
): void {
  try {
    window.localStorage.setItem(PREFIX + caseId, JSON.stringify(verdicts));
  } catch {
    // 存储不可用时静默降级
  }
}
