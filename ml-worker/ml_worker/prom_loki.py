"""Prometheus HTTP API & Loki log range client + Grafana annotation helper."""

from __future__ import annotations

import logging
import math
import time

import httpx

logger = logging.getLogger("ml-worker.clients")


class TelemetryFetcher:
    """Fetches metrics from Prometheus and logs from Loki."""

    def __init__(self, prometheus_url: str, loki_url: str, timeout: float = 5.0) -> None:
        self.prometheus_url = prometheus_url.rstrip("/")
        self.loki_url = loki_url.rstrip("/")
        self.timeout = timeout

    async def query_prometheus_scalar(self, client: httpx.AsyncClient, promql: str) -> float:
        try:
            resp = await client.get(
                f"{self.prometheus_url}/api/v1/query",
                params={"query": promql},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            payload = resp.json()
            results = payload.get("data", {}).get("result", [])
            if not results:
                return 0.0
            val = float(results[0]["value"][1])
            return 0.0 if math.isnan(val) else val
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
            logger.debug("Prometheus query failed (%s): %s", promql, exc)
            return 0.0

    async def fetch_metrics_snapshot(self, client: httpx.AsyncClient) -> dict[str, float]:
        queries = {
            "request_rate": 'sum(rate(demo_app_http_requests_total[1m])) or vector(0)',
            "latency": (
                "histogram_quantile(0.95, sum(rate(demo_app_http_request_duration_seconds_bucket[1m])) "
                "by (le)) or vector(0)"
            ),
            "error_rate": (
                '(sum(rate(demo_app_http_requests_total{status_code=~"5.."}[1m])) or vector(0)) / '
                "clamp_min(sum(rate(demo_app_http_requests_total[1m])) or vector(1), 0.001)"
            ),
            "cpu": "avg(demo_app_cpu_percent) or vector(0)",
            "memory": "avg(demo_app_memory_mb) or vector(0)",
        }
        snapshot: dict[str, float] = {}
        for key, promql in queries.items():
            snapshot[key] = await self.query_prometheus_scalar(client, promql)
        return snapshot

    async def fetch_recent_logs(
        self, client: httpx.AsyncClient, lookback_seconds: int = 20, limit: int = 200
    ) -> list[str]:
        end_ns = int(time.time() * 1e9)
        start_ns = end_ns - int(lookback_seconds * 1e9)
        try:
            resp = await client.get(
                f"{self.loki_url}/loki/api/v1/query_range",
                params={
                    "query": '{service_name="demo-app"}',
                    "start": str(start_ns),
                    "end": str(end_ns),
                    "limit": str(limit),
                },
                timeout=self.timeout,
            )
            resp.raise_for_status()
            streams = resp.json().get("data", {}).get("result", [])
            lines: list[str] = []
            for stream in streams:
                for _ts, line in stream.get("values", []):
                    lines.append(line)
            return lines
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
            logger.debug("Loki query failed: %s", exc)
            return []


async def post_grafana_annotation(
    client: httpx.AsyncClient,
    grafana_url: str,
    user: str,
    password: str,
    text: str,
    tags: list[str],
) -> None:
    try:
        resp = await client.post(
            f"{grafana_url.rstrip('/')}/api/annotations",
            auth=(user, password),
            json={
                "time": int(time.time() * 1000),
                "tags": tags,
                "text": text,
            },
            timeout=5.0,
        )
        if resp.status_code >= 400:
            logger.debug("Grafana annotation failed (%s): %s", resp.status_code, resp.text)
    except httpx.HTTPError as exc:
        logger.debug("Grafana annotation error: %s", exc)
