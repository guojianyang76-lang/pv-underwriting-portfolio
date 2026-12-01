import type { MaterialResult } from "@/lib/report-types";

const NEUTRAL = /^(通过|不适用|未评估)$/;
const RISK = /拒保|不承保|拦截|加费|附加条件|预警|提示/;

function statusOf(material: MaterialResult): {
  label: string;
  className: string;
} {
  if (!material.provided) {
    return { label: "未提供", className: "bg-slate-100 text-slate-600 ring-slate-200/70" };
  }
  const decision = material.decision;
  if (/拒保|不承保|拦截/.test(decision)) {
    return { label: "风险命中", className: "bg-red-50 text-red-700 ring-red-200/70" };
  }
  if (decision === "建议补材") {
    return { label: "建议补材", className: "bg-amber-50 text-amber-800 ring-amber-200/70" };
  }
  if (/加费|附加条件|预警|提示/.test(decision)) {
    return { label: "风险命中", className: "bg-orange-50 text-orange-800 ring-orange-200/70" };
  }
  if (decision === "通过") {
    return { label: "通过", className: "bg-emerald-50 text-emerald-800 ring-emerald-200/70" };
  }
  if (decision === "不适用" || decision === "未评估") {
    return { label: decision, className: "bg-slate-50 text-slate-500 ring-slate-200/70" };
  }
  return { label: decision, className: "bg-slate-100 text-slate-600 ring-slate-200/70" };
}

export default function MaterialSummaryTable({
  materials,
}: {
  materials: MaterialResult[];
}) {
  return (
    <div className="overflow-hidden rounded-panel bg-surface shadow-xs">
      <table className="w-full border-collapse text-left">
        <thead>
          <tr className="bg-navy text-white">
            <th className="px-3 py-2.5 text-[11px] font-medium">材料</th>
            <th className="px-3 py-2.5 text-[11px] font-medium">状态</th>
            <th className="px-3 py-2.5 text-center text-[11px] font-medium">检查项</th>
            <th className="px-3 py-2.5 text-center text-[11px] font-medium">需关注</th>
            <th className="px-3 py-2.5 text-center text-[11px] font-medium">材料份数</th>
          </tr>
        </thead>
        <tbody>
          {materials.map((material) => {
            const status = statusOf(material);
            const attention = material.checks.filter(
              (check) => !NEUTRAL.test(check.decision),
            ).length;
            const riskCount = material.checks.filter((check) =>
              RISK.test(check.decision),
            ).length;
            const lowConfidence = material.checks.some(
              (check) => check.low_confidence,
            );
            return (
              <tr
                key={material.material_id}
                className="border-t border-line align-middle"
              >
                <td className="px-3 py-2.5">
                  <span className="font-mono text-[10.5px] text-ink-subtle">
                    {material.material_id}
                  </span>
                  <span className="ml-2 text-[12px] text-ink">{material.name}</span>
                </td>
                <td className="px-3 py-2.5">
                  <span
                    className={`inline-flex rounded-full px-2 py-[2px] text-[10px] font-medium ring-1 ring-inset ${status.className}`}
                  >
                    {status.label}
                  </span>
                  {lowConfidence ? (
                    <span className="ml-1.5 inline-flex rounded-full bg-cyan-50 px-2 py-[2px] text-[10px] font-medium text-cyan-900 ring-1 ring-inset ring-cyan-200/70">
                      待人工复核
                    </span>
                  ) : null}
                </td>
                <td className="px-3 py-2.5 text-center font-mono text-[11px] tnum text-ink-muted">
                  {material.checks.length}
                </td>
                <td className="px-3 py-2.5 text-center">
                  <span
                    className={`font-mono text-[11px] tnum ${
                      attention > 0 ? "font-semibold text-amber-700" : "text-ink-muted"
                    }`}
                  >
                    {attention}
                  </span>
                  {riskCount > 0 ? (
                    <span className="ml-1 font-mono text-[10px] text-red-600">
                      ({riskCount})
                    </span>
                  ) : null}
                </td>
                <td className="px-3 py-2.5 text-center font-mono text-[11px] tnum text-ink-muted">
                  {material.provided ? material.file_count : "—"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
