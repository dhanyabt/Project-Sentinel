import React from "react";
import { CostReport } from "../types";

interface Props {
  cost: CostReport | null;
}

export const CostPanel: React.FC<Props> = ({ cost }) => {
  if (!cost) {
    return <div className="text-sm text-slate-400">Loading cost & rightsizing analysis...</div>;
  }

  const s = cost.summary;
  const badge = (status: string) => {
    if (status === "idle_oversized" || status === "oversized") {
      return "border-amber-500/40 bg-amber-500/15 text-amber-300";
    }
    if (status === "underprovisioned") {
      return "border-rose-500/40 bg-rose-500/15 text-rose-300";
    }
    return "border-emerald-500/40 bg-emerald-500/15 text-emerald-300";
  };

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 gap-4 md:grid-cols-4">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Current Monthly Est.</div>
          <div className="mt-1 text-xl font-bold text-slate-100">
            ${s.total_current_monthly_usd.toFixed(2)}/mo
          </div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Recommended Monthly Est.</div>
          <div className="mt-1 text-xl font-bold text-cyan-300">
            ${s.total_recommended_monthly_usd.toFixed(2)}/mo
          </div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Estimated Monthly Savings</div>
          <div className="mt-1 text-xl font-bold text-emerald-400">
            ${s.estimated_monthly_savings_usd.toFixed(2)}/mo
          </div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Estimated Annual Savings</div>
          <div className="mt-1 text-xl font-bold text-emerald-300">
            ${s.estimated_annual_savings_usd.toFixed(2)}/yr
          </div>
        </div>
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <h3 className="mb-3 text-sm font-semibold text-slate-200">
          Service Utilization & Rightsizing Recommendations ({s.samples_analyzed} telemetry samples)
        </h3>
        <div className="space-y-3">
          {cost.services.map((svc) => (
            <div
              key={svc.service}
              className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="font-mono text-sm font-bold text-cyan-300">{svc.service}</span>
                  <span className={`rounded border px-2 py-0.5 text-[10px] font-bold ${badge(svc.status)}`}>
                    {svc.status}
                  </span>
                </div>
                <div className="font-mono text-emerald-300">
                  Savings: ${svc.estimated_monthly_savings_usd.toFixed(2)}/mo
                </div>
              </div>
              <div className="mt-1 text-slate-400">
                Avg CPU: {svc.avg_cpu_pct}% · p95 CPU: {svc.p95_cpu_pct}% · RAM: {svc.avg_mem_mb} MB (
                {svc.mem_utilization_pct}%) · Spec: {svc.current_spec} →{" "}
                <span className="text-slate-200">{svc.recommended_spec}</span>
              </div>
              <div className="mt-1 text-slate-300">{svc.rationale}</div>
            </div>
          ))}
        </div>
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs text-slate-400">
        <span className="font-semibold text-slate-200">Pricing & Threshold Assumptions: </span>
        ${cost.assumptions.vcpu_hourly_usd}/vCPU-hr, ${cost.assumptions.gb_ram_hourly_usd}/GB-hr,{" "}
        {cost.assumptions.hours_per_month} hrs/mo; idle &lt;{cost.assumptions.idle_cpu_threshold_pct}% avg CPU,
        oversized &lt;{cost.assumptions.oversized_cpu_threshold_pct}% p95 CPU &amp; &lt;
        {cost.assumptions.oversized_mem_threshold_pct}% RAM, saturated &gt;=
        {cost.assumptions.saturated_cpu_threshold_pct}% p95 CPU.
      </div>
    </div>
  );
};
