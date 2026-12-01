const STRUCTURED_FIELD_LABELS: Record<string, string> = {
  project_name: "项目名称",
  project_unit: "项目单位",
  project_address: "项目地址",
  capacity: "装机容量",
};

/** 把模型返回的原始字典 / 英文词换成核保人看得懂的中文。 */
export function humanizeQuote(value: string): string {
  const text = value
    .replace(/\bcombustibles\b/gi, "可燃物")
    .replace(/\bnone\b/gi, "无")
    .replace(/\bminor\b/gi, "轻微")
    .replace(/\bsevere\b/gi, "严重");
  const structured = text.match(/抽取字段[：:]\s*\{([\s\S]*)\}/);
  if (structured) {
    const parts = [...structured[1].matchAll(/'([^']+)'\s*:\s*'([^']*)'/g)]
      .map(([, key, item]) =>
        item.trim()
          ? `${STRUCTURED_FIELD_LABELS[key] ?? key}：${item.trim()}`
          : "",
      )
      .filter(Boolean);
    return parts.length > 0
      ? parts.join("；")
      : "备案证字段未抽取到（需人工核验）";
  }
  return text;
}
