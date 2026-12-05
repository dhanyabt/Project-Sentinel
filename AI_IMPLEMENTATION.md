# Sentra AI — AI & ML Implementation

Every ML and LLM component is selected for online streaming operation, explainability, and safe execution without offline retraining cycles.

## 1. Streaming Anomaly & Concept-Drift Detection (`ml-worker/ml_worker/detector.py`)

- **`river.preprocessing.MinMaxScaler` + `river.anomaly.HalfSpaceTrees`:** Scores a 7-dimensional feature vector (`latency`, `error_rate`, `cpu`, `memory`, `request_rate`, `log_error_rate`, `novelty_count`) continuously in O(1) per tick, combined with bounded SLO symptom scores and hysteresis (`ANOMALY_HIGH_THRESHOLD=0.72`, `ANOMALY_LOW_THRESHOLD=0.45`, `HYSTERESIS_COUNT=2`).
- **`river.drift.ADWIN`:** Monitors `request_rate` and `latency` distributions. On healthy concept drift (`error_rate < 0.05`), ADWIN automatically resets the scaler and `HalfSpaceTrees` baseline online, emits a `baseline_adapted` event, and suppresses false alarms during traffic surges.
- **`drain3.TemplateMiner`:** Mines log templates online from structured logs and flags unseen or rare error templates as anomaly features.
- **`sklearn.cluster.DBSCAN`:** Clusters bursts of anomaly ticks in time + feature space so an alert storm produces **one** deduplicated incident.
- **Predictive Linear-Regression Forecaster:** Fits ordinary least-squares slope (`numpy.polyfit`) over the sliding window (`trend_history`) on `memory`, `latency`, and `error_rate` to raise early `warning` incidents with estimated time-to-breach (`eta_seconds <= 600s`) before SLO violation.

## 2. Root-Cause Graph, Prioritization & Adaptive RAG (`backend/app/`)

- **NetworkX Dependency Graph (`evidence.py`):** Builds a directed call graph from trace spans (`Tempo` in `lgtm` mode; SQLite `local_traces` in `local` mode) and scores failing leaf/upstream nodes to identify `root_cause_service`.
- **Prioritizer (`prioritizer.py`):** Computes a `0–100` score (`P1`–`P4`) across 5 components: severity (30), anomaly score (25), dependency-graph centrality (20), user impact `error_rate * traffic` (15), and recent deploy flag (10).
- **Adaptive RAG (`embeddings.py`, `rag.py`):** Embeds incident summaries and runbooks via Gemini embeddings (when permitted) with automatic fallback to `sentence-transformers` or 384-dim normalized NumPy projection. Retrieves top-k matches re-ranked by `similarity * weight`, where `weight` increases on verified recovery and decreases on rejection/failure.
- **Jev Gatekeeper (`gatekeeper.py`):** Pluggable `Gatekeeper.score(incident, runbook)` combining RAG similarity, Laplace-smoothed historical success, evidence completeness, and per-action `gatekeeper_trust` to route between `auto_suggest` and `needs_human_review`.

## 3. Contextual Bandit, Log Redaction & GenAI RCA (`bandit.py`, `redaction.py`, `genai_rca.py`)

- **Contextual Thompson-Sampling Bandit:** Maintains `Beta(alpha, beta)` posteriors per `(incident_type|root_cause|symptom|deploy_flag, action)` across 6 whitelisted actions (`restart_container`, `rollback_deploy`, `scale_up`, `clear_cache`, `increase_db_pool`, `redeploy_pod`), weighted by domain priors and updated with `+1.0` / `-1.0` rewards.
- **Pre-LLM Log Redaction (`redaction.py`):** Regex sanitization strips connection strings, JWTs, API keys, Bearer tokens, password/secret/token assignments, emails, and IPv4 addresses before any prompt reaches Gemini or Fallback RCA, logging **counts only**.
- **Gemini 2.5 Flash / Pro + Strict Schema (`genai_rca.py`):** Routes routine cases to `gemini-2.5-flash` and low-confidence/critical cases to `gemini-2.5-pro` using a default-free `GeminiRCAResponseSchema`. Never executes raw LLM text — maps strictly to whitelisted actions with typed parameter clamping. Automatically labels `"Gemini"` vs `"Fallback"` and falls back immediately on missing key, `429`, or `403`.

## 4. Evaluation Harness (`scripts/evaluate.py`)

Evaluates 14+ labeled fault and normal-variation scenarios (measuring precision, recall, false alarms, TTD, RCA accuracy, bandit top-1/top-3, recovery rate, MTTR, ADWIN vs fixed-threshold drift, and Gemini vs Fallback). See [EVALUATION.md](EVALUATION.md) for current numbers.
