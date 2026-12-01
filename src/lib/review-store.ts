/** 核保人审核留痕：只存在本机浏览器里，案件 id 作键。 */
export interface ReviewRecord {
  decision: string;
  comment: string;
  reviewer: string;
  submittedAt: string;
}

const PREFIX = "pv-underwriting:review:";

export function loadReview(caseId: string): ReviewRecord | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(PREFIX + caseId);
    return raw ? (JSON.parse(raw) as ReviewRecord) : null;
  } catch {
    return null;
  }
}

export function saveReview(caseId: string, record: ReviewRecord): void {
  try {
    window.localStorage.setItem(PREFIX + caseId, JSON.stringify(record));
  } catch {
    // 存储不可用时静默降级：审核结果只影响展示，不阻塞流程
  }
}

/** 已提交过人工审核意见的案件 id 集合（案件导航"已完成"分类用）。 */
export function loadReviewedCaseIds(): Set<string> {
  if (typeof window === "undefined") return new Set();
  const ids = new Set<string>();
  try {
    for (let index = 0; index < window.localStorage.length; index += 1) {
      const key = window.localStorage.key(index);
      if (key?.startsWith(PREFIX)) ids.add(key.slice(PREFIX.length));
    }
  } catch {
    // 存储不可用时视为无已审核记录
  }
  return ids;
}
