"""Incident prioritization scoring using severity, anomaly score, graph criticality, user impact, and deploy flag."""

from __future__ import annotations

from typing import Any


def compute_priority_score(
    severity: str,
    anomaly_score: float,
    dependency_graph: dict[str, Any],
    root_cause_service: str,
    features: dict[str, Any],
    recent_deploy: bool,
) -> dict[str, Any]:
    """Compute a 0-100 incident priority score and explicit factor breakdown."""
    sev_map = {"critical": 30.0, "high": 22.0, "warning": 14.0, "medium": 15.0, "low": 8.0}
    sev_pts = sev_map.get(severity.lower(), 15.0)

    anom_pts = round(max(0.0, min(1.0, float(anomaly_score))) * 25.0, 2)

    # Service criticality from NetworkX span dependency graph degree (how central the failing node is)
    nodes = dependency_graph.get("nodes", [])
    edges = dependency_graph.get("edges", [])
    degree = sum(
        1 for e in edges if e.get("source") == root_cause_service or e.get("target") == root_cause_service
    )
    total_nodes = max(1, len(nodes))
    criticality_ratio = min(1.0, (degree + 1) / max(2, total_nodes))
    criticality_pts = round(criticality_ratio * 20.0, 2)

    # User impact: error_rate * traffic volume factor (plus latency impact when errors are low)
    err = max(0.0, min(1.0, float(features.get("error_rate", 0.0))))
    rps = max(0.0, float(features.get("request_rate", 10.0)))
    lat = max(0.0, float(features.get("latency", 0.0)))
    traffic_factor = min(1.0, max(0.25, rps / 50.0))
    impact_signal = max(err * traffic_factor, min(1.0, lat / 2.0) * 0.5 * traffic_factor)
    user_impact_pts = round(min(15.0, impact_signal * 15.0), 2)

    deploy_pts = 10.0 if recent_deploy else 0.0

    total = round(min(100.0, sev_pts + anom_pts + criticality_pts + user_impact_pts + deploy_pts), 1)
    if total >= 80.0:
        tier = "P1"
    elif total >= 60.0:
        tier = "P2"
    elif total >= 38.0:
        tier = "P3"
    else:
        tier = "P4"

    return {
        "priority_score": total,
        "priority_tier": tier,
        "breakdown": {
            "severity": sev_pts,
            "anomaly_score": anom_pts,
            "service_criticality": criticality_pts,
            "user_impact": user_impact_pts,
            "recent_deploy": deploy_pts,
        },
    }
