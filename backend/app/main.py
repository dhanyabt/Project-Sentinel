"""Sentra AI FastAPI Backend: Analysis, Adaptive RAG, Jev Gatekeeper, Bandit, GenAI RCA, Runner, Verifier."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from fastapi import Depends, FastAPI, HTTPException, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, generate_latest
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.bandit import CANDIDATE_ACTIONS, ContextualThompsonBandit
from app.config import settings
from app.cost_analyzer import analyze_cost_and_rightsizing
from app.data_source import get_data_source
from app.db import SessionLocal, get_db, init_db
from app.evidence import EvidenceGatherer
from app.gatekeeper import DefaultGatekeeper, get_or_create_trust, update_trust
from app.genai_rca import GenAIRCAEngine, get_action_risk_level, sanitize_parameters
from app.models import (
    AuditLog,
    BanditArm,
    BaselineEvent,
    Deployment,
    FixExecution,
    GatekeeperTrust,
    Incident,
    RCADocument,
    RewardEvent,
    Runbook,
    TelemetryPoint,
)
from app.prioritizer import compute_priority_score
from app.rag import AdaptiveRAG
from app.reporting import build_incident_timeline, render_markdown_report, render_pdf_report
from app.runner import (
    AutomationRunner,
    RunnerBlockedError,
    is_kill_switch_enabled,
    is_tiered_autonomy_enabled,
    set_kill_switch,
    set_tiered_autonomy,
)
from app.schemas import (
    ApproveFixRequest,
    BaselineEventCreate,
    DeploymentCreate,
    IncidentCreate,
    KillSwitchUpdate,
    RejectFixRequest,
    RunbookCreate,
    TelemetryIn,
    TieredAutonomyUpdate,
)
from app.verifier import ClosedLoopVerifier
from app.ws import ConnectionManager

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("backend")

INCIDENTS_COUNTER = Counter("sentra_backend_incidents_total", "Total incidents ingested")
RECOVERIES_COUNTER = Counter("sentra_backend_recoveries_total", "Total verified recoveries")
KILL_SWITCH_GAUGE = Gauge("sentra_global_kill_switch", "1 if global kill switch is active")

ws_manager = ConnectionManager()
evidence_gatherer = EvidenceGatherer()
rag_engine = AdaptiveRAG()
gatekeeper = DefaultGatekeeper()
bandit = ContextualThompsonBandit()
genai_engine = GenAIRCAEngine()
runner = AutomationRunner()
verifier = ClosedLoopVerifier(bandit=bandit, rag=rag_engine, runner=runner, ws_broadcaster=ws_manager)

_background_tasks: set[asyncio.Task[Any]] = set()


def _seed_defaults_if_empty(db: Session) -> None:
    if db.query(Runbook).count() > 0:
        return
    default_runbooks = [
        {
            "name": "HTTP 500 Storm Recovery",
            "service": "demo-app",
            "incident_type": "http_500_spike",
            "description": "Restart container or rollback recent deployment when upstream 500 error ratio spikes.",
            "recommended_action": "restart_container",
            "parameters": {"service": "demo-app"},
        },
        {
            "name": "Bad Deployment Rollback",
            "service": "demo-app",
            "incident_type": "bad_deploy_or_500_storm",
            "description": "Rollback service to previous stable commit SHA when errors correlate with recent deploy.",
            "recommended_action": "rollback_deploy",
            "parameters": {"service": "demo-app", "commit_sha": "previous-stable"},
        },
        {
            "name": "Slow DB Pool Saturation",
            "service": "demo-app",
            "incident_type": "slow_db_latency",
            "description": "Increase database connection pool size and clear query cache during DB latency spikes.",
            "recommended_action": "increase_db_pool",
            "parameters": {"service": "demo-app", "pool_size": 50},
        },
        {
            "name": "CPU Saturation Horizontal Scale",
            "service": "demo-app",
            "incident_type": "cpu_saturation",
            "description": "Scale up service replicas when sustained CPU utilization exceeds 75%.",
            "recommended_action": "scale_up",
            "parameters": {"service": "demo-app", "replicas": 3},
        },
        {
            "name": "Memory Leak Container Recycle",
            "service": "demo-app",
            "incident_type": "memory_leak",
            "description": "Restart leaking container cleanly to reclaim RSS memory before OOMKill.",
            "recommended_action": "restart_container",
            "parameters": {"service": "demo-app"},
        },
    ]
    for rb in default_runbooks:
        doc = rag_engine.add_document(
            db,
            title=rb["name"],
            content=rb["description"],
            service=rb["service"],
            incident_type=rb["incident_type"],
            recommended_action=rb["recommended_action"],
            source="runbook",
        )
        db.add(
            Runbook(
                name=rb["name"],
                service=rb["service"],
                incident_type=rb["incident_type"],
                description=rb["description"],
                recommended_action=rb["recommended_action"],
                parameters_json=rb["parameters"],
                doc_id=doc.id,
            )
        )
    for act in CANDIDATE_ACTIONS:
        get_or_create_trust(db, act)
    db.commit()

    # Auto-seed demo incidents & learning data when starting on an empty DB (e.g. fresh Render deploy)
    if settings.auto_seed_demo and not os.getenv("PYTEST_CURRENT_TEST") and db.query(Incident).count() == 0:
        _seed_demo_incidents_and_learning(db)


def _seed_demo_incidents_and_learning(db: Session) -> None:
    import time

    dep = Deployment(
        commit_sha="sha-prod-v1.4.2",
        service="demo-app",
        author="ci-bot",
        version="v1.4.2",
    )
    db.add(dep)

    now_ts = time.time()
    for i in range(12):
        db.add(
            TelemetryPoint(
                timestamp=now_ts - (12 - i) * 15,
                anomaly_score=0.18 if i < 9 else 0.86,
                drift_detected=(i == 4),
                is_anomaly=(i >= 9),
                features_json={
                    "request_rate": 18.0 if i < 4 else 65.0,
                    "latency": 0.045 if i < 9 else 1.25,
                    "error_rate": 0.0 if i < 9 else 0.35,
                    "cpu": 16.0 if i < 9 else 42.0,
                    "memory": 95.0,
                },
            )
        )

    db.add(
        BaselineEvent(
            signals_json=["request_rate"],
            features_json={"request_rate": 65.0, "latency": 0.05, "error_rate": 0.0},
            message="ADWIN concept drift detected on request_rate; baseline adapted online.",
        )
    )

    sample_graph = {
        "nodes": [
            {"id": "demo-app", "errors": 1, "total_latency_ms": 420.0, "is_root_cause": False},
            {"id": "shop-api", "errors": 2, "total_latency_ms": 380.0, "is_root_cause": False},
            {"id": "postgres-db", "errors": 4, "total_latency_ms": 1320.0, "is_root_cause": True},
        ],
        "edges": [
            {"source": "demo-app", "target": "shop-api", "calls": 15, "errors": 1},
            {"source": "shop-api", "target": "postgres-db", "calls": 12, "errors": 4},
        ],
    }
    prio1 = compute_priority_score(
        "critical", 0.91, sample_graph, "postgres-db", {"error_rate": 0.35, "request_rate": 65.0, "latency": 1.25}, True
    )
    inc1 = Incident(
        service="demo-app",
        incident_type="slow_db_latency",
        severity="critical",
        status="recovered",
        anomaly_score=0.91,
        cluster_id=0,
        summary="DB connection pool exhaustion on postgres-db (latency=1.25s)",
        root_cause_service="postgres-db",
        recent_deploy_sha="sha-prod-v1.4.2",
        priority_score=prio1["priority_score"],
        priority_breakdown_json=prio1,
        features_json={"latency": 1.25, "error_rate": 0.35, "cpu": 42.0, "memory": 115.0, "request_rate": 65.0},
        evidence_json={"error_logs": ["ERROR DB connection pool timeout waiting for postgres-db"], "completeness": 1.0},
        dependency_graph_json=sample_graph,
        rca_json={
            "what_happened": "Service 'demo-app' experienced 'slow_db_latency' (anomaly score 0.91).",
            "why_it_happened": "Dependency graph points to 'postgres-db' connection pool saturation.",
            "evidence_cited": ["p95 latency=1.250s, error_rate=35.0%", "Recent deploy sha-prod-v1.4.2"],
            "recommended_actions": [],
            "model_used": "deterministic-fallback",
            "rca_source": "Fallback",
            "redaction_counts": {},
        },
        ranked_fixes_json=[
            {"action": "increase_db_pool", "sampled_score": 0.92, "mean_reward": 0.85, "confidence": 0.84, "alpha": 5.5, "beta": 1.0, "pulls": 1, "context_bucket": "slow_db_latency|postgres-db|high_lat|deploy_yes", "gatekeeper_trust": 0.73, "risk_level": "low"},
            {"action": "clear_cache", "sampled_score": 0.64, "mean_reward": 0.50, "confidence": 0.60, "alpha": 1.0, "beta": 1.5, "pulls": 0, "context_bucket": "slow_db_latency|postgres-db|high_lat|deploy_yes", "gatekeeper_trust": 0.65, "risk_level": "low"},
        ],
        gatekeeper_json={"confidence": 0.82, "route": "auto_suggest", "auto_trust": 0.73, "similarity_score": 0.88, "historical_success_score": 0.85, "evidence_completeness": 1.0, "rationale": "Matched Slow DB Pool Saturation runbook."},
    )
    db.add(inc1)
    db.commit()
    db.refresh(inc1)

    fix1 = FixExecution(
        incident_id=inc1.id,
        action="increase_db_pool",
        parameters_json={"service": "demo-app", "pool_size": 50},
        context_bucket="slow_db_latency|postgres-db|high_lat|deploy_yes",
        status="verified",
        dry_run=False,
        executor="local-simulation",
        output="Simulated increase_db_pool (pool_size=50)",
        approved_by="sre-operator",
        executed_at=datetime.now(UTC),
    )
    db.add(fix1)
    db.add(
        BanditArm(
            context_bucket="slow_db_latency|postgres-db|high_lat|deploy_yes",
            action="increase_db_pool",
            alpha=5.5,
            beta=1.0,
            pulls=1,
            total_reward=1.0,
        )
    )
    db.add(
        RewardEvent(
            incident_id=inc1.id,
            context_bucket="slow_db_latency|postgres-db|high_lat|deploy_yes",
            action="increase_db_pool",
            reward=1.0,
            alpha_after=5.5,
            beta_after=1.0,
        )
    )
    db.add_all(
        [
            AuditLog(incident_id=inc1.id, action="detect_anomaly", agent_role="Monitor", actor="ml-worker", status="detected", details_json={"anomaly_score": 0.91}),
            AuditLog(incident_id=inc1.id, action="gather_evidence_and_correlate", agent_role="Investigator", actor="evidence-gatherer", status="correlated", details_json={"root_cause_service": "postgres-db"}),
            AuditLog(incident_id=inc1.id, action="diagnose_and_rank", agent_role="Diagnoser", actor="deterministic-fallback", status="auto_suggest", details_json={"top_action": "increase_db_pool"}),
            AuditLog(incident_id=inc1.id, action="increase_db_pool", agent_role="Remediator", actor="sre-operator", status="executed", details_json={"executor": "local-simulation"}),
            AuditLog(incident_id=inc1.id, action="verify_increase_db_pool", agent_role="Verifier", actor="verifier", status="recovered", details_json={"latency_s": 0.03}),
        ]
    )

    prio2 = compute_priority_score(
        "high", 0.87, sample_graph, "demo-app", {"error_rate": 0.45, "request_rate": 40.0, "latency": 0.42}, True
    )
    inc2 = Incident(
        service="demo-app",
        incident_type="bad_deploy_or_500_storm",
        severity="high",
        status="open",
        anomaly_score=0.87,
        cluster_id=1,
        summary="HTTP 500 regression observed on /products after sha-prod-v1.4.2",
        root_cause_service="demo-app",
        recent_deploy_sha="sha-prod-v1.4.2",
        priority_score=prio2["priority_score"],
        priority_breakdown_json=prio2,
        features_json={"latency": 0.42, "error_rate": 0.45, "cpu": 34.0, "memory": 128.0, "request_rate": 40.0},
        evidence_json={"error_logs": ["CRITICAL: SchemaMismatch on /products commit=sha-prod-v1.4.2"], "completeness": 0.75},
        dependency_graph_json=sample_graph,
        rca_json={
            "what_happened": "Service 'demo-app' experienced 'bad_deploy_or_500_storm' (anomaly score 0.87).",
            "why_it_happened": "Errors started immediately following deployment sha-prod-v1.4.2.",
            "evidence_cited": ["error_rate=45.0%, latency=0.420s", "Recent deploy sha-prod-v1.4.2"],
            "recommended_actions": [],
            "model_used": "deterministic-fallback",
            "rca_source": "Fallback",
            "redaction_counts": {},
        },
        ranked_fixes_json=[
            {"action": "rollback_deploy", "sampled_score": 0.88, "mean_reward": 0.83, "confidence": 0.79, "alpha": 5.0, "beta": 1.0, "pulls": 0, "context_bucket": "bad_deploy_or_500_storm|demo-app|high_err|deploy_yes", "gatekeeper_trust": 0.65, "risk_level": "high"},
            {"action": "restart_container", "sampled_score": 0.69, "mean_reward": 0.55, "confidence": 0.65, "alpha": 2.0, "beta": 1.5, "pulls": 0, "context_bucket": "bad_deploy_or_500_storm|demo-app|high_err|deploy_yes", "gatekeeper_trust": 0.65, "risk_level": "medium"},
            {"action": "clear_cache", "sampled_score": 0.41, "mean_reward": 0.40, "confidence": 0.55, "alpha": 1.0, "beta": 1.5, "pulls": 0, "context_bucket": "bad_deploy_or_500_storm|demo-app|high_err|deploy_yes", "gatekeeper_trust": 0.65, "risk_level": "low"},
        ],
        gatekeeper_json={"confidence": 0.74, "route": "auto_suggest", "auto_trust": 0.65, "similarity_score": 0.82, "historical_success_score": 0.50, "evidence_completeness": 0.75, "rationale": "Matched Bad Deployment Rollback runbook."},
    )
    db.add(inc2)
    db.commit()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    with SessionLocal() as db:
        _seed_defaults_if_empty(db)
        KILL_SWITCH_GAUGE.set(1.0 if is_kill_switch_enabled(db) else 0.0)
    yield
    for t in list(_background_tasks):
        t.cancel()


_raw_origins = settings.allowed_origins.strip()
_cors_origins = ["*"] if _raw_origins == "*" else [o.strip() for o in _raw_origins.split(",") if o.strip()]

app = FastAPI(title="Sentra AI Operations Backend", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _serialize_incident(inc: Incident) -> dict[str, Any]:
    return {
        "id": inc.id,
        "service": inc.service,
        "incident_type": inc.incident_type,
        "severity": inc.severity,
        "status": inc.status,
        "anomaly_score": inc.anomaly_score,
        "cluster_id": inc.cluster_id,
        "summary": inc.summary,
        "root_cause_service": inc.root_cause_service,
        "recent_deploy_sha": inc.recent_deploy_sha,
        "priority_score": inc.priority_score,
        "priority_breakdown": inc.priority_breakdown_json,
        "features": inc.features_json,
        "evidence": inc.evidence_json,
        "dependency_graph": inc.dependency_graph_json,
        "rca": inc.rca_json,
        "ranked_fixes": inc.ranked_fixes_json,
        "gatekeeper": inc.gatekeeper_json,
        "created_at": inc.created_at.isoformat() if inc.created_at else None,
        "updated_at": inc.updated_at.isoformat() if inc.updated_at else None,
    }


@app.get("/health")
def health(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "backend",
        "data_source": settings.data_source,
        "global_kill_switch": is_kill_switch_enabled(db),
        "incidents_count": db.query(Incident).count(),
    }


@app.get("/metrics")
def metrics() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.websocket("/ws/incidents")
async def websocket_incidents(websocket: WebSocket) -> None:
    await ws_manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)


@app.post("/api/deployments")
async def record_deployment(payload: DeploymentCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    ts = payload.timestamp or datetime.now(UTC)
    dep = Deployment(
        commit_sha=payload.commit_sha,
        timestamp=ts,
        service=payload.service,
        author=payload.author,
        version=payload.version,
    )
    db.add(dep)
    db.commit()
    db.refresh(dep)

    # Best-effort Grafana annotation for deployments (lgtm mode only)
    if settings.data_source != "local":
        try:
            async with httpx.AsyncClient() as client:
                await client.post(
                    f"{settings.grafana_url.rstrip('/')}/api/annotations",
                    auth=(settings.grafana_user, settings.grafana_password),
                    json={
                        "time": int(ts.timestamp() * 1000),
                        "tags": ["deployment", payload.service],
                        "text": f"Deploy {payload.service} commit={payload.commit_sha} by {payload.author}",
                    },
                    timeout=1.5,
                )
        except httpx.HTTPError:
            pass

    await ws_manager.broadcast(
        {
            "type": "deployment",
            "data": {
                "id": dep.id,
                "commit_sha": dep.commit_sha,
                "service": dep.service,
                "author": dep.author,
                "timestamp": dep.timestamp.isoformat(),
            },
        }
    )
    return {"id": dep.id, "commit_sha": dep.commit_sha, "service": dep.service, "timestamp": dep.timestamp.isoformat()}


@app.get("/api/deployments")
def list_deployments(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.query(Deployment).order_by(desc(Deployment.timestamp)).limit(50).all()
    return [
        {
            "id": d.id,
            "commit_sha": d.commit_sha,
            "service": d.service,
            "author": d.author,
            "version": d.version,
            "timestamp": d.timestamp.isoformat(),
        }
        for d in rows
    ]


@app.post("/api/telemetry")
async def ingest_telemetry(payload: TelemetryIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    pt = TelemetryPoint(
        timestamp=payload.timestamp,
        anomaly_score=payload.anomaly_score,
        drift_detected=payload.drift_detected,
        is_anomaly=payload.is_anomaly,
        features_json=payload.features,
    )
    db.add(pt)
    db.commit()
    await ws_manager.broadcast({"type": "telemetry", "data": payload.model_dump()})
    return {"ok": True}


@app.get("/api/telemetry")
def get_telemetry(limit: int = 80, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.query(TelemetryPoint).order_by(desc(TelemetryPoint.id)).limit(limit).all()
    rows.reverse()
    return [
        {
            "timestamp": r.timestamp,
            "anomaly_score": r.anomaly_score,
            "drift_detected": r.drift_detected,
            "is_anomaly": r.is_anomaly,
            "features": r.features_json,
        }
        for r in rows
    ]


@app.post("/api/baseline-events")
async def create_baseline_event(payload: BaselineEventCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    ev = BaselineEvent(
        signals_json=payload.signals,
        features_json=payload.features,
        message=payload.message,
    )
    db.add(ev)
    db.commit()
    db.refresh(ev)
    data = {
        "id": ev.id,
        "signals": ev.signals_json,
        "features": ev.features_json,
        "message": ev.message,
        "created_at": ev.created_at.isoformat(),
    }
    await ws_manager.broadcast({"type": "baseline_adapted", "data": data})
    return data


@app.get("/api/baseline-events")
def list_baseline_events(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.query(BaselineEvent).order_by(desc(BaselineEvent.created_at)).limit(50).all()
    return [
        {
            "id": e.id,
            "signals": e.signals_json,
            "features": e.features_json,
            "message": e.message,
            "created_at": e.created_at.isoformat(),
        }
        for e in rows
    ]


@app.post("/api/incidents")
async def create_incident(payload: IncidentCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    INCIDENTS_COUNTER.inc()
    evidence, dep_graph, root_cause_service, recent_deploy = await evidence_gatherer.gather(
        db=db,
        service=payload.service,
        incident_type=payload.incident_type,
        features=payload.features,
        novel_templates=payload.novel_templates,
    )
    recent_deploy_flag = bool(recent_deploy and recent_deploy.get("is_recent"))
    recent_sha = recent_deploy.get("commit_sha") if recent_deploy else None

    # Adaptive RAG retrieval
    rag_query = f"{payload.service} {payload.incident_type} {payload.summary} {' '.join(payload.novel_templates)}"
    rag_matches = [d.to_dict() for d in rag_engine.retrieve(db, rag_query, service=payload.service, top_k=4)]
    top_rag = rag_matches[0] if rag_matches else None

    # Contextual Thompson-Sampling Bandit
    context_bucket, ranked_objs = bandit.rank_actions(
        db=db,
        incident_type=payload.incident_type,
        root_cause_service=root_cause_service,
        features=payload.features,
        recent_deploy=recent_deploy_flag,
    )
    ranked_fixes = [r.to_dict() for r in ranked_objs]

    # Jev Gatekeeper confidence & trust enrichment
    top_action = ranked_fixes[0]["action"] if ranked_fixes else "restart_container"
    trust_row = get_or_create_trust(db, top_action)
    gk_decision = gatekeeper.score(
        incident={
            "service": payload.service,
            "incident_type": payload.incident_type,
            "evidence": evidence,
            "auto_trust": trust_row.trust_score,
        },
        runbook=top_rag,
    )

    for item in ranked_fixes:
        item_trust = get_or_create_trust(db, item["action"]).trust_score
        item["gatekeeper_trust"] = item_trust
        item["risk_level"] = get_action_risk_level(item["action"])

    # GenAI RCA & structured whitelisted commands
    rca_output = genai_engine.generate(
        incident={
            "service": payload.service,
            "incident_type": payload.incident_type,
            "severity": payload.severity,
            "anomaly_score": payload.anomaly_score,
            "root_cause_service": root_cause_service,
            "summary": payload.summary,
        },
        evidence=evidence,
        rag_docs=rag_matches,
        ranked_actions=ranked_fixes,
        gatekeeper_confidence=gk_decision.confidence,
    )

    prio = compute_priority_score(
        severity=payload.severity,
        anomaly_score=payload.anomaly_score,
        dependency_graph=dep_graph,
        root_cause_service=root_cause_service,
        features=payload.features,
        recent_deploy=recent_deploy_flag,
    )

    status = "needs_human_review" if gk_decision.route == "needs_human_review" else "open"
    inc = Incident(
        service=payload.service,
        incident_type=payload.incident_type,
        severity=payload.severity,
        status=status,
        anomaly_score=payload.anomaly_score,
        cluster_id=payload.cluster_id,
        summary=payload.summary,
        root_cause_service=root_cause_service,
        recent_deploy_sha=recent_sha,
        priority_score=prio["priority_score"],
        priority_breakdown_json=prio,
        features_json=payload.features,
        evidence_json={**evidence, "rag_matches": rag_matches},
        dependency_graph_json=dep_graph,
        rca_json=rca_output.model_dump(),
        ranked_fixes_json=ranked_fixes,
        gatekeeper_json=gk_decision.to_dict(),
    )
    db.add(inc)
    db.commit()
    db.refresh(inc)

    # Record multi-agent activity trail (Monitor -> Investigator -> Diagnoser)
    db.add_all(
        [
            AuditLog(
                incident_id=inc.id,
                action="detect_anomaly",
                agent_role="Monitor",
                actor="ml-worker",
                status="detected",
                details_json={"incident_type": payload.incident_type, "anomaly_score": payload.anomaly_score},
            ),
            AuditLog(
                incident_id=inc.id,
                action="gather_evidence_and_correlate",
                agent_role="Investigator",
                actor="evidence-gatherer",
                status="correlated",
                details_json={
                    "root_cause_service": root_cause_service,
                    "recent_deploy_sha": recent_sha,
                    "priority_score": prio["priority_score"],
                },
            ),
            AuditLog(
                incident_id=inc.id,
                action="diagnose_and_rank",
                agent_role="Diagnoser",
                actor=rca_output.model_used,
                status=gk_decision.route,
                details_json={
                    "rca_source": rca_output.rca_source,
                    "top_action": top_action,
                    "gatekeeper_confidence": gk_decision.confidence,
                    "redaction_counts": rca_output.redaction_counts,
                },
            ),
        ]
    )
    db.commit()

    # Create initial proposed FixExecution for top action
    proposed_cmd = (
        rca_output.recommended_actions[0]
        if rca_output.recommended_actions
        else None
    )
    fix = FixExecution(
        incident_id=inc.id,
        action=proposed_cmd.action if proposed_cmd else top_action,
        parameters_json=proposed_cmd.parameters if proposed_cmd else {"service": payload.service},
        context_bucket=context_bucket,
        rag_doc_id=top_rag["doc_id"] if top_rag else None,
        status="proposed",
    )
    db.add(fix)
    db.commit()
    db.refresh(fix)

    # Tiered autonomy: auto-execute ONLY low-risk actions when flag is ON and trust >= 0.70
    top_risk = get_action_risk_level(fix.action)
    if (
        is_tiered_autonomy_enabled(db)
        and top_risk == "low"
        and gk_decision.route == "auto_suggest"
        and trust_row.trust_score >= 0.70
        and not is_kill_switch_enabled(db)
    ):
        try:
            await runner.execute(db, inc.id, fix, actor="auto_tiered_autonomy")
            inc.status = "verifying"
            db.commit()
            db.refresh(inc)
            task = asyncio.create_task(verifier.monitor_and_adapt(SessionLocal, inc.id, fix.id))
            _background_tasks.add(task)
            task.add_done_callback(_background_tasks.discard)
        except RunnerBlockedError:
            pass

    serialized = _serialize_incident(inc)
    await ws_manager.broadcast({"type": "incident_created", "data": serialized})
    return serialized


@app.get("/api/incidents")
def list_incidents(status: str | None = None, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    q = db.query(Incident)
    if status:
        q = q.filter(Incident.status == status)
    rows = q.order_by(desc(Incident.priority_score), desc(Incident.created_at)).limit(100).all()
    return [_serialize_incident(r) for r in rows]


@app.get("/api/incidents/{incident_id}")
def get_incident(incident_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    inc = db.get(Incident, incident_id)
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")
    fixes = db.query(FixExecution).filter(FixExecution.incident_id == incident_id).all()
    data = _serialize_incident(inc)
    data["fixes"] = [
        {
            "id": f.id,
            "action": f.action,
            "parameters": f.parameters_json,
            "status": f.status,
            "dry_run": f.dry_run,
            "executor": f.executor,
            "output": f.output,
            "approved_by": f.approved_by,
            "rejection_reason": f.rejection_reason,
            "executed_at": f.executed_at.isoformat() if f.executed_at else None,
        }
        for f in fixes
    ]
    return data


@app.post("/api/incidents/{incident_id}/approve")
async def approve_incident_fix(
    incident_id: int,
    req: ApproveFixRequest,
    verify_async: bool = True,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    inc = db.get(Incident, incident_id)
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")

    ranked = inc.ranked_fixes_json or []
    default_action = ranked[0]["action"] if ranked else "restart_container"
    chosen_action = req.action or default_action

    # High-risk actions ALWAYS require explicit approval with typed confirmation
    if get_action_risk_level(chosen_action) == "high":
        expected = chosen_action
        if (req.confirmation or "").strip() not in {expected, "CONFIRM"}:
            raise HTTPException(
                status_code=400,
                detail=f"High-risk action '{chosen_action}' requires typed confirmation matching '{expected}'.",
            )

    context_bucket = ranked[0]["context_bucket"] if ranked else f"{inc.incident_type}|{inc.service}|normal|deploy_no"
    rag_matches = (inc.evidence_json or {}).get("rag_matches", [])
    top_doc_id = rag_matches[0]["doc_id"] if rag_matches else None

    params = sanitize_parameters(
        chosen_action,
        req.parameters,
        inc.service,
        inc.recent_deploy_sha or "previous-stable",
    )

    fix = (
        db.query(FixExecution)
        .filter(FixExecution.incident_id == incident_id, FixExecution.status == "proposed")
        .order_by(desc(FixExecution.id))
        .first()
    )
    if fix is None:
        fix = FixExecution(
            incident_id=incident_id,
            action=chosen_action,
            parameters_json=params,
            context_bucket=context_bucket,
            rag_doc_id=top_doc_id,
            status="approved",
        )
        db.add(fix)
        db.commit()
        db.refresh(fix)
    else:
        fix.action = chosen_action
        fix.parameters_json = params
        fix.status = "approved"
        db.commit()

    inc.status = "executing"
    db.commit()

    try:
        exec_res = await runner.execute(db, incident_id, fix, actor=req.approved_by)
    except RunnerBlockedError as exc:
        inc.status = "needs_human_review"
        db.commit()
        raise HTTPException(status_code=423, detail=str(exc)) from exc

    inc.status = "verifying"
    db.commit()
    db.refresh(inc)

    if verify_async:
        task = asyncio.create_task(
            verifier.monitor_and_adapt(SessionLocal, incident_id, fix.id)
        )
        _background_tasks.add(task)
        task.add_done_callback(_background_tasks.discard)

    payload = {
        "incident": _serialize_incident(inc),
        "fix_id": fix.id,
        "execution": {
            "success": exec_res.success,
            "executor": exec_res.executor,
            "dry_run": exec_res.dry_run,
            "output": exec_res.output,
        },
    }
    await ws_manager.broadcast({"type": "incident_updated", "data": payload["incident"]})
    return payload


@app.post("/api/incidents/{incident_id}/reject")
async def reject_incident_fix(
    incident_id: int, req: RejectFixRequest, db: Session = Depends(get_db)
) -> dict[str, Any]:
    inc = db.get(Incident, incident_id)
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")

    ranked = inc.ranked_fixes_json or []
    chosen_action = req.action or (ranked[0]["action"] if ranked else "restart_container")
    context_bucket = ranked[0]["context_bucket"] if ranked else f"{inc.incident_type}|{inc.service}|normal|deploy_no"
    rag_matches = (inc.evidence_json or {}).get("rag_matches", [])
    top_doc_id = rag_matches[0]["doc_id"] if rag_matches else None

    # Immediate penalty signal to Bandit, RAG weight, and Jev Gatekeeper trust
    arm = bandit.update_reward(db, context_bucket, chosen_action, reward=-1.0, incident_id=incident_id)
    new_weight = rag_engine.update_document_weight(db, top_doc_id, success=False)
    new_trust = update_trust(db, chosen_action, outcome="rejected")

    fix = (
        db.query(FixExecution)
        .filter(FixExecution.incident_id == incident_id, FixExecution.status == "proposed")
        .order_by(desc(FixExecution.id))
        .first()
    )
    if fix:
        fix.status = "rejected"
        fix.rejection_reason = req.reason
        fix.approved_by = req.rejected_by

    inc.status = "rejected"
    db.add(
        AuditLog(
            incident_id=incident_id,
            fix_id=fix.id if fix else None,
            action=f"reject_{chosen_action}",
            agent_role="Remediator",
            actor=req.rejected_by,
            status="rejected",
            details_json={"reason": req.reason, "new_trust": new_trust, "new_rag_weight": new_weight},
        )
    )
    db.commit()
    db.refresh(inc)

    serialized = _serialize_incident(inc)
    await ws_manager.broadcast({"type": "incident_updated", "data": serialized})
    return {
        "incident": serialized,
        "penalty": {
            "action": chosen_action,
            "bandit_alpha": arm.alpha,
            "bandit_beta": arm.beta,
            "rag_weight": new_weight,
            "gatekeeper_trust": new_trust,
        },
    }


@app.get("/api/analytics/learning")
def learning_analytics(db: Session = Depends(get_db)) -> dict[str, Any]:
    arms = db.query(BanditArm).all()
    rewards = db.query(RewardEvent).order_by(RewardEvent.created_at).all()
    trusts = db.query(GatekeeperTrust).all()
    fixes = db.query(FixExecution).all()
    docs = db.query(RCADocument).order_by(desc(RCADocument.weight)).all()

    action_stats: dict[str, dict[str, Any]] = {}
    for f in fixes:
        st = action_stats.setdefault(f.action, {"action": f.action, "total": 0, "verified": 0, "failed": 0, "rejected": 0})
        st["total"] += 1
        if f.status == "verified":
            st["verified"] += 1
        elif f.status == "failed":
            st["failed"] += 1
        elif f.status == "rejected":
            st["rejected"] += 1

    cumulative = 0.0
    learning_curve = []
    for idx, r in enumerate(rewards, start=1):
        cumulative += r.reward
        learning_curve.append(
            {
                "step": idx,
                "incident_id": r.incident_id,
                "action": r.action,
                "reward": r.reward,
                "cumulative_reward": round(cumulative, 2),
                "timestamp": r.created_at.isoformat(),
            }
        )

    return {
        "bandit_arms": [
            {
                "context_bucket": a.context_bucket,
                "action": a.action,
                "alpha": a.alpha,
                "beta": a.beta,
                "pulls": a.pulls,
                "mean_reward": round(a.alpha / (a.alpha + a.beta), 4),
            }
            for a in arms
        ],
        "learning_curve": learning_curve,
        "fix_success_rates": list(action_stats.values()),
        "trust_scores": [
            {
                "fix_type": t.fix_type,
                "trust_score": t.trust_score,
                "successes": t.successes,
                "failures": t.failures,
                "rejections": t.rejections,
            }
            for t in trusts
        ],
        "rag_documents": [
            {
                "id": d.id,
                "title": d.title,
                "source": d.source,
                "weight": d.weight,
                "success_count": d.success_count,
                "failure_count": d.failure_count,
            }
            for d in docs
        ],
    }


@app.get("/api/runbooks")
def list_runbooks(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.query(Runbook).all()
    return [
        {
            "id": r.id,
            "name": r.name,
            "service": r.service,
            "incident_type": r.incident_type,
            "description": r.description,
            "recommended_action": r.recommended_action,
            "parameters": r.parameters_json,
            "doc_id": r.doc_id,
        }
        for r in rows
    ]


@app.post("/api/runbooks")
def create_runbook(req: RunbookCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    doc = rag_engine.add_document(
        db,
        title=req.name,
        content=req.description,
        service=req.service,
        incident_type=req.incident_type,
        recommended_action=req.recommended_action,
        source="runbook",
    )
    rb = Runbook(
        name=req.name,
        service=req.service,
        incident_type=req.incident_type,
        description=req.description,
        recommended_action=req.recommended_action,
        parameters_json=req.parameters,
        doc_id=doc.id,
    )
    db.add(rb)
    db.commit()
    db.refresh(rb)
    return {"id": rb.id, "name": rb.name, "doc_id": doc.id}


@app.get("/api/audit-logs")
def list_audit_logs(agent: str | None = None, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    q = db.query(AuditLog)
    if agent:
        q = q.filter(AuditLog.agent_role == agent)
    rows = q.order_by(desc(AuditLog.created_at), desc(AuditLog.id)).limit(150).all()
    return [
        {
            "id": a.id,
            "incident_id": a.incident_id,
            "fix_id": a.fix_id,
            "action": a.action,
            "agent_role": a.agent_role or "System",
            "actor": a.actor,
            "status": a.status,
            "details": a.details_json,
            "created_at": a.created_at.isoformat(),
        }
        for a in rows
    ]


@app.get("/api/incidents/{incident_id}/timeline")
def get_incident_timeline(incident_id: int, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    inc = db.get(Incident, incident_id)
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")
    fixes = db.query(FixExecution).filter(FixExecution.incident_id == incident_id).all()
    audits = db.query(AuditLog).filter(AuditLog.incident_id == incident_id).all()
    rewards = db.query(RewardEvent).filter(RewardEvent.incident_id == incident_id).all()
    return build_incident_timeline(inc, fixes, audits, rewards)


@app.get("/api/incidents/{incident_id}/report")
def download_incident_report(
    incident_id: int, format: str = "md", db: Session = Depends(get_db)
) -> Response:
    inc = db.get(Incident, incident_id)
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")
    fixes = db.query(FixExecution).filter(FixExecution.incident_id == incident_id).all()
    audits = db.query(AuditLog).filter(AuditLog.incident_id == incident_id).all()
    rewards = db.query(RewardEvent).filter(RewardEvent.incident_id == incident_id).all()
    timeline = build_incident_timeline(inc, fixes, audits, rewards)
    md = render_markdown_report(inc, timeline, fixes)
    if format.lower() == "pdf":
        pdf_bytes = render_pdf_report(md)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="incident-{incident_id}-report.pdf"'},
        )
    return Response(
        content=md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="incident-{incident_id}-report.md"'},
    )


@app.get("/api/analytics/cost")
def get_cost_analysis(db: Session = Depends(get_db)) -> dict[str, Any]:
    return analyze_cost_and_rightsizing(db)


@app.get("/api/settings/kill-switch")
def get_kill_switch_state(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"enabled": is_kill_switch_enabled(db)}


@app.post("/api/settings/kill-switch")
async def toggle_kill_switch(req: KillSwitchUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    state = set_kill_switch(db, req.enabled, actor=req.actor)
    KILL_SWITCH_GAUGE.set(1.0 if state else 0.0)
    await ws_manager.broadcast({"type": "kill_switch", "data": {"enabled": state}})
    return {"enabled": state}


@app.post("/api/fixes/{fix_id}/undo")
async def undo_fix(fix_id: int, actor: str = "operator", db: Session = Depends(get_db)) -> dict[str, Any]:
    fix = db.get(FixExecution, fix_id)
    if not fix:
        raise HTTPException(status_code=404, detail="Fix not found")
    try:
        res = await runner.undo(db, fix, actor=actor)
    except RunnerBlockedError as exc:
        raise HTTPException(status_code=423, detail=str(exc)) from exc
    inc = db.get(Incident, fix.incident_id)
    if inc:
        inc.status = "needs_human_review"
        db.commit()
        db.refresh(inc)
        await ws_manager.broadcast({"type": "incident_updated", "data": _serialize_incident(inc)})
    return {"fix_id": fix.id, "status": fix.status, "output": res.output}


@app.post("/api/incidents/{incident_id}/undo")
async def undo_latest_incident_fix(
    incident_id: int, actor: str = "operator", db: Session = Depends(get_db)
) -> dict[str, Any]:
    fix = (
        db.query(FixExecution)
        .filter(FixExecution.incident_id == incident_id, FixExecution.status.in_(["executed", "verified", "failed"]))
        .order_by(desc(FixExecution.id))
        .first()
    )
    if not fix:
        raise HTTPException(status_code=404, detail="No executed fix found to undo for this incident")
    return await undo_fix(fix.id, actor=actor, db=db)


@app.get("/api/observability/logs")
async def observability_logs(q: str = "", level: str = "", limit: int = 100) -> list[dict[str, Any]]:
    async with httpx.AsyncClient() as client:
        return await get_data_source().search_logs(client, query=q, level=level, limit=min(300, max(1, limit)))


@app.get("/api/observability/markers")
def observability_markers(db: Session = Depends(get_db)) -> dict[str, Any]:
    deps = db.query(Deployment).order_by(desc(Deployment.timestamp)).limit(25).all()
    rec_incs = (
        db.query(Incident)
        .filter(Incident.status == "recovered")
        .order_by(desc(Incident.updated_at))
        .limit(25)
        .all()
    )
    drifts = db.query(BaselineEvent).order_by(desc(BaselineEvent.created_at)).limit(25).all()
    return {
        "deployments": [
            {
                "id": d.id,
                "ts_epoch": (d.timestamp if d.timestamp.tzinfo else d.timestamp.replace(tzinfo=UTC)).timestamp(),
                "label": f"Deploy {d.commit_sha}",
                "service": d.service,
            }
            for d in deps
        ],
        "recoveries": [
            {
                "id": i.id,
                "ts_epoch": (
                    i.updated_at if i.updated_at.tzinfo else i.updated_at.replace(tzinfo=UTC)
                ).timestamp()
                if i.updated_at
                else 0.0,
                "label": f"Recovered #{i.id}",
                "service": i.service,
            }
            for i in rec_incs
        ],
        "drifts": [
            {
                "id": e.id,
                "ts_epoch": (e.created_at if e.created_at.tzinfo else e.created_at.replace(tzinfo=UTC)).timestamp(),
                "label": f"Drift ({', '.join(e.signals_json)})",
            }
            for e in drifts
        ],
    }


@app.get("/api/settings/tiered-autonomy")
def get_tiered_autonomy_state(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"enabled": is_tiered_autonomy_enabled(db), "low_risk_trust_threshold": 0.70}


@app.post("/api/settings/tiered-autonomy")
async def toggle_tiered_autonomy(req: TieredAutonomyUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    state = set_tiered_autonomy(db, req.enabled, actor=req.actor)
    await ws_manager.broadcast({"type": "tiered_autonomy", "data": {"enabled": state}})
    return {"enabled": state, "low_risk_trust_threshold": 0.70}


@app.get("/api/evaluation/latest")
def get_latest_evaluation() -> dict[str, Any]:
    candidates = [
        Path.cwd() / "evaluation_results.json",
        Path(__file__).resolve().parents[2] / "evaluation_results.json",
    ]
    for path in candidates:
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise HTTPException(status_code=500, detail=f"Failed reading evaluation file: {exc}") from exc
    return {"available": False, "message": "No evaluation_results.json found. Run: python scripts/evaluate.py"}
