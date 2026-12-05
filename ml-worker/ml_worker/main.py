"""ML Worker entrypoint: 15s polling loop + Prometheus /metrics & /health server."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Any

import httpx
import uvicorn
from fastapi import FastAPI, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, generate_latest

from ml_worker.config import MLWorkerConfig
from ml_worker.data_source import get_data_source
from ml_worker.detector import AdaptiveDetector
from ml_worker.prom_loki import post_grafana_annotation
from ml_worker.state_store import StateStore

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("ml-worker")

ANOMALY_SCORE_GAUGE = Gauge("sentra_anomaly_score", "Current streaming anomaly score (0-1)")
DRIFT_DETECTED_GAUGE = Gauge("sentra_drift_detected", "1 if ADWIN drift detected on last tick")
NOVEL_TEMPLATES_COUNTER = Counter("sentra_log_novel_templates_total", "Novel Drain3 templates seen")
INCIDENTS_EMITTED_COUNTER = Counter("sentra_incidents_emitted_total", "Incidents posted to backend")

config = MLWorkerConfig()
detector = AdaptiveDetector(config)
state_store = StateStore(config.state_dir, config.database_url)
data_source = get_data_source(config)
last_status: dict[str, Any] = {"ticks": 0, "last_score": 0.0, "in_anomaly": False, "data_source": config.data_source}


async def run_detection_loop() -> None:
    saved = state_store.load()
    if saved:
        detector.load_state(saved)
        logger.info("Restored ML detector state (ticks_seen=%d)", detector.ticks_seen)

    async with httpx.AsyncClient() as client:
        while True:
            try:
                metrics = await data_source.fetch_metrics(client)
                logs = await data_source.fetch_logs(
                    client, lookback_seconds=max(20, config.poll_interval_seconds + 5)
                )
                result = detector.process_tick(metrics, logs)

                ANOMALY_SCORE_GAUGE.set(result.anomaly_score)
                DRIFT_DETECTED_GAUGE.set(1.0 if result.drift_detected else 0.0)
                if result.novel_templates:
                    NOVEL_TEMPLATES_COUNTER.inc(len(result.novel_templates))

                last_status.update(
                    {
                        "ticks": detector.ticks_seen,
                        "last_score": result.anomaly_score,
                        "in_anomaly": result.is_anomaly,
                        "drift_detected": result.drift_detected,
                        "features": result.features,
                    }
                )

                # Always stream telemetry sample to backend for live dashboard chart
                try:
                    await client.post(
                        f"{config.backend_url.rstrip('/')}/api/telemetry",
                        json={
                            "timestamp": result.timestamp,
                            "anomaly_score": result.anomaly_score,
                            "drift_detected": result.drift_detected,
                            "is_anomaly": result.is_anomaly,
                            "features": result.features,
                        },
                        timeout=4.0,
                    )
                except httpx.HTTPError as exc:
                    logger.debug("Telemetry stream push skipped: %s", exc)

                if result.drift_detected:
                    event_payload = {
                        "signals": result.drift_signals,
                        "features": result.features,
                        "message": f"ADWIN concept drift detected on {', '.join(result.drift_signals)}; baseline adapted online.",
                    }
                    logger.info("Baseline adapted: %s", event_payload["message"])
                    try:
                        await client.post(
                            f"{config.backend_url.rstrip('/')}/api/baseline-events",
                            json=event_payload,
                            timeout=5.0,
                        )
                    except httpx.HTTPError as exc:
                        logger.warning("Failed posting baseline event: %s", exc)

                    if config.data_source != "local":
                        await post_grafana_annotation(
                            client,
                            config.grafana_url,
                            config.grafana_user,
                            config.grafana_password,
                            text=f"Baseline Adapted ({', '.join(result.drift_signals)})",
                            tags=["baseline_adapted", "drift"],
                        )

                if result.incident_emitted:
                    INCIDENTS_EMITTED_COUNTER.inc()
                    incident_payload = {
                        "service": "demo-app",
                        "incident_type": result.incident_type,
                        "severity": "critical" if result.anomaly_score >= 0.85 else "high",
                        "anomaly_score": result.anomaly_score,
                        "cluster_id": result.cluster_id,
                        "summary": (
                            f"Anomaly detected on demo-app ({result.incident_type}) "
                            f"score={result.anomaly_score:.2f}"
                        ),
                        "features": result.features,
                        "novel_templates": result.novel_templates,
                        "rare_templates": result.rare_templates,
                    }
                    logger.warning("Emitting incident to backend: %s", incident_payload["summary"])
                    try:
                        resp = await client.post(
                            f"{config.backend_url.rstrip('/')}/api/incidents",
                            json=incident_payload,
                            timeout=10.0,
                        )
                        resp.raise_for_status()
                    except httpx.HTTPError as exc:
                        logger.error("Failed posting incident to backend: %s", exc)
                elif result.predictive_warning and result.predictive_signal:
                    INCIDENTS_EMITTED_COUNTER.inc()
                    warn_payload = {
                        "service": "demo-app",
                        "incident_type": f"predictive_{result.predictive_signal}_warning",
                        "severity": "warning",
                        "anomaly_score": max(0.55, result.anomaly_score),
                        "cluster_id": None,
                        "summary": (
                            f"Early warning: {result.predictive_signal} trending at "
                            f"+{result.slope_per_min}/min; estimated breach in {result.eta_seconds}s"
                        ),
                        "features": {
                            **result.features,
                            "predictive": True,
                            "predictive_signal": result.predictive_signal,
                            "eta_seconds": result.eta_seconds,
                            "slope_per_min": result.slope_per_min,
                        },
                        "novel_templates": [],
                        "rare_templates": [],
                    }
                    logger.warning("Emitting predictive early-warning: %s", warn_payload["summary"])
                    try:
                        resp = await client.post(
                            f"{config.backend_url.rstrip('/')}/api/incidents",
                            json=warn_payload,
                            timeout=10.0,
                        )
                        resp.raise_for_status()
                    except httpx.HTTPError as exc:
                        logger.error("Failed posting predictive warning: %s", exc)

                if detector.ticks_seen % config.persist_every_n_ticks == 0:
                    state_store.save(detector.export_state())

            except Exception:
                logger.exception("Error in ML worker tick")

            await asyncio.sleep(config.poll_interval_seconds)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    task = asyncio.create_task(run_detection_loop())
    try:
        yield
    finally:
        task.cancel()
        state_store.save(detector.export_state())


app = FastAPI(title="Sentra ML Worker", version="1.0.0", lifespan=lifespan)


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", **last_status}


@app.get("/metrics")
async def metrics() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8002)
