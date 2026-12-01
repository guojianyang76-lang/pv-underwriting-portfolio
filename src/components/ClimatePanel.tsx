import { CloudSun, Info, TriangleAlert } from "lucide-react";

import type { ClimateInfo } from "@/lib/report-types";
import SectionLabel from "./SectionLabel";

function Value({ label, value, unit }: { label: string; value: string; unit?: string }) {
  return (
    <div className="rounded-card bg-navy-soft px-3.5 py-3">
      <dt className="text-[10px] font-medium uppercase tracking-[0.12em] text-ink-subtle">
        {label}
      </dt>
      <dd className="mt-1 text-[19px] font-semibold leading-none tracking-tight tnum text-ink">
        {value}
        {unit ? (
          <span className="ml-1 text-[11px] font-normal text-ink-muted">{unit}</span>
        ) : null}
      </dd>
    </div>
  );
}

export default function ClimatePanel({ climate }: { climate?: ClimateInfo }) {
  if (!climate || climate.status === "not_attempted") {
    return (
      <div className="rounded-panel bg-surface p-5 shadow-xs">
        <p className="text-[12.5px] leading-relaxed text-ink-muted">
          投保单与照片里都没有拿到安装地区，无法自动查询当地气温与荷载数据。
        </p>
      </div>
    );
  }

  if (climate.status !== "ok") {
    return (
      <div className="rounded-panel bg-surface p-5 shadow-xs">
        <p className="flex items-center gap-1.5 text-[12.5px] font-medium text-ink">
          <TriangleAlert className="h-3.5 w-3.5 text-amber-600" strokeWidth={2} />
          气象数据未自动取到
        </p>
        <p className="mt-2 text-[11.5px] leading-[1.75] text-ink-muted">
          {climate.reason ?? "查询失败"}
        </p>
        <p className="mt-2 text-[11px] leading-relaxed text-ink-subtle">
          这种情况按规则不由系统猜一个值，请核保人按上面给出的候选站点指定后重跑。
        </p>
      </div>
    );
  }

  const snowText =
    typeof climate.snow_pa === "number"
      ? `${climate.snow_pa}`
      : "不适用";
  const hailText =
    typeof climate.max_hail_mm === "number"
      ? `${climate.max_hail_mm}`
      : "待核实";

  return (
    <section className="flex flex-col gap-4">
      <SectionLabel
        title="地区气象数据（自动查询）"
        labelEn="CLIMATE LOOKUP"
        icon={CloudSun}
        hint="依据照片水印地址推断安装地区后联网取的规范值"
      />

      <div className="flex flex-col gap-4 rounded-panel bg-surface p-5 shadow-xs">
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[12px] text-ink-muted">
          <span className="font-medium text-ink">
            {climate.province}
            {climate.requested_city}
          </span>
          <span className="text-line-strong">·</span>
          <span>依据{climate.basis ?? "投保单填写"}</span>
          <span className="text-line-strong">·</span>
          <span>{climate.origin ?? "在线查询"}</span>
        </p>

        <dl className="grid grid-cols-3 gap-2.5">
          <Value label="50年重现期设计风速" value={String(climate.design_wind_ms ?? "—")} unit="m/s" />
          <Value label="雪荷载" value={snowText} unit={typeof climate.snow_pa === "number" ? "Pa" : ""} />
          <Value
            label="历史最大冰雹"
            value={hailText}
            unit={typeof climate.max_hail_mm === "number" ? "mm" : ""}
          />
        </dl>
        {typeof climate.max_hail_mm !== "number" ? (
          <p className="rounded-card bg-amber-50 px-3 py-2 text-[11px] leading-relaxed text-amber-900 ring-1 ring-inset ring-amber-200/70">
            当前城市还没有可追溯的历史冰雹记录，抗冰雹一项不参与量化；系统不会用一个猜测值替代。
          </p>
        ) : null}

        <div className="flex flex-col gap-2 border-t border-line pt-3">
          <p className="text-[11.5px] leading-relaxed text-ink-muted">
            <span className="font-medium text-ink">取数口径：</span>
            实际取的是 <span className="font-mono">{climate.station}</span> 站
            {climate.station_proxy ? (
              <span className="ml-1.5 rounded-full bg-amber-50 px-2 py-[1px] text-[10px] text-amber-800 ring-1 ring-inset ring-amber-200">
                邻近站点代理
              </span>
            ) : (
              <span className="ml-1.5 rounded-full bg-emerald-50 px-2 py-[1px] text-[10px] text-emerald-700 ring-1 ring-inset ring-emerald-200">
                本地同名站点
              </span>
            )}
          </p>
          {climate.station_note ? (
            <p className="rounded-[12px] bg-surface-sunken px-3 py-2 text-[11px] leading-[1.7] text-ink-muted">
              {climate.station_note}
            </p>
          ) : null}
          {climate.source ? (
            <p className="flex gap-1.5 text-[10.5px] leading-[1.7] text-ink-subtle">
              <Info className="mt-[2px] h-3 w-3 shrink-0" strokeWidth={2} />
              <span>{climate.source}</span>
            </p>
          ) : null}
        </div>
      </div>
    </section>
  );
}
