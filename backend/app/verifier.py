"""Phase 8 Closed-Loop Verification: Blackbox HTTP 200 + Prometheus latency checks + learning updates."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.bandit import ContextualThompsonBandit
from app.config import settings
from app.data_source import get_data_source
from app.gatekeeper import update_trust
from app.models import AuditLog, FixExecution, Incident
from app.rag import AdaptiveRAG

logger = logging.getLogger("backend.verifier")


class ClosedLoopVerifier:
    """Monitors recovery post-fix and updates Bandit, Adaptive RAG, pgvector RCA memory, Jev trust, and Grafana."""

    def __init__(
        self,
        bandit: ContextualThompsonBandit,
        rag: AdaptiveRAG,
        runner=None,
        ws_broadcaster=None,
    ) -> None:
        self.bandit = bandit
        self.rag = rag
        self.runner = runner
        self.ws_broadcaster = ws_broadcaster

    async def check_service_health(self, client: httpx.AsyncClient) -> tuple[bool, float]:
        """Verify HTTP 200 and latency under baseline via the active DataSource."""
        return await get_data_source().check_health_and_latency(client)

    async def _post_grafana_recovery_annotation(self, client: httpx.AsyncClient, incident_id: int, action: str) -> None:
        if settings.data_source == "local":
            return
        try:
            await client.post(
                f"{settings.grafana_url.rstrip('/')}/api/annotations",
                auth=(settings.grafana_user, settings.grafana_password),
                json={
                    "time": int(time.time() * 1000),
                    "tags": ["recovered", f"incident-{incident_id}"],
                    "text": f"Recovered (Incident #{incident_id}) via {action}",
                },
                timeout=1.5,
            )
        except httpx.HTTPError as exc:
            logger.debug("Grafana recovery annotation skipped: %s", exc)

    def apply_verification_outcome(
        self,
        db: Session,
        incident: Incident,
        fix: FixExecution,
        recovered: bool,
        latency_s: float,
    ) -> dict[str, Any]:
        """Apply closed-loop learning updates synchronously (used by both background loop & integration tests)."""
        reward_val = 1.0 if recovered else -1.0
        arm = self.bandit.update_reward(
            db,
            context_bucket=fix.context_bucket,
            action=fix.action,
            reward=reward_val,
            incident_id=incident.id,
        )
        new_weight = self.rag.update_document_weight(db, fix.rag_doc_id, success=recovered)
        new_trust = update_trust(db, fix.action, "recovered" if recovered else "failed")

        if recovered:
            incident.status = "recovered"
            fix.status = "verified"
            rca_text = (
                f"Incident #{incident.id} on {incident.service} ({incident.incident_type}): "
                f"{(incident.rca_json or {}).get('what_happened', incident.summary)} "
                f"Resolved via {fix.action}."
            )
            self.rag.add_document(
                db,
                title=f"Verified RCA #{incident.id}: {incident.incident_type} -> {fix.action}",
                content=rca_text,
                service=incident.service,
                incident_type=incident.incident_type,
                recommended_action=fix.action,
                source="verified_rca",
                initial_weight=1.3,
            )
        else:
            # Auto-rollback failed remediation first, then escalate to next-ranked fix
            ranked = incident.ranked_fixes_json or []
            next_actions = [r["action"] for r in ranked if r.get("action") != fix.action]
            next_fix = next_actions[0] if next_actions else "human_oncall"
            auto_rolled_back = False
            if self.runner is not None:
                auto_rolled_back = self.runner.undo_sync_fallback(
                    db, fix, actor="auto_rollback_verifier"
                )
            incident.status = "escalated"
            if not auto_rolled_back:
                fix.status = "failed"
            rca = dict(incident.rca_json or {})
            rca["escalation_note"] = (
                f"Action '{fix.action}' failed verification (latency={latency_s}s). "
                + ("Auto-rolled back prior state. " if auto_rolled_back else "")
                + f"Escalating to next candidate: {next_fix}."
            )
            incident.rca_json = rca

        db.add(
            AuditLog(
                incident_id=incident.id,
                fix_id=fix.id,
                action=f"verify_{fix.action}",
                agent_role="Verifier",
                actor="verifier",
                status="recovered" if recovered else "escalated",
                details_json={
                    "reward": reward_val,
                    "bandit_alpha": arm.alpha,
                    "bandit_beta": arm.beta,
                    "rag_weight": new_weight,
                    "gatekeeper_trust": new_trust,
                    "latency_s": latency_s,
                },
            )
        )
        db.commit()
        db.refresh(incident)
        db.refresh(fix)

        return {
            "incident_id": incident.id,
            "recovered": recovered,
            "status": incident.status,
            "reward": reward_val,
            "bandit_alpha": arm.alpha,
            "bandit_beta": arm.beta,
            "rag_weight": new_weight,
            "gatekeeper_trust": new_trust,
            "latency_s": latency_s,
        }

    async def monitor_and_adapt(
        self,
        session_factory,
        incident_id: int,
        fix_id: int,
        window_seconds: int | None = None,
        poll_seconds: int | None = None,
    ) -> dict[str, Any]:
        window = window_seconds if window_seconds is not None else settings.verification_window_seconds
        poll = max(1, poll_seconds if poll_seconds is not None else settings.verification_poll_seconds)
        deadline = time.monotonic() + max(1, window)
        consecutive_ok = 0
        last_latency = 0.0
        recovered = False

        async with httpx.AsyncClient() as client:
            while True:
                healthy, last_latency = await self.check_service_health(client)
                if healthy:
                    consecutive_ok += 1
                    if consecutive_ok >= 2 or window <= poll:
                        recovered = True
                        break
                else:
                    consecutive_ok = 0

                if time.monotonic() >= deadline:
                    break
                await asyncio.sleep(min(poll, max(0.5, deadline - time.monotonic())))

            with session_factory() as db:
                incident = db.get(Incident, incident_id)
                fix = db.get(FixExecution, fix_id)
                if not incident or not fix:
                    return {"error": "Incident or fix not found"}
                summary = self.apply_verification_outcome(db, incident, fix, recovered, last_latency)

            if recovered:
                await self._post_grafana_recovery_annotation(client, incident_id, fix.action)

        if self.ws_broadcaster:
            await self.ws_broadcaster.broadcast({"type": "verification_complete", "data": summary})
        return summary
