"use client";

import { useEffect, useMemo, useState } from "react";
import {
  ArrowLeft,
  Building2,
  CloudSun,
  Database,
  Gauge,
  Image as ImageIcon,
  MapPin,
  ShieldCheck,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";

type Metric = { label: string; value: string; source: string; note: string };

type ProvinceDetail = {
  province: string;
  stations: number;
  with_snow: number;
  wind_min: number | null;
  wind_max: number | null;
  snow_min: number | null;
  snow_max: number | null;
  snowiest: string;
};

type Inventory = {
  generated_at: string;
  metrics: Metric[];
  provinces: string[];
  province_detail: ProvinceDetail[];
  note: string;
};

const REGIONS: [string, string[]][] = [
  ["华北", ["北京", "天津", "河北", "山西", "内蒙古"]],
  ["东北", ["辽宁", "吉林", "黑龙江"]],
  ["华东", ["上海", "江苏", "浙江", "安徽", "福建", "江西", "山东"]],
  ["中南", ["河南", "湖北", "湖南", "广东", "广西", "海南"]],
  ["西南", ["重庆", "四川", "贵州", "云南", "西藏"]],
  ["西北", ["陕西", "甘肃", "青海", "宁夏", "新疆"]],
  ["港澳台", ["香港", "澳门", "台湾"]],
];

function leadingNumber(value: string): number {
  const match = String(value).match(/(\d+(?:\.\d+)?)/);
  return match ? Number(match[1]) : 0;
}

function percentage(value: string): number | null {
  const match = String(value).match(/(\d+(?:\.\d+)?)\s*%/);
  return match ? Number(match[1]) : null;
}

function metricByLabel(
  metrics: Metric[],
  label: string,
): Metric | undefined {
  return metrics.find((item) => item.label.includes(label));
}

export default function DataInventoryDashboard({
  onBack,
}: {
  onBack: () => void;
}) {
  const [data, setData] = useState<Inventory | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    let active = true;
    fetch("/data-inventory.json")
      .then((response) => (response.ok ? response.json() : Promise.reject()))
      .then((payload: Inventory) => {
        if (active) setData(payload);
      })
      .catch(() => {
        if (active) setError(true);
      });
    return () => {
      active = false;
    };
  }, []);

  const provinceByName = useMemo(() => {
    const map = new Map<string, ProvinceDetail>();
    for (const item of data?.province_detail ?? []) {
      map.set(item.province, item);
    }
    return map;
  }, [data]);

  const coverage = data
    ? percentage(metricByLabel(data.metrics, "组件列表页覆盖率")?.value ?? "")
    : null;

  const credibilityRows = useMemo(() => {
    const m = (label: string) =>
      leadingNumber(metricByLabel(data?.metrics ?? [], label)?.value ?? "");
    return [
      {
        label: "本地人工核验",
        value: m("本地组件抗灾参数库"),
        tone: "bg-positive",
      },
      {
        label: "联网查到（同型号）",
        value: m("联网查询到的组件型号"),
        tone: "bg-accent",
      },
      {
        label: "图片型数据表识读",
        value: m("图片型数据表识读记录"),
        tone: "bg-accent",
      },
      {
        label: "待人工补充",
        value: m("待人工补充的型号"),
        tone: "bg-amber-500",
      },
    ];
  }, [data]);

  const heroMetrics = useMemo(() => {
    if (!data) return [];
    const picks: [string, LucideIcon][] = [
      ["组件型号索引", Database],
      ["地区气象台站", CloudSun],
      ["省级行政区覆盖率", MapPin],
      ["照片识别缓存", ImageIcon],
    ];
    const result: { label: string; Icon: LucideIcon; metric: Metric }[] = [];
    for (const [label, Icon] of picks) {
      const metric = metricByLabel(data.metrics, label);
      if (metric) result.push({ label, Icon, metric });
    }
    return result;
  }, [data]);

  if (error) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-canvas px-6">
        <div className="max-w-md rounded-panel bg-surface p-8 text-center shadow-md">
          <p className="text-[15px] font-semibold text-ink">数据资产看板加载失败</p>
          <p className="mt-2 text-[12.5px] text-ink-muted">
            请确认 public/data-inventory.json 存在，或重新运行数据资产汇总脚本。
          </p>
          <button
            type="button"
            onClick={onBack}
            className="mt-5 rounded-full bg-navy px-4 py-2 text-[12px] font-medium text-white"
          >
            返回工作台
          </button>
        </div>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-canvas">
        <p className="text-[13px] text-ink-subtle">数据资产汇总中…</p>
      </div>
    );
  }

  const donutRadius = 54;
  const donutCircumference = 2 * Math.PI * donutRadius;
  const coveredFraction = coverage ? Math.min(coverage / 100, 1) : 0;

  return (
    <div className="min-h-screen bg-canvas">
      <header className="sticky top-0 z-20 border-b border-line bg-white/70 backdrop-blur-xl backdrop-saturate-150">
        <div className="mx-auto flex w-full max-w-[1400px] items-center justify-between gap-4 px-6 py-4 lg:px-10">
          <div className="flex min-w-0 items-center gap-3">
            <button
              type="button"
              onClick={onBack}
              aria-label="返回工作台"
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-line bg-surface text-ink transition hover:bg-surface-muted"
            >
              <ArrowLeft className="h-4 w-4" strokeWidth={2.2} />
            </button>
            <div className="min-w-0">
              <h1 className="text-[19px] font-semibold tracking-tight text-ink">
                数据资产看板
              </h1>
              <p className="truncate font-mono text-[10.5px] text-ink-subtle">
                更新于 {data.generated_at} · OPEN-AI-01
              </p>
            </div>
          </div>
          <div className="hidden items-center gap-2 rounded-full bg-navy-soft px-3 py-1.5 md:flex">
            <ShieldCheck className="h-3.5 w-3.5 text-navy" strokeWidth={2.2} />
            <span className="text-[11px] font-medium text-navy">
              全部可追溯来源链接
            </span>
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1400px] px-6 py-6 lg:px-10">
        <section className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {heroMetrics.map(({ label, Icon, metric }) => (
            <div
              key={label}
              className="rounded-card bg-surface px-5 py-4 shadow-xs"
            >
              <div className="flex items-center justify-between">
                <span className="text-[11.5px] text-ink-muted">{label}</span>
                <Icon className="h-4 w-4 text-ink-subtle" strokeWidth={2} />
              </div>
              <p className="mt-2 text-[26px] font-semibold tracking-tight text-ink">
                {metric.value}
              </p>
              <p className="mt-1.5 line-clamp-2 text-[11px] leading-relaxed text-ink-subtle">
                {metric.note}
              </p>
            </div>
          ))}
        </section>

        <section className="mt-4 grid gap-3 lg:grid-cols-[1.25fr_1fr]">
          <div className="rounded-card bg-surface p-5 shadow-xs">
            <div className="flex items-center gap-2">
              <MapPin className="h-4 w-4 text-accent" strokeWidth={2} />
              <h2 className="text-[14px] font-semibold tracking-tight text-ink">
                气象台站 · 省份覆盖
              </h2>
              <span className="ml-auto rounded-full bg-positive/10 px-2 py-[1px] text-[10px] font-medium text-positive">
                34 / 34 全覆盖
              </span>
            </div>
            <p className="mt-1.5 text-[11.5px] text-ink-subtle">
              每个省级行政区至少 1 个规范气象台站；色块深浅代表台站数量。
            </p>
            <div className="mt-4 flex flex-col gap-4">
              {REGIONS.map(([region, names]) => (
                <div key={region} className="flex items-start gap-3">
                  <span className="mt-1 w-9 shrink-0 text-[10.5px] font-medium text-ink-subtle">
                    {region}
                  </span>
                  <div className="flex flex-1 flex-wrap gap-1.5">
                    {names.map((name) => {
                      const item = provinceByName.get(name);
                      const stations = item?.stations ?? 0;
                      const alpha =
                        stations >= 30
                          ? "bg-navy text-white"
                          : stations >= 15
                            ? "bg-navy/75 text-white"
                            : stations >= 5
                              ? "bg-navy/50 text-white"
                              : "bg-navy-soft text-navy";
                      return (
                        <div
                          key={name}
                          title={
                            item
                              ? `${name}：${item.stations} 站，风压 ${item.wind_min}–${item.wind_max} kN/m²，雪压 ${item.snow_min ?? "-"}–${item.snow_max ?? "-"} kN/m²`
                              : `${name}：无台站`
                          }
                          className={`flex min-w-[54px] items-center justify-center gap-1 rounded-[9px] px-2 py-1.5 text-[11px] font-medium ${alpha}`}
                        >
                          <span>{name}</span>
                          <span className="font-mono text-[9px] opacity-80">
                            {stations}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="flex flex-col gap-3">
            <div className="rounded-card bg-surface p-5 shadow-xs">
              <div className="flex items-center gap-2">
                <Gauge className="h-4 w-4 text-accent" strokeWidth={2} />
                <h2 className="text-[14px] font-semibold tracking-tight text-ink">
                  组件库列表页覆盖
                </h2>
              </div>
              <div className="mt-4 flex items-center gap-5">
                <div className="relative h-[136px] w-[136px] shrink-0">
                  <svg viewBox="0 0 136 136" className="h-full w-full -rotate-90">
                    <circle
                      cx="68"
                      cy="68"
                      r={donutRadius}
                      fill="none"
                      stroke="var(--color-surface-sunken)"
                      strokeWidth="12"
                    />
                    <circle
                      cx="68"
                      cy="68"
                      r={donutRadius}
                      fill="none"
                      stroke="var(--color-accent)"
                      strokeWidth="12"
                      strokeLinecap="round"
                      strokeDasharray={`${donutCircumference * coveredFraction} ${donutCircumference}`}
                    />
                  </svg>
                  <div className="absolute inset-0 flex flex-col items-center justify-center">
                    <span className="text-[22px] font-semibold tracking-tight text-ink">
                      {coverage ?? "-"}%
                    </span>
                    <span className="text-[10px] text-ink-subtle">列表页已覆盖</span>
                  </div>
                </div>
                <div className="min-w-0 flex-1">
                  <p className="text-[11.5px] leading-relaxed text-ink-muted">
                    {metricByLabel(data.metrics, "组件列表页覆盖率")?.value}
                  </p>
                  <p className="mt-1.5 text-[11px] leading-relaxed text-ink-subtle">
                    已覆盖页面里的型号基本不重复，断点续爬可继续提升命中率。
                  </p>
                </div>
              </div>
            </div>

            <div className="rounded-card bg-surface p-5 shadow-xs">
              <div className="flex items-center gap-2">
                <Building2 className="h-4 w-4 text-accent" strokeWidth={2} />
                <h2 className="text-[14px] font-semibold tracking-tight text-ink">
                  组件参数来源
                </h2>
              </div>
              <div className="mt-4 flex flex-col gap-3">
                {credibilityRows.map((row) => {
                  const max = Math.max(...credibilityRows.map((r) => r.value), 1);
                  return (
                    <div key={row.label}>
                      <div className="flex items-center justify-between text-[11.5px]">
                        <span className="text-ink-muted">{row.label}</span>
                        <span className="font-mono text-ink">{row.value} 条</span>
                      </div>
                      <div className="mt-1 h-2 overflow-hidden rounded-full bg-surface-sunken">
                        <div
                          className={`h-full rounded-full ${row.tone}`}
                          style={{ width: `${Math.max((row.value / max) * 100, 4)}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        </section>

        <section className="mt-4 grid gap-3 lg:grid-cols-[1fr_1fr]">
          <div className="rounded-card bg-surface p-5 shadow-xs">
            <h2 className="text-[14px] font-semibold tracking-tight text-ink">
              数据可信度分级
            </h2>
            <p className="mt-1 text-[11.5px] leading-relaxed text-ink-subtle">
              报告里每个参数都标注来源等级，查得到的给链接、查不到的不编数。
            </p>
            <ul className="mt-4 flex flex-col gap-2">
              {[
                ["已人工核验", "本地参数库，优先级最高", "bg-positive"],
                ["联网查到（同型号）", "产品页 / 厂商数据表，保留公开链接", "bg-accent"],
                ["图片型数据表识读", "模型只做 OCR，数值由规则抽取", "bg-accent"],
                ["同系列推断", "去功率后缀后一致，报告标注需人工核验", "bg-amber-500"],
                ["待采集", "查不到不编数值，登记待采集清单", "bg-ink-subtle"],
              ].map(([title, desc, tone]) => (
                <li
                  key={title}
                  className="flex items-start gap-2.5 rounded-[10px] border border-line bg-surface-muted px-3 py-2.5"
                >
                  <span className={`mt-1 h-2 w-2 shrink-0 rounded-full ${tone}`} />
                  <div>
                    <p className="text-[12px] font-medium text-ink">{title}</p>
                    <p className="mt-0.5 text-[11px] leading-relaxed text-ink-muted">
                      {desc}
                    </p>
                  </div>
                </li>
              ))}
            </ul>
          </div>

          <div className="rounded-card bg-surface p-5 shadow-xs">
            <h2 className="text-[14px] font-semibold tracking-tight text-ink">
              数据资产全览
            </h2>
            <div className="mt-3 flex flex-col gap-1">
              {data.metrics.map((metric) => (
                <div
                  key={metric.label}
                  className="flex items-baseline justify-between gap-3 border-b border-line/60 py-2 last:border-0"
                >
                  <span className="min-w-0 text-[12px] text-ink-muted">
                    {metric.label}
                  </span>
                  <span className="shrink-0 font-mono text-[12px] font-medium text-ink">
                    {metric.value}
                  </span>
                </div>
              ))}
            </div>
            <p className="mt-4 text-[11px] leading-relaxed text-ink-subtle">
              {data.note}
            </p>
          </div>
        </section>
      </main>
    </div>
  );
}
