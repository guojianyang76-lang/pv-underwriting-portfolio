import { Gauge, MapPin } from "lucide-react";

const LABELS: Record<string, string> = {
  参数_抗冰雹等级: "抗冰雹等级",
  参数_抗风压等级: "抗风压等级",
  参数_雪荷载等级: "雪荷载等级",
  参数_quote: "参数匹配说明",
  参数_来源链接: "组件参数来源",
  参数_匹配到的型号: "实际匹配型号",
  参数_匹配层级: "匹配层级",
  参数_公开页面原文: "公开页面原文",
  参数_核验原因: "需核验原因",
  参数_参数来源等级: "参数来源等级",
  参数_需人工核验: "需人工核验",
  量化_抗灾能力等级: "抗击能力等级",
  量化_预期出险风险等级: "预期出险风险等级",
  量化_建议加费幅度: "建议加费幅度",
  量化_加费幅度说明: "加费幅度口径",
  量化_component_model: "组件型号",
  量化_vendor: "组件厂商",
  量化_行业出险参考: "行业出险参考",
  量化_结论: "量化结论",
  量化_note: "测算说明",
  量化_安装方式折减系数: "支架折减系数",
  量化_安装方式档位: "安装方式档位",
  量化_安装缺陷升档: "安装缺陷升档",
};

/** 面板只展示标量；对象（如"数据来源"）单独列出来，避免把对象当文本渲染 */
function isScalar(value: unknown): value is string | number {
  return typeof value === "string" || typeof value === "number";
}

function scalarText(value: unknown): string {
  if (typeof value === "number") return String(value);
  return typeof value === "string" ? value : "";
}

/** 只有这两项适合用大号数字展示，其余带文字的都按行排 */
const RESULT_CARDS = new Set(["量化_抗灾能力等级", "量化_预期出险风险等级"]);

export default function QuantPanel({
  quant,
}: {
  quant?: Record<string, unknown>;
}) {
  const entries = Object.entries(quant ?? {});

  if (entries.length === 0) {
    return (
      <div className="rounded-panel bg-surface p-5 shadow-xs">
        <p className="text-[12.5px] leading-relaxed text-ink-muted">
          本案未提供逆变器与汇流箱铭牌照片，暂无法测算自然灾害风险等级。
        </p>
      </div>
    );
  }

  const region = scalarText(quant?.安装地区);
  const note = scalarText(quant?.量化_note);
  const conclusion = scalarText(quant?.量化_结论);
  const sources = (quant?.量化_数据来源 ?? {}) as Record<string, unknown>;
  const matchLevel = scalarText(quant?.参数_匹配层级);
  const needsReview = quant?.参数_需人工核验 === true;
  const chain = (quant?.量化_决策链 ?? {}) as {
    comparisons?: Record<
      string,
      { 当地需求?: number | null; 单位?: string; 比值?: number | null }
    >;
    不适用项?: string[];
  };
  const comparisons = Object.entries(chain.comparisons ?? {});
  const parameters = entries.filter(
    ([key, value]) => key.startsWith("参数_") && isScalar(value),
  ) as [string, string | number][];
  const results = entries.filter(
    ([key, value]) => RESULT_CARDS.has(key) && isScalar(value),
  ) as [string, string | number][];
  const extraRows = entries.filter(
    ([key, value]) =>
      key.startsWith("量化_") &&
      !RESULT_CARDS.has(key) &&
      key !== "量化_note" &&
      key !== "量化_结论" &&
      key !== "量化_数据来源" &&
      isScalar(value),
  ) as [string, string | number][];

  return (
    <div className="flex flex-col gap-4 rounded-panel bg-surface p-5 shadow-xs">
      {region ? (
        <p className="flex items-center gap-1.5 text-[12px] text-ink-muted">
          <MapPin className="h-3.5 w-3.5 text-ink-subtle" strokeWidth={2} />
          {region}
        </p>
      ) : null}

      <div className="rounded-card bg-surface-sunken/70 px-3.5 py-2.5">
        <p className="text-[11.5px] leading-relaxed text-ink-muted">
          下面列的是<strong className="font-semibold text-ink">组件自身能力</strong>，同一型号在不同项目会显示相同数值；
          项目之间的差异看“组件能力 ÷ 当地需求”的比值，而不是看这三个绝对值。
          其中抗冰雹 25mm 多为 IEC 61215 标准试验口径，很多组件都按同一标准标注，不代表各地冰雹风险相同。
        </p>
        {needsReview || matchLevel.includes("同系列") ? (
          <p className="mt-1.5 text-[11px] leading-relaxed text-amber-800">
            当前参数来自{matchLevel || "同系列"}代入，需人工核验具体型号；核验前不把该组参数当作最终承保依据。
          </p>
        ) : null}
      </div>

      {results.length > 0 ? (
        <dl className="grid grid-cols-2 gap-2.5">
          {results.map(([key, value]) => (
            <div
              key={key}
              className="rounded-card bg-navy-soft px-3.5 py-3"
            >
              <dt className="text-[10px] font-medium uppercase tracking-[0.12em] text-ink-subtle">
                {LABELS[key] ?? key}
              </dt>
              <dd className="mt-1 text-[19px] font-semibold leading-none tracking-tight tnum text-ink">
                {value}
              </dd>
            </div>
          ))}
        </dl>
      ) : null}

      {parameters.length > 0 ? (
        <dl className="flex flex-col gap-0">
          <p className="mb-1 flex items-center gap-1.5 text-[10px] font-medium uppercase tracking-[0.12em] text-ink-subtle">
            <Gauge className="h-3 w-3" strokeWidth={2} />
            组件抗灾参数
          </p>
          {parameters.map(([key, value]) => (
            <div
              key={key}
              className="flex items-baseline justify-between gap-3 border-b border-line py-2 last:border-b-0"
            >
              <dt className="text-[12px] text-ink-muted">
                {LABELS[key] ?? key}
              </dt>
              <dd className="text-right font-mono text-[12.5px] tnum text-ink">
                {String(value)}
              </dd>
            </div>
          ))}
        </dl>
      ) : null}

      {comparisons.length > 0 ? (
        <dl className="flex flex-col gap-0 border-t border-line pt-2">
          <p className="mb-1 text-[10px] font-medium uppercase tracking-[0.12em] text-ink-subtle">
            当地需求与比值
          </p>
          {comparisons.map(([name, item]) => {
            const skipped = (chain.不适用项 ?? []).includes(name);
            return (
              <div
                key={name}
                className="flex items-baseline justify-between gap-3 border-b border-line py-2 last:border-b-0"
              >
                <dt className="text-[12px] text-ink-muted">{name}</dt>
                <dd className="text-right font-mono text-[11.5px] tnum text-ink">
                  {skipped
                    ? "当地规范未列（不适用）"
                    : `需求 ${item.当地需求 ?? "—"} ${item.单位 ?? ""} · 比值 ${
                        typeof item.比值 === "number" ? item.比值.toFixed(2) : "缺数据"
                      }`}
                </dd>
              </div>
            );
          })}
        </dl>
      ) : null}

      {Object.keys(sources).length > 0 ? (
        <div className="flex flex-col gap-1.5 border-t border-line pt-3">
          <p className="text-[10px] font-medium uppercase tracking-[0.12em] text-ink-subtle">
            数据来源
          </p>
          {Object.entries(sources).map(([key, value]) => (
            <p key={key} className="text-[10.5px] leading-[1.7] text-ink-subtle">
              <span className="text-ink-muted">{key}：</span>
              {scalarText(value)}
            </p>
          ))}
        </div>
      ) : null}

      {note ? (
        <p className="text-[11.5px] leading-[1.75] text-ink-muted">{note}</p>
      ) : null}

      {extraRows.length > 0 ? (
        <dl className="flex flex-col gap-0 border-t border-line pt-2">
          {extraRows.map(([key, value]) => (
            <div
              key={key}
              className="flex items-baseline justify-between gap-3 py-2"
            >
              <dt className="shrink-0 text-[12px] text-ink-muted">
                {LABELS[key] ?? key}
              </dt>
              <dd className="text-right text-[12px] leading-relaxed text-ink">
                {String(value)}
              </dd>
            </div>
          ))}
        </dl>
      ) : null}

      {conclusion ? (
        <p className="text-[12px] text-ink-muted">
          量化结论：
          <span className="ml-1 font-medium text-ink">{conclusion}</span>
        </p>
      ) : null}
    </div>
  );
}
