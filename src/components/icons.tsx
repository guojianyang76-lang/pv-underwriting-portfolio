import type { ComponentType } from "react";

import {
  Ban,
  Camera,
  Cctv,
  CircleAlert,
  CircleCheck,
  Factory,
  Fence,
  FileText,
  House,
  Info,
  Layers,
  Minus,
  ScanLine,
  ShieldAlert,
  TrendingUp,
  Upload,
  Zap,
} from "lucide-react";

type IconComponent = ComponentType<{
  className?: string;
  strokeWidth?: number;
}>;

const MATERIAL_ICONS: Record<string, IconComponent> = {
  M1: Camera,
  M2: House,
  M3: Fence,
  M4: Factory,
  M5: FileText,
  M6: Zap,
  M7: ScanLine,
  M8: Cctv,
};

export function materialIcon(materialId: string): IconComponent {
  return MATERIAL_ICONS[materialId] ?? Layers;
}

export function decisionIcon(decision: string): IconComponent {
  const text = decision ?? "";
  if (/拒保|不承保|拦截/.test(text)) return Ban;
  if (/加费/.test(text)) return TrendingUp;
  if (/附加条件/.test(text)) return ShieldAlert;
  if (/预警/.test(text)) return CircleAlert;
  if (/提示/.test(text)) return Info;
  if (/建议补材|待确认/.test(text)) return Upload;
  if (/通过|承保优惠/.test(text)) return CircleCheck;
  return Minus;
}

export { CircleCheck, CircleAlert, TrendingUp, Upload, Info, Ban };
