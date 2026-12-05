"""DataSource abstraction for ml-worker: LgtmSource (Prometheus/Loki) and LocalSource (JSON /metrics + JSONL logs)."""

from __future__ import annotations

import json
import logging
import time
from abc import ABC, abstractmethod
from collections import deque
from pathlib import Path

import httpx

from ml_worker.config import MLWorkerConfig
from ml_worker.prom_loki import TelemetryFetcher

logger = logging.getLogger("ml-worker.datasource")


class DataSource(ABC):
    """Abstract telemetry source polled every 15s by ml-worker."""

    @abstractmethod
    async def fetch_metrics(self, client: httpx.AsyncClient) -> dict[str, float]:
        """Return latest metric feature snapshot."""

    @abstractmethod
    async def fetch_logs(
        self, client: httpx.AsyncClient, lookback_seconds: int = 20, limit: int = 200
    ) -> list[str]:
        """Return recent log lines."""


class LgtmSource(DataSource):
    """Queries Prometheus HTTP API and Loki log range API."""

    def __init__(self, prometheus_url: str, loki_url: str) -> None:
        self.fetcher = TelemetryFetcher(prometheus_url, loki_url)

    async def fetch_metrics(self, client: httpx.AsyncClient) -> dict[str, float]:
        return await self.fetcher.fetch_metrics_snapshot(client)

    async def fetch_logs(
        self, client: httpx.AsyncClient, lookback_seconds: int = 20, limit: int = 200
    ) -> list[str]:
        return await self.fetcher.fetch_recent_logs(
            client, lookback_seconds=lookback_seconds, limit=limit
        )


class LocalSource(DataSource):
    """Queries demo-app JSON /metrics and tails local structured JSONL log file."""

    def __init__(self, demo_app_url: str, log_file: str) -> None:
        self.demo_app_url = demo_app_url.rstrip("/")
        self.log_file = Path(log_file)

    async def fetch_metrics(self, client: httpx.AsyncClient) -> dict[str, float]:
        try:
            resp = await client.get(
                f"{self.demo_app_url}/metrics",
                params={"format": "json"},
                headers={"Accept": "application/json"},
                timeout=3.0,
            )
            resp.raise_for_status()
            data = resp.json()
            return {
                "request_rate": float(data.get("request_rate", 0.0)),
                "latency": float(data.get("latency_p95_s", data.get("latency", 0.0))),
                "error_rate": float(data.get("error_rate", 0.0)),
                "cpu": float(data.get("cpu_percent", data.get("cpu", 0.0))),
                "memory": float(data.get("memory_mb", data.get("memory", 0.0))),
            }
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            logger.debug("LocalSource metrics fetch failed: %s", exc)
            return {"request_rate": 0.0, "latency": 0.0, "error_rate": 0.0, "cpu": 0.0, "memory": 0.0}

    async def fetch_logs(
        self, client: httpx.AsyncClient, lookback_seconds: int = 20, limit: int = 200
    ) -> list[str]:
        if not self.log_file.exists():
            return []
        cutoff = time.time() - lookback_seconds
        recent: deque[str] = deque(maxlen=limit)
        try:
            with self.log_file.open("r", encoding="utf-8") as fh:
                for line in fh:
                    stripped = line.strip()
                    if not stripped:
                        continue
                    try:
                        obj = json.loads(stripped)
                        if float(obj.get("ts_epoch", 0.0)) >= cutoff:
                            recent.append(stripped)
                    except (json.JSONDecodeError, ValueError, TypeError):
                        recent.append(stripped)
            return list(recent)
        except OSError as exc:
            logger.debug("LocalSource log read failed: %s", exc)
            return []


def get_data_source(config: MLWorkerConfig) -> DataSource:
    if config.data_source == "local":
        return LocalSource(config.demo_app_url, config.local_log_file)
    return LgtmSource(config.prometheus_url, config.loki_url)
