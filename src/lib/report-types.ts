/** 规则引擎输出的核保报告结构（与 engine/report.py 的 to_dict 对应）。 */

export interface CheckResult {
  check_id: string;
  name: string;
  decision: string;
  reason: string;
  rule_ref: string;
  /** 官方规则阶段：1=阶段一（验收口径）/ 2=阶段二（加分项）/ 3=阶段三 */
  phase?: number;
  /** 该条规则在官方文件中的出处 */
  source?: string;
  signals?: string[];
  decisions?: string[];
  confidence?: number;
  low_confidence?: boolean;
  evidence?: Record<string, unknown>;
  /** 按结论优先级被跳过的留痕（如 M1-1 已判拒保 → M2-2 跳过） */
  skipped_by?: string[];
}

export interface MaterialResult {
  material_id: string;
  name: string;
  decision: string;
  provided: boolean;
  file_count: number;
  files: string[];
  confidence?: number;
  issue?: string;
  checks: CheckResult[];
}

export interface RiskPoint {
  material_id: string;
  material: string;
  check_id: string;
  check: string;
  decision: string;
  decision_label?: string;
  rule_ref: string;
  report: string;
  evidence?: Record<string, unknown>;
}

export interface LowConfidenceItem {
  material_id: string;
  material: string;
  check_id: string | null;
  check: string;
  confidence: number | null;
  /** 是否属于会影响综合结论的“关键缺口”；false 表示仅提示人工复核 */
  blocking?: boolean;
}

/** 按规则要求需先补齐材料才能出结论的检查项（不属于风险点，但影响综合意见）。 */
export interface MoreInfoItem {
  material_id: string;
  material: string;
  check_id: string;
  check: string;
  decision: string;
  reason: string;
}

/** 材料一致性提醒：疑似混入多家企业或材料与照片对不上时，以最高优先级提示核保人。 */
export interface ConsistencyAlert {
  severity: "high" | "medium";
  title: string;
  reasons: string[];
  companies: string[];
}

export interface Overall {
  decision: string;
  requires_more_material: boolean;
  max_severity: number;
  notes: string[];
  consistency_alert?: ConsistencyAlert;
  risk_points: RiskPoint[];
  /** 环境 / 业务范围类直接拒保（结论优先级最高的一档） */
  environment_rejects?: RiskPoint[];
  /** 其他明确拒保 */
  other_rejects?: RiskPoint[];
  /** 需补材后才能出结论的检查项 */
  more_info_items?: MoreInfoItem[];
  missing_materials: string[];
  low_confidence_items: LowConfidenceItem[];
  suggestions: string[];
  /** 可选材料（M2/M3/M4/M6/M7/M8）未提供的材料名，建议补齐但不影响结论 */
  unprovided_materials?: string[];
  counts: {
    materials: number;
    checks: number;
    risk_points: number;
    environment_rejects?: number;
    other_rejects?: number;
  };
}

/** 照片上读到的一条标识信息（水印/文字/铭牌）。bbox 是归一化角点 [左上x, 左上y, 右下x, 右下y]。 */
export interface PhotoMark {
  file: string;
  type: string;
  content: string;
  meaning: string;
  value: string;
  bbox: number[] | null;
  confidence: number | null;
  provider?: string;
}

/** 照片识别出来的一个字段建议值，带来源照片与在图片里的位置。 */
export interface SuggestedField {
  value: string;
  raw_text?: string;
  file?: string;
  bbox?: number[] | null;
  confidence?: number | null;
  source?: string;
  agreement?: number;
}

/** 照片值 vs 投保单填写值的交叉验证结果。 */
export interface CrossCheck {
  field: string;
  applicant_value: string;
  photo_value: string;
  match: boolean;
  file?: string;
  bbox?: number[] | null;
  note: string;
}

export interface PhotoInfo {
  marks?: PhotoMark[];
  suggested?: Record<string, SuggestedField>;
  autofilled?: Record<string, SuggestedField>;
  cross_check?: CrossCheck[];
  region_from_photo?: Record<string, string>;
  error?: string;
  errors?: Record<string, string>;
  latency_seconds?: Record<string, number>;
}

/** 气象数据的来源与取值（含"该城市没有规范台站、用了邻近站点代理"的说明）。 */
export interface ClimateInfo {
  status: "ok" | "unavailable" | "error" | "not_attempted" | string;
  province?: string;
  city?: string;
  requested_city?: string;
  station?: string;
  station_proxy?: boolean;
  station_note?: string;
  design_wind_ms?: number | null;
  snow_pa?: number | null;
  max_hail_mm?: number | null;
  source?: string;
  origin?: string;
  basis?: string;
  reason?: string;
}

/** 规则引擎写好的结论摘要；页面与 PDF 共用同一份，避免两边文案不一致。 */
export interface ConclusionPoint {
  material_id: string;
  material: string;
  check_id: string;
  check: string;
  decision: string;
  rule_ref?: string;
  evidence_file?: string;
  evidence_quote?: string;
}

export interface ConclusionDigest {
  decision: string;
  headline: string;
  reasons: string[];
  next_action: string;
  decisive: ConclusionPoint[];
  improvements: ConclusionPoint[];
  pending: Array<{
    material_id: string;
    material: string;
    check_id: string;
    check: string;
    reason: string;
  }>;
  counts: {
    materials: number;
    checks: number;
    risk_points: number;
    decisive: number;
    pending: number;
    improvements: number;
  };
  generated_at: string;
  version: string;
  source: string;
}

export interface Report {
  case_id: string;
  label?: string;
  source?: string;
  decision: string;
  pipeline?: {
    case_dir?: string;
    tier?: string;
    phase?: number;
    elapsed_seconds?: number;
    processed?: string[];
    notes?: string[];
    auto_sort?: string[];
    warnings?: string[];
    dry_run?: boolean;
    rules_version?: string;
    providers?: string[];
  };
  applicant: {
    insured_name?: string;
    insured_address?: string;
    policy_start_date?: string;
    province?: string;
    city?: string;
    project_type?: string;
    capacity_kw?: string;
    insured_amount_wan?: string;
    grid_date?: string;
    industry?: string;
    installer?: string;
    operator?: string;
    claim_history?: string;
  };
  site?: Record<string, unknown>;
  quant?: Record<string, unknown>;
  photo_info?: PhotoInfo;
  climate?: ClimateInfo;
  conclusion?: ConclusionDigest;
  overall: Overall;
  materials: MaterialResult[];
}

export interface CaseIndexItem {
  id: string;
  label: string;
  case_id: string;
  decision: string;
  insured_name: string;
  insured_address: string;
  materials: number;
  checks: number;
  risk_points: number;
  /** 是否存在需补材/低置信度等"缺材料"信号（用于案件导航分类） */
  requires_more_material?: boolean;
  /** 是否存在多公司混投等一致性提醒（用于案件导航分类） */
  consistency_alert?: boolean;
  /** 与报告 conclusion.version 对应，列表与详情页可核对是否同一版结果 */
  data_version?: string;
  generated_at?: string;
  /** 新建/最近一次生成时间（毫秒时间戳），左侧列表按它降序 */
  created_at?: number;
}
