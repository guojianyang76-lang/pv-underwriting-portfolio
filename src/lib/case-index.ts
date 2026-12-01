import type { CaseIndexItem, Report } from "@/lib/report-types";

/**
 * 报告 → 侧边栏案件条目。
 * 服务端（读取本地案件目录）与客户端（新建核保后即时插入）都要用，所以单独放这里。
 */
export function toIndexItem(
  id: string,
  report: Report,
  createdAt?: number,
): CaseIndexItem {
  const counts = report.overall.counts;
  const applicant = report.applicant ?? {};
  return {
    id,
    label: report.label ?? "本次提交",
    case_id: report.case_id,
    decision: report.decision,
    insured_name: applicant.insured_name ?? "",
    insured_address: applicant.insured_address ?? "",
    materials: counts.materials,
    checks: counts.checks,
    risk_points: counts.risk_points,
    requires_more_material: report.overall.requires_more_material,
    consistency_alert: Boolean(report.overall.consistency_alert),
    data_version: report.conclusion?.version,
    generated_at: report.conclusion?.generated_at,
    created_at: createdAt,
  };
}
