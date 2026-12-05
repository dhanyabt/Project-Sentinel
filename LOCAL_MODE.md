# Sentra AI — Windows Local Mode Guide (`DATA_SOURCE=local`)

Run the entire closed-loop **Adaptive Autonomous Operational Intelligence** platform natively on Windows with **no Docker, no WSL, and no Grafana**.

## How Local Mode Differs from LGTM Mode

| Component | `DATA_SOURCE=lgtm` (Docker Compose) | `DATA_SOURCE=local` (Windows Native) |
|---|---|---|
| Telemetry Source | `LgtmSource` (Prometheus, Loki, Tempo, Blackbox) | `LocalSource` (JSON `/metrics`, `logs/demo-app.jsonl`, SQLite `local_traces`) |
| Storage & Embeddings | Postgres + `pgvector` | SQLite (`sentra_local.db`) + NumPy cosine similarity |
| Dashboards & Logs | Grafana (`:3000`) + React UI (`:5173`) | React UI (`:5173`) with live metric charts, deploy/recovery/drift markers, searchable log viewer, and dependency graph |
| Automation Runner | Docker SDK / `ansible-runner` / K8s | Windows Python `subprocess` + `psutil` + `demo-app` `/control/*` endpoints + Undo |
| RCA LLM | Gemini 2.5 Flash/Pro (when `GEMINI_API_KEY` set) | Gemini 2.5 Flash/Pro with automatic Fallback on missing key, error, or rate limit (`Gemini` / `Fallback` badge in UI) |

---

## Exact Commands

### 1. Start All Services (One Command)
```powershell
powershell -ExecutionPolicy Bypass -File scripts/run_local.ps1
```
Optional flags:
- `-VerificationWindowSeconds 60` (default `60` in local launcher; set `300` for full 5-minute verification)
- `-ForceInstall` (reinstall Python and npm packages)

What `run_local.ps1` does automatically:
1. Copies `.env.example` to `.env` if missing.
2. Creates `.venv` and installs Python + `dashboard` npm dependencies if needed.
3. Starts `demo-app` (`:8001`), `backend` (`:8000`), `ml-worker` (`:8002`), and `dashboard` (`:5173`) as separate background processes with logs under `logs/`.
4. Runs `scripts/health_check.ps1` until all endpoints pass.

### 2. Check Service Health
```powershell
powershell -ExecutionPolicy Bypass -File scripts/health_check.ps1
```

### 3. Seed Sample Runbooks & Deployments
```powershell
.\.venv\Scripts\python.exe scripts/seed_data.py
```

### 4. Run the Full End-to-End Closed-Loop Demo
```powershell
.\.venv\Scripts\python.exe scripts/demo.py
```

### 5. Stop All Services
```powershell
powershell -ExecutionPolicy Bypass -File scripts/stop_local.ps1
```

---

## 3-Minute Live Demo Script

1. **Start & Verify (0:00–0:30)**
   - Run `powershell -ExecutionPolicy Bypass -File scripts/run_local.ps1`.
   - Open **http://localhost:5173** in your browser. Confirm the header shows `mode: local` and `Kill Switch: ARMED`.
2. **Baseline Drift Adaptation (0:30–1:15)**
   - Run `.\.venv\Scripts\python.exe scripts/demo.py` (or open the **Baseline & Deploys** tab).
   - Observe ADWIN detecting a 12x healthy traffic shift (`10 -> 125 req/s`) and adapting the baseline with **0 false alarms**, leaving an amber ADWIN Drift marker on the charts.
3. **Fault Injection → Detection → RCA → Approval (1:15–2:15)**
   - Inject a fault manually or let `demo.py` inject `bad_deploy`:
     ```powershell
     .\.venv\Scripts\python.exe scripts/fault_inject.py --fault slow-db
     ```
   - `ml-worker` polls `LocalSource` every 15s, clusters the burst with DBSCAN, and posts ONE incident to `backend`.
   - On **Live Operations**, inspect the **Service Dependency Graph**, **Root Cause Analysis** (`Gemini` or `Fallback` badge), and **Contextual Bandit Ranked Fixes** + **Jev Gatekeeper Trust**.
   - Click **Approve** on the top fix (or **Reject** with a reason to see immediate penalty).
4. **Verification, Learning Update & Undo (2:15–3:00)**
   - Watch the incident transition from `verifying` → `recovered` after the verification window (`VERIFICATION_WINDOW_SECONDS`), adding a green recovery marker on the charts.
   - Switch to **Metrics & Logs** to filter live JSONL logs by level/trace ID, and **Learning & Trust** to inspect the Bandit cumulative reward curve, Jev trust scores, and updated RAG weights.
   - Optionally click **Undo Last Fix** on the incident card to restore the pre-fix state snapshot and verify the audit log.
