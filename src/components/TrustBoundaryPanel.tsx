import { CircleX, CircleCheck, ShieldCheck } from "lucide-react";

import SectionLabel from "./SectionLabel";

/** 信任边界对比演示：直接问模型 vs 逐字抄原文再抽数。用真实测过的铭牌例子。 */
export default function TrustBoundaryPanel() {
  return (
    <section className="flex flex-col gap-4">
      <SectionLabel
        title="AI 信任边界（对比演示）"
        labelEn="TRUST BOUNDARY"
        icon={ShieldCheck}
        hint="同一张铭牌照片，两种问法给出两个答案——这正是我们不把结论交给模型的原因"
      />

      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        <div className="rounded-panel border border-red-200/70 bg-red-50/50 p-4">
          <div className="flex items-center gap-2">
            <CircleX className="h-4 w-4 shrink-0 text-red-600" strokeWidth={2.2} />
            <p className="text-[12.5px] font-semibold text-red-900">
              直接问模型「抗风压多少」
            </p>
          </div>
          <p className="mt-2 text-[13px] leading-relaxed text-red-800">
            它把铭牌上的 Min Designed Mechanical Load 当成答案，
            输出 <span className="font-mono font-semibold">1600 Pa</span>。
          </p>
          <p className="mt-2 text-[11.5px] text-red-700">
            实测结论：错。这个数是机械载荷标注，不是抗风压等级。
          </p>
        </div>

        <div className="rounded-panel border border-emerald-200/70 bg-emerald-50/50 p-4">
          <div className="flex items-center gap-2">
            <CircleCheck className="h-4 w-4 shrink-0 text-emerald-600" strokeWidth={2.2} />
            <p className="text-[12.5px] font-semibold text-emerald-900">
              我们：逐字抄原文，代码抽数
            </p>
          </div>
          <p className="mt-2 text-[13px] leading-relaxed text-emerald-800">
            模型只抄「Snow load 5400 Pa / Wind load 2400 Pa」，
            数值由确定性代码抽取，得到
            <span className="font-mono font-semibold">抗风压 2400 Pa、雪荷载 5400 Pa</span>。
          </p>
          <p className="mt-2 text-[11.5px] text-emerald-700">
            结论：对。模型没有机会填一个“看起来合理”的数。
          </p>
        </div>
      </div>

      <p className="text-[11.5px] leading-relaxed text-ink-subtle">
        设计取舍：感知交给 AI，结论由规则引擎按条款生成。同一批材料跑两次，结果一字不差，
        可复现、可追责。
      </p>
    </section>
  );
}
