"""DataSource abstraction for backend: LocalSource (SQLite traces, JSONL logs, JSON /metrics) vs LgtmSource."""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import time
from abc import ABC, abstractmethod
from collections import deque
from pathlib import Path
from typing import Any

import httpx

from app.config import settings

logger = logging.getLogger("backend.datasource")


class DataSource(ABC):
    """Unified telemetry interface for evidence gathering, log viewer, and post-fix verification."""

    @abstractmethod
    async def fetch_error_logs(self, client: httpx.AsyncClient, service: str, limit: int = 25) -> list[str]:
        """Fetch recent error logs for evidence gathering."""

    @abstractmethod
    async def search_logs(
        self, client: httpx.AsyncClient, query: str = "", level: str = "", limit: int = 100
    ) -> list[dict[str, Any]]:
        """Return structured logs for the dashboard log viewer."""

    @abstractmethod
    async def fetch_traces(self, client: httpx.AsyncClient, service: str, limit: int = 20) -> list[dict[str, Any]]:
        """Fetch recent trace spans."""

    @abstractmethod
    async def fetch_metrics_snapshot(self, client: httpx.AsyncClient) -> dict[str, float]:
        """Fetch latest service metrics snapshot."""

    @abstractmethod
    async def check_health_and_latency(self, client: httpx.AsyncClient) -> tuple[bool, float]:
        """Verify HTTP 200 health and current p95 latency in seconds."""


class LgtmSource(DataSource):
    """Queries Prometheus, Loki, Tempo, and Blackbox Exporter."""

    async def fetch_error_logs(self, client: httpx.AsyncClient, service: str, limit: int = 25) -> list[str]:
        end_ns = int(time.time() * 1e9)
        start_ns = end_ns - int(300 * 1e9)
        try:
            resp = await client.get(
                f"{settings.loki_url.rstrip('/')}/loki/api/v1/query_range",
                params={
                    "query": f'{{service_name="{service}"}} |= "ERROR"',
                    "start": str(start_ns),
                    "end": str(end_ns),
                    "limit": str(limit),
                },
                timeout=1.5,
            )
            resp.raise_for_status()
            lines: list[str] = []
            for stream in resp.json().get("data", {}).get("result", []):
                for _ts, line in stream.get("values", []):
                    lines.append(line)
            return lines[:limit]
        except Exception as exc:
            logger.debug("Loki evidence unavailable: %s", exc)
            return []

    async def search_logs(
        self, client: httpx.AsyncClient, query: str = "", level: str = "", limit: int = 100
    ) -> list[dict[str, Any]]:
        end_ns = int(time.time() * 1e9)
        start_ns = end_ns - int(900 * 1e9)
        logql = '{service_name="demo-app"}'
        if level:
            logql += f' |= "{level.upper()}"'
        if query:
            logql += f' |= "{query}"'
        try:
            resp = await client.get(
                f"{settings.loki_url.rstrip('/')}/loki/api/v1/query_range",
                params={"query": logql, "start": str(start_ns), "end": str(end_ns), "limit": str(limit)},
                timeout=2.0,
            )
            resp.raise_for_status()
            items: list[dict[str, Any]] = []
            for stream in resp.json().get("data", {}).get("result", []):
                for _ts, line in stream.get("values", []):
                    try:
                        items.append(json.loads(line))
                    except json.JSONDecodeError:
                        items.append({"timestamp": "", "level": "INFO", "message": line})
            return items[-limit:]
        except Exception:
            return []

    async def fetch_traces(self, client: httpx.AsyncClient, service: str, limit: int = 20) -> list[dict[str, Any]]:
        try:
            resp = await client.get(
                f"{settings.tempo_url.rstrip('/')}/api/search",
                params={"tags": f"service.name={service}", "limit": str(limit)},
                timeout=1.5,
            )
            resp.raise_for_status()
            parsed: list[dict[str, Any]] = []
            for tr in resp.json().get("traces", []):
                dur_ms = float(tr.get("durationMs", 0.0))
                root_name = tr.get("rootTraceName", service)
                parsed.append(
                    {
                        "trace_id": tr.get("traceID", ""),
                        "parent_service": tr.get("rootServiceName", service),
                        "service": root_name.split("->")[-1].split(".")[0].strip() if "->" in root_name else service,
                        "duration_ms": dur_ms,
                        "error": dur_ms > 800,
                    }
                )
            return parsed
        except Exception as exc:
            logger.debug("Tempo evidence unavailable: %s", exc)
            return []

    async def fetch_metrics_snapshot(self, client: httpx.AsyncClient) -> dict[str, float]:
        queries = {
            "request_rate": "sum(rate(demo_app_http_requests_total[1m])) or vector(0)",
            "p95_latency_s": (
                "histogram_quantile(0.95, sum(rate(demo_app_http_request_duration_seconds_bucket[1m])) "
                "by (le)) or vector(0)"
            ),
            "cpu_percent": "avg(demo_app_cpu_percent) or vector(0)",
            "memory_mb": "avg(demo_app_memory_mb) or vector(0)",
        }

        async def _q(k: str, promql: str) -> tuple[str, float]:
            try:
                resp = await client.get(
                    f"{settings.prometheus_url.rstrip('/')}/api/v1/query",
                    params={"query": promql},
                    timeout=1.5,
                )
                resp.raise_for_status()
                res = resp.json().get("data", {}).get("result", [])
                val = float(res[0]["value"][1]) if res else 0.0
                return k, (0.0 if val != val else round(val, 4))
            except Exception:
                return k, 0.0

        return dict(await asyncio.gather(*[_q(k, q) for k, q in queries.items()]))

    async def check_health_and_latency(self, client: httpx.AsyncClient) -> tuple[bool, float]:
        http_ok = False
        try:
            bb_resp = await client.get(
                f"{settings.blackbox_url.rstrip('/')}/probe",
                params={"target": f"{settings.demo_app_url.rstrip('/')}/health", "module": "http_2xx"},
                timeout=1.5,
            )
            if bb_resp.status_code == 200 and "probe_success 1" in bb_resp.text:
                http_ok = True
        except httpx.HTTPError:
            pass

        direct_latency_s = 0.0
        if not http_ok:
            t0 = time.perf_counter()
            try:
                resp = await client.get(f"{settings.demo_app_url.rstrip('/')}/health", timeout=1.5)
                direct_latency_s = time.perf_counter() - t0
                http_ok = resp.status_code == 200
            except httpx.HTTPError:
                return False, 999.0

        prom_lat = direct_latency_s
        try:
            prom_resp = await client.get(
                f"{settings.prometheus_url.rstrip('/')}/api/v1/query",
                params={
                    "query": (
                        "histogram_quantile(0.95, sum(rate(demo_app_http_request_duration_seconds_bucket[1m])) "
                        "by (le)) or vector(0)"
                    )
                },
                timeout=1.5,
            )
            if prom_resp.status_code == 200:
                res = prom_resp.json().get("data", {}).get("result", [])
                if res:
                    val = float(res[0]["value"][1])
                    if val == val:
                        prom_lat = val
        except httpx.HTTPError:
            pass

        return http_ok and prom_lat <= 1.0, round(prom_lat, 4)


class LocalSource(DataSource):
    """Local Windows telemetry source: demo-app JSON /metrics, JSONL log file, and SQLite traces."""

    def _read_jsonl(self, limit: int = 300) -> list[dict[str, Any]]:
        path = Path(settings.local_log_file)
        if not path.exists():
            return []
        lines: deque[str] = deque(maxlen=limit)
        try:
            with path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        lines.append(line.strip())
        except OSError:
            return []

        parsed: list[dict[str, Any]] = []
        for raw in lines:
            try:
                parsed.append(json.loads(raw))
            except json.JSONDecodeError:
                parsed.append({"timestamp": "", "level": "INFO", "message": raw})
        return parsed

    async def fetch_error_logs(self, client: httpx.AsyncClient, service: str, limit: int = 25) -> list[str]:
        items = self._read_jsonl(limit=250)
        errors = [
            f"[{i.get('level', 'ERROR')}] {i.get('message', '')}"
            for i in items
            if str(i.get("level", "")).upper() in {"ERROR", "CRITICAL", "WARNING"}
            or "error" in str(i.get("message", "")).lower()
        ]
        return errors[-limit:]

    async def search_logs(
        self, client: httpx.AsyncClient, query: str = "", level: str = "", limit: int = 100
    ) -> list[dict[str, Any]]:
        items = self._read_jsonl(limit=400)
        q_lower = query.strip().lower()
        lvl_upper = level.strip().upper()
        filtered: list[dict[str, Any]] = []
        for entry in items:
            if lvl_upper and str(entry.get("level", "")).upper() != lvl_upper:
                continue
            if q_lower and q_lower not in json.dumps(entry).lower():
                continue
            filtered.append(entry)
        return list(reversed(filtered[-limit:]))

    async def fetch_traces(self, client: httpx.AsyncClient, service: str, limit: int = 20) -> list[dict[str, Any]]:
        db_path = Path(settings.local_traces_db)
        if not db_path.exists():
            return []
        try:
            with sqlite3.connect(str(db_path), timeout=3.0) as conn:
                cur = conn.execute(
                    """
                    SELECT trace_id, parent_service, service, duration_ms, error
                    FROM local_traces
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (limit,),
                )
                return [
                    {
                        "trace_id": row[0],
                        "parent_service": row[1],
                        "service": row[2],
                        "duration_ms": float(row[3]),
                        "error": bool(row[4]),
                    }
                    for row in cur.fetchall()
                ]
        except sqlite3.Error:
            return []

    async def fetch_metrics_snapshot(self, client: httpx.AsyncClient) -> dict[str, float]:
        try:
            resp = await client.get(
                f"{settings.demo_app_url.rstrip('/')}/metrics",
                params={"format": "json"},
                headers={"Accept": "application/json"},
                timeout=2.0,
            )
            resp.raise_for_status()
            data = resp.json()
            return {
                "request_rate": float(data.get("request_rate", 0.0)),
                "p95_latency_s": float(data.get("latency_p95_s", 0.0)),
                "error_rate": float(data.get("error_rate", 0.0)),
                "cpu_percent": float(data.get("cpu_percent", 0.0)),
                "memory_mb": float(data.get("memory_mb", 0.0)),
            }
        except (httpx.HTTPError, ValueError, TypeError):
            return {"request_rate": 0.0, "p95_latency_s": 0.0, "error_rate": 0.0, "cpu_percent": 0.0, "memory_mb": 0.0}

    async def check_health_and_latency(self, client: httpx.AsyncClient) -> tuple[bool, float]:
        t0 = time.perf_counter()
        try:
            health_resp = await client.get(f"{settings.demo_app_url.rstrip('/')}/health", timeout=2.0)
            direct_lat = time.perf_counter() - t0
            if health_resp.status_code != 200:
                return False, 999.0
        except httpx.HTTPError:
            return False, 999.0

        snap = await self.fetch_metrics_snapshot(client)
        p95 = max(direct_lat, float(snap.get("p95_latency_s", 0.0)))
        err = float(snap.get("error_rate", 0.0))
        return err < 0.1 and p95 <= 1.0, round(p95, 4)


def get_data_source() -> DataSource:
    if settings.data_source == "local":
        return LocalSource()
    return LgtmSource()
