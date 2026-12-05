import React from "react";
import { TelemetryPoint } from "../types";

interface Props {
  points: TelemetryPoint[];
}

export const AnomalyChart: React.FC<Props> = ({ points }) => {
  const width = 640;
  const height = 190;
  const pad = 26;

  if (points.length === 0) {
    return (
      <div className="flex h-48 items-center justify-center rounded-lg border border-slate-800 bg-slate-900/60 text-sm text-slate-400">
        Waiting for ml-worker 15s streaming telemetry ticks...
      </div>
    );
  }

  const maxIdx = Math.max(1, points.length - 1);
  const toX = (i: number) => pad + (i / maxIdx) * (width - pad * 2);
  const toY = (v: number) => height - pad - Math.max(0, Math.min(1, v)) * (height - pad * 2);

  const linePath = points
    .map((p, i) => `${i === 0 ? "M" : "L"}${toX(i).toFixed(1)},${toY(p.anomaly_score).toFixed(1)}`)
    .join(" ");

  const highY = toY(0.72);
  const lowY = toY(0.45);

  return (
    <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-3">
      <div className="mb-2 flex items-center justify-between text-xs text-slate-400">
        <span>Streaming HalfSpaceTrees Anomaly Score (0.0 – 1.0)</span>
        <div className="flex items-center gap-4">
          <span className="flex items-center gap-1">
            <span className="inline-block h-2 w-2 rounded-full bg-rose-400" /> Threshold 0.72
          </span>
          <span className="flex items-center gap-1">
            <span className="inline-block h-2 w-2 rounded-full bg-amber-400" /> ADWIN Drift
          </span>
        </div>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="w-full overflow-visible">
        <line x1={pad} y1={highY} x2={width - pad} y2={highY} stroke="#fb7185" strokeDasharray="4 4" strokeWidth={1} />
        <line x1={pad} y1={lowY} x2={width - pad} y2={lowY} stroke="#64748b" strokeDasharray="3 3" strokeWidth={1} />
        {points.map((p, i) =>
          p.drift_detected ? (
            <line
              key={`drift-${i}`}
              x1={toX(i)}
              y1={pad}
              x2={toX(i)}
              y2={height - pad}
              stroke="#fbbf24"
              strokeWidth={2}
              strokeOpacity={0.75}
            />
          ) : null
        )}
        <path d={linePath} fill="none" stroke="#38bdf8" strokeWidth={2.5} />
        {points.map((p, i) => (
          <circle
            key={`pt-${i}`}
            cx={toX(i)}
            cy={toY(p.anomaly_score)}
            r={p.is_anomaly ? 4 : 2.5}
            fill={p.is_anomaly ? "#f43f5e" : p.drift_detected ? "#fbbf24" : "#38bdf8"}
          />
        ))}
        <text x={4} y={highY + 4} fill="#fb7185" fontSize="10">0.72</text>
        <text x={4} y={lowY + 4} fill="#94a3b8" fontSize="10">0.45</text>
      </svg>
    </div>
  );
};
