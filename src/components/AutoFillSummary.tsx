"use client";

import { Wand2 } from "lucide-react";

import type { Report } from "@/lib/report-types";
import { FIELD_LABELS, baseName, positionText } from "@/lib/photo-utils";
import SectionLabel from "./SectionLabel";

interface Row {
  item: string;
  value: string;
  source: string;
  target: string;
  auto: boolean;
}

function text(value: unknown): string {
  if (value === null || value === undefined) return "";
  return typeof value === "object" ? "" : String(value);
}

/**
 * 系统自动得到的信息总清单：把"照片读到的""清单提取的""联网查到的"全部摊开，
 * 每一项都写清来源与去向。核保人一眼能看出系统替他做了哪些活、依据是什么。
 */
export default function AutoFillSummary({ report }: { report: Report }) {
  const photoInfo = report.photo_info;
  const climate = report.climate;
  const quant = report.quant ?? {};
  const autofilled = photoInfo?.autofilled ?? {};
  const suggested = photoInfo?.suggested ?? {};
  const crossCheck = photoInfo?.cross_check ?? [];

  const rows: Row[] = [];

  // 1. 照片里读出来、并且已经自动填进投保信息的字段
  for (const [key, item] of Object.entries(autofilled)) {
    rows.push({
      item: FIELD_LABELS[key] ?? key,
      value: item.value,
      source: `照片识别 · ${baseName(item.file ?? "")}（${positionText(item.bbox)}）`,
      target: "已自动填入投保信息",
      auto: true,
    });
  }

  // 2. 照片里读出来、但只作为建议值（投保单已填的字段不覆盖）
  for (const [key, item] of Object.entries(suggested)) {
    if (autofilled[key]) continue;
    const replaced = crossCheck.find((entry) => entry.field === (FIELD_LABELS[key] ?? key));
    rows.push({
      item: FIELD_LABELS[key] ?? key,
      value: item.value,
      source: `照片识别 · ${baseName(item.file ?? "")}（${positionText(item.bbox)}）`,
      target: replaced
        ? replaced.match
          ? "与投保单一致，已交叉验证"
          : "与投保单不一致，已出预警"
        : key === "photo_datetime"
          ? "用于校验照片是否在起保前 15 日内"
          : "作为建议值供核保人确认",
      auto: false,
    });
  }

  // 3. 联网查到的气象数据
  if (climate && climate.status === "ok") {
    rows.push({
      item: "安装地区气象数据",
      value: `50 年重现期设计风速 ${text(climate.design_wind_ms)} m/s；雪荷载 ${
        typeof climate.snow_pa === "number" ? `${climate.snow_pa} Pa` : "当地规范未列（不适用）"
      }`,
      source: `${text(climate.province)}${text(climate.requested_city)} → ${
        climate.station_proxy ? `邻近 ${text(climate.station)} 站代理` : `${text(climate.station)} 站`
      } · GB50009-2012 附录 E.5 · ${text(climate.origin)}（依据${text(climate.basis)}）`,
      target: "已填入抗灾量化测算",
      auto: true,
    });
  } else if (climate && climate.status !== "not_attempted") {
    rows.push({
      item: "安装地区气象数据",
      value: "未取到",
      source: text(climate.reason) || "查询失败",
      target: "已提示补采，未参与定级",
      auto: false,
    });
  }

  // 4. 设备型号与抗灾参数（来自设备清单 / 铭牌 + 公开数据表）
  const model = text(quant["量化_component_model"]) || text(quant["参数_参数匹配说明"]);
  if (model) {
    rows.push({
      item: "组件型号",
      value: model,
      source: `设备清单 / 铭牌识别${quant["量化_vendor"] ? ` · ${text(quant["量化_vendor"])}` : ""}`,
      target: "已用于匹配抗灾参数",
      auto: true,
    });
  }
  const params = [
    quant["参数_抗冰雹等级"] ? `抗冰雹 ${text(quant["参数_抗冰雹等级"])}` : "",
    quant["参数_抗风压等级"] ? `抗风压 ${text(quant["参数_抗风压等级"])}` : "",
    quant["参数_雪荷载等级"] ? `雪荷载 ${text(quant["参数_雪荷载等级"])}` : "",
  ].filter(Boolean);
  if (params.length > 0) {
    rows.push({
      item: "组件抗灾参数",
      value: params.join("；"),
      source: text(quant["参数_来源链接"]) || "公开数据表",
      target: "已填入抗灾量化测算",
      auto: true,
    });
  }
  const grade = text(quant["量化_抗灾能力等级"]);
  if (grade) {
    rows.push({
      item: "量化结论",
      value: `抗击能力等级 ${grade}；预期出险风险等级 ${text(quant["量化_预期出险风险等级"]) || "-"}`,
      source: "组件能力 ÷ 当地需求，取最薄弱环节",
      target: `写入报告 · 量化结论 ${text(quant["量化_结论"]) || "-"}`,
      auto: true,
    });
  }

  if (rows.length === 0) return null;

  return (
    <section className="flex flex-col gap-4">
      <SectionLabel
        title="系统自动读取与自动查询清单"
        labelEn="AUTO-FILLED"
        icon={Wand2}
        hint="凡是系统自己读出来、自己查回来的内容都在这里，含来源与去向"
      />
      <div className="overflow-hidden rounded-panel bg-surface shadow-xs">
        <ul className="divide-y divide-line">
          {rows.map((row) => (
            <li key={`${row.item}-${row.value}`} className="flex flex-col gap-1.5 px-5 py-3.5">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="flex items-center gap-2 text-[12px] text-ink-subtle">
                  {row.item}
                  {row.auto ? (
                    <span className="rounded-full bg-accent px-2 py-[1px] text-[9.5px] font-medium text-white">
                      系统自动
                    </span>
                  ) : (
                    <span className="rounded-full bg-surface-sunken px-2 py-[1px] text-[9.5px] text-ink-muted">
                      建议值
                    </span>
                  )}
                </span>
                <span className="text-[10.5px] text-ink-subtle">{row.target}</span>
              </div>
              <p className="break-words text-[13px] font-medium leading-relaxed text-ink">
                {row.value || "—"}
              </p>
              <p className="font-mono text-[10px] leading-relaxed text-ink-subtle">
                {row.source}
              </p>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
