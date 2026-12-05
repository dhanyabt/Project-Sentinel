# Sentra AI — 3-Minute Live Demo Script (Local Mode)

## Prerequisites

Start all 4 services on Windows (`DATA_SOURCE=local`):

```powershell
powershell -ExecutionPolicy Bypass -File scripts/run_local.ps1
powershell -ExecutionPolicy Bypass -File scripts/health_check.ps1
```

Open **http://localhost:5173** in your browser.

---

## Minute 0:00 – 0:45 — Live Telemetry, Cost Analyzer, & ADWIN Drift

1. Point out the header badges: `mode: local`, `Auto-Run Low Risk: OFF`, and `Kill Switch: ARMED`.
2. Open the **Evaluation** tab to show the 14+ scenario benchmark results (`Precision`, `Recall`, `False Alarms`, `TTD`, `RCA Accuracy`, `Bandit Top-1/Top-3`, `MTTR`, and `ADWIN vs Fixed Threshold` showing `0` vs `45` false alarms).
3. Open **Cost & Rightsizing** to show utilization analysis, monthly/annual USD savings, and explicit pricing assumptions.

## Minute 0:45 – 1:45 — End-to-End Fault Injection & Prioritized RCA

Run the automated demo script (or inject a fault with `scripts/fault_inject.py --fault bad-deploy`):

```powershell
.\.venv\Scripts\python.exe scripts/seed_data.py
.\.venv\Scripts\python.exe scripts/demo.py
```

1. Switch to **Live Operations**:
   - Point out the **Prioritized Incident Feed** sorted by `P1`–`P4` priority score and the **Priority Breakdown** bar.
   - Show the **Root Cause Analysis** card (`Gemini` or `Fallback` badge + `Redacted` counts badge if secrets/PII were stripped), **Service Dependency Graph**, and **Chronological Incident Timeline**.
   - Point out the **Risk Badge** (`low` / `medium` / `high`) on each Bandit-ranked fix.

## Minute 1:45 – 2:30 — Human-in-the-Loop Approval, High-Risk Confirmation, & Undo

1. Click **Approve** on a `high`-risk action (`rollback_deploy`) to demonstrate the **typed confirmation prompt**, or approve/reject a fix from the UI.
2. Click **.md** or **.pdf** to download the incident recovery report (`GET /api/incidents/{id}/report`).
3. Click **Undo** to demonstrate pre-fix snapshot restoration (`POST /api/incidents/{id}/undo`).

## Minute 2:30 – 3:00 — Agent Activity, Logs, & Learning Curves

1. Open **Agent Activity** and filter by `Monitor`, `Investigator`, `Diagnoser`, `Remediator`, and `Verifier`.
2. Open **Metrics & Logs** to search structured `logs/demo-app.jsonl` logs by severity or `trace_id`.
3. Open **Learning & Trust** to show the Bandit cumulative reward curve, Jev Gatekeeper trust scores, and Adaptive RAG weights.

Stop the stack when finished:
```powershell
powershell -ExecutionPolicy Bypass -File scripts/stop_local.ps1
```
