"""SQLAlchemy ORM models for Sentra AI (Postgres+pgvector and SQLite compatible)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Incident(Base):
    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    service: Mapped[str] = mapped_column(String(120), index=True)
    incident_type: Mapped[str] = mapped_column(String(120), index=True)
    severity: Mapped[str] = mapped_column(String(32), default="high")
    status: Mapped[str] = mapped_column(String(48), default="open", index=True)
    anomaly_score: Mapped[float] = mapped_column(Float, default=0.0)
    cluster_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    summary: Mapped[str] = mapped_column(Text)
    root_cause_service: Mapped[str | None] = mapped_column(String(120), nullable=True)
    recent_deploy_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    priority_score: Mapped[float] = mapped_column(Float, default=50.0, index=True)
    priority_breakdown_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    features_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    evidence_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    dependency_graph_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    rca_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    ranked_fixes_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    gatekeeper_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class RCADocument(Base):
    __tablename__ = "rca_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(255))
    content: Mapped[str] = mapped_column(Text)
    service: Mapped[str] = mapped_column(String(120), default="demo-app")
    incident_type: Mapped[str] = mapped_column(String(120), default="general")
    source: Mapped[str] = mapped_column(String(32), default="runbook")
    recommended_action: Mapped[str] = mapped_column(String(64), default="restart_container")
    weight: Mapped[float] = mapped_column(Float, default=1.0)
    success_count: Mapped[int] = mapped_column(Integer, default=0)
    failure_count: Mapped[int] = mapped_column(Integer, default=0)
    embedding_json: Mapped[list[float]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Runbook(Base):
    __tablename__ = "runbooks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(160), unique=True)
    service: Mapped[str] = mapped_column(String(120), default="demo-app")
    incident_type: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text)
    recommended_action: Mapped[str] = mapped_column(String(64))
    parameters_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    doc_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class FixExecution(Base):
    __tablename__ = "fixes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    incident_id: Mapped[int] = mapped_column(Integer, index=True)
    action: Mapped[str] = mapped_column(String(64))
    parameters_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    context_bucket: Mapped[str] = mapped_column(String(180))
    rag_doc_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="proposed")
    dry_run: Mapped[bool] = mapped_column(Boolean, default=False)
    executor: Mapped[str] = mapped_column(String(64), default="docker")
    output: Mapped[str] = mapped_column(Text, default="")
    approved_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BanditArm(Base):
    __tablename__ = "bandit_arms"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    context_bucket: Mapped[str] = mapped_column(String(180), index=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    alpha: Mapped[float] = mapped_column(Float, default=1.0)
    beta: Mapped[float] = mapped_column(Float, default=1.0)
    pulls: Mapped[int] = mapped_column(Integer, default=0)
    total_reward: Mapped[float] = mapped_column(Float, default=0.0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class RewardEvent(Base):
    __tablename__ = "rewards"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    incident_id: Mapped[int] = mapped_column(Integer, index=True)
    context_bucket: Mapped[str] = mapped_column(String(180))
    action: Mapped[str] = mapped_column(String(64))
    reward: Mapped[float] = mapped_column(Float)
    alpha_after: Mapped[float] = mapped_column(Float)
    beta_after: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Deployment(Base):
    __tablename__ = "deployments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    commit_sha: Mapped[str] = mapped_column(String(64), index=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    service: Mapped[str] = mapped_column(String(120), index=True)
    author: Mapped[str] = mapped_column(String(120), default="ci-bot")
    version: Mapped[str] = mapped_column(String(64), default="latest")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GatekeeperTrust(Base):
    __tablename__ = "gatekeeper_trust"

    fix_type: Mapped[str] = mapped_column(String(64), primary_key=True)
    trust_score: Mapped[float] = mapped_column(Float, default=0.65)
    successes: Mapped[int] = mapped_column(Integer, default=0)
    failures: Mapped[int] = mapped_column(Integer, default=0)
    rejections: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class BaselineEvent(Base):
    __tablename__ = "baseline_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    signals_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    features_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    incident_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fix_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    action: Mapped[str] = mapped_column(String(64))
    agent_role: Mapped[str] = mapped_column(String(32), default="System", index=True)
    actor: Mapped[str] = mapped_column(String(120), default="system")
    status: Mapped[str] = mapped_column(String(32))
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TelemetryPoint(Base):
    __tablename__ = "telemetry_points"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    timestamp: Mapped[float] = mapped_column(Float, index=True)
    anomaly_score: Mapped[float] = mapped_column(Float)
    drift_detected: Mapped[bool] = mapped_column(Boolean, default=False)
    is_anomaly: Mapped[bool] = mapped_column(Boolean, default=False)
    features_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class SystemSetting(Base):
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(255))
