"""Telemetry setup for demo-app: supports both OTLP (lgtm) and local JSONL logs + SQLite trace spans."""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
import uuid
from pathlib import Path

from dotenv import load_dotenv
from opentelemetry import metrics, trace
from opentelemetry._logs import set_logger_provider
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import Counter, Gauge, Histogram

load_dotenv()

REQUEST_COUNTER = Counter(
    "demo_app_http_requests_total",
    "Total HTTP requests handled by demo-app",
    ["method", "endpoint", "status_code"],
)

REQUEST_LATENCY = Histogram(
    "demo_app_http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["endpoint"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

CPU_GAUGE = Gauge("demo_app_cpu_percent", "Current CPU usage percent of demo-app")
MEMORY_GAUGE = Gauge("demo_app_memory_mb", "Current memory usage in MB of demo-app")
DB_POOL_GAUGE = Gauge("demo_app_db_pool_used", "Simulated active DB connections")


class JsonTraceFormatter(logging.Formatter):
    """Formats logs as structured JSON with active trace/span IDs."""

    def format(self, record: logging.LogRecord) -> str:
        span = trace.get_current_span()
        ctx = span.get_span_context() if span else None
        trace_id = format(ctx.trace_id, "032x") if ctx and ctx.is_valid else uuid.uuid4().hex
        span_id = format(ctx.span_id, "016x") if ctx and ctx.is_valid else uuid.uuid4().hex[:16]
        payload = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "ts_epoch": round(time.time(), 3),
            "level": record.levelname,
            "service_name": os.getenv("OTEL_SERVICE_NAME", "demo-app"),
            "trace_id": trace_id,
            "span_id": span_id,
            "logger": record.name,
            "message": record.getMessage(),
        }
        return json.dumps(payload)


class LocalTraceStore:
    """Lightweight SQLite span recorder used when DATA_SOURCE=local."""

    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or os.getenv("LOCAL_TRACES_DB", "./sentra_local.db")
        self._initialized = False

    def _ensure_table(self) -> None:
        if self._initialized:
            return
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path, timeout=5.0) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS local_traces (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trace_id TEXT NOT NULL,
                    span_id TEXT NOT NULL,
                    parent_service TEXT NOT NULL,
                    service TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    duration_ms REAL NOT NULL,
                    error INTEGER NOT NULL DEFAULT 0,
                    timestamp REAL NOT NULL
                )
                """
            )
            conn.commit()
        self._initialized = True

    def record_span(
        self,
        parent_service: str,
        service: str,
        operation: str,
        duration_ms: float,
        error: bool = False,
        trace_id: str | None = None,
    ) -> None:
        if os.getenv("DATA_SOURCE", "lgtm").lower() != "local":
            return
        try:
            self._ensure_table()
            with sqlite3.connect(self.db_path, timeout=5.0) as conn:
                conn.execute(
                    """
                    INSERT INTO local_traces (
                        trace_id, span_id, parent_service, service, operation, duration_ms, error, timestamp
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        trace_id or uuid.uuid4().hex,
                        uuid.uuid4().hex[:16],
                        parent_service,
                        service,
                        operation,
                        round(duration_ms, 2),
                        1 if error else 0,
                        time.time(),
                    ),
                )
                conn.commit()
        except sqlite3.Error:
            pass


local_trace_store = LocalTraceStore()


def setup_telemetry(app: object | None = None) -> logging.Logger:
    """Configure OpenTelemetry (when OTLP endpoint set) and local JSONL file logging."""
    service_name = os.getenv("OTEL_SERVICE_NAME", "demo-app")
    otlp_endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    data_source = os.getenv("DATA_SOURCE", "lgtm").lower()
    log_file = os.getenv("LOCAL_LOG_FILE", "./logs/demo-app.jsonl")

    resource = Resource.create(
        {
            "service.name": service_name,
            "deployment.environment": os.getenv("DEPLOYMENT_ENV", "local"),
        }
    )

    logger = logging.getLogger("demo-app")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(JsonTraceFormatter())
        logger.addHandler(stream_handler)

    if data_source == "local" or os.getenv("LOCAL_LOG_FILE"):
        has_file_handler = any(isinstance(h, logging.FileHandler) for h in logger.handlers)
        if not has_file_handler:
            Path(log_file).parent.mkdir(parents=True, exist_ok=True)
            file_handler = logging.FileHandler(log_file, encoding="utf-8")
            file_handler.setFormatter(JsonTraceFormatter())
            logger.addHandler(file_handler)

    if otlp_endpoint and data_source != "local":
        from opentelemetry.exporter.otlp.proto.grpc._log_exporter import OTLPLogExporter
        from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import (
            OTLPMetricExporter,
        )
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
            OTLPSpanExporter,
        )

        tracer_provider = TracerProvider(resource=resource)
        tracer_provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=otlp_endpoint, insecure=True))
        )
        trace.set_tracer_provider(tracer_provider)

        metric_reader = PeriodicExportingMetricReader(
            OTLPMetricExporter(endpoint=otlp_endpoint, insecure=True),
            export_interval_millis=10000,
        )
        meter_provider = MeterProvider(resource=resource, metric_readers=[metric_reader])
        metrics.set_meter_provider(meter_provider)

        logger_provider = LoggerProvider(resource=resource)
        logger_provider.add_log_record_processor(
            BatchLogRecordProcessor(OTLPLogExporter(endpoint=otlp_endpoint, insecure=True))
        )
        set_logger_provider(logger_provider)
        logger.addHandler(LoggingHandler(level=logging.INFO, logger_provider=logger_provider))

    if app is not None and not getattr(app, "_otel_instrumented", False):
        FastAPIInstrumentor.instrument_app(app)
        app._otel_instrumented = True

    return logger
