"""Phase 8 integration test: Full closed loop (Deploy -> Incident -> Approve -> Runner -> Verifier -> Learning)."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi.testclient import TestClient


def test_full_closed_loop_and_rejection_paths(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "integration.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("RUNNER_DRY_RUN", "true")

    # Reload config & db engine for isolated test database
    import app.config as cfg_mod
    import app.db as db_mod
    import app.main as main_mod

    cfg_mod.settings.database_url = f"sqlite:///{db_file}"
    cfg_mod.settings.runner_dry_run = True
    eng = db_mod.create_db_engine(cfg_mod.settings.database_url)
    db_mod.engine = eng
    db_mod.SessionLocal.configure(bind=eng)
    db_mod.init_db(eng)

    with TestClient(main_mod.app) as client:
        # 1. Record recent CI/CD deployment
        dep_resp = client.post(
            "/api/deployments",
            json={"commit_sha": "sha-bad-999", "service": "demo-app", "author": "alice"},
        )
        assert dep_resp.status_code == 200

        # 2. ML Worker posts detected incident
        inc_resp = client.post(
            "/api/incidents",
            json={
                "service": "demo-app",
                "incident_type": "bad_deploy_or_500_storm",
                "severity": "critical",
                "anomaly_score": 0.94,
                "cluster_id": 0,
                "summary": "HTTP 500 storm after deployment",
                "features": {"error_rate": 0.65, "latency": 0.9, "cpu": 30.0, "memory": 120.0},
                "novel_templates": ["CRITICAL: SchemaMismatch commit=sha-bad-999"],
            },
        )
        assert inc_resp.status_code == 200
        inc_data = inc_resp.json()
        inc_id = inc_data["id"]
        assert inc_data["recent_deploy_sha"] == "sha-bad-999"
        assert inc_data["root_cause_service"] is not None
        assert len(inc_data["ranked_fixes"]) >= 1

        # 3. High-risk fix without typed confirmation is rejected with 400; with confirmation it executes
        no_confirm = client.post(
            f"/api/incidents/{inc_id}/approve?verify_async=false",
            json={"action": "rollback_deploy", "approved_by": "sre-oncall"},
        )
        assert no_confirm.status_code == 400

        approve_resp = client.post(
            f"/api/incidents/{inc_id}/approve?verify_async=false",
            json={"action": "rollback_deploy", "approved_by": "sre-oncall", "confirmation": "rollback_deploy"},
        )
        assert approve_resp.status_code == 200
        fix_id = approve_resp.json()["fix_id"]
        assert approve_resp.json()["execution"]["dry_run"] is True

        # 4. Simulate Phase 8 verifier recovery outcome -> +1 reward, RAG boost, trust increase, verified RCA saved
        with db_mod.SessionLocal() as db:
            inc_obj = db.get(main_mod.Incident, inc_id)
            fix_obj = db.get(main_mod.FixExecution, fix_id)
            outcome = main_mod.verifier.apply_verification_outcome(
                db, inc_obj, fix_obj, recovered=True, latency_s=0.04
            )
            assert outcome["recovered"] is True
            assert outcome["reward"] == 1.0
            assert outcome["gatekeeper_trust"] > 0.65

        # 5. Check learning analytics & audit logs reflect the closed loop
        analytics = client.get("/api/analytics/learning").json()
        assert len(analytics["learning_curve"]) == 1
        assert analytics["learning_curve"][0]["cumulative_reward"] == 1.0
        assert any(d["source"] == "verified_rca" for d in analytics["rag_documents"])

        # 6. Rejection path on a second incident penalizes bandit, RAG, and trust
        inc2_resp = client.post(
            "/api/incidents",
            json={
                "service": "demo-app",
                "incident_type": "cpu_saturation",
                "severity": "high",
                "anomaly_score": 0.88,
                "summary": "CPU saturation spike",
                "features": {"error_rate": 0.0, "latency": 0.2, "cpu": 92.0, "memory": 140.0},
            },
        )
        inc2_id = inc2_resp.json()["id"]
        rej_resp = client.post(
            f"/api/incidents/{inc2_id}/reject",
            json={"action": "scale_up", "reason": "False positive load test", "rejected_by": "sre-oncall"},
        )
        assert rej_resp.status_code == 200
        assert rej_resp.json()["penalty"]["gatekeeper_trust"] < 0.65

        # 7. Escalation path when verification fails
        inc3_resp = client.post(
            "/api/incidents",
            json={
                "service": "demo-app",
                "incident_type": "slow_db_latency",
                "severity": "high",
                "anomaly_score": 0.85,
                "summary": "DB slow query",
                "features": {"error_rate": 0.0, "latency": 1.6, "cpu": 25.0, "memory": 110.0},
            },
        )
        inc3_id = inc3_resp.json()["id"]
        app3 = client.post(
            f"/api/incidents/{inc3_id}/approve?verify_async=false",
            json={"action": "increase_db_pool", "approved_by": "sre-oncall"},
        )
        fix3_id = app3.json()["fix_id"]
        with db_mod.SessionLocal() as db:
            inc3_obj = db.get(main_mod.Incident, inc3_id)
            fix3_obj = db.get(main_mod.FixExecution, fix3_id)
            esc_outcome = main_mod.verifier.apply_verification_outcome(
                db, inc3_obj, fix3_obj, recovered=False, latency_s=1.8
            )
            assert esc_outcome["status"] == "escalated"
            assert esc_outcome["reward"] == -1.0
            assert "Auto-rolled back" in inc3_obj.rca_json.get("escalation_note", "")
            audits = db.query(main_mod.AuditLog).filter(main_mod.AuditLog.fix_id == fix3_id).all()
            assert any(a.status == "auto_rolled_back" for a in audits)

    eng.dispose()
    if os.path.exists(db_file):
        os.remove(db_file)
