# Sentra AI — Adaptive Autonomous Operational Intelligence

Sentra AI is a closed-loop AIOps platform combining open-source Grafana LGTM observability, streaming anomaly and concept-drift detection (`river`, `drain3`, `DBSCAN`), Adaptive RAG + pgvector memory, Jev Gatekeeper confidence scoring, a Contextual Thompson-Sampling Bandit, Gemini 2.5 Flash/Pro structured RCA, human-in-the-loop approvals, multi-target automation (Docker SDK, Ansible, Kubernetes), and closed-loop post-fix verification.

## Architecture

```mermaid
flowchart LR
    App["demo-app (FastAPI + OTel)"] -->|OTLP| OTel["OTel Collector"]
    OTel --> Prom["Prometheus"]
    OTel --> Loki["Loki"]
    OTel --> Tempo["Tempo"]
    Prom & Loki -->|15s poll| ML["ml-worker (River HST + ADWIN + Drain3 + DBSCAN)"]
    ML -->|POST /api/incidents & drift| BE["backend (FastAPI + pgvector)"]
    BE --> RAG["Adaptive RAG + Jev Gatekeeper"]
    BE --> Bandit["Contextual Thompson Bandit"]
    BE --> GenAI["Gemini 2.5 Flash / Pro RCA"]
    BE <-->|WebSocket + Approve/Reject| UI["dashboard (React + Tailwind)"]
    BE -->|Whitelisted Actions| Runner["Runner (Docker / Ansible / K8s)"]
    Runner --> App
    BB["Blackbox Exporter"] --> Verifier["5m Closed-Loop Verifier"]
    Prom --> Verifier
    Verifier -->|Reward +1/-1, RAG Weight, Trust, Grafana Annotation| BE
```

## Monorepo Layout

- `infra/` — `docker-compose.yml`, OpenTelemetry Collector, Prometheus, Loki, Tempo, Grafana provisioning + dashboard, Blackbox Exporter, Ansible playbooks, Kubernetes manifests, and AWS/GCP Terraform templates.
- `demo-app/` — Instrumented FastAPI shop service with fault-injection endpoints (`/fault/cpu`, `/fault/memory`, `/fault/slow-db`, `/fault/error-500`, `/fault/bad-deploy`, `/fault/reset`).
- `ml-worker/` — 15s polling streaming ML anomaly & drift detector (`river`, `drain3`, `scikit-learn` DBSCAN) with persistent state.
- `backend/` — FastAPI core engine (evidence gathering, NetworkX span dependency graph, pgvector Adaptive RAG, Jev Gatekeeper, Thompson-Sampling Bandit, Gemini 2.5 RCA, whitelisted Automation Runner with global kill switch, and closed-loop Verifier).
- `dashboard/` — React + Tailwind + Vite HITL operations console.
- `.github/workflows/ci-cd.yml` — Lint/test, GHCR image build/push, conditional EC2/GCP deploy, and `/api/deployments` metadata hook.
- `scripts/` — `seed_data.py`, `fault_inject.py`, and `demo.py`.

## Quick Start (Docker Compose)

1. Copy environment template:
   ```bash
   cp .env.example .env
   ```
   Optionally set `GEMINI_API_KEY` in `.env`. Without a key, Sentra AI automatically falls back to local `sentence-transformers` (or deterministic projection) embeddings and structured fallback RCA.
2. Start the entire stack:
   ```bash
   make up
   ```
3. Seed sample runbooks & deployment metadata, then run the closed-loop demo:
   ```bash
   make seed
   make demo
   ```
4. Open UIs:
   - **Sentra AI Dashboard:** http://localhost:5173
   - **Grafana (LGTM):** http://localhost:3000 (anonymous Admin enabled; `admin`/`admin`)
   - **Backend Swagger API:** http://localhost:8000/docs
   - **Demo Shop App:** http://localhost:8001/docs

## Running Tests

```bash
make test
make lint
```

## Cloud Deployment Notes (AWS / GCP)

- **AWS EC2 (Docker Compose):** Provision host with `infra/terraform/aws/main.tf`, configure GitHub repository secrets `EC2_HOST`, `EC2_USER`, `EC2_SSH_KEY`, and set workflow variable `DEPLOY_TARGET=ec2`.
- **GCP GKE (Kubernetes):** Provision cluster with `infra/terraform/gcp/main.tf`, configure `GCP_SA_KEY`, `GCP_PROJECT_ID`, `GCP_REGION`, `GKE_CLUSTER_NAME`, and set `DEPLOY_TARGET=gcp` to apply `infra/k8s/*.yaml`.
- **CI/CD Deployment Correlation:** Set `SENTRA_BACKEND_URL` in GitHub Actions variables so every push posts `{commit_sha, timestamp, service, author}` to `POST /api/deployments` for automated bad-deploy correlation in RCA.
