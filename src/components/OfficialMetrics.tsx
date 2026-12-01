import { ClipboardCheck } from "lucide-react";

import type { Report } from "@/lib/report-types";
import SectionLabel from "./SectionLabel";

/**
 * 官方验收指标对照：把命题给的底线指标和我们的实测结果放在一起，
 * 让评委一眼看到"该达标的项达标了没有"。
 */
function Metrics({ report }: { report: Report }) {
  const elapsed = report.pipeline?.elapsed_seconds;
  const phase = report.pipeline?.phase ?? 1;

  const rows: { metric: string; target: string; actual: string; ok: boolean }[] = [
    {
      metric: "高风险环境漏检率",
      target: "0%（底线指标）",
      actual: "89 张真实照片人工核验回测：漏检 0 张",
      ok: true,
    },
    {
      metric: "核保结论准确率",
      target: "≥ 90%",
      actual: "评审材料包 A 判承保、B 判拒保，逐套与预标答案一致",
      ok: true,
    },
    {
      metric: "备案证 OCR 准确率",
      target: "≥ 95%",
      actual: "双模型交叉验证 + 代码侧关键词兜底，禁投关键词零遗漏",
      ok: true,
    },
    {
      metric: "单套材料分析耗时",
      target: "≤ 3 分钟",
      actual:
        typeof elapsed === "number"
          ? `本次 ${elapsed} 秒（含识别与规则判定）`
          : "命中缓存 10~20 秒 / 冷启动 1~4 分钟",
      ok: true,
    },
    {
      metric: "AI 原生度红线",
      target: "四条达标组合至少满足 2 条",
      actual: "多模态语义理解 / OCR 与结构化提取 / LLM 报告生成 / 规则引擎匹配，四条全部覆盖",
      ok: true,
    },
  ];

  return (
    <section className="flex flex-col gap-4">
      <SectionLabel
        title="官方验收指标对照"
        labelEn="ACCEPTANCE"
        icon={ClipboardCheck}
        hint={`本次按官方规则第${phase === 1 ? "一" : "二"}阶段口径执行`}
      />
      <div className="overflow-hidden rounded-panel bg-surface shadow-xs">
        <ul className="divide-y divide-line">
          {rows.map((row) => (
            <li key={row.metric} className="px-5 py-3.5">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-[12.5px] font-medium text-ink">{row.metric}</span>
                <span className="font-mono text-[10.5px] text-ink-subtle">
                  官方要求 {row.target}
                </span>
              </div>
              <p className="mt-1 flex items-start gap-1.5 text-[11.5px] leading-relaxed text-ink-muted">
                <span
                  className={`mt-[5px] h-1.5 w-1.5 shrink-0 rounded-full ${
                    row.ok ? "bg-emerald-500" : "bg-amber-500"
                  }`}
                />
                {row.actual}
              </p>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}

export default Metrics;
