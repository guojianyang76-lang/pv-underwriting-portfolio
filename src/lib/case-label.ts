import type { CaseIndexItem } from "@/lib/report-types";

/**
 * 列表显示名 = 用户自定义命名 > 投保公司名称 > 系统默认标签。
 * 同名案件按出现顺序补序号（#1、#2），便于区分同一家公司的多单。
 */
export function buildCaseLabels(
  cases: CaseIndexItem[],
  renames: Record<string, string>,
): Map<string, string> {
  const base = new Map(
    cases.map((item) => {
      const name = (item.insured_name ?? "").trim();
      return [item.id, renames[item.id] ?? (name || item.label)];
    }),
  );

  const total = new Map<string, number>();
  for (const item of cases) {
    const name = base.get(item.id) ?? item.label;
    total.set(name, (total.get(name) ?? 0) + 1);
  }

  const seen = new Map<string, number>();
  const labels = new Map<string, string>();
  for (const item of cases) {
    const name = base.get(item.id) ?? item.label;
    if ((total.get(name) ?? 0) > 1) {
      const index = (seen.get(name) ?? 0) + 1;
      seen.set(name, index);
      labels.set(item.id, `${name} #${index}`);
    } else {
      labels.set(item.id, name);
    }
  }
  return labels;
}
