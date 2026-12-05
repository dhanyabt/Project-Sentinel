# Sentra AI — Adaptive Autonomous Operational Intelligence

Sentra AI is a closed-loop AIOps platform with **two switchable runtime modes** (`DATA_SOURCE=local` for native Windows/Python without Docker, and `DATA_SOURCE=lgtm` for containerized Grafana LGTM + Postgres/`pgvector`).

It combines streaming anomaly and concept-drift detection (`river` HalfSpaceTrees + ADWIN, `drain3`, `DBSCAN`), linear-regression predictive early warnings, NetworkX span root-cause graphs, Adaptive RAG, Jev Gatekeeper confidence scoring, a Contextual Thompson-Sampling Bandit, pre-LLM log redaction, Gemini 2.5 Flash/Pro RCA (with deterministic fallback), risk-tiered approvals + undo + auto-rollback, cost rightsizing analysis, downloadable MD/PDF recovery reports, and an offline AI evaluation harness.

---

## Architecture

```mermaid
flowchart LR
    App["demo-app (:8001)"] -->|"local: JSON /metrics + JSONL + SQLite spans | lgtm: OTLP"| DS["DataSource (LocalSource / LgtmSource)"]
    DS -->|"15s poll"| ML["ml-worker (:8002): River HST + ADWIN + Drain3 + DBSCAN + Linear Trend"]
    ML -->|"POST /api/incidents & /api/telemetry"| BE["backend (:8000)"]
    BE -->|"Monitor -> Investigator -> Diagnoser"| Pipe["Prioritizer + NetworkX + Adaptive RAG + Gatekeeper + Bandit + Redacted GenAI"]
    Pipe <-->|"WebSocket + Approve/Reject/Undo + Kill Switch"| UI["dashboard (:5173): Metrics, Logs, Agents, Cost, Evaluation"]
    BE -->|"Remediator (Whitelisted Runner)"| App
    BE -->|"Verifier (Post-Fix Health & Auto-Rollback)"| DS
    BE -->|"Reward +1/-1, RAG Weight, Jev Trust"| BE
```

---

## Quick Start — Windows Local Mode (No Docker / No WSL / No Grafana)

1. **Start all 4 services in one command** (`demo-app`, `backend`, `ml-worker`, `dashboard`):
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts/run_local.ps1
   ```
   *(Automatically creates `.venv`, installs dependencies, copies `.env.example` → `.env` with `DATA_SOURCE=local`, writes logs under `logs/`, and checks health.)*

2. **Verify health & run the closed-loop demo:**
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts/health_check.ps1
   .\.venv\Scripts\python.exe scripts/seed_data.py
   .\.venv\Scripts\python.exe scripts/demo.py
   ```

3. **Run the AI Evaluation Harness (15 scenarios):**
   ```powershell
   .\.venv\Scripts\python.exe scripts/evaluate.py
   ```

4. **Open UIs:**
   - **Sentra AI Dashboard:** http://localhost:5173 *(includes Live Metrics & Markers, Searchable Log Viewer, Agent Activity, Cost & Rightsizing, Incident History, Learning & Trust, Evaluation, and Baseline & Deploys)*
   - **Backend API (Swagger):** http://localhost:8000/docs
   - **Demo Shop App (Swagger):** http://localhost:8001/docs
   - **ML Worker Health:** http://localhost:8002/health

5. **Stop local services:**
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts/stop_local.ps1
   ```

---

## Quick Start — Docker / Grafana LGTM Mode (`DATA_SOURCE=lgtm`)

Requires Docker Engine / Docker Desktop (on Windows, WSL 2 enabled via `wsl --install` as Administrator):

```bash
cp .env.example .env
# Keep DATA_SOURCE=lgtm and DATABASE_URL=postgresql+psycopg://sentra:sentra_dev_password@postgres:5432/sentra
docker compose -f infra/docker-compose.yml --env-file .env up -d --build
```

- **Sentra AI Dashboard:** http://localhost:5173
- **Grafana (LGTM):** http://localhost:3000 (`admin` / `admin`, anonymous Admin enabled)

---

## Key Capabilities

- **Streaming ML + Predictive Early Warnings:** River `HalfSpaceTrees` + `MinMaxScaler`, `ADWIN` online baseline adaptation (zero offline retraining), `Drain3` log template mining, `DBSCAN` alert-storm clustering, and linear-regression breach forecasting (`memory`, `latency`, `error_rate`).
- **Prioritized RCA & Adaptive Learning:** `0–100` (`P1`–`P4`) prioritization score, NetworkX trace dependency graph, Adaptive RAG (`pgvector` in LGTM mode; SQLite + NumPy cosine similarity in local mode), Jev Gatekeeper confidence routing, and Contextual Thompson-Sampling Bandit.
- **Safety, Redaction, & Recovery:** Pre-LLM secret/PII redaction (`backend/app/redaction.py`), action whitelist, `low`/`medium`/`high` risk levels, typed confirmation for high-risk actions, optional low-risk tiered autonomy, global kill switch, manual **Undo**, **auto-rollback on failed verification**, and downloadable `.md` / `.pdf` recovery reports.
- **Multi-Agent Observability & FinOps:** Tagged `Monitor`, `Investigator`, `Diagnoser`, `Remediator`, `Verifier` audit stream and service utilization/rightsizing cost analyzer.

---

## Testing & Linting

```powershell
.\.venv\Scripts\python.exe -m ruff check demo-app ml-worker backend scripts
.\.venv\Scripts\python.exe -m pytest demo-app/tests -v
.\.venv\Scripts\python.exe -m pytest ml-worker/tests -v
.\.venv\Scripts\python.exe -m pytest backend/tests -v
cd dashboard && npm run build
```

---

## Documentation

- [LOCAL_MODE.md](LOCAL_MODE.md) — Windows local-mode setup, architecture differences, and commands
- [ARCHITECTURE.md](ARCHITECTURE.md) — System design, data flows, service ports, and known limitations
- [AI_IMPLEMENTATION.md](AI_IMPLEMENTATION.md) — ML models, Bandit, RAG, Gatekeeper, Redaction, and Gemini/Fallback design
- [EVALUATION.md](EVALUATION.md) — Latest 15-scenario evaluation metrics and ADWIN vs fixed-threshold results
- [CLOUD_DEPLOYMENT.md](CLOUD_DEPLOYMENT.md) — AWS EC2, GCP GKE, and GitHub Actions CI/CD deployment notes
- [THIRD_PARTY.md](THIRD_PARTY.md) — Libraries, APIs, observability stack, and tools used
- [DEMO_SCRIPT.md](DEMO_SCRIPT.md) — 3-minute guided live walkthrough
