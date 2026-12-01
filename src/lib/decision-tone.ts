/** 核保结论的视觉映射：颜色跟着结论走，一屏之内能看出严重程度。 */

export type DecisionTone =
  | "reject"
  | "surcharge"
  | "warn"
  | "hint"
  | "pending"
  | "muted"
  | "pass";

export function toneOf(decision: string): DecisionTone {
  const text = decision ?? "";
  if (/拒保|不承保|拦截/.test(text)) return "reject";
  if (/加费|附加条件/.test(text)) return "surcharge";
  if (/预警/.test(text)) return "warn";
  if (/提示/.test(text)) return "hint";
  if (/建议补材|待确认/.test(text)) return "pending";
  // 注意顺序：不承保已在上面的拒保分支拦下，这里可以安全匹配"承保"
  if (/通过|承保/.test(text)) return "pass";
  return "muted";
}

/** 徽章：底色极淡、文字深色，克制不刺眼 */
const TONE_BADGE: Record<DecisionTone, string> = {
  reject: "bg-red-50 text-red-700 ring-red-200/70",
  surcharge: "bg-amber-50 text-amber-800 ring-amber-200/70",
  warn: "bg-orange-50 text-orange-800 ring-orange-200/70",
  hint: "bg-sky-50 text-sky-800 ring-sky-200/70",
  pending: "bg-cyan-50 text-cyan-900 ring-cyan-200/70",
  muted: "bg-slate-100 text-slate-600 ring-slate-200/70",
  pass: "bg-emerald-50 text-emerald-800 ring-emerald-200/70",
};

const TONE_DOT: Record<DecisionTone, string> = {
  reject: "bg-red-500",
  surcharge: "bg-amber-500",
  warn: "bg-orange-500",
  hint: "bg-sky-500",
  pending: "bg-cyan-500",
  muted: "bg-slate-400",
  pass: "bg-emerald-500",
};

const TONE_TEXT: Record<DecisionTone, string> = {
  reject: "text-red-600",
  surcharge: "text-amber-700",
  warn: "text-orange-700",
  hint: "text-sky-700",
  pending: "text-cyan-700",
  muted: "text-slate-600",
  pass: "text-emerald-700",
};

/** 主面板：极淡的渐变底，避免大色块 */
const TONE_HERO: Record<DecisionTone, string> = {
  reject: "from-red-50/80 via-white to-white",
  surcharge: "from-amber-50/70 via-white to-white",
  warn: "from-orange-50/70 via-white to-white",
  hint: "from-sky-50/70 via-white to-white",
  pending: "from-cyan-50/70 via-white to-white",
  muted: "from-slate-50 via-white to-white",
  pass: "from-emerald-50/70 via-white to-white",
};

const TONE_RULE: Record<DecisionTone, string> = {
  reject: "bg-red-500",
  surcharge: "bg-amber-500",
  warn: "bg-orange-500",
  hint: "bg-sky-500",
  pending: "bg-cyan-500",
  muted: "bg-slate-300",
  pass: "bg-emerald-500",
};

export const toneBadge = (tone: DecisionTone) => TONE_BADGE[tone];
export const toneDot = (tone: DecisionTone) => TONE_DOT[tone];
export const toneText = (tone: DecisionTone) => TONE_TEXT[tone];
export const toneHero = (tone: DecisionTone) => TONE_HERO[tone];
export const toneRule = (tone: DecisionTone) => TONE_RULE[tone];
export const toneIsSevere = (tone: DecisionTone) => tone === "reject";
