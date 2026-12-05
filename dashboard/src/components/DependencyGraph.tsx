import React from "react";
import { Incident } from "../types";

interface Props {
  graph: Incident["dependency_graph"];
}

export const DependencyGraph: React.FC<Props> = ({ graph }) => {
  const nodes = graph?.nodes || [];
  const edges = graph?.edges || [];

  if (nodes.length === 0) {
    return <p className="text-xs text-slate-400">No span graph recorded.</p>;
  }

  const width = 440;
  const height = 160;
  const positions: Record<string, { x: number; y: number }> = {};
  nodes.forEach((n, idx) => {
    const col = idx % 3;
    const row = Math.floor(idx / 3);
    positions[n.id] = {
      x: 75 + col * 145,
      y: 45 + row * 70,
    };
  });

  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="w-full rounded border border-slate-800 bg-slate-950/70">
      <defs>
        <marker id="arrow" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">
          <path d="M0,0 L0,6 L6,3 z" fill="#64748b" />
        </marker>
      </defs>
      {edges.map((e, i) => {
        const s = positions[e.source];
        const t = positions[e.target];
        if (!s || !t) return null;
        return (
          <line
            key={`edge-${i}`}
            x1={s.x}
            y1={s.y}
            x2={t.x}
            y2={t.y}
            stroke={e.errors > 0 ? "#fb7185" : "#475569"}
            strokeWidth={e.errors > 0 ? 2 : 1.2}
            markerEnd="url(#arrow)"
          />
        );
      })}
      {nodes.map((n) => {
        const pos = positions[n.id];
        return (
          <g key={n.id} transform={`translate(${pos.x},${pos.y})`}>
            <rect
              x={-56}
              y={-18}
              width={112}
              height={36}
              rx={8}
              fill={n.is_root_cause ? "#4c0519" : "#0f172a"}
              stroke={n.is_root_cause ? "#f43f5e" : "#334155"}
              strokeWidth={n.is_root_cause ? 2 : 1}
            />
            <text textAnchor="middle" y={-1} fill="#f8fafc" fontSize="10" fontWeight="600">
              {n.id}
            </text>
            <text textAnchor="middle" y={11} fill={n.is_root_cause ? "#fda4af" : "#94a3b8"} fontSize="8.5">
              {n.is_root_cause ? "ROOT CAUSE" : `errs:${n.errors}`}
            </text>
          </g>
        );
      })}
    </svg>
  );
};
