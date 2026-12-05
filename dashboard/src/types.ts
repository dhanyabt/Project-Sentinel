export interface TelemetryPoint {
  timestamp: number;
  anomaly_score: number;
  drift_detected: boolean;
  is_anomaly: boolean;
  features: Record<string, number>;
}

export interface RankedFix {
  action: string;
  sampled_score: number;
  mean_reward: number;
  confidence: number;
  alpha: number;
  beta: number;
  pulls: number;
  context_bucket: string;
  gatekeeper_trust?: number;
  risk_level?: "low" | "medium" | "high";
}

export interface Incident {
  id: number;
  service: string;
  incident_type: string;
  severity: string;
  status: string;
  anomaly_score: number;
  cluster_id: number | null;
  summary: string;
  root_cause_service: string | null;
  recent_deploy_sha: string | null;
  priority_score?: number;
  priority_breakdown?: {
    priority_score: number;
    priority_tier: string;
    breakdown: Record<string, number>;
  };
  features: Record<string, number | boolean | string>;
  evidence: {
    error_logs?: string[];
    slow_traces?: Array<{ trace_id: string; service: string; duration_ms: number; error: boolean }>;
    prometheus_snapshot?: Record<string, number>;
    novel_templates?: string[];
    recent_deployment?: { commit_sha: string; author: string; timestamp: string; is_recent: boolean } | null;
    rag_matches?: Array<{
      doc_id: number;
      title: string;
      similarity: number;
      weight: number;
      reranked_score: number;
      recommended_action: string;
    }>;
    completeness?: number;
  };
  dependency_graph: {
    nodes: Array<{ id: string; errors: number; total_latency_ms: number; is_root_cause: boolean }>;
    edges: Array<{ source: string; target: string; calls: number; errors: number }>;
  };
  rca: {
    what_happened: string;
    why_it_happened: string;
    evidence_cited: string[];
    recommended_actions: Array<{
      action: string;
      parameters: Record<string, unknown>;
      command_preview: string;
      rationale: string;
    }>;
    model_used: string;
    rca_source?: "Gemini" | "Fallback";
    redaction_counts?: Record<string, number>;
    escalation_note?: string;
  };
  ranked_fixes: RankedFix[];
  gatekeeper: {
    confidence: number;
    route: string;
    auto_trust: number;
    similarity_score: number;
    historical_success_score: number;
    evidence_completeness: number;
    rationale: string;
  };
  created_at: string;
  updated_at: string;
}

export interface LogEntry {
  timestamp: string;
  ts_epoch?: number;
  level: string;
  service_name?: string;
  trace_id?: string;
  span_id?: string;
  message: string;
}

export interface ObservabilityMarkers {
  deployments: Array<{ id: number; ts_epoch: number; label: string; service: string }>;
  recoveries: Array<{ id: number; ts_epoch: number; label: string; service: string }>;
  drifts: Array<{ id: number; ts_epoch: number; label: string }>;
}

export interface TimelineEvent {
  stage: string;
  agent_role: string;
  timestamp: string;
  summary: string;
}

export interface AgentActivityEntry {
  id: number;
  incident_id: number | null;
  fix_id: number | null;
  action: string;
  agent_role: string;
  actor: string;
  status: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface CostReport {
  assumptions: Record<string, number>;
  summary: {
    total_current_monthly_usd: number;
    total_recommended_monthly_usd: number;
    estimated_monthly_savings_usd: number;
    estimated_annual_savings_usd: number;
    samples_analyzed: number;
  };
  services: Array<{
    service: string;
    status: string;
    samples_analyzed: number;
    avg_cpu_pct: number;
    p95_cpu_pct: number;
    avg_mem_mb: number;
    mem_utilization_pct: number;
    current_spec: string;
    recommended_spec: string;
    current_monthly_usd: number;
    recommended_monthly_usd: number;
    estimated_monthly_savings_usd: number;
    rationale: string;
  }>;
}

export interface EvaluationReport {
  available?: boolean;
  message?: string;
  generated_at?: string;
  total_scenarios?: number;
  fault_scenarios?: number;
  normal_scenarios?: number;
  metrics?: {
    precision: number;
    recall: number;
    f1: number;
    false_alarm_count: number;
    mean_ttd_seconds: number;
    rca_accuracy: number;
    bandit_top1_accuracy: number;
    bandit_top3_accuracy: number;
    recovery_rate: number;
    mean_mttr_seconds: number;
  };
  adwin_vs_fixed?: {
    scenario: string;
    adwin_drifts_detected: number;
    adwin_false_alarms: number;
    fixed_threshold_upper_rps: number;
    fixed_threshold_false_alarms: number;
  };
  gemini_vs_fallback?: {
    gemini_key_configured: boolean;
    gemini_status: string;
    gemini_source_returned: string;
    gemini_model: string;
    fallback_source_returned: string;
    fallback_model: string;
  };
  scenarios?: Array<{
    id: string;
    category: string;
    is_fault: boolean;
    detected: boolean;
    false_alarm: boolean;
    ttd_seconds: number | null;
    expected_root_cause: string;
    predicted_root_cause: string;
    rca_correct: boolean | null;
    top1_fix: string;
    bandit_top1: boolean | null;
    bandit_top3: boolean | null;
    recovery_verified: boolean | null;
    mttr_seconds: number | null;
  }>;
}

export interface BaselineEvent {
  id: number;
  signals: string[];
  features: Record<string, number>;
  message: string;
  created_at: string;
}

export interface DeploymentRecord {
  id: number;
  commit_sha: string;
  service: string;
  author: string;
  version: string;
  timestamp: string;
}

export interface LearningAnalytics {
  bandit_arms: Array<{
    context_bucket: string;
    action: string;
    alpha: number;
    beta: number;
    pulls: number;
    mean_reward: number;
  }>;
  learning_curve: Array<{
    step: number;
    incident_id: number;
    action: string;
    reward: number;
    cumulative_reward: number;
    timestamp: string;
  }>;
  fix_success_rates: Array<{
    action: string;
    total: number;
    verified: number;
    failed: number;
    rejected: number;
  }>;
  trust_scores: Array<{
    fix_type: string;
    trust_score: number;
    successes: number;
    failures: number;
    rejections: number;
  }>;
  rag_documents: Array<{
    id: number;
    title: string;
    source: string;
    weight: number;
    success_count: number;
    failure_count: number;
  }>;
}
