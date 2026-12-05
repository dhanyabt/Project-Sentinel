import React from "react";
import { Search } from "lucide-react";
import { LogEntry } from "../types";

interface Props {
  logs: LogEntry[];
  query: string;
  level: string;
  onQueryChange: (q: string) => void;
  onLevelChange: (lvl: string) => void;
}

export const LogViewer: React.FC<Props> = ({
  logs,
  query,
  level,
  onQueryChange,
  onLevelChange,
}) => {
  const levelColor = (lvl: string) => {
    const u = (lvl || "INFO").toUpperCase();
    if (u === "ERROR" || u === "CRITICAL") return "text-rose-400";
    if (u === "WARNING") return "text-amber-300";
    return "text-emerald-300";
  };

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <h3 className="text-sm font-semibold text-slate-200">
          Structured Log Viewer ({logs.length} lines)
        </h3>
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-500" />
            <input
              value={query}
              onChange={(e) => onQueryChange(e.target.value)}
              placeholder="Filter message, trace_id, commit..."
              className="rounded-lg border border-slate-700 bg-slate-950 py-1.5 pl-8 pr-3 text-xs text-slate-200 placeholder-slate-500"
            />
          </div>
          <select
            value={level}
            onChange={(e) => onLevelChange(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="">All Levels</option>
            <option value="INFO">INFO</option>
            <option value="WARNING">WARNING</option>
            <option value="ERROR">ERROR</option>
            <option value="CRITICAL">CRITICAL</option>
          </select>
        </div>
      </div>

      <div className="max-h-96 space-y-1 overflow-y-auto rounded-lg border border-slate-800 bg-slate-950 p-3 font-mono text-[11px]">
        {logs.length === 0 ? (
          <div className="py-8 text-center text-slate-500">No matching logs captured yet.</div>
        ) : (
          logs.map((log, idx) => (
            <div key={idx} className="flex flex-wrap items-baseline gap-2 border-b border-slate-900 pb-1">
              <span className="text-slate-500">{log.timestamp || "-"}</span>
              <span className={`font-semibold ${levelColor(log.level)}`}>
                [{(log.level || "INFO").toUpperCase()}]
              </span>
              {log.trace_id && (
                <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-cyan-300">
                  trace:{log.trace_id.slice(0, 8)}
                </span>
              )}
              <span className="text-slate-200">{log.message}</span>
            </div>
          ))
        )}
      </div>
    </div>
  );
};
