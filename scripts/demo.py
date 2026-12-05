"""End-to-end closed-loop demo runner: traffic drift adaptation + fault injection -> RCA -> approval -> fix -> verification -> learning update."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ml-worker"))

from ml_worker.config import MLWorkerConfig  # noqa: E402
from ml_worker.detector import AdaptiveDetector  # noqa: E402

_raw_backend = os.getenv("BACKEND_URL", "http://localhost:8000").rstrip("/")
_raw_demo = os.getenv("DEMO_APP_URL", "http://localhost:8001").rstrip("/")
BACKEND_URL = "http://localhost:8000" if _raw_backend == "http://backend:8000" else _raw_backend
DEMO_APP_URL = "http://localhost:8001" if _raw_demo == "http://demo-app:8001" else _raw_demo


def run_demo() -> int:
    print("=== Sentra AI Closed-Loop Autonomous Operations Demo ===")
    det = AdaptiveDetector(
        MLWorkerConfig(warmup_ticks=5, hysteresis_count=2, anomaly_high_threshold=0.72)
    )

    with httpx.Client(timeout=15.0) as client:
        # 1. Reset any prior fault and verify services are reachable
        print("[1/6] Checking demo-app and backend health...")
        client.post(f"{DEMO_APP_URL}/fault/reset").raise_for_status()
        assert client.get(f"{DEMO_APP_URL}/health").status_code == 200
        assert client.get(f"{BACKEND_URL}/health").status_code == 200

        # 2. Traffic Drift Scenario (ADWIN adapts baseline without false incidents)
        print("[2/6] Running ADWIN traffic-drift scenario (10 req/s -> 125 req/s healthy shift)...")
        drift_detected = False
        false_incidents = 0
        for i in range(40):
            res = det.process_tick(
                {"request_rate": 10.0, "latency": 0.04, "error_rate": 0.0, "cpu": 12.0, "memory": 80.0},
                now_ts=1000.0 + i * 15,
            )
            client.post(
                f"{BACKEND_URL}/api/telemetry",
                json={
                    "timestamp": time.time(),
                    "anomaly_score": res.anomaly_score,
                    "drift_detected": res.drift_detected,
                    "is_anomaly": res.is_anomaly,
                    "features": res.features,
                },
            )
        for i in range(45):
            res = det.process_tick(
                {"request_rate": 125.0, "latency": 0.05, "error_rate": 0.0, "cpu": 24.0, "memory": 88.0},
                now_ts=2000.0 + i * 15,
            )
            if res.drift_detected:
                drift_detected = True
                client.post(
                    f"{BACKEND_URL}/api/baseline-events",
                    json={
                        "signals": res.drift_signals,
                        "features": res.features,
                        "message": "ADWIN adapted baseline to healthy 12x traffic shift without false alarm.",
                    },
                )
            if res.incident_emitted:
                false_incidents += 1
            client.post(
                f"{BACKEND_URL}/api/telemetry",
                json={
                    "timestamp": time.time(),
                    "anomaly_score": res.anomaly_score,
                    "drift_detected": res.drift_detected,
                    "is_anomaly": res.is_anomaly,
                    "features": res.features,
                },
            )
        print(f"    Drift detected: {drift_detected}, False alarms: {false_incidents}")
        assert drift_detected and false_incidents == 0

        # 3. Record deployment & inject bad_deploy fault on demo-app
        print("[3/6] Recording deployment sha-demo-bad01 & injecting bad_deploy fault...")
        client.post(
            f"{BACKEND_URL}/api/deployments",
            json={"commit_sha": "sha-demo-bad01", "service": "demo-app", "author": "demo-ci"},
        ).raise_for_status()
        client.post(
            f"{DEMO_APP_URL}/fault/bad-deploy", json={"commit_sha": "sha-demo-bad01"}
        ).raise_for_status()

        # Generate failed traffic against demo-app
        errors = 0
        for _ in range(5):
            r = client.get(f"{DEMO_APP_URL}/products")
            if r.status_code >= 500:
                errors += 1
        print(f"    Observed {errors}/5 HTTP 500 failures on demo-app /products")

        # 4. Feed fault ticks into AdaptiveDetector -> emit ONE clustered incident
        print("[4/6] Running streaming anomaly + Drain3 + DBSCAN detection...")
        emitted_incident = None
        for i in range(3):
            res = det.process_tick(
                {"request_rate": 125.0, "latency": 0.85, "error_rate": 0.85, "cpu": 35.0, "memory": 100.0},
                log_lines=[
                    '{"level":"ERROR","message":"CRITICAL: NullPointer/SchemaMismatch in products handler commit=sha-demo-bad01"}'
                ],
                now_ts=3500.0 + i * 5,
            )
            client.post(
                f"{BACKEND_URL}/api/telemetry",
                json={
                    "timestamp": time.time(),
                    "anomaly_score": res.anomaly_score,
                    "drift_detected": res.drift_detected,
                    "is_anomaly": res.is_anomaly,
                    "features": res.features,
                },
            )
            if res.incident_emitted:
                inc_resp = client.post(
                    f"{BACKEND_URL}/api/incidents",
                    json={
                        "service": "demo-app",
                        "incident_type": res.incident_type,
                        "severity": "critical",
                        "anomaly_score": res.anomaly_score,
                        "cluster_id": res.cluster_id,
                        "summary": f"Fault storm detected ({res.incident_type}) score={res.anomaly_score:.2f}",
                        "features": res.features,
                        "novel_templates": res.novel_templates,
                        "rare_templates": res.rare_templates,
                    },
                )
                inc_resp.raise_for_status()
                emitted_incident = inc_resp.json()

        assert emitted_incident is not None, "Expected incident to be emitted"
        inc_id = emitted_incident["id"]
        top_action = emitted_incident["ranked_fixes"][0]["action"]
        print(
            f"    Created Incident #{inc_id} | root_cause={emitted_incident['root_cause_service']} | "
            f"top_fix={top_action} | deploy={emitted_incident['recent_deploy_sha']}"
        )

        # 5. Approve top remediation -> Runner executes & resets demo-app
        print(f"[5/6] Approving top fix '{top_action}' on Incident #{inc_id}...")
        app_resp = client.post(
            f"{BACKEND_URL}/api/incidents/{inc_id}/approve",
            json={"action": top_action, "approved_by": "demo-runner", "confirmation": top_action},
        )
        app_resp.raise_for_status()
        print("    Runner output:", app_resp.json()["execution"]["output"])

        # 6. Wait briefly for background verifier (or poll until recovered)
        print("[6/6] Waiting for closed-loop verification & learning updates...")
        for _ in range(25):
            inc_state = client.get(f"{BACKEND_URL}/api/incidents/{inc_id}").json()
            if inc_state["status"] in {"recovered", "escalated"}:
                print(f"    Incident #{inc_id} final status: {inc_state['status']}")
                break
            time.sleep(1.0)

        analytics = client.get(f"{BACKEND_URL}/api/analytics/learning").json()
        print("    Learning curve steps:", len(analytics["learning_curve"]))
        print("    Healthcheck after fix:", client.get(f"{DEMO_APP_URL}/health").json())

    print("=== Demo complete! ===")
    return 0


if __name__ == "__main__":
    sys.exit(run_demo())
