import React from "react";
import { LearningAnalytics } from "../types";

interface Props {
  analytics: LearningAnalytics | null;
}

export const LearningPanel: React.FC<Props> = ({ analytics }) => {
  if (!analytics) {
    return <div className="text-sm text-slate-400">Loading learning analytics...</div>;
  }

  const curve = analytics.learning_curve;
  const width = 560;
  const height = 160;
  const pad = 28;
  const vals = curve.map((c) => c.cumulative_reward);
  const minV = Math.min(0, ...vals);
  const maxV = Math.max(1, ...vals);
  const span = Math.max(1, maxV - minV);
  const maxStep = Math.max(1, curve.length - 1);

  const path = curve
    .map((pt, idx) => {
      const x = pad + (idx / maxStep) * (width - pad * 2);
      const y = height - pad - ((pt.cumulative_reward - minV) / span) * (height - pad * 2);
      return `${idx === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="mb-2 text-sm font-semibold text-slate-200">
            Bandit Cumulative Reward Learning Curve
          </h3>
          {curve.length === 0 ? (
            <p className="py-10 text-center text-xs text-slate-400">
              No rewards recorded yet. Approve or reject an incident fix to update the bandit.
            </p>
          ) : (
            <svg viewBox={`0 0 ${width} ${height}`} className="w-full">
              <path d={path} fill="none" stroke="#34d399" strokeWidth={2.5} />
              {curve.map((pt, idx) => {
                const x = pad + (idx / maxStep) * (width - pad * 2);
                const y = height - pad - ((pt.cumulative_reward - minV) / span) * (height - pad * 2);
                return (
                  <circle
                    key={idx}
                    cx={x}
                    cy={y}
                    r={3.5}
                    fill={pt.reward > 0 ? "#10b981" : "#f43f5e"}
                  />
                );
              })}
            </svg>
          )}
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="mb-3 text-sm font-semibold text-slate-200">Jev Gatekeeper Auto-Trust Scores</h3>
          <div className="space-y-3">
            {analytics.trust_scores.map((t) => (
              <div key={t.fix_type}>
                <div className="mb-1 flex justify-between text-xs">
                  <span className="font-mono text-slate-200">{t.fix_type}</span>
                  <span className="text-slate-400">
                    {(t.trust_score * 100).toFixed(0)}% (ok:{t.successes} / fail:{t.failures} / rej:{t.rejections})
                  </span>
                </div>
                <div className="h-2 w-full rounded bg-slate-800">
                  <div
                    className="h-2 rounded bg-cyan-400 transition-all"
                    style={{ width: `${Math.min(100, t.trust_score * 100)}%` }}
                  />
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="mb-3 text-sm font-semibold text-slate-200">Fix Success Rates</h3>
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 text-slate-400">
              <tr>
                <th className="py-2">Action</th>
                <th>Total</th>
                <th>Verified</th>
                <th>Failed</th>
                <th>Rejected</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {analytics.fix_success_rates.map((r) => (
                <tr key={r.action}>
                  <td className="py-2 font-mono text-cyan-300">{r.action}</td>
                  <td>{r.total}</td>
                  <td className="text-emerald-400">{r.verified}</td>
                  <td className="text-rose-400">{r.failed}</td>
                  <td className="text-amber-400">{r.rejected}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="mb-3 text-sm font-semibold text-slate-200">Adaptive RAG Document Weights</h3>
          <div className="max-h-64 space-y-2 overflow-y-auto pr-1">
            {analytics.rag_documents.map((doc) => (
              <div
                key={doc.id}
                className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2 text-xs"
              >
                <div>
                  <div className="font-medium text-slate-200">{doc.title}</div>
                  <div className="text-slate-400">
                    source: {doc.source} · ok:{doc.success_count} / fail:{doc.failure_count}
                  </div>
                </div>
                <span className="rounded bg-slate-800 px-2 py-1 font-mono text-emerald-300">
                  w={doc.weight.toFixed(2)}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
};
