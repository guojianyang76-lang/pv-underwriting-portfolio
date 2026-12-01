import type { ComponentType } from "react";

interface SectionLabelProps {
  title: string;
  labelEn?: string;
  hint?: string;
  icon?: ComponentType<{ className?: string; strokeWidth?: number }>;
}

export default function SectionLabel({
  title,
  labelEn,
  hint,
  icon: Icon,
}: SectionLabelProps) {
  return (
    <div className="flex items-end justify-between gap-4">
      <div className="min-w-0">
        <h2 className="flex items-center gap-2 text-[14px] font-semibold tracking-tight text-ink">
          {Icon ? (
            <Icon className="h-4 w-4 text-ink-subtle" strokeWidth={2} />
          ) : null}
          {title}
        </h2>
        {hint ? (
          <p className="mt-1 text-[11.5px] text-ink-subtle">{hint}</p>
        ) : null}
      </div>
      {labelEn ? (
        <span className="shrink-0 font-mono text-[10px] uppercase tracking-[0.18em] text-ink-subtle">
          {labelEn}
        </span>
      ) : null}
    </div>
  );
}
