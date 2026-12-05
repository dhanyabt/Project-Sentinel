"""GenAI RCA & structured whitelisted fix synthesis using Gemini 2.5 Flash / Pro with Fallback labeling."""

from __future__ import annotations

import json
import logging
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from app.config import settings
from app.redaction import redact_structure

logger = logging.getLogger("backend.genai")

AllowedAction = Literal[
    "restart_container",
    "rollback_deploy",
    "scale_up",
    "clear_cache",
    "increase_db_pool",
    "redeploy_pod",
]

WHITELIST_TEMPLATES: dict[str, dict[str, Any]] = {
    "restart_container": {
        "command_preview": "docker restart sentra-{service} (local: POST /control/restart)",
        "executor": "docker",
        "risk_level": "medium",
        "default_params": {"service": "demo-app"},
    },
    "rollback_deploy": {
        "command_preview": "rollback {service} -> {commit_sha} (local: POST /control/rollback)",
        "executor": "ansible",
        "risk_level": "high",
        "default_params": {"service": "demo-app", "commit_sha": "previous-stable"},
    },
    "scale_up": {
        "command_preview": "scale {service} --replicas={replicas} (local: POST /control/scale)",
        "executor": "kubernetes",
        "risk_level": "medium",
        "default_params": {"service": "demo-app", "replicas": 3},
    },
    "clear_cache": {
        "command_preview": "clear_cache {service} (local: POST /control/clear-cache)",
        "executor": "ansible",
        "risk_level": "low",
        "default_params": {"service": "demo-app"},
    },
    "increase_db_pool": {
        "command_preview": "increase_db_pool {service} --pool_size={pool_size} (local: POST /control/db-pool)",
        "executor": "ansible",
        "risk_level": "low",
        "default_params": {"service": "demo-app", "pool_size": 50},
    },
    "redeploy_pod": {
        "command_preview": "redeploy {service} (local: POST /control/restart)",
        "executor": "kubernetes",
        "risk_level": "high",
        "default_params": {"service": "demo-app"},
    },
}


def get_action_risk_level(action: str) -> str:
    return str(WHITELIST_TEMPLATES.get(action, {}).get("risk_level", "high"))


class StructuredFixCommand(BaseModel):
    action: AllowedAction
    parameters: dict[str, Any] = Field(default_factory=dict)
    command_preview: str
    rationale: str


class GeminiFixCommandSchema(BaseModel):
    action: AllowedAction
    service: str
    replicas: int
    pool_size: int
    commit_sha: str
    rationale: str


class GeminiRCAResponseSchema(BaseModel):
    """Strict schema without default values (required by Gemini response_schema)."""

    what_happened: str
    why_it_happened: str
    evidence_cited: list[str]
    recommended_actions: list[GeminiFixCommandSchema]


class GenAIRCAOutput(BaseModel):
    what_happened: str
    why_it_happened: str
    evidence_cited: list[str] = Field(default_factory=list)
    recommended_actions: list[StructuredFixCommand] = Field(default_factory=list)
    model_used: str = "deterministic-fallback"
    rca_source: Literal["Gemini", "Fallback"] = "Fallback"
    redaction_counts: dict[str, int] = Field(default_factory=dict)


def sanitize_parameters(action: str, raw_params: dict[str, Any], service: str, commit_sha: str) -> dict[str, Any]:
    """Validate and constrain parameters to safe typed bounds; never allow arbitrary shell injection."""
    clean_service = service if service in {"demo-app", "backend", "ml-worker"} else "demo-app"
    if action == "scale_up":
        replicas = int(raw_params.get("replicas", 3))
        return {"service": clean_service, "replicas": max(1, min(10, replicas))}
    if action == "increase_db_pool":
        pool_size = int(raw_params.get("pool_size", 50))
        return {"service": clean_service, "pool_size": max(10, min(200, pool_size))}
    if action == "rollback_deploy":
        sha = str(raw_params.get("commit_sha") or commit_sha or "previous-stable")[:40]
        safe_sha = "".join(c for c in sha if c.isalnum() or c in {"-", "_"}) or "previous-stable"
        return {"service": clean_service, "commit_sha": safe_sha}
    return {"service": clean_service}


def _build_command_preview(action: str, params: dict[str, Any]) -> str:
    tpl = WHITELIST_TEMPLATES[action]["command_preview"]
    return tpl.format(**params)


def _fallback_rca(
    incident: dict[str, Any],
    ranked_actions: list[dict[str, Any]],
    evidence: dict[str, Any],
    rag_docs: list[dict[str, Any]],
    fallback_reason: str = "",
) -> GenAIRCAOutput:
    service = str(incident.get("service", "demo-app"))
    inc_type = str(incident.get("incident_type", "anomalous_telemetry"))
    root_cause = str(incident.get("root_cause_service") or service)
    recent_dep = evidence.get("recent_deployment") or {}
    commit_sha = str(recent_dep.get("commit_sha") or "previous-stable")

    evidence_lines: list[str] = []
    if evidence.get("error_logs"):
        evidence_lines.append(f"Error logs ({len(evidence['error_logs'])}): {evidence['error_logs'][0][:160]}")
    features = evidence.get("features") or {}
    if features:
        evidence_lines.append(
            f"Metrics: latency={features.get('latency', 0):.3f}s, "
            f"error_rate={features.get('error_rate', 0):.2%}, cpu={features.get('cpu', 0):.1f}%"
        )
    if recent_dep and recent_dep.get("is_recent"):
        evidence_lines.append(
            f"Recent deploy detected: commit {commit_sha} by {recent_dep.get('author', 'ci-bot')}"
        )
    if rag_docs:
        evidence_lines.append(
            f"Top RAG match: '{rag_docs[0]['title']}' (weight={rag_docs[0]['weight']})"
        )
    if fallback_reason:
        evidence_lines.append(f"RCA mode: deterministic fallback ({fallback_reason})")

    cmds: list[StructuredFixCommand] = []
    for item in ranked_actions[:3]:
        act = item["action"]
        if act not in WHITELIST_TEMPLATES:
            continue
        params = sanitize_parameters(act, {}, service, commit_sha)
        cmds.append(
            StructuredFixCommand(
                action=act,  # type: ignore[arg-type]
                parameters=params,
                command_preview=_build_command_preview(act, params),
                rationale=f"Bandit sampled_score={item['sampled_score']:.2f}, confidence={item['confidence']:.2f}",
            )
        )

    return GenAIRCAOutput(
        what_happened=f"Service '{service}' experienced '{inc_type}' (anomaly score {incident.get('anomaly_score', 0):.2f}).",
        why_it_happened=(
            f"Dependency graph analysis points to '{root_cause}' as the primary failing component"
            + (f" following recent commit {commit_sha}." if recent_dep.get("is_recent") else ".")
        ),
        evidence_cited=evidence_lines or ["Streaming telemetry exceeded anomaly hysteresis threshold."],
        recommended_actions=cmds,
        model_used="deterministic-fallback",
        rca_source="Fallback",
        redaction_counts={},
    )


class GenAIRCAEngine:
    """Generates plain-English RCA + whitelisted fix JSON using Gemini 2.5 Flash or Pro with automatic fallback."""

    def select_model(self, gatekeeper_confidence: float, severity: str) -> str:
        if gatekeeper_confidence < 0.62 or severity == "critical":
            return settings.gemini_pro_model
        return settings.gemini_flash_model

    def generate(
        self,
        incident: dict[str, Any],
        evidence: dict[str, Any],
        rag_docs: list[dict[str, Any]],
        ranked_actions: list[dict[str, Any]],
        gatekeeper_confidence: float,
    ) -> GenAIRCAOutput:
        # Redact sensitive tokens, passwords, keys, IPs, emails, JWTs before any LLM or fallback RCA
        safe_incident, c_inc = redact_structure(incident)
        safe_evidence, c_ev = redact_structure(evidence)
        safe_rag, c_rag = redact_structure(rag_docs)
        redaction_counts: dict[str, int] = {}
        for d in (c_inc, c_ev, c_rag):
            for k, v in d.items():
                redaction_counts[k] = redaction_counts.get(k, 0) + v
        if redaction_counts:
            logger.info("Redacted sensitive items before LLM call (counts only): %s", redaction_counts)

        if not settings.gemini_api_key:
            out = _fallback_rca(
                safe_incident, ranked_actions, safe_evidence, safe_rag, fallback_reason="GEMINI_API_KEY not set"
            )
            out.redaction_counts = redaction_counts
            return out

        model_name = self.select_model(gatekeeper_confidence, str(safe_incident.get("severity", "high")))
        service = str(safe_incident.get("service", "demo-app"))
        recent_dep = safe_evidence.get("recent_deployment") or {}
        commit_sha = str(recent_dep.get("commit_sha") or "previous-stable")

        prompt = (
            "You are a senior SRE AI. Produce a concise Root Cause Analysis and structured remediation "
            "recommendations strictly in JSON matching the required schema. ONLY choose actions from: "
            f"{list(WHITELIST_TEMPLATES.keys())}.\n\n"
            f"Incident: {json.dumps(safe_incident, default=str)}\n"
            f"Evidence: {json.dumps(safe_evidence, default=str)[:3000]}\n"
            f"Similar Runbooks/RCAs: {json.dumps(safe_rag[:3], default=str)[:1500]}\n"
            f"Bandit Top Actions: {json.dumps(ranked_actions[:3], default=str)}\n"
        )

        from google import genai
        from google.genai import types

        client = genai.Client(api_key=settings.gemini_api_key)
        last_err: Exception | None = None
        for attempt in range(2):
            try:
                resp = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=GeminiRCAResponseSchema,
                        temperature=0.2,
                    ),
                )
                raw_parsed = GeminiRCAResponseSchema.model_validate_json(resp.text)
                sanitized_cmds: list[StructuredFixCommand] = []
                for cmd in raw_parsed.recommended_actions[:3]:
                    safe_params = sanitize_parameters(
                        cmd.action,
                        {
                            "service": cmd.service,
                            "replicas": cmd.replicas,
                            "pool_size": cmd.pool_size,
                            "commit_sha": cmd.commit_sha,
                        },
                        service,
                        commit_sha,
                    )
                    sanitized_cmds.append(
                        StructuredFixCommand(
                            action=cmd.action,
                            parameters=safe_params,
                            command_preview=_build_command_preview(cmd.action, safe_params),
                            rationale=cmd.rationale,
                        )
                    )
                return GenAIRCAOutput(
                    what_happened=raw_parsed.what_happened,
                    why_it_happened=raw_parsed.why_it_happened,
                    evidence_cited=raw_parsed.evidence_cited,
                    recommended_actions=sanitized_cmds,
                    model_used=model_name,
                    rca_source="Gemini",
                    redaction_counts=redaction_counts,
                )
            except (ValidationError, Exception) as exc:
                last_err = exc
                err_str = str(exc)
                if any(tok in err_str.upper() for tok in ("429", "RESOURCE_EXHAUSTED", "QUOTA", "403", "PERMISSION_DENIED")):
                    logger.warning("Gemini API quota/permission error (%s); falling back immediately", exc)
                    break
                logger.warning("Gemini RCA attempt %d failed (%s); retrying", attempt + 1, exc)

        out = _fallback_rca(
            safe_incident,
            ranked_actions,
            safe_evidence,
            safe_rag,
            fallback_reason=f"Gemini unavailable: {type(last_err).__name__ if last_err else 'error'}",
        )
        out.redaction_counts = redaction_counts
        return out
