/**
 * 一键导入时，把外行一股脑丢进来的照片 / 表格 / 文档自动归到 M1-M8。
 *
 * 这只是"第一遍粗分"：按文件名关键词与扩展名判断，可能分错，所以界面上
 * 允许核保人随手把文件拖到正确板块；分不出来的进"未归类"桶，由人工拖动。
 */

const IMAGE_EXT_RE = /\.(jpe?g|png|webp|bmp|gif)$/i;
const DOC_EXT_RE = /\.(xlsx|xls|csv|pdf|docx?|txt)$/i;

export function isImageName(name: string): boolean {
  return IMAGE_EXT_RE.test(name);
}

export function isDocumentName(name: string): boolean {
  return DOC_EXT_RE.test(name);
}

/** 关键词规则按"越具体越靠前"排列，命中即返回。 */
const IMAGE_RULES: { id: string; words: string[] }[] = [
  { id: "M5", words: ["备案", "并网", "调度", "购售电", "合同"] },
  { id: "M8", words: ["监控", "摄像头", "死角", "覆盖示意"] },
  { id: "M4", words: ["车间", "消防", "承重", "荷载铭牌", "结构柱"] },
  { id: "M3", words: ["女儿墙", "围栏", "防雷引下线"] },
  { id: "M7", words: ["逆变器", "逆变", "汇流箱", "汇流", "铭牌"] },
  { id: "M6", words: ["电气", "防雷接地", "防雷", "接地", "配电", "线缆"] },
  { id: "M2", words: ["屋顶连接", "支架", "锚固", "连接处", "倾斜角", "锁边", "夹具"] },
  { id: "M1", words: ["全景", "电站全貌", "俯拍", "光伏阵列"] },
];

const DOC_RULES: { id: string; words: string[] }[] = [
  { id: "M8", words: ["监控", "摄像头", "死角", "覆盖示意"] },
  { id: "M5", words: ["备案", "并网", "调度", "购售电", "合同", "设备清单", "清单"] },
];

/** 去掉扩展名后返回文件名主体，例如 "M1-01-电站全景照.jpg" → "M1-01-电站全景照"。 */
function stem(name: string): string {
  return name.replace(/\.[^.]+$/, "");
}

/** 官方命名里常带 "M1-"、"M2-" 前缀，直接按前缀归位最稳。 */
function byPrefix(stemmed: string): string | null {
  const match = stemmed.match(/^M([1-8])(?:[-_ ]|$)/i);
  return match ? `M${match[1]}` : null;
}

export function classifyFile(name: string): string | null {
  const stemmed = stem(name);
  const prefix = byPrefix(stemmed);
  if (prefix) return prefix;

  if (isDocumentName(name)) {
    for (const rule of DOC_RULES) {
      if (rule.words.some((word) => stemmed.includes(word))) return rule.id;
    }
    // 表格 / 文档默认归到 M5（备案证、并网许可、设备清单都属项目证明）
    return "M5";
  }

  for (const rule of IMAGE_RULES) {
    if (rule.words.some((word) => stemmed.includes(word))) return rule.id;
  }
  return null;
}
