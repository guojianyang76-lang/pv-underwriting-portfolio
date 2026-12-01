import { toneBadge, toneDot, toneOf } from "@/lib/decision-tone";

interface StatusBadgeProps {
  decision: string;
  size?: "sm" | "md" | "lg";
}

const SIZE_CLASSES = {
  sm: "gap-1.5 px-2.5 py-1 text-[11px]",
  md: "gap-2 px-3 py-1.5 text-[12px]",
  lg: "gap-2 px-4 py-2 text-[14px]",
} as const;

export default function StatusBadge({ decision, size = "sm" }: StatusBadgeProps) {
  const tone = toneOf(decision);
  return (
    <span
      className={`inline-flex shrink-0 items-center rounded-full font-medium ring-1 ring-inset ${SIZE_CLASSES[size]} ${toneBadge(
        tone,
      )}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${toneDot(tone)}`} />
      {decision}
    </span>
  );
}
