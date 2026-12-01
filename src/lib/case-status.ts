import type { CaseIndexItem } from "@/lib/report-types";

export type CaseStatus = "待人工复核" | "待补材" | "待审核" | "已完成";

export const STATUS_ORDER: CaseStatus[] = [
  "待人工复核",
  "待补材",
  "待审核",
  "已完成",
];

/** 按优先级判定案件状态：已审核 > 建议补材 > 需人工复核 > 待审核。 */
export function statusOf(
  item: CaseIndexItem,
  reviewedIds: Set<string>,
): CaseStatus {
  if (reviewedIds.has(item.case_id)) return "已完成";
  if (item.decision === "建议补材") return "待补材";
  if (
    /拒保|加费|附加条件|预警/.test(item.decision) ||
    item.consistency_alert
  ) {
    return "待人工复核";
  }
  if (item.requires_more_material) {
    return "待补材";
  }
  return "待审核";
}
