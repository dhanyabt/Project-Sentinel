"""Unit tests for ml-worker: ADWIN drift adaptation, Drain3 templates, DBSCAN storm clustering, state persistence."""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ml_worker.config import MLWorkerConfig
from ml_worker.detector import AdaptiveDetector
from ml_worker.state_store import StateStore


def test_adwin_drift_adapts_without_false_incident(tmp_path: Path) -> None:
    cfg = MLWorkerConfig(
        state_dir=str(tmp_path),
        warmup_ticks=5,
        hysteresis_count=2,
        anomaly_high_threshold=0.72,
    )
    det = AdaptiveDetector(cfg)

    # Normal baseline traffic ~10 req/s
    for i in range(40):
        res = det.process_tick(
            {"request_rate": 10.0 + (i % 2) * 0.5, "latency": 0.05, "error_rate": 0.0, "cpu": 12.0, "memory": 80.0},
            now_ts=1000.0 + i * 15,
        )
        assert not res.incident_emitted

    # Step change in healthy traffic volume (10 -> 120 req/s) should trigger ADWIN drift without incident
    drift_seen = False
    incidents_during_drift = 0
    for i in range(60):
        res = det.process_tick(
            {"request_rate": 120.0 + (i % 3), "latency": 0.06, "error_rate": 0.0, "cpu": 25.0, "memory": 90.0},
            now_ts=2000.0 + i * 15,
        )
        if res.drift_detected:
            drift_seen = True
        if res.incident_emitted:
            incidents_during_drift += 1

    assert drift_seen, "Expected ADWIN to detect healthy traffic volume shift"
    assert incidents_during_drift == 0


def test_drain3_and_dbscan_storm_clustering(tmp_path: Path) -> None:
    cfg = MLWorkerConfig(state_dir=str(tmp_path), warmup_ticks=3, hysteresis_count=2)
    det = AdaptiveDetector(cfg)

    for i in range(5):
        det.process_tick(
            {"request_rate": 10.0, "latency": 0.04, "error_rate": 0.0, "cpu": 10.0, "memory": 70.0},
            log_lines=['{"level":"INFO","message":"Checkout succeeded for user_id=u1"}'],
            now_ts=100.0 + i * 15,
        )

    emitted_count = 0
    novel_seen = []
    base_ts = 200.0
    for i in range(5):
        res = det.process_tick(
            {"request_rate": 15.0, "latency": 1.6, "error_rate": 0.65, "cpu": 20.0, "memory": 90.0},
            log_lines=[
                '{"level":"ERROR","message":"ERROR Checkout failed: upstream payment-gateway returned HTTP 500"}'
            ],
            now_ts=base_ts + i * 5,
        )
        novel_seen.extend(res.novel_templates)
        if res.incident_emitted:
            emitted_count += 1

    assert len(novel_seen) >= 1, "Drain3 should flag the newly seen error template"
    assert emitted_count == 1, "DBSCAN storm clustering + cooldown should collapse burst into ONE incident"


def test_state_persistence_roundtrip(tmp_path: Path) -> None:
    cfg = MLWorkerConfig(state_dir=str(tmp_path))
    det = AdaptiveDetector(cfg)
    for i in range(6):
        det.process_tick(
            {"request_rate": 20.0, "latency": 0.05, "error_rate": 0.0, "cpu": 15.0, "memory": 85.0},
            now_ts=time.time() + i,
        )

    store = StateStore(str(tmp_path))
    store.save(det.export_state())

    det2 = AdaptiveDetector(cfg)
    loaded = store.load()
    assert loaded is not None
    det2.load_state(loaded)
    assert det2.ticks_seen == 6


def test_local_source_reads_jsonl_logs(tmp_path: Path) -> None:
    import asyncio
    import json

    import httpx
    from ml_worker.data_source import LocalSource

    log_file = tmp_path / "demo-app.jsonl"
    log_file.write_text(
        json.dumps({"ts_epoch": time.time(), "level": "ERROR", "message": "HTTP 500"}) + "\n",
        encoding="utf-8",
    )
    src = LocalSource("http://localhost:8001", str(log_file))

    async def _run():
        async with httpx.AsyncClient() as client:
            return await src.fetch_logs(client, lookback_seconds=60)

    lines = asyncio.run(_run())
    assert len(lines) == 1
    assert "HTTP 500" in lines[0]


def test_predictive_memory_leak_warning(tmp_path: Path) -> None:
    cfg = MLWorkerConfig(state_dir=str(tmp_path), warmup_ticks=3, hysteresis_count=2)
    det = AdaptiveDetector(cfg)

    for i in range(4):
        det.process_tick(
            {"request_rate": 12.0, "latency": 0.04, "error_rate": 0.0, "cpu": 15.0, "memory": 120.0},
            now_ts=100.0 + i * 15,
        )

    # Gradual memory leak (160 -> 300 MB over 6 ticks, still below 450 MB breach threshold)
    warn_res = None
    for i in range(6):
        res = det.process_tick(
            {
                "request_rate": 12.0,
                "latency": 0.04,
                "error_rate": 0.0,
                "cpu": 16.0,
                "memory": 160.0 + i * 28.0,
            },
            now_ts=200.0 + i * 15,
        )
        if res.predictive_warning:
            warn_res = res
            break

    assert warn_res is not None
    assert warn_res.predictive_signal == "memory"
    assert warn_res.eta_seconds is not None and 0 < warn_res.eta_seconds <= 600
    assert warn_res.slope_per_min is not None and warn_res.slope_per_min > 10.0
