import type { Report } from "@/lib/report-types";
import { toneHero, toneIsSevere, toneOf, toneText } from "@/lib/decision-tone";

function Metric({ label, value }: { label: string; value: number }) {
  return (
    <div>
      <dt className="text-[10px] font-medium uppercase tracking-[0.14em] text-ink-subtle">
        {label}
      </dt>
      <dd className="mt-1.5 text-[32px] font-semibold leading-none tracking-tight tnum text-ink">
        {value}
      </dd>
    </div>
  );
}

export default function DecisionBanner({ report }: { report: Report }) {
  const tone = toneOf(report.decision);
  const counts = report.overall.counts;
  const digest = report.conclusion;
  const reasons = (digest?.reasons?.length ? digest.reasons : report.overall.notes).slice(0, 4);

  return (
    <section
      className={`relative overflow-hidden rounded-panel bg-gradient-to-br p-8 shadow-md ${toneHero(
        tone,
      )}`}
    >
      <div className="flex flex-wrap items-end justify-between gap-10">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-3">
            <p className="text-[11px] font-semibold uppercase tracking-[0.2em] text-ink-subtle">
              综合核保意见
            </p>
            {digest ? (
              <span className="rounded-full bg-white/70 px-2.5 py-1 font-mono text-[10px] text-ink-subtle ring-1 ring-inset ring-black/5">
                {digest.version} · {digest.generated_at} · 与导出 PDF 同源
              </span>
            ) : null}
          </div>
          <h2
            className={`mt-4 text-[52px] font-semibold leading-[0.95] tracking-[-0.02em] tnum ${toneText(
              tone,
            )}`}
          >
            {report.decision}
          </h2>

          {digest?.headline ? (
            <p
              className={`mt-4 max-w-3xl text-[15px] font-medium leading-relaxed ${
                toneIsSevere(tone) ? "text-red-900" : "text-ink"
              }`}
            >
              {digest.headline}
            </p>
          ) : null}

          <ul className="mt-5 flex flex-col gap-1.5">
            {reasons.map((note) => (
              <li key={note} className="text-[13px] leading-relaxed text-ink-muted">
                · {note}
              </li>
            ))}
          </ul>

          {digest?.next_action ? (
            <p className="mt-4 inline-flex rounded-full bg-white/75 px-3 py-1.5 text-[12px] font-medium text-ink ring-1 ring-inset ring-black/5">
              建议动作：{digest.next_action}
            </p>
          ) : null}
        </div>

        <dl className="flex shrink-0 gap-10 text-right">
          <Metric label="材料" value={counts.materials} />
          <Metric label="检查项" value={counts.checks} />
          <Metric label="风险点" value={counts.risk_points} />
        </dl>
      </div>
    </section>
  );
}
