import React from "react";
import { ObservabilityMarkers, TelemetryPoint } from "../types";

interface Props {
  points: TelemetryPoint[];
  markers: ObservabilityMarkers;
}

interface SeriesConfig {
  title: string;
  unit: string;
  color: string;
  maxValue?: number;
  threshold?: number;
  extractor: (p: TelemetryPoint) => number;
}

export const MetricsCharts: React.FC<Props> = ({ points, markers }) => {
  if (points.length === 0) {
    return (
      <div className="flex h-40 items-center justify-center rounded-xl border border-slate-800 bg-slate-900/60 text-sm text-slate-400">
        Waiting for 15s streaming telemetry ticks from ml-worker...
      </div>
    );
  }

  const width = 380;
  const height = 135;
  const pad = 22;
  const minTs = points[0].timestamp;
  const maxTs = Math.max(minTs + 1, points[points.length - 1].timestamp);
  const maxIdx = Math.max(1, points.length - 1);

  const toX = (i: number) => pad + (i / maxIdx) * (width - pad * 2);
  const markerX = (ts: number) => {
    const ratio = (ts - minTs) / (maxTs - minTs);
    if (ratio < 0 || ratio > 1) return null;
    return pad + ratio * (width - pad * 2);
  };

  const series: SeriesConfig[] = [
    {
      title: "Streaming Anomaly Score",
      unit: "",
      color: "#38bdf8",
      maxValue: 1,
      threshold: 0.72,
      extractor: (p) => p.anomaly_score,
    },
    {
      title: "p95 Latency",
      unit: "s",
      color: "#a78bfa",
      extractor: (p) => Number(p.features?.latency ?? 0),
    },
    {
      title: "HTTP 5xx Error Rate",
      unit: "%",
      color: "#fb7185",
      maxValue: 100,
      extractor: (p) => Number(p.features?.error_rate ?? 0) * 100,
    },
    {
      title: "CPU & Memory",
      unit: "%",
      color: "#34d399",
      maxValue: 100,
      extractor: (p) => Number(p.features?.cpu ?? 0),
    },
  ];

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
        <span className="font-semibold uppercase tracking-wider text-slate-300">
          Live Service Metrics (Grafana-Free Local Telemetry)
        </span>
        <div className="flex flex-wrap items-center gap-4">
          <span className="flex items-center gap-1">
            <span className="inline-block h-2 w-2 rounded-full bg-cyan-400" /> Deploy
          </span>
          <span className="flex items-center gap-1">
            <span className="inline-block h-2 w-2 rounded-full bg-emerald-400" /> Recovered
          </span>
          <span className="flex items-center gap-1">
            <span className="inline-block h-2 w-2 rounded-full bg-amber-400" /> ADWIN Drift
          </span>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {series.map((cfg) => {
          const values = points.map(cfg.extractor);
          const latest = values[values.length - 1] ?? 0;
          const memLatest = Number(points[points.length - 1]?.features?.memory ?? 0);
          const yMax = cfg.maxValue ?? Math.max(0.1, ...values) * 1.2;
          const toY = (v: number) =>
            height - pad - Math.max(0, Math.min(1, v / yMax)) * (height - pad * 2);

          const path = values
            .map((v, i) => `${i === 0 ? "M" : "L"}${toX(i).toFixed(1)},${toY(v).toFixed(1)}`)
            .join(" ");

          return (
            <div key={cfg.title} className="rounded-xl border border-slate-800 bg-slate-900/70 p-3">
              <div className="mb-1 flex items-center justify-between text-xs">
                <span className="font-medium text-slate-300">{cfg.title}</span>
                <span className="font-mono text-slate-200">
                  {latest.toFixed(cfg.unit === "s" ? 3 : 1)}
                  {cfg.unit}
                  {cfg.title === "CPU & Memory" ? ` · ${memLatest.toFixed(0)} MB` : ""}
                </span>
              </div>
              <svg viewBox={`0 0 ${width} ${height}`} className="w-full overflow-visible">
                {cfg.threshold !== undefined && (
                  <line
                    x1={pad}
                    y1={toY(cfg.threshold)}
                    x2={width - pad}
                    y2={toY(cfg.threshold)}
                    stroke="#fb7185"
                    strokeDasharray="4 4"
                    strokeWidth={1}
                  />
                )}
                {points.map((p, i) =>
                  p.drift_detected ? (
                    <line
                      key={`d-${i}`}
                      x1={toX(i)}
                      y1={pad}
                      x2={toX(i)}
                      y2={height - pad}
                      stroke="#fbbf24"
                      strokeWidth={1.6}
                      strokeOpacity={0.7}
                    />
                  ) : null
                )}
                {(markers.deployments || []).map((m) => {
                  const mx = markerX(m.ts_epoch);
                  return mx !== null ? (
                    <line
                      key={`dep-${m.id}`}
                      x1={mx}
                      y1={pad}
                      x2={mx}
                      y2={height - pad}
                      stroke="#22d3ee"
                      strokeDasharray="3 2"
                      strokeWidth={1.5}
                    />
                  ) : null;
                })}
                {(markers.recoveries || []).map((m) => {
                  const mx = markerX(m.ts_epoch);
                  return mx !== null ? (
                    <line
                      key={`rec-${m.id}`}
                      x1={mx}
                      y1={pad}
                      x2={mx}
                      y2={height - pad}
                      stroke="#34d399"
                      strokeWidth={1.8}
                    />
                  ) : null;
                })}
                <path d={path} fill="none" stroke={cfg.color} strokeWidth={2.2} />
              </svg>
            </div>
          );
        })}
      </div>
    </div>
  );
};
