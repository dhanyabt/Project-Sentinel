"""Tests for demo-app endpoints and fault injection."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"] = ""

DEMO_APP_DIR = str(Path(__file__).resolve().parents[1])
if DEMO_APP_DIR not in sys.path:
    sys.path.insert(0, DEMO_APP_DIR)
for mod_name in list(sys.modules):
    if mod_name == "app" or mod_name.startswith("app."):
        del sys.modules[mod_name]

from app.main import app, fault_state  # noqa: E402


def test_shop_happy_path_and_metrics(monkeypatch) -> None:
    monkeypatch.setenv("DATA_SOURCE", "lgtm")
    fault_state.reset()
    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        products = client.get("/products")
        assert products.status_code == 200
        assert products.json()["count"] >= 4

        cart = client.post("/cart", json={"user_id": "u1", "product_id": 1, "quantity": 2})
        assert cart.status_code == 200
        assert len(cart.json()["cart"]) == 1

        checkout = client.post("/checkout", params={"user_id": "u1"})
        assert checkout.status_code == 200
        assert checkout.json()["status"] == "confirmed"

        metrics = client.get("/metrics")
        assert metrics.status_code == 200
        assert "demo_app_http_requests_total" in metrics.text


def test_fault_injection_and_reset() -> None:
    fault_state.reset()
    with TestClient(app) as client:
        r_500 = client.post("/fault/error-500")
        assert r_500.status_code == 200
        assert client.get("/health").status_code == 500
        assert client.post("/checkout").status_code == 500

        r_reset = client.post("/fault/reset")
        assert r_reset.status_code == 200
        assert client.get("/health").status_code == 200

        r_deploy = client.post("/fault/bad-deploy", json={"commit_sha": "abc1234"})
        assert r_deploy.status_code == 200
        assert client.get("/products").status_code == 500

        r_mem = client.post("/fault/memory", json={"megabytes": 4})
        assert r_mem.status_code == 200
        assert r_mem.json()["state"]["memory_leak_mb"] == 4

        client.post("/fault/reset", json={"pool_size": 40})
        status = client.get("/fault/status").json()
        assert status["bad_deploy"] is False
        assert status["memory_leak_mb"] == 0
        assert status["db_pool_size"] == 40


def test_local_mode_json_metrics_traces_and_undo(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DATA_SOURCE", "local")
    monkeypatch.setenv("LOCAL_TRACES_DB", str(tmp_path / "traces.db"))
    from app.otel import local_trace_store

    local_trace_store.db_path = str(tmp_path / "traces.db")
    local_trace_store._initialized = False
    fault_state.reset()

    with TestClient(app) as client:
        client.post("/fault/error-500")
        m_json = client.get("/metrics").json()
        assert m_json["service"] == "demo-app"
        assert m_json["error_rate"] >= 0.5

        res = client.post("/control/restart")
        assert res.status_code == 200
        prev_snap = res.json()["previous_state"]
        assert client.get("/health").status_code == 200

        # Undo restores previous fault state
        undo = client.post("/control/restore", json={"snapshot": prev_snap})
        assert undo.status_code == 200
        assert undo.json()["state"]["error_500"] is True
        fault_state.reset()
