"""Jev Gatekeeper: pluggable runbook confidence scoring, routing, and per-fix auto-trust tracking."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.models import GatekeeperTrust


@dataclass
class GatekeeperDecision:
    confidence: float
    route: str  # "auto_suggest" | "needs_human_review"
    auto_trust: float
    similarity_score: float
    historical_success_score: float
    evidence_completeness: float
    rationale: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "confidence": round(self.confidence, 4),
            "route": self.route,
            "auto_trust": round(self.auto_trust, 4),
            "similarity_score": round(self.similarity_score, 4),
            "historical_success_score": round(self.historical_success_score, 4),
            "evidence_completeness": round(self.evidence_completeness, 4),
            "rationale": self.rationale,
        }


class Gatekeeper(ABC):
    """Pluggable interface for Jev Gatekeeper confidence evaluation."""

    @abstractmethod
    def score(self, incident: dict[str, Any], runbook: dict[str, Any] | None) -> GatekeeperDecision:
        """Score runbook relevance & evidence completeness and route the incident."""


class DefaultGatekeeper(Gatekeeper):
    """Default strategy combining RAG similarity, historical success rate, trust, and evidence completeness."""

    def __init__(self, auto_suggest_threshold: float = 0.62) -> None:
        self.auto_suggest_threshold = auto_suggest_threshold

    def score(self, incident: dict[str, Any], runbook: dict[str, Any] | None) -> GatekeeperDecision:
        evidence = incident.get("evidence", {})
        completeness = float(evidence.get("completeness", 0.5))
        auto_trust = float(incident.get("auto_trust", 0.65))

        if runbook is None:
            confidence = round(0.35 * completeness + 0.25 * auto_trust, 4)
            return GatekeeperDecision(
                confidence=confidence,
                route="needs_human_review",
                auto_trust=auto_trust,
                similarity_score=0.0,
                historical_success_score=0.5,
                evidence_completeness=completeness,
                rationale="No matching runbook/RCA found; flagging for human review with full telemetry evidence.",
            )

        sim = float(runbook.get("similarity", 0.5))
        succ = int(runbook.get("success_count", 0))
        fail = int(runbook.get("failure_count", 0))
        hist_success = (succ + 1.0) / (succ + fail + 2.0)  # Laplace-smoothed success rate

        confidence = max(
            0.0,
            min(1.0, 0.40 * sim + 0.25 * hist_success + 0.20 * completeness + 0.15 * auto_trust),
        )
        route = "auto_suggest" if confidence >= self.auto_suggest_threshold else "needs_human_review"
        rationale = (
            f"Runbook '{runbook.get('title', 'unknown')}' matched with sim={sim:.2f}, "
            f"hist_success={hist_success:.2f}, completeness={completeness:.2f}, trust={auto_trust:.2f}."
        )
        return GatekeeperDecision(
            confidence=confidence,
            route=route,
            auto_trust=auto_trust,
            similarity_score=sim,
            historical_success_score=hist_success,
            evidence_completeness=completeness,
            rationale=rationale,
        )


def get_or_create_trust(db: Session, fix_type: str) -> GatekeeperTrust:
    row = db.get(GatekeeperTrust, fix_type)
    if row is None:
        row = GatekeeperTrust(fix_type=fix_type, trust_score=0.65)
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def update_trust(db: Session, fix_type: str, outcome: str) -> float:
    """Update auto-trust score on 'recovered', 'failed', or 'rejected'."""
    row = get_or_create_trust(db, fix_type)
    if outcome == "recovered":
        row.successes += 1
        row.trust_score = round(min(0.99, row.trust_score + 0.08), 4)
    elif outcome == "rejected":
        row.rejections += 1
        row.trust_score = round(max(0.10, row.trust_score - 0.10), 4)
    else:
        row.failures += 1
        row.trust_score = round(max(0.10, row.trust_score - 0.12), 4)
    db.commit()
    db.refresh(row)
    return row.trust_score
