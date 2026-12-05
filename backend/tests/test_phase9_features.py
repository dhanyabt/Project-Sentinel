"""Unit tests for timeline, MD/PDF recovery reports, agent roles, prioritization, and cost analyzer."""

from __future__ import annotations

from app.cost_analyzer import analyze_cost_and_rightsizing
from app.models import AuditLog, FixExecution, Incident, RewardEvent, TelemetryPoint
from app.prioritizer import compute_priority_score
from app.reporting import build_incident_timeline, render_markdown_report, render_pdf_report


def test_priority_scoring_and_breakdown() -> None:
    graph = {
        "nodes": [{"id": "shop-api"}, {"id": "postgres-db"}, {"id": "redis-cache"}],
        "edges": [
            {"source": "shop-api", "target": "postgres-db"},
            {"source": "checkout", "target": "postgres-db"},
            {"source": "shop-api", "target": "redis-cache"},
        ],
    }
    p1 = compute_priority_score(
        severity="critical",
        anomaly_score=0.95,
        dependency_graph=graph,
        root_cause_service="postgres-db",
        features={"error_rate": 0.8, "request_rate": 50.0, "latency": 1.5},
        recent_deploy=True,
    )
    p3 = compute_priority_score(
        severity="warning",
        anomaly_score=0.40,
        dependency_graph=graph,
        root_cause_service="redis-cache",
        features={"error_rate": 0.0, "request_rate": 10.0, "latency": 0.05},
        recent_deploy=False,
    )
    assert p1["priority_score"] > p3["priority_score"]
    assert p1["priority_tier"] == "P1"
    assert set(p1["breakdown"].keys()) == {
        "severity",
        "anomaly_score",
        "service_criticality",
        "user_impact",
        "recent_deploy",
    }


def test_timeline_and_md_pdf_reports(db_session) -> None:
    inc = Incident(
        service="demo-app",
        incident_type="bad_deploy_or_500_storm",
        severity="critical",
        status="recovered",
        anomaly_score=0.92,
        summary="500 storm",
        root_cause_service="payment-gateway",
        recent_deploy_sha="sha-123",
        priority_score=89.5,
        priority_breakdown_json={"priority_tier": "P1"},
        rca_json={"rca_source": "Fallback", "model_used": "deterministic-fallback", "what_happened": "500s"},
    )
    db_session.add(inc)
    db_session.commit()
    db_session.refresh(inc)

    fix = FixExecution(
        incident_id=inc.id,
        action="rollback_deploy",
        context_bucket="ctx",
        status="verified",
        executor="local-windows",
        output="Rolled back",
        approved_by="sre-op",
    )
    db_session.add(fix)
    db_session.add(
        AuditLog(
            incident_id=inc.id,
            action="verify_rollback_deploy",
            agent_role="Verifier",
            actor="verifier",
            status="recovered",
            details_json={"latency_s": 0.03},
        )
    )
    db_session.add(
        RewardEvent(
            incident_id=inc.id,
            context_bucket="ctx",
            action="rollback_deploy",
            reward=1.0,
            alpha_after=6.0,
            beta_after=1.0,
        )
    )
    db_session.commit()

    timeline = build_incident_timeline(
        inc,
        [fix],
        db_session.query(AuditLog).filter(AuditLog.incident_id == inc.id).all(),
        db_session.query(RewardEvent).filter(RewardEvent.incident_id == inc.id).all(),
    )
    stages = [e["stage"] for e in timeline]
    assert {"detected", "correlated", "rca", "approved", "verified", "learned"}.issubset(set(stages))

    md = render_markdown_report(inc, timeline, [fix])
    assert f"Incident #{inc.id}" in md
    assert "Chronological Timeline" in md

    pdf = render_pdf_report(md)
    assert pdf.startswith(b"%PDF-1.4")
    assert b"%%EOF" in pdf


def test_cost_and_rightsizing_analyzer(db_session) -> None:
    for i in range(10):
        db_session.add(
            TelemetryPoint(
                timestamp=1000.0 + i * 15,
                anomaly_score=0.1,
                drift_detected=False,
                is_anomaly=False,
                features_json={"cpu": 6.0, "memory": 85.0},
            )
        )
    db_session.commit()

    report = analyze_cost_and_rightsizing(db_session)
    assert report["summary"]["estimated_monthly_savings_usd"] > 0
    assert "vcpu_hourly_usd" in report["assumptions"]
    assert any(s["status"] == "idle_oversized" for s in report["services"])
