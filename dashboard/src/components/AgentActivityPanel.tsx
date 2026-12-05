import React from "react";
import { AgentActivityEntry } from "../types";

interface Props {
  entries: AgentActivityEntry[];
  selectedRole: string;
  onRoleChange: (role: string) => void;
}

const ROLES = ["", "Monitor", "Investigator", "Diagnoser", "Remediator", "Verifier"];

export const AgentActivityPanel: React.FC<Props> = ({ entries, selectedRole, onRoleChange }) => {
  const roleBadge = (role: string) => {
    const map: Record<string, string> = {
      Monitor: "border-cyan-500/40 bg-cyan-500/15 text-cyan-300",
      Investigator: "border-violet-500/40 bg-violet-500/15 text-violet-300",
      Diagnoser: "border-amber-500/40 bg-amber-500/15 text-amber-300",
      Remediator: "border-rose-500/40 bg-rose-500/15 text-rose-300",
      Verifier: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
    };
    return map[role] || "border-slate-700 bg-slate-800 text-slate-300";
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-sm font-semibold text-slate-200">
          Multi-Agent Activity Stream ({entries.length} events)
        </h2>
        <div className="flex flex-wrap gap-1.5">
          {ROLES.map((r) => (
            <button
              key={r || "ALL"}
              onClick={() => onRoleChange(r)}
              className={`rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
                selectedRole === r
                  ? "border-cyan-500 bg-cyan-500/20 text-cyan-200"
                  : "border-slate-700 bg-slate-900 text-slate-400 hover:bg-slate-800"
              }`}
            >
              {r || "All Agents"}
            </button>
          ))}
        </div>
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        {entries.length === 0 ? (
          <p className="py-8 text-center text-xs text-slate-400">
            No agent activity recorded yet for this filter.
          </p>
        ) : (
          <div className="max-h-[540px] space-y-2 overflow-y-auto pr-1">
            {entries.map((e) => (
              <div
                key={e.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/70 px-3 py-2 text-xs"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span className={`rounded border px-2 py-0.5 text-[10px] font-bold ${roleBadge(e.agent_role)}`}>
                    {e.agent_role}
                  </span>
                  <span className="font-mono text-cyan-300">{e.action}</span>
                  {e.incident_id && (
                    <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">
                      Incident #{e.incident_id}
                    </span>
                  )}
                  <span className="text-slate-400">status: {e.status}</span>
                </div>
                <div className="text-[10px] text-slate-500">
                  actor: {e.actor} · {e.created_at}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};
