"""Contextual Bandit with Thompson Sampling (Beta posteriors per context bucket + fix action)."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.models import BanditArm, RewardEvent

CANDIDATE_ACTIONS: tuple[str, ...] = (
    "restart_container",
    "rollback_deploy",
    "scale_up",
    "clear_cache",
    "increase_db_pool",
    "redeploy_pod",
)


def build_context_bucket(
    incident_type: str,
    root_cause_service: str,
    features: dict[str, Any],
    recent_deploy: bool,
) -> str:
    """Discretize incident context into a stable bucket key for Beta posteriors."""
    err = float(features.get("error_rate", 0.0))
    lat = float(features.get("latency", 0.0))
    cpu = float(features.get("cpu", 0.0))
    mem = float(features.get("memory", 0.0))

    symptom = "normal"
    if err >= 0.15:
        symptom = "high_err"
    elif lat >= 0.5:
        symptom = "high_lat"
    elif cpu >= 70.0:
        symptom = "high_cpu"
    elif mem >= 300.0:
        symptom = "high_mem"

    deploy_flag = "deploy_yes" if recent_deploy else "deploy_no"
    return f"{incident_type}|{root_cause_service}|{symptom}|{deploy_flag}"


def _initial_priors(action: str, incident_type: str, recent_deploy: bool) -> tuple[float, float]:
    """Domain priors so cold-start suggestions align with SRE intuition while remaining adaptable."""
    alpha, beta = 1.0, 1.5
    if recent_deploy and action == "rollback_deploy":
        alpha, beta = 5.0, 1.0
    elif "db" in incident_type and action == "increase_db_pool":
        alpha, beta = 4.5, 1.0
    elif "cpu" in incident_type and action == "scale_up":
        alpha, beta = 4.5, 1.0
    elif ("500" in incident_type or "memory" in incident_type) and action == "restart_container":
        alpha, beta = 4.5, 1.0
    elif "cache" in incident_type and action == "clear_cache":
        alpha, beta = 4.5, 1.0
    return alpha, beta


@dataclass
class RankedFix:
    action: str
    sampled_score: float
    mean_reward: float
    confidence: float
    alpha: float
    beta: float
    pulls: int
    context_bucket: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "sampled_score": round(self.sampled_score, 4),
            "mean_reward": round(self.mean_reward, 4),
            "confidence": round(self.confidence, 4),
            "alpha": round(self.alpha, 3),
            "beta": round(self.beta, 3),
            "pulls": self.pulls,
            "context_bucket": self.context_bucket,
        }


class ContextualThompsonBandit:
    """Thompson Sampling over Beta(alpha, beta) arms for autonomous remediation selection."""

    def __init__(self, rng: random.Random | None = None) -> None:
        self.rng = rng or random.Random()

    def get_or_create_arm(
        self,
        db: Session,
        context_bucket: str,
        action: str,
        incident_type: str = "",
        recent_deploy: bool = False,
    ) -> BanditArm:
        arm = (
            db.query(BanditArm)
            .filter(BanditArm.context_bucket == context_bucket, BanditArm.action == action)
            .first()
        )
        if arm is None:
            alpha, beta = _initial_priors(action, incident_type, recent_deploy)
            arm = BanditArm(
                context_bucket=context_bucket,
                action=action,
                alpha=alpha,
                beta=beta,
                pulls=0,
                total_reward=0.0,
            )
            db.add(arm)
            db.commit()
            db.refresh(arm)
        return arm

    def rank_actions(
        self,
        db: Session,
        incident_type: str,
        root_cause_service: str,
        features: dict[str, Any],
        recent_deploy: bool,
    ) -> tuple[str, list[RankedFix]]:
        context_bucket = build_context_bucket(
            incident_type, root_cause_service, features, recent_deploy
        )
        ranked: list[RankedFix] = []
        for action in CANDIDATE_ACTIONS:
            arm = self.get_or_create_arm(
                db, context_bucket, action, incident_type=incident_type, recent_deploy=recent_deploy
            )
            sampled = self.rng.betavariate(max(0.05, arm.alpha), max(0.05, arm.beta))
            total = arm.alpha + arm.beta
            mean = arm.alpha / total
            std_dev = math.sqrt((arm.alpha * arm.beta) / ((total * total) * (total + 1.0)))
            confidence = max(0.05, min(0.99, 1.0 - 2.0 * std_dev))
            ranked.append(
                RankedFix(
                    action=action,
                    sampled_score=sampled,
                    mean_reward=mean,
                    confidence=confidence,
                    alpha=arm.alpha,
                    beta=arm.beta,
                    pulls=arm.pulls,
                    context_bucket=context_bucket,
                )
            )
        ranked.sort(key=lambda x: x.sampled_score, reverse=True)
        return context_bucket, ranked

    def update_reward(
        self,
        db: Session,
        context_bucket: str,
        action: str,
        reward: float,
        incident_id: int,
    ) -> BanditArm:
        arm = self.get_or_create_arm(db, context_bucket, action)
        if reward > 0:
            arm.alpha = round(arm.alpha + float(reward), 4)
        else:
            arm.beta = round(arm.beta + abs(float(reward)), 4)
        arm.pulls += 1
        arm.total_reward = round(arm.total_reward + float(reward), 4)

        db.add(
            RewardEvent(
                incident_id=incident_id,
                context_bucket=context_bucket,
                action=action,
                reward=float(reward),
                alpha_after=arm.alpha,
                beta_after=arm.beta,
            )
        )
        db.commit()
        db.refresh(arm)
        return arm
