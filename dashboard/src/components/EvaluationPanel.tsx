import React from "react";
import { EvaluationReport } from "../types";

interface Props {
  report: EvaluationReport | null;
}

export const EvaluationPanel: React.FC<Props> = ({ report }) => {
  if (!report || report.available === false || !report.metrics) {
    return (
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-8 text-center text-sm text-slate-400">
        {report?.message || "No evaluation results found yet. Run: python scripts/evaluate.py"}
      </div>
    );
  }

  const m = report.metrics;
  const adw = report.adwin_vs_fixed;
  const gem = report.gemini_vs_fallback;

  const cards = [
    { label: "Precision / Recall", value: `${(m.precision * 100).toFixed(0)}% / ${(m.recall * 100).toFixed(0)}%` },
    { label: "False Alarms", value: `${m.false_alarm_count} / ${report.normal_scenarios}` },
    { label: "Mean TTD", value: `${m.mean_ttd_seconds}s` },
    { label: "RCA Accuracy", value: `${(m.rca_accuracy * 100).toFixed(0)}%` },
    {
      label: "Bandit Top-1 / Top-3",
      value: `${(m.bandit_top1_accuracy * 100).toFixed(0)}% / ${(m.bandit_top3_accuracy * 100).toFixed(0)}%`,
    },
    { label: "Mean MTTR", value: `${m.mean_mttr_seconds}s` },
  ];

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-4 md:grid-cols-3 lg:grid-cols-6">
        {cards.map((c) => (
          <div key={c.label} className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
            <div className="text-[11px] text-slate-400">{c.label}</div>
            <div className="mt-1 text-lg font-bold text-cyan-300">{c.value}</div>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {adw && (
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 text-xs">
            <h3 className="mb-2 text-sm font-semibold text-slate-200">
              ADWIN Adaptive vs Fixed-Threshold Baseline (Traffic Drift)
            </h3>
            <p className="text-slate-400">Scenario: {adw.scenario}</p>
            <div className="mt-3 grid grid-cols-2 gap-3">
              <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3">
                <div className="text-emerald-300 font-semibold">ADWIN Adaptive</div>
                <div className="mt-1 text-slate-200">
                  Drifts detected: {adw.adwin_drifts_detected} · False alarms:{" "}
                  <span className="font-bold text-emerald-300">{adw.adwin_false_alarms}</span>
                </div>
              </div>
              <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3">
                <div className="text-rose-300 font-semibold">
                  Fixed Threshold (&gt;{adw.fixed_threshold_upper_rps} rps)
                </div>
                <div className="mt-1 text-slate-200">
                  False alarms:{" "}
                  <span className="font-bold text-rose-300">{adw.fixed_threshold_false_alarms}</span>
                </div>
              </div>
            </div>
          </div>
        )}

        {gem && (
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 text-xs">
            <h3 className="mb-2 text-sm font-semibold text-slate-200">Gemini vs Fallback RCA</h3>
            <div className="space-y-1.5 text-slate-300">
              <div>
                Key Configured:{" "}
                <span className="font-mono text-cyan-300">{String(gem.gemini_key_configured)}</span>
              </div>
              <div>
                Gemini Result:{" "}
                <span className="font-mono text-amber-300">{gem.gemini_source_returned}</span> ({gem.gemini_model})
              </div>
              <div>
                Fallback Result:{" "}
                <span className="font-mono text-emerald-300">{gem.fallback_source_returned}</span> ({gem.fallback_model})
              </div>
              <div className="text-[11px] text-slate-400">Status: {gem.gemini_status}</div>
            </div>
          </div>
        )}
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="text-sm font-semibold text-slate-200">
            Per-Scenario Evaluation Results ({report.total_scenarios} scenarios)
          </h3>
          <span className="text-[11px] text-slate-500">{report.generated_at}</span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 text-slate-400">
              <tr>
                <th className="py-2">Scenario</th>
                <th>Fault?</th>
                <th>Detected</th>
                <th>False Alarm</th>
                <th>TTD</th>
                <th>Root Cause OK</th>
                <th>Top-1 Fix</th>
                <th>Top-1 OK</th>
                <th>Top-3 OK</th>
                <th>Recovered</th>
                <th>MTTR</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {(report.scenarios || []).map((r) => (
                <tr key={r.id} className="hover:bg-slate-800/40">
                  <td className="py-2 font-mono text-cyan-300">{r.id}</td>
                  <td>{r.is_fault ? "Yes" : "No"}</td>
                  <td className={r.detected ? "text-emerald-300" : "text-slate-400"}>
                    {String(r.detected)}
                  </td>
                  <td className={r.false_alarm ? "text-rose-400 font-bold" : "text-slate-400"}>
                    {String(r.false_alarm)}
                  </td>
                  <td>{r.ttd_seconds !== null ? `${r.ttd_seconds}s` : "-"}</td>
                  <td>{r.rca_correct === null ? "-" : r.rca_correct ? "PASS" : "FAIL"}</td>
                  <td className="font-mono">{r.top1_fix}</td>
                  <td>{r.bandit_top1 === null ? "-" : r.bandit_top1 ? "PASS" : "FAIL"}</td>
                  <td>{r.bandit_top3 === null ? "-" : r.bandit_top3 ? "PASS" : "FAIL"}</td>
                  <td>{r.recovery_verified === null ? "-" : r.recovery_verified ? "YES" : "NO"}</td>
                  <td>{r.mttr_seconds !== null ? `${r.mttr_seconds}s` : "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
