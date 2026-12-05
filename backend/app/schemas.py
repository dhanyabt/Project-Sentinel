"""Pydantic schemas for backend API requests and responses."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class DeploymentCreate(BaseModel):
    commit_sha: str
    timestamp: datetime | None = None
    service: str = "demo-app"
    author: str = "ci-bot"
    version: str = "latest"


class IncidentCreate(BaseModel):
    service: str = "demo-app"
    incident_type: str
    severity: str = "high"
    anomaly_score: float = Field(ge=0.0, le=1.0)
    cluster_id: int | None = None
    summary: str
    features: dict[str, Any] = Field(default_factory=dict)
    novel_templates: list[str] = Field(default_factory=list)
    rare_templates: list[str] = Field(default_factory=list)


class BaselineEventCreate(BaseModel):
    signals: list[str] = Field(default_factory=list)
    features: dict[str, Any] = Field(default_factory=dict)
    message: str


class TelemetryIn(BaseModel):
    timestamp: float
    anomaly_score: float
    drift_detected: bool = False
    is_anomaly: bool = False
    features: dict[str, Any] = Field(default_factory=dict)


class ApproveFixRequest(BaseModel):
    action: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    approved_by: str = "operator"
    confirmation: str | None = None


class RejectFixRequest(BaseModel):
    action: str | None = None
    reason: str = "Operator rejected suggested remediation"
    rejected_by: str = "operator"


class RunbookCreate(BaseModel):
    name: str
    service: str = "demo-app"
    incident_type: str
    description: str
    recommended_action: str
    parameters: dict[str, Any] = Field(default_factory=dict)


class KillSwitchUpdate(BaseModel):
    enabled: bool
    actor: str = "operator"


class TieredAutonomyUpdate(BaseModel):
    enabled: bool
    actor: str = "operator"
