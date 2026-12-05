"""Phase 4 unit tests: NetworkX root cause graph, Adaptive RAG weighting, and Jev Gatekeeper."""

from __future__ import annotations

from typing import Any

from app.evidence import build_dependency_graph_and_root_cause
from app.gatekeeper import DefaultGatekeeper, Gatekeeper, GatekeeperDecision, update_trust
from app.rag import AdaptiveRAG


def test_networkx_dependency_graph_root_cause() -> None:
    traces = [
        {"parent_service": "shop-api", "service": "checkout-service", "duration_ms": 1400, "error": True},
        {"parent_service": "checkout-service", "service": "postgres-db", "duration_ms": 1350, "error": True},
        {"parent_service": "shop-api", "service": "redis-cache", "duration_ms": 5, "error": False},
    ]
    graph, root_cause = build_dependency_graph_and_root_cause(traces, fallback_service="demo-app")
    assert root_cause == "postgres-db"
    assert len(graph["nodes"]) == 4
    assert any(n["id"] == "postgres-db" and n["is_root_cause"] for n in graph["nodes"])


def test_adaptive_rag_reranking_updates_on_feedback(db_session) -> None:
    rag = AdaptiveRAG()
    doc_a = rag.add_document(
        db_session,
        title="Restart container for 500 storm",
        content="Restart demo-app container when 500 storm occurs.",
        service="demo-app",
        incident_type="http_500_spike",
        recommended_action="restart_container",
    )
    doc_b = rag.add_document(
        db_session,
        title="Rollback bad deploy for 500 storm",
        content="Rollback demo-app deployment when 500 storm occurs.",
        service="demo-app",
        incident_type="http_500_spike",
        recommended_action="rollback_deploy",
    )

    # Boost doc_b on verified success, penalize doc_a on rejection
    w_b = rag.update_document_weight(db_session, doc_b.id, success=True)
    w_a = rag.update_document_weight(db_session, doc_a.id, success=False)
    assert w_b is not None and w_b > 1.0
    assert w_a is not None and w_a < 1.0

    results = rag.retrieve(db_session, "demo-app 500 storm", service="demo-app", top_k=2)
    assert len(results) == 2
    assert results[0].doc_id == doc_b.id


def test_jev_gatekeeper_routing_trust_and_pluggability(db_session) -> None:
    gk = DefaultGatekeeper(auto_suggest_threshold=0.62)

    high_conf = gk.score(
        incident={"evidence": {"completeness": 1.0}, "auto_trust": 0.85},
        runbook={"title": "RB1", "similarity": 0.90, "success_count": 4, "failure_count": 0},
    )
    assert high_conf.route == "auto_suggest"
    assert high_conf.confidence >= 0.62

    low_conf = gk.score(
        incident={"evidence": {"completeness": 0.25}, "auto_trust": 0.30},
        runbook=None,
    )
    assert low_conf.route == "needs_human_review"

    t1 = update_trust(db_session, "restart_container", "recovered")
    t2 = update_trust(db_session, "restart_container", "rejected")
    assert t1 > 0.65
    assert t2 < t1

    class AlwaysReviewGatekeeper(Gatekeeper):
        def score(self, incident: dict[str, Any], runbook: dict[str, Any] | None) -> GatekeeperDecision:
            return GatekeeperDecision(0.4, "needs_human_review", 0.5, 0.5, 0.5, 0.5, "custom policy")

    assert AlwaysReviewGatekeeper().score({}, None).route == "needs_human_review"
