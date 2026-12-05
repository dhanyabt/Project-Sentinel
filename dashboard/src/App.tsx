import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Bot,
  CheckCircle2,
  DollarSign,
  Download,
  GitCommit,
  History,
  RotateCcw,
  ScrollText,
  ShieldAlert,
  ShieldCheck,
  TrendingUp,
  XCircle,
  Zap,
} from "lucide-react";
import { AgentActivityPanel } from "./components/AgentActivityPanel";
import { CostPanel } from "./components/CostPanel";
import { DependencyGraph } from "./components/DependencyGraph";
import { EvaluationPanel } from "./components/EvaluationPanel";
import { LearningPanel } from "./components/LearningPanel";
import { LogViewer } from "./components/LogViewer";
import { MetricsCharts } from "./components/MetricsCharts";
import {
  AgentActivityEntry,
  BaselineEvent,
  CostReport,
  DeploymentRecord,
  EvaluationReport,
  Incident,
  LearningAnalytics,
  LogEntry,
  ObservabilityMarkers,
  TelemetryPoint,
  TimelineEvent,
} from "./types";

const API_BASE = import.meta.env.VITE_API_URL || "";
const GRAFANA_URL = import.meta.env.VITE_GRAFANA_URL || "http://localhost:3000";

type Tab =
  | "live"
  | "observability"
  | "agents"
  | "cost"
  | "history"
  | "learning"
  | "evaluation"
  | "baseline";

export function App() {
  const [tab, setTab] = useState<Tab>("live");
  const [dataSourceMode, setDataSourceMode] = useState<string>("local");
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [timeline, setTimeline] = useState<TimelineEvent[]>([]);
  const [telemetry, setTelemetry] = useState<TelemetryPoint[]>([]);
  const [markers, setMarkers] = useState<ObservabilityMarkers>({
    deployments: [],
    recoveries: [],
    drifts: [],
  });
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [logQuery, setLogQuery] = useState("");
  const [logLevel, setLogLevel] = useState("");
  const [agentEntries, setAgentEntries] = useState<AgentActivityEntry[]>([]);
  const [agentRoleFilter, setAgentRoleFilter] = useState("");
  const [costReport, setCostReport] = useState<CostReport | null>(null);
  const [baselineEvents, setBaselineEvents] = useState<BaselineEvent[]>([]);
  const [deployments, setDeployments] = useState<DeploymentRecord[]>([]);
  const [analytics, setAnalytics] = useState<LearningAnalytics | null>(null);
  const [evaluation, setEvaluation] = useState<EvaluationReport | null>(null);
  const [killSwitch, setKillSwitch] = useState(false);
  const [tieredAutonomy, setTieredAutonomy] = useState(false);
  const [highRiskPending, setHighRiskPending] = useState<{ incidentId: number; action: string } | null>(null);
  const [highRiskTyped, setHighRiskTyped] = useState("");
  const [rejectReason, setRejectReason] = useState("");
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [banner, setBanner] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    try {
      const logParams = new URLSearchParams({ q: logQuery, level: logLevel, limit: "120" });
      const agentParams = agentRoleFilter ? `?agent=${encodeURIComponent(agentRoleFilter)}` : "";
      const [
        healthRes,
        incRes,
        telRes,
        mkrRes,
        logRes,
        agentRes,
        costRes,
        baseRes,
        depRes,
        ksRes,
        taRes,
        anaRes,
        evalRes,
      ] = await Promise.all([
        fetch(`${API_BASE}/health`),
        fetch(`${API_BASE}/api/incidents`),
        fetch(`${API_BASE}/api/telemetry?limit=80`),
        fetch(`${API_BASE}/api/observability/markers`),
        fetch(`${API_BASE}/api/observability/logs?${logParams.toString()}`),
        fetch(`${API_BASE}/api/audit-logs${agentParams}`),
        fetch(`${API_BASE}/api/analytics/cost`),
        fetch(`${API_BASE}/api/baseline-events`),
        fetch(`${API_BASE}/api/deployments`),
        fetch(`${API_BASE}/api/settings/kill-switch`),
        fetch(`${API_BASE}/api/settings/tiered-autonomy`),
        fetch(`${API_BASE}/api/analytics/learning`),
        fetch(`${API_BASE}/api/evaluation/latest`),
      ]);
      if (healthRes.ok) {
        const h = await healthRes.json();
        if (h.data_source) setDataSourceMode(h.data_source);
      }
      if (incRes.ok) {
        const list: Incident[] = await incRes.json();
        setIncidents(list);
        if (list.length > 0 && selectedId === null) {
          setSelectedId(list[0].id);
        }
      }
      if (telRes.ok) setTelemetry(await telRes.json());
      if (mkrRes.ok) setMarkers(await mkrRes.json());
      if (logRes.ok) setLogs(await logRes.json());
      if (agentRes.ok) setAgentEntries(await agentRes.json());
      if (costRes.ok) setCostReport(await costRes.json());
      if (baseRes.ok) setBaselineEvents(await baseRes.json());
      if (depRes.ok) setDeployments(await depRes.json());
      if (ksRes.ok) setKillSwitch((await ksRes.json()).enabled);
      if (taRes.ok) setTieredAutonomy((await taRes.json()).enabled);
      if (anaRes.ok) setAnalytics(await anaRes.json());
      if (evalRes.ok) setEvaluation(await evalRes.json());
    } catch {
      // Backend may still be starting
    }
  }, [selectedId, logQuery, logLevel, agentRoleFilter]);

  useEffect(() => {
    loadAll();
    const timer = setInterval(loadAll, 5000);
    return () => clearInterval(timer);
  }, [loadAll]);

  const selected = incidents.find((i) => i.id === selectedId) || incidents[0] || null;

  useEffect(() => {
    if (!selected) {
      setTimeline([]);
      return;
    }
    fetch(`${API_BASE}/api/incidents/${selected.id}/timeline`)
      .then((r) => (r.ok ? r.json() : []))
      .then((data) => setTimeline(data))
      .catch(() => setTimeline([]));
  }, [selected]);

  useEffect(() => {
    const wsUrl =
      import.meta.env.VITE_WS_URL ||
      `${window.location.protocol === "https:" ? "wss" : "ws"}://${window.location.host}/ws/incidents`;
    let ws: WebSocket | null = null;
    try {
      ws = new WebSocket(wsUrl);
      ws.onmessage = (evt) => {
        const msg = JSON.parse(evt.data);
        if (msg.type === "telemetry") {
          setTelemetry((prev) => [...prev.slice(-79), msg.data]);
        } else if (msg.type === "incident_created" || msg.type === "incident_updated") {
          loadAll();
        } else if (msg.type === "baseline_adapted") {
          setBaselineEvents((prev) => [msg.data, ...prev]);
        } else if (msg.type === "kill_switch") {
          setKillSwitch(msg.data.enabled);
        } else if (msg.type === "tiered_autonomy") {
          setTieredAutonomy(msg.data.enabled);
        } else if (msg.type === "verification_complete") {
          setBanner(
            `Verification complete for Incident #${msg.data.incident_id}: status=${msg.data.status}, reward=${msg.data.reward}`
          );
          loadAll();
        }
      };
    } catch {
      // Fallback polling remains active
    }
    return () => {
      ws?.close();
    };
  }, [loadAll]);

  const handleApprove = async (
    incidentId: number,
    action: string,
    riskLevel?: string,
    confirmation?: string
  ) => {
    if (riskLevel === "high" && !confirmation) {
      setHighRiskPending({ incidentId, action });
      setHighRiskTyped("");
      return;
    }
    setBusyAction(`approve-${action}`);
    try {
      const res = await fetch(`${API_BASE}/api/incidents/${incidentId}/approve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action,
          approved_by: "sre-operator",
          confirmation: confirmation || undefined,
        }),
      });
      const body = await res.json();
      if (!res.ok) {
        setBanner(`Action blocked: ${body.detail || "unknown error"}`);
      } else {
        setHighRiskPending(null);
        setHighRiskTyped("");
        setBanner(`Approved '${action}' for Incident #${incidentId} (${body.execution.output})`);
      }
      await loadAll();
    } finally {
      setBusyAction(null);
    }
  };

  const handleReject = async (incidentId: number, action: string) => {
    setBusyAction(`reject-${action}`);
    try {
      const res = await fetch(`${API_BASE}/api/incidents/${incidentId}/reject`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action,
          reason: rejectReason || "Operator rejected suggested remediation",
          rejected_by: "sre-operator",
        }),
      });
      if (res.ok) {
        setRejectReason("");
        setBanner(`Rejected '${action}' for Incident #${incidentId}; bandit & trust penalized.`);
      }
      await loadAll();
    } finally {
      setBusyAction(null);
    }
  };

  const handleUndo = async (incidentId: number) => {
    setBusyAction(`undo-${incidentId}`);
    try {
      const res = await fetch(`${API_BASE}/api/incidents/${incidentId}/undo?actor=sre-operator`, {
        method: "POST",
      });
      const body = await res.json();
      if (!res.ok) {
        setBanner(`Undo failed: ${body.detail || "no executed fix found"}`);
      } else {
        setBanner(`Undid remediation on Incident #${incidentId}: ${body.output}`);
      }
      await loadAll();
    } finally {
      setBusyAction(null);
    }
  };

  const toggleKillSwitch = async () => {
    const res = await fetch(`${API_BASE}/api/settings/kill-switch`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled: !killSwitch, actor: "sre-operator" }),
    });
    if (res.ok) {
      const data = await res.json();
      setKillSwitch(data.enabled);
    }
  };

  const toggleTieredAutonomy = async () => {
    const res = await fetch(`${API_BASE}/api/settings/tiered-autonomy`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled: !tieredAutonomy, actor: "sre-operator" }),
    });
    if (res.ok) {
      const data = await res.json();
      setTieredAutonomy(data.enabled);
    }
  };

  const riskBadge = (risk?: string) => {
    const r = (risk || "medium").toLowerCase();
    if (r === "low") return "border-emerald-500/40 bg-emerald-500/15 text-emerald-300";
    if (r === "high") return "border-rose-500/40 bg-rose-500/15 text-rose-300";
    return "border-amber-500/40 bg-amber-500/15 text-amber-300";
  };

  const priorityBadge = (tier?: string) => {
    if (tier === "P1") return "border-rose-500/50 bg-rose-500/20 text-rose-200";
    if (tier === "P2") return "border-amber-500/50 bg-amber-500/20 text-amber-200";
    if (tier === "P3") return "border-cyan-500/40 bg-cyan-500/15 text-cyan-200";
    return "border-slate-700 bg-slate-800 text-slate-300";
  };

  const statusBadge = (status: string) => {
    const map: Record<string, string> = {
      recovered: "bg-emerald-500/20 text-emerald-300 border-emerald-500/40",
      open: "bg-rose-500/20 text-rose-300 border-rose-500/40",
      needs_human_review: "bg-amber-500/20 text-amber-300 border-amber-500/40",
      verifying: "bg-cyan-500/20 text-cyan-300 border-cyan-500/40",
      escalated: "bg-fuchsia-500/20 text-fuchsia-300 border-fuchsia-500/40",
      rejected: "bg-slate-700/40 text-slate-300 border-slate-600",
    };
    return map[status] || "bg-slate-800 text-slate-300 border-slate-700";
  };

  const rcaSourceLabel = (inc: Incident) => {
    if (inc.rca?.rca_source) return inc.rca.rca_source;
    return inc.rca?.model_used?.startsWith("gemini") ? "Gemini" : "Fallback";
  };

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="border-b border-slate-800 bg-slate-900/90 px-6 py-4">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <Activity className="h-7 w-7 text-cyan-400" />
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-lg font-bold tracking-tight">Sentra AI</h1>
                <span className="rounded border border-cyan-500/40 bg-cyan-500/10 px-2 py-0.5 font-mono text-[10px] uppercase text-cyan-300">
                  mode: {dataSourceMode}
                </span>
              </div>
              <p className="text-xs text-slate-400">
                Adaptive Autonomous Operational Intelligence (Closed-Loop AIOps)
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            {dataSourceMode !== "local" && (
              <a
                href={GRAFANA_URL}
                target="_blank"
                rel="noreferrer"
                className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
              >
                Open Grafana LGTM
              </a>
            )}
            <button
              onClick={toggleTieredAutonomy}
              className={`flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                tieredAutonomy
                  ? "border-cyan-500 bg-cyan-500/20 text-cyan-200"
                  : "border-slate-700 bg-slate-800 text-slate-300"
              }`}
            >
              <Zap className="h-3.5 w-3.5" />
              Auto-Run Low Risk: {tieredAutonomy ? "ON" : "OFF"}
            </button>
            <button
              onClick={toggleKillSwitch}
              className={`flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                killSwitch
                  ? "border-rose-500 bg-rose-500/20 text-rose-200"
                  : "border-emerald-600/50 bg-emerald-500/10 text-emerald-300"
              }`}
            >
              {killSwitch ? <ShieldAlert className="h-4 w-4" /> : <ShieldCheck className="h-4 w-4" />}
              Kill Switch: {killSwitch ? "ACTIVE (BLOCKED)" : "ARMED"}
            </button>
          </div>
        </div>

        <nav className="mx-auto mt-4 flex max-w-7xl flex-wrap gap-2">
          {[
            { id: "live", label: "Live Operations", icon: Activity },
            { id: "observability", label: "Metrics & Logs", icon: ScrollText },
            { id: "agents", label: "Agent Activity", icon: Bot },
            { id: "cost", label: "Cost & Rightsizing", icon: DollarSign },
            { id: "history", label: "Incident History", icon: History },
            { id: "learning", label: "Learning & Trust", icon: TrendingUp },
            { id: "evaluation", label: "Evaluation", icon: BarChart3 },
            { id: "baseline", label: "Baseline & Deploys", icon: GitCommit },
          ].map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              onClick={() => setTab(id as Tab)}
              className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                tab === id ? "bg-cyan-500/20 text-cyan-300" : "text-slate-400 hover:bg-slate-800"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </button>
          ))}
        </nav>
      </header>

      <main className="mx-auto max-w-7xl p-6">
        {banner && (
          <div className="mb-4 flex items-center justify-between rounded-lg border border-cyan-500/40 bg-cyan-500/10 px-4 py-2 text-xs text-cyan-200">
            <span>{banner}</span>
            <button onClick={() => setBanner(null)} className="text-cyan-400 hover:underline">
              Dismiss
            </button>
          </div>
        )}

        {tab === "live" && (
          <div className="space-y-6">
            <MetricsCharts points={telemetry} markers={markers} />

            <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
              <div className="space-y-3 lg:col-span-4">
                <h2 className="text-sm font-semibold text-slate-300">
                  Prioritized Incident Feed ({incidents.length})
                </h2>
                <div className="max-h-[680px] space-y-2 overflow-y-auto pr-1">
                  {incidents.length === 0 ? (
                    <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-6 text-center text-xs text-slate-400">
                      No incidents detected yet. Inject a fault or run demo.py to trigger closed-loop detection.
                    </div>
                  ) : (
                    incidents.map((inc) => (
                      <button
                        key={inc.id}
                        onClick={() => setSelectedId(inc.id)}
                        className={`w-full rounded-xl border p-3 text-left transition ${
                          selected?.id === inc.id
                            ? "border-cyan-500/60 bg-slate-900"
                            : "border-slate-800 bg-slate-900/50 hover:border-slate-700"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-1">
                          <span className="text-xs font-bold text-slate-200">
                            #{inc.id} · {inc.incident_type}
                          </span>
                          <div className="flex items-center gap-1">
                            {inc.priority_breakdown?.priority_tier && (
                              <span
                                className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-bold ${priorityBadge(
                                  inc.priority_breakdown.priority_tier
                                )}`}
                              >
                                {inc.priority_breakdown.priority_tier} ({Math.round(inc.priority_score ?? 50)})
                              </span>
                            )}
                            <span className={`rounded border px-2 py-0.5 text-[10px] font-semibold ${statusBadge(inc.status)}`}>
                              {inc.status}
                            </span>
                          </div>
                        </div>
                        <p className="mt-1 line-clamp-2 text-xs text-slate-400">{inc.summary}</p>
                        <div className="mt-2 flex justify-between text-[11px] text-slate-500">
                          <span>score: {inc.anomaly_score.toFixed(2)}</span>
                          <span>root: {inc.root_cause_service || inc.service}</span>
                        </div>
                      </button>
                    ))
                  )}
                </div>
              </div>

              <div className="lg:col-span-8">
                {selected ? (
                  <div className="space-y-5 rounded-xl border border-slate-800 bg-slate-900/70 p-5">
                    <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-800 pb-4">
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <AlertTriangle className="h-5 w-5 text-amber-400" />
                          <h2 className="text-base font-bold">
                            Incident #{selected.id}: {selected.incident_type}
                          </h2>
                          {selected.priority_breakdown?.priority_tier && (
                            <span
                              className={`rounded border px-2 py-0.5 font-mono text-[10px] font-bold ${priorityBadge(
                                selected.priority_breakdown.priority_tier
                              )}`}
                            >
                              {selected.priority_breakdown.priority_tier} · {selected.priority_score}
                            </span>
                          )}
                          {(selected.features?.predictive || selected.severity === "warning") && (
                            <span className="rounded border border-amber-500/40 bg-amber-500/15 px-2 py-0.5 text-[10px] font-bold text-amber-300">
                              EARLY WARNING
                            </span>
                          )}
                        </div>
                        <p className="mt-1 text-xs text-slate-400">
                          Service: <span className="text-slate-200">{selected.service}</span> · Root Cause:{" "}
                          <span className="text-rose-300">{selected.root_cause_service}</span>
                          {selected.recent_deploy_sha && (
                            <>
                              {" "}
                              · Recent Deploy:{" "}
                              <span className="font-mono text-amber-300">{selected.recent_deploy_sha}</span>
                            </>
                          )}
                        </p>
                      </div>
                      <div className="flex flex-col items-end gap-1.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <a
                            href={`${API_BASE}/api/incidents/${selected.id}/report?format=md`}
                            download={`incident-${selected.id}-report.md`}
                            className="flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] font-medium text-slate-200 hover:bg-slate-700"
                          >
                            <Download className="h-3 w-3" /> .md
                          </a>
                          <a
                            href={`${API_BASE}/api/incidents/${selected.id}/report?format=pdf`}
                            download={`incident-${selected.id}-report.pdf`}
                            className="flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] font-medium text-slate-200 hover:bg-slate-700"
                          >
                            <Download className="h-3 w-3" /> .pdf
                          </a>
                          {(selected.status === "recovered" ||
                            selected.status === "verifying" ||
                            selected.status === "escalated") && (
                            <button
                              disabled={busyAction !== null}
                              onClick={() => handleUndo(selected.id)}
                              className="flex items-center gap-1 rounded border border-amber-500/40 bg-amber-500/10 px-2.5 py-1 text-[11px] font-semibold text-amber-300 hover:bg-amber-500/20"
                            >
                              <RotateCcw className="h-3 w-3" /> Undo
                            </button>
                          )}
                          <span className={`rounded border px-2.5 py-1 text-xs font-semibold ${statusBadge(selected.status)}`}>
                            {selected.status}
                          </span>
                        </div>
                        <div className="text-[11px] text-slate-400">
                          Gatekeeper: {selected.gatekeeper.route} ({(selected.gatekeeper.confidence * 100).toFixed(0)}%)
                        </div>
                      </div>
                    </div>

                    {selected.priority_breakdown?.breakdown && (
                      <div className="flex flex-wrap items-center gap-3 rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2 text-[11px] text-slate-300">
                        <span className="font-semibold text-slate-400">Priority Breakdown:</span>
                        {Object.entries(selected.priority_breakdown.breakdown).map(([k, v]) => (
                          <span key={k} className="rounded bg-slate-800/80 px-2 py-0.5 font-mono">
                            {k}: +{v}
                          </span>
                        ))}
                      </div>
                    )}

                    <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-4">
                      <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
                        <h3 className="text-xs font-semibold uppercase tracking-wider text-cyan-400">
                          Root Cause Analysis
                        </h3>
                        <div className="flex items-center gap-2">
                          {selected.rca.redaction_counts &&
                            Object.keys(selected.rca.redaction_counts).length > 0 && (
                              <span className="rounded border border-cyan-500/40 bg-cyan-500/10 px-2 py-0.5 text-[10px] text-cyan-300">
                                Redacted:{" "}
                                {Object.entries(selected.rca.redaction_counts)
                                  .map(([k, v]) => `${k}:${v}`)
                                  .join(", ")}
                              </span>
                            )}
                          <span
                            className={`rounded border px-2 py-0.5 text-[10px] font-bold ${
                              rcaSourceLabel(selected) === "Gemini"
                                ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                                : "border-amber-500/40 bg-amber-500/15 text-amber-300"
                            }`}
                          >
                            {rcaSourceLabel(selected)}
                          </span>
                          <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-[10px] text-slate-300">
                            {selected.rca.model_used}
                          </span>
                        </div>
                      </div>
                      <p className="text-sm text-slate-200">{selected.rca.what_happened}</p>
                      <p className="mt-1 text-xs text-slate-400">{selected.rca.why_it_happened}</p>
                      {selected.rca.escalation_note && (
                        <p className="mt-2 rounded bg-rose-950/50 px-2 py-1 text-xs text-rose-300">
                          {selected.rca.escalation_note}
                        </p>
                      )}
                      <ul className="mt-2 list-disc space-y-0.5 pl-4 text-xs text-slate-400">
                        {selected.rca.evidence_cited?.map((ev, idx) => (
                          <li key={idx}>{ev}</li>
                        ))}
                      </ul>
                    </div>

                    <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                      <div>
                        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                          Service Dependency Graph
                        </h3>
                        <DependencyGraph graph={selected.dependency_graph} />
                      </div>
                      <div>
                        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                          Evidence (Logs & Metrics)
                        </h3>
                        <div className="max-h-40 space-y-1.5 overflow-y-auto rounded border border-slate-800 bg-slate-950/70 p-2.5 text-[11px]">
                          <div className="font-mono text-cyan-300">
                            latency={Number(selected.features.latency ?? 0).toFixed(3)}s · err=
                            {(Number(selected.features.error_rate ?? 0) * 100).toFixed(1)}% · cpu=
                            {Number(selected.features.cpu ?? 0).toFixed(1)}%
                          </div>
                          {(selected.evidence.error_logs || []).slice(0, 4).map((line, i) => (
                            <div key={i} className="truncate font-mono text-rose-300">
                              {line}
                            </div>
                          ))}
                          {(!selected.evidence.error_logs || selected.evidence.error_logs.length === 0) && (
                            <div className="text-slate-500">No error log lines captured in window.</div>
                          )}
                        </div>
                      </div>
                    </div>

                    <div>
                      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                        <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                          Contextual Bandit Ranked Fixes & Jev Gatekeeper Trust
                        </h3>
                        <input
                          value={rejectReason}
                          onChange={(e) => setRejectReason(e.target.value)}
                          placeholder="Optional rejection reason..."
                          className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-slate-200 placeholder-slate-500"
                        />
                      </div>
                      <div className="space-y-2">
                        {selected.ranked_fixes.slice(0, 4).map((fix, idx) => (
                          <div
                            key={fix.action}
                            className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-800 bg-slate-950/70 p-3"
                          >
                            <div>
                              <div className="flex items-center gap-2">
                                <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-bold text-slate-300">
                                  #{idx + 1}
                                </span>
                                <span className="font-mono text-sm font-semibold text-cyan-300">{fix.action}</span>
                                <span
                                  className={`rounded border px-1.5 py-0.5 text-[10px] font-bold uppercase ${riskBadge(
                                    fix.risk_level
                                  )}`}
                                >
                                  {fix.risk_level || "medium"} risk
                                </span>
                              </div>
                              <div className="mt-1 text-[11px] text-slate-400">
                                Bandit score: {fix.sampled_score.toFixed(2)} · Confidence:{" "}
                                {(fix.confidence * 100).toFixed(0)}% · Jev Trust:{" "}
                                {((fix.gatekeeper_trust ?? 0.65) * 100).toFixed(0)}%
                              </div>
                            </div>

                            <div className="flex items-center gap-2">
                              <button
                                disabled={busyAction !== null}
                                onClick={() =>
                                  handleApprove(selected.id, fix.action, fix.risk_level || "medium")
                                }
                                className="flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
                              >
                                <CheckCircle2 className="h-3.5 w-3.5" /> Approve
                              </button>
                              <button
                                disabled={busyAction !== null}
                                onClick={() => handleReject(selected.id, fix.action)}
                                className="flex items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs font-semibold text-rose-300 hover:bg-rose-500/20 disabled:opacity-50"
                              >
                                <XCircle className="h-3.5 w-3.5" /> Reject
                              </button>
                            </div>
                          </div>
                        ))}
                      </div>
                      {highRiskPending && highRiskPending.incidentId === selected.id && (
                        <div className="mt-3 rounded-lg border border-rose-500/50 bg-rose-950/30 p-3 text-xs">
                          <div className="font-semibold text-rose-200">
                            High-Risk Action Confirmation Required
                          </div>
                          <p className="mt-1 text-slate-300">
                            Type <span className="font-mono text-rose-300">{highRiskPending.action}</span> to
                            confirm execution:
                          </p>
                          <div className="mt-2 flex flex-wrap items-center gap-2">
                            <input
                              value={highRiskTyped}
                              onChange={(e) => setHighRiskTyped(e.target.value)}
                              placeholder={highRiskPending.action}
                              className="rounded border border-rose-500/50 bg-slate-950 px-2.5 py-1 font-mono text-xs text-slate-100"
                            />
                            <button
                              disabled={highRiskTyped.trim() !== highRiskPending.action || busyAction !== null}
                              onClick={() =>
                                handleApprove(
                                  highRiskPending.incidentId,
                                  highRiskPending.action,
                                  "high",
                                  highRiskTyped.trim()
                                )
                              }
                              className="rounded bg-rose-600 px-3 py-1 font-semibold text-white hover:bg-rose-500 disabled:opacity-40"
                            >
                              Confirm & Execute
                            </button>
                            <button
                              onClick={() => setHighRiskPending(null)}
                              className="rounded border border-slate-700 px-2.5 py-1 text-slate-300 hover:bg-slate-800"
                            >
                              Cancel
                            </button>
                          </div>
                        </div>
                      )}
                    </div>

                    <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-4">
                      <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                        Chronological Incident Timeline
                      </h3>
                      <div className="space-y-1.5 text-xs">
                        {timeline.map((ev, i) => (
                          <div key={i} className="flex flex-wrap items-baseline gap-2 border-l-2 border-cyan-500/40 pl-3">
                            <span className="font-mono text-[10px] uppercase text-cyan-300">[{ev.stage}]</span>
                            <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">
                              {ev.agent_role}
                            </span>
                            <span className="text-slate-200">{ev.summary}</span>
                            <span className="text-[10px] text-slate-500">{ev.timestamp}</span>
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>
                ) : (
                  <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-10 text-center text-sm text-slate-400">
                    Select an incident from the live feed to inspect evidence and approve remediation.
                  </div>
                )}
              </div>
            </div>
          </div>
        )}

        {tab === "observability" && (
          <div className="space-y-6">
            <MetricsCharts points={telemetry} markers={markers} />
            <LogViewer
              logs={logs}
              query={logQuery}
              level={logLevel}
              onQueryChange={setLogQuery}
              onLevelChange={setLogLevel}
            />
          </div>
        )}

        {tab === "agents" && (
          <AgentActivityPanel
            entries={agentEntries}
            selectedRole={agentRoleFilter}
            onRoleChange={setAgentRoleFilter}
          />
        )}

        {tab === "cost" && <CostPanel cost={costReport} />}

        {tab === "history" && (
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
            <h2 className="mb-3 text-sm font-semibold">Incident History (Sorted by Priority Score)</h2>
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800 text-slate-400">
                <tr>
                  <th className="py-2">ID</th>
                  <th>Priority</th>
                  <th>Service</th>
                  <th>Type</th>
                  <th>Root Cause</th>
                  <th>RCA Source</th>
                  <th>Score</th>
                  <th>Status</th>
                  <th>Deploy SHA</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {incidents.map((inc) => (
                  <tr key={inc.id} className="hover:bg-slate-800/40">
                    <td className="py-2 font-mono">#{inc.id}</td>
                    <td>
                      <span
                        className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-bold ${priorityBadge(
                          inc.priority_breakdown?.priority_tier
                        )}`}
                      >
                        {inc.priority_breakdown?.priority_tier || "P2"} ({Math.round(inc.priority_score ?? 50)})
                      </span>
                    </td>
                    <td>{inc.service}</td>
                    <td className="font-mono text-cyan-300">{inc.incident_type}</td>
                    <td>{inc.root_cause_service}</td>
                    <td>{rcaSourceLabel(inc)}</td>
                    <td>{inc.anomaly_score.toFixed(2)}</td>
                    <td>
                      <span className={`rounded border px-2 py-0.5 text-[10px] ${statusBadge(inc.status)}`}>
                        {inc.status}
                      </span>
                    </td>
                    <td className="font-mono text-amber-300">{inc.recent_deploy_sha || "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {tab === "learning" && <LearningPanel analytics={analytics} />}

        {tab === "evaluation" && <EvaluationPanel report={evaluation} />}

        {tab === "baseline" && (
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <h2 className="mb-3 text-sm font-semibold">ADWIN Baseline Adapted Timeline</h2>
              <div className="space-y-2">
                {baselineEvents.length === 0 ? (
                  <p className="text-xs text-slate-400">No baseline drift adaptations recorded yet.</p>
                ) : (
                  baselineEvents.map((ev) => (
                    <div key={ev.id} className="rounded-lg border border-amber-500/30 bg-amber-500/5 p-3 text-xs">
                      <div className="font-semibold text-amber-300">{ev.signals.join(", ")}</div>
                      <div className="mt-1 text-slate-300">{ev.message}</div>
                      <div className="mt-1 text-[10px] text-slate-500">{ev.created_at}</div>
                    </div>
                  ))
                )}
              </div>
            </div>

            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <h2 className="mb-3 text-sm font-semibold">CI/CD Deployment Correlation Log</h2>
              <div className="space-y-2">
                {deployments.length === 0 ? (
                  <p className="text-xs text-slate-400">No deployments posted to /api/deployments yet.</p>
                ) : (
                  deployments.map((d) => (
                    <div key={d.id} className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs">
                      <div>
                        <div className="font-mono text-cyan-300">{d.commit_sha}</div>
                        <div className="text-slate-400">
                          {d.service} · author: {d.author}
                        </div>
                      </div>
                      <div className="text-[10px] text-slate-500">{d.timestamp}</div>
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}

export default App;
