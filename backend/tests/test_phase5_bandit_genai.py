"""Phase 5 unit tests: Contextual Thompson-Sampling Bandit & GenAI RCA schema/whitelist safety."""

from __future__ import annotations

import random

from app.bandit import CANDIDATE_ACTIONS, ContextualThompsonBandit, build_context_bucket
from app.genai_rca import GenAIRCAEngine, GenAIRCAOutput, sanitize_parameters


def test_bandit_context_and_thompson_updates(db_session) -> None:
    bandit = ContextualThompsonBandit(rng=random.Random(42))
    bucket = build_context_bucket(
        "http_500_spike",
        "payment-gateway",
        {"error_rate": 0.45, "latency": 0.2, "cpu": 15.0, "memory": 90.0},
        recent_deploy=True,
    )
    assert bucket == "http_500_spike|payment-gateway|high_err|deploy_yes"

    _, ranked = bandit.rank_actions(
        db_session,
        incident_type="http_500_spike",
        root_cause_service="payment-gateway",
        features={"error_rate": 0.45, "latency": 0.2, "cpu": 15.0, "memory": 90.0},
        recent_deploy=True,
    )
    assert len(ranked) == len(CANDIDATE_ACTIONS)

    # Reward rollback_deploy repeatedly and penalize clear_cache
    for idx in range(5):
        bandit.update_reward(db_session, bucket, "rollback_deploy", reward=1.0, incident_id=idx + 1)
        bandit.update_reward(db_session, bucket, "clear_cache", reward=-1.0, incident_id=idx + 1)

    _, ranked_after = bandit.rank_actions(
        db_session,
        incident_type="http_500_spike",
        root_cause_service="payment-gateway",
        features={"error_rate": 0.45, "latency": 0.2, "cpu": 15.0, "memory": 90.0},
        recent_deploy=True,
    )
    by_action = {r.action: r for r in ranked_after}
    assert by_action["rollback_deploy"].mean_reward > by_action["clear_cache"].mean_reward


def test_genai_model_selection_and_whitelist_sanitization() -> None:
    engine = GenAIRCAEngine()
    assert "flash" in engine.select_model(gatekeeper_confidence=0.80, severity="high")
    assert "pro" in engine.select_model(gatekeeper_confidence=0.45, severity="high")
    assert "pro" in engine.select_model(gatekeeper_confidence=0.85, severity="critical")

    # Parameter sanitization clamps values and strips unsafe shell chars
    safe_scale = sanitize_parameters("scale_up", {"replicas": 999}, "unknown-svc", "abc; rm -rf /")
    assert safe_scale == {"service": "demo-app", "replicas": 10}

    safe_rb = sanitize_parameters("rollback_deploy", {"commit_sha": "deadbeef;rm -rf"}, "demo-app", "fallback")
    assert ";" not in safe_rb["commit_sha"]
    assert " " not in safe_rb["commit_sha"]

    # Deterministic fallback output strictly satisfies Pydantic schema
    out = engine.generate(
        incident={"service": "demo-app", "incident_type": "slow_db_latency", "anomaly_score": 0.91},
        evidence={"error_logs": ["Slow DB timeout"], "features": {"latency": 1.4, "error_rate": 0.0, "cpu": 20.0}},
        rag_docs=[],
        ranked_actions=[{"action": "increase_db_pool", "sampled_score": 0.85, "confidence": 0.72}],
        gatekeeper_confidence=0.75,
    )
    assert isinstance(out, GenAIRCAOutput)
    assert out.recommended_actions[0].action == "increase_db_pool"
    assert out.rca_source == "Fallback"
