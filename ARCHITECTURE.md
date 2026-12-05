# Sentra AI — System Architecture

## Overview

Sentra AI is a closed-loop **Adaptive Autonomous Operational Intelligence** monorepo with two runtime modes controlled by `DATA_SOURCE`:

- **`DATA_SOURCE=local` (Windows Native Local Mode):** Zero Docker/WSL/Grafana required. Uses `LocalSource` (JSON `/metrics`, `logs/demo-app.jsonl`, SQLite `local_traces`), SQLite (`sentra_local.db`) with NumPy cosine embeddings, Windows `subprocess` + `psutil` + `/control/*` runner, and React dashboard charts/logs.
- **`DATA_SOURCE=lgtm` (Containerized Grafana LGTM Mode):** Uses `LgtmSource` (OpenTelemetry Collector, Prometheus, Loki, Tempo, Blackbox Exporter, Grafana), Postgres + `pgvector`, and Docker SDK / Ansible / Kubernetes runners via [infra/docker-compose.yml](infra/docker-compose.yml).

## Closed-Loop Data Flow

```mermaid
flowchart LR
    App["demo-app (:8001)"] -->|"lgtm: OTLP | local: /metrics JSON + JSONL + SQLite spans"| DS["DataSource (LgtmSource / LocalSource)"]
    DS -->|"15s poll"| ML["ml-worker (:8002): River HST + ADWIN + Drain3 + DBSCAN + Linear Trend"]
    ML -->|"POST /api/incidents & /api/telemetry"| BE["backend (:8000)"]
    BE -->|"Monitor -> Investigator -> Diagnoser"| Pipe["Prioritizer + NetworkX RCA + Adaptive RAG + Gatekeeper + Bandit + Redacted GenAI"]
    Pipe <-->|"WebSocket + Approve/Reject/Undo + Kill Switch"| UI["dashboard (:5173)"]
    BE -->|"Remediator (Whitelisted Runner)"| App
    BE -->|"Verifier (Post-Fix Health & Latency)"| DS
    BE -->|"Reward +1/-1, RAG Weight, Jev Trust, Auto-Rollback"| BE
```

## Components & Ports

| Service | Path | Port | Responsibility |
|---|---|---|---|
| `demo-app` | `demo-app/app/main.py` | `8001` | FastAPI shop (`/health`, `/products`, `/cart`, `/checkout`), `/fault/*` injectors, `/control/*` remediation/restore endpoints, JSON/Prometheus `/metrics`. |
| `ml-worker` | `ml-worker/ml_worker/main.py` | `8002` | 15s polling via `DataSource`, River `HalfSpaceTrees`, `ADWIN` drift adaptation, `Drain3` log mining, `DBSCAN` storm clustering, linear-regression predictive warnings, state persistence. |
| `backend` | `backend/app/main.py` | `8000` | Evidence gatherer, NetworkX dependency graph, Prioritizer (`P1`–`P4`), Adaptive RAG, Jev Gatekeeper, Thompson-Sampling Bandit, log redactor, Gemini/Fallback RCA, Runner + Undo, Verifier + auto-rollback, Cost analyzer, MD/PDF reports, Evaluation API. |
| `dashboard` | `dashboard/src/App.tsx` | `5173` | React + Tailwind + Vite console with Live Operations, Metrics & Logs, Agent Activity, Cost & Rightsizing, Incident History, Learning & Trust, Evaluation, and Baseline & Deploys. |

## Known Limitations

- `DATA_SOURCE=lgtm` (`docker compose up` with Prometheus, Loki, Tempo, Grafana, Postgres+`pgvector`) has its manifests and Compose config validated (`docker compose config --quiet`), but live container execution was **not** run on this host because Docker Desktop requires WSL (`wsl --install` with Administrator rights), which is not installed here.
- `COST` analyzer in `backend/app/cost_analyzer.py` computes estimates from observed `demo-app` telemetry and modeled reference specs (`SERVICE_ALLOCATIONS` and `PRICING_ASSUMPTIONS`), not live AWS/GCP billing APIs.
