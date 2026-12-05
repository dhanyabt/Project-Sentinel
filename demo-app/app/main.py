"""Instrumented FastAPI 'shop' service with fault-injection, JSON/Prometheus metrics, and local control endpoints."""

from __future__ import annotations

import asyncio
import math
import os
import threading
import time
import uuid
from collections import deque
from contextlib import asynccontextmanager
from typing import Any

import psutil
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel

from app.otel import (
    CPU_GAUGE,
    DB_POOL_GAUGE,
    MEMORY_GAUGE,
    REQUEST_COUNTER,
    REQUEST_LATENCY,
    local_trace_store,
    setup_telemetry,
)

PRODUCTS = [
    {"id": 1, "name": "Sentinel Mechanical Keyboard", "price": 149.0, "stock": 42},
    {"id": 2, "name": "Telemetry Ultrawide Monitor", "price": 499.0, "stock": 18},
    {"id": 3, "name": "Adaptive USB-C Dock", "price": 89.0, "stock": 65},
    {"id": 4, "name": "Distributed Coffee Mug", "price": 19.0, "stock": 120},
]


class FaultState:
    """Thread-safe container for active fault injections and service control state."""

    def __init__(self) -> None:
        self.cpu_spike: bool = False
        self.cpu_intensity: float = 0.8
        self.memory_chunks: list[bytearray] = []
        self.memory_leak_mb: int = 0
        self.slow_db: bool = False
        self.slow_db_ms: int = 1200
        self.error_500: bool = False
        self.error_rate: float = 1.0
        self.bad_deploy: bool = False
        self.bad_deploy_sha: str = ""
        self.db_pool_size: int = 20
        self.replicas: int = 1
        self.active_commit: str = "baseline-v1.0.0"
        self.previous_commit: str = "baseline-v1.0.0"
        self.cache_warm: bool = True
        self.restart_count: int = 0
        self.last_remediated_at: float = 0.0
        self._stop_cpu_event = threading.Event()
        self._cpu_thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def start_cpu_burn(self, intensity: float = 0.8) -> None:
        with self._lock:
            self.cpu_spike = True
            self.cpu_intensity = max(0.1, min(1.0, intensity))
            if self._cpu_thread and self._cpu_thread.is_alive():
                return
            self._stop_cpu_event.clear()

            def _burn() -> None:
                while not self._stop_cpu_event.is_set():
                    start = time.perf_counter()
                    while time.perf_counter() - start < 0.05 * self.cpu_intensity:
                        math.sqrt(987654321.12345)
                    time.sleep(max(0.005, 0.05 * (1.0 - self.cpu_intensity)))

            self._cpu_thread = threading.Thread(target=_burn, daemon=True)
            self._cpu_thread.start()

    def inject_memory(self, megabytes: int = 64) -> None:
        with self._lock:
            capped = max(1, min(512, megabytes))
            self.memory_chunks.append(bytearray(capped * 1024 * 1024))
            self.memory_leak_mb += capped

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "cpu_spike": self.cpu_spike,
                "cpu_intensity": self.cpu_intensity,
                "memory_leak_mb": self.memory_leak_mb,
                "slow_db": self.slow_db,
                "slow_db_ms": self.slow_db_ms,
                "error_500": self.error_500,
                "bad_deploy": self.bad_deploy,
                "bad_deploy_sha": self.bad_deploy_sha,
                "db_pool_size": self.db_pool_size,
                "replicas": self.replicas,
                "active_commit": self.active_commit,
                "previous_commit": self.previous_commit,
                "cache_warm": self.cache_warm,
                "restart_count": self.restart_count,
            }

    def restore(self, snap: dict[str, Any]) -> None:
        self.reset()
        with self._lock:
            self.db_pool_size = int(snap.get("db_pool_size", 20))
            self.replicas = int(snap.get("replicas", 1))
            self.active_commit = str(snap.get("active_commit", "baseline-v1.0.0"))
            self.previous_commit = str(snap.get("previous_commit", "baseline-v1.0.0"))
            self.cache_warm = bool(snap.get("cache_warm", True))
            self.slow_db = bool(snap.get("slow_db", False))
            self.slow_db_ms = int(snap.get("slow_db_ms", 1200))
            self.error_500 = bool(snap.get("error_500", False))
            self.bad_deploy = bool(snap.get("bad_deploy", False))
            self.bad_deploy_sha = str(snap.get("bad_deploy_sha", ""))
        if snap.get("cpu_spike"):
            self.start_cpu_burn(float(snap.get("cpu_intensity", 0.8)))
        leak_mb = int(snap.get("memory_leak_mb", 0))
        if leak_mb > 0:
            self.inject_memory(leak_mb)

    def reset(self, pool_size: int | None = None) -> None:
        with self._lock:
            self.cpu_spike = False
            self._stop_cpu_event.set()
            self.memory_chunks.clear()
            self.memory_leak_mb = 0
            self.slow_db = False
            self.error_500 = False
            self.bad_deploy = False
            self.bad_deploy_sha = ""
            self.last_remediated_at = time.time()
            if pool_size is not None:
                self.db_pool_size = max(5, pool_size)

    def to_dict(self) -> dict[str, Any]:
        return {
            "cpu_spike": self.cpu_spike,
            "memory_leak_mb": self.memory_leak_mb,
            "slow_db": self.slow_db,
            "slow_db_ms": self.slow_db_ms if self.slow_db else 0,
            "error_500": self.error_500,
            "bad_deploy": self.bad_deploy,
            "bad_deploy_sha": self.bad_deploy_sha,
            "db_pool_size": self.db_pool_size,
            "replicas": self.replicas,
            "active_commit": self.active_commit,
            "cache_warm": self.cache_warm,
            "restart_count": self.restart_count,
        }


fault_state = FaultState()
CARTS: dict[str, list[dict[str, Any]]] = {}
_process = psutil.Process(os.getpid())
_recent_samples: deque[tuple[float, float, int]] = deque(maxlen=500)
_current_cpu_pct: float = 0.0
_current_mem_mb: float = 0.0


def compute_json_metrics() -> dict[str, Any]:
    now = time.time()
    cutoff = max(now - 60.0, fault_state.last_remediated_at)
    window = [s for s in list(_recent_samples) if s[0] >= cutoff]
    req_count = len(window)
    req_rate = round(req_count / 60.0, 4)

    if window:
        latencies = sorted(s[1] for s in window)
        p95_idx = min(len(latencies) - 1, max(0, int(math.ceil(0.95 * len(latencies))) - 1))
        p95_lat = round(latencies[p95_idx], 4)
        err_count = sum(1 for s in window if s[2] >= 500)
        err_rate = round(err_count / req_count, 4)
    else:
        p95_lat = 0.02 if not fault_state.slow_db else round(fault_state.slow_db_ms / 1000.0, 4)
        err_rate = 1.0 if (fault_state.error_500 or fault_state.bad_deploy) else 0.0

    # Reflect active faults immediately even before full 60s window rotates
    if fault_state.error_500 or fault_state.bad_deploy:
        err_rate = max(err_rate, 0.5)
    if fault_state.slow_db:
        p95_lat = max(p95_lat, round(fault_state.slow_db_ms / 1000.0, 4))

    cpu = _current_cpu_pct
    if fault_state.cpu_spike:
        cpu = max(cpu, round(85.0 * fault_state.cpu_intensity, 2))
    mem = _current_mem_mb or round(_process.memory_info().rss / (1024 * 1024), 2)
    if fault_state.memory_leak_mb > 0:
        mem = max(mem, 120.0 + fault_state.memory_leak_mb)

    return {
        "service": "demo-app",
        "timestamp": now,
        "request_rate": req_rate,
        "latency": p95_lat,
        "latency_p95_s": p95_lat,
        "error_rate": err_rate,
        "cpu": round(cpu, 2),
        "cpu_percent": round(cpu, 2),
        "memory": round(mem, 2),
        "memory_mb": round(mem, 2),
        "db_pool_used": fault_state.db_pool_size if fault_state.slow_db else 4,
        "replicas": fault_state.replicas,
        "active_commit": fault_state.active_commit,
    }


async def _sample_system_metrics() -> None:
    """Periodically update CPU, memory, and DB pool gauges."""
    global _current_cpu_pct, _current_mem_mb
    _process.cpu_percent(interval=None)
    while True:
        cpu = _process.cpu_percent(interval=None)
        if fault_state.cpu_spike:
            cpu = max(cpu, 85.0 * fault_state.cpu_intensity)
        mem_mb = _process.memory_info().rss / (1024 * 1024)
        _current_cpu_pct = round(cpu, 2)
        _current_mem_mb = round(mem_mb, 2)
        CPU_GAUGE.set(_current_cpu_pct)
        MEMORY_GAUGE.set(_current_mem_mb)
        DB_POOL_GAUGE.set(fault_state.db_pool_size if fault_state.slow_db else 4)
        await asyncio.sleep(2.0)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    task = asyncio.create_task(_sample_system_metrics())
    try:
        yield
    finally:
        task.cancel()
        fault_state.reset()


app = FastAPI(title="Sentra Demo Shop", version="1.0.0", lifespan=lifespan)
logger = setup_telemetry(app)
tracer = trace.get_tracer("demo-app")


@app.middleware("http")
async def metrics_middleware(request: Request, call_next) -> Response:
    start = time.perf_counter()
    endpoint = request.url.path
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        elapsed = time.perf_counter() - start
        if not endpoint.startswith("/metrics"):
            REQUEST_COUNTER.labels(
                method=request.method,
                endpoint=endpoint,
                status_code=str(status_code),
            ).inc()
            REQUEST_LATENCY.labels(endpoint=endpoint).observe(elapsed)
            _recent_samples.append((time.time(), elapsed, status_code))


class CartItem(BaseModel):
    user_id: str = "guest"
    product_id: int
    quantity: int = 1


class FaultRequest(BaseModel):
    intensity: float = 0.85
    megabytes: int = 64
    delay_ms: int = 1200
    commit_sha: str = "bad-commit-deadbeef"
    pool_size: int | None = None


class ControlRequest(BaseModel):
    replicas: int | None = None
    commit_sha: str | None = None
    pool_size: int | None = None
    snapshot: dict[str, Any] | None = None


@app.get("/health")
async def health() -> dict[str, Any]:
    if fault_state.bad_deploy:
        logger.error(
            "Healthcheck degraded after bad deployment commit=%s",
            fault_state.bad_deploy_sha,
        )
        raise HTTPException(status_code=503, detail="Bad deploy healthcheck failure")
    if fault_state.error_500:
        logger.error("Healthcheck failing due to injected 500 storm")
        raise HTTPException(status_code=500, detail="Service unhealthy: 500 storm active")
    return {"status": "ok", "service": "demo-app", "faults": fault_state.to_dict()}


@app.get("/metrics")
async def metrics_endpoint(request: Request, format: str | None = None) -> Response:
    wants_json = (
        format == "json"
        or os.getenv("DATA_SOURCE", "lgtm").lower() == "local"
        or "application/json" in request.headers.get("accept", "")
    )
    if wants_json:
        return JSONResponse(content=compute_json_metrics())
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/metrics/prometheus")
async def metrics_prometheus() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/products")
async def list_products() -> dict[str, Any]:
    t0 = time.perf_counter()
    trace_id = uuid.uuid4().hex
    with tracer.start_as_current_span("shop-api -> postgres-db.query_products") as span:
        span.set_attribute("peer.service", "postgres-db")
        span.set_attribute("db.system", "postgresql")
        if fault_state.slow_db:
            delay_s = fault_state.slow_db_ms / 1000.0
            span.set_attribute("fault.slow_db_ms", fault_state.slow_db_ms)
            logger.warning(
                "Slow database query detected on postgres-db latency_ms=%d pool_used=%d",
                fault_state.slow_db_ms,
                fault_state.db_pool_size,
            )
            await asyncio.sleep(delay_s)
            local_trace_store.record_span(
                "shop-api", "postgres-db", "query_products", (time.perf_counter() - t0) * 1000.0, error=True, trace_id=trace_id
            )
        if fault_state.bad_deploy:
            span.set_status(Status(StatusCode.ERROR, "bad_deploy_schema_mismatch"))
            logger.error(
                "CRITICAL: NullPointer/SchemaMismatch in products handler commit=%s",
                fault_state.bad_deploy_sha,
            )
            local_trace_store.record_span(
                "demo-app", "shop-api", "GET /products", (time.perf_counter() - t0) * 1000.0, error=True, trace_id=trace_id
            )
            raise HTTPException(status_code=500, detail="Bad deployment regression on /products")
    local_trace_store.record_span(
        "shop-api", "postgres-db", "query_products", (time.perf_counter() - t0) * 1000.0, error=False, trace_id=trace_id
    )
    return {"items": PRODUCTS, "count": len(PRODUCTS)}


@app.post("/cart")
async def add_to_cart(item: CartItem) -> dict[str, Any]:
    t0 = time.perf_counter()
    trace_id = uuid.uuid4().hex
    with tracer.start_as_current_span("shop-api -> redis-cache.update_cart") as span:
        span.set_attribute("peer.service", "redis-cache")
        product = next((p for p in PRODUCTS if p["id"] == item.product_id), None)
        if not product:
            raise HTTPException(status_code=404, detail="Product not found")
        cart = CARTS.setdefault(item.user_id, [])
        cart.append({"product_id": product["id"], "name": product["name"], "qty": item.quantity})
    local_trace_store.record_span(
        "shop-api", "redis-cache", "update_cart", (time.perf_counter() - t0) * 1000.0, error=False, trace_id=trace_id
    )
    return {"user_id": item.user_id, "cart": cart}


@app.post("/checkout")
async def checkout(user_id: str = "guest") -> dict[str, Any]:
    trace_id = uuid.uuid4().hex
    with tracer.start_as_current_span("shop-api -> checkout-service") as root_span:
        root_span.set_attribute("peer.service", "checkout-service")
        t_db = time.perf_counter()
        with tracer.start_as_current_span("checkout-service -> postgres-db.lock_inventory") as db_span:
            db_span.set_attribute("peer.service", "postgres-db")
            if fault_state.slow_db:
                await asyncio.sleep(fault_state.slow_db_ms / 1000.0)
                logger.error("DB connection pool timeout waiting for postgres-db lock_inventory")
        local_trace_store.record_span(
            "checkout-service",
            "postgres-db",
            "lock_inventory",
            (time.perf_counter() - t_db) * 1000.0,
            error=fault_state.slow_db,
            trace_id=trace_id,
        )
        t_pay = time.perf_counter()
        with tracer.start_as_current_span("checkout-service -> payment-gateway.charge") as pay_span:
            pay_span.set_attribute("peer.service", "payment-gateway")
            if fault_state.error_500 or fault_state.bad_deploy:
                pay_span.set_status(Status(StatusCode.ERROR, "payment_gateway_500"))
                root_span.set_status(Status(StatusCode.ERROR, "checkout_failed"))
                logger.error(
                    "ERROR Checkout failed: upstream payment-gateway returned HTTP 500 bad_deploy=%s",
                    fault_state.bad_deploy,
                )
                local_trace_store.record_span(
                    "checkout-service",
                    "payment-gateway",
                    "charge",
                    (time.perf_counter() - t_pay) * 1000.0,
                    error=True,
                    trace_id=trace_id,
                )
                raise HTTPException(status_code=500, detail="Checkout failed: upstream 500")
        local_trace_store.record_span(
            "checkout-service",
            "payment-gateway",
            "charge",
            (time.perf_counter() - t_pay) * 1000.0,
            error=False,
            trace_id=trace_id,
        )
    CARTS.pop(user_id, None)
    logger.info("Checkout succeeded for user_id=%s", user_id)
    return {"status": "confirmed", "user_id": user_id}


@app.post("/fault/cpu")
async def inject_cpu(req: FaultRequest | None = None) -> dict[str, Any]:
    intensity = req.intensity if req else 0.85
    fault_state.start_cpu_burn(intensity=intensity)
    logger.warning("Fault injected: CPU spike intensity=%.2f", intensity)
    return {"injected": "cpu_spike", "state": fault_state.to_dict()}


@app.post("/fault/memory")
async def inject_memory(req: FaultRequest | None = None) -> dict[str, Any]:
    mb = req.megabytes if req else 64
    fault_state.inject_memory(megabytes=mb)
    logger.warning("Fault injected: memory leak +%d MB (total=%d MB)", mb, fault_state.memory_leak_mb)
    return {"injected": "memory_leak", "state": fault_state.to_dict()}


@app.post("/fault/slow-db")
async def inject_slow_db(req: FaultRequest | None = None) -> dict[str, Any]:
    delay_ms = req.delay_ms if req else 1200
    fault_state.slow_db = True
    fault_state.slow_db_ms = max(50, delay_ms)
    logger.warning("Fault injected: slow DB delay_ms=%d", fault_state.slow_db_ms)
    return {"injected": "slow_db", "state": fault_state.to_dict()}


@app.post("/fault/error-500")
async def inject_error_500() -> dict[str, Any]:
    fault_state.error_500 = True
    logger.error("Fault injected: HTTP 500 error storm enabled")
    return {"injected": "error_500", "state": fault_state.to_dict()}


@app.post("/fault/bad-deploy")
async def inject_bad_deploy(req: FaultRequest | None = None) -> dict[str, Any]:
    sha = req.commit_sha if req else "bad-commit-deadbeef"
    fault_state.previous_commit = fault_state.active_commit
    fault_state.active_commit = sha
    fault_state.bad_deploy = True
    fault_state.bad_deploy_sha = sha
    logger.error("Fault injected: bad deploy simulation commit=%s", sha)
    return {"injected": "bad_deploy", "state": fault_state.to_dict()}


@app.post("/fault/reset")
async def reset_faults(req: FaultRequest | None = None) -> dict[str, Any]:
    pool_size = req.pool_size if req else None
    fault_state.reset(pool_size=pool_size)
    logger.info("All demo-app faults cleared and system recovered")
    return {"status": "reset", "state": fault_state.to_dict()}


@app.get("/fault/status")
async def fault_status() -> dict[str, Any]:
    return fault_state.to_dict()


# --- Local Mode Control Endpoints (for Windows runner & Undo) ---


@app.get("/control/state")
async def get_control_state() -> dict[str, Any]:
    return fault_state.snapshot()


@app.post("/control/restart")
async def control_restart() -> dict[str, Any]:
    prev = fault_state.snapshot()
    fault_state.reset()
    fault_state.restart_count += 1
    logger.info("Control action: restarted demo-app service state (restart_count=%d)", fault_state.restart_count)
    return {"action": "restart_container", "previous_state": prev, "state": fault_state.to_dict()}


@app.post("/control/scale")
async def control_scale(req: ControlRequest) -> dict[str, Any]:
    prev = fault_state.snapshot()
    fault_state.replicas = max(1, min(10, req.replicas or 3))
    fault_state.reset()
    logger.info("Control action: scaled demo-app replicas=%d", fault_state.replicas)
    return {"action": "scale_up", "previous_state": prev, "state": fault_state.to_dict()}


@app.post("/control/rollback")
async def control_rollback(req: ControlRequest | None = None) -> dict[str, Any]:
    prev = fault_state.snapshot()
    requested_sha = req.commit_sha if req and req.commit_sha else None
    if not requested_sha or requested_sha == fault_state.active_commit:
        target_sha = fault_state.previous_commit
    else:
        target_sha = requested_sha
    fault_state.active_commit = target_sha
    fault_state.reset()
    logger.info("Control action: rolled back demo-app to commit=%s", target_sha)
    return {"action": "rollback_deploy", "previous_state": prev, "state": fault_state.to_dict()}


@app.post("/control/clear-cache")
async def control_clear_cache() -> dict[str, Any]:
    prev = fault_state.snapshot()
    CARTS.clear()
    fault_state.cache_warm = False
    fault_state.reset()
    logger.info("Control action: cleared cache and transient fault flags")
    return {"action": "clear_cache", "previous_state": prev, "state": fault_state.to_dict()}


@app.post("/control/db-pool")
async def control_db_pool(req: ControlRequest) -> dict[str, Any]:
    prev = fault_state.snapshot()
    pool = max(10, min(200, req.pool_size or 50))
    fault_state.reset(pool_size=pool)
    logger.info("Control action: increased DB pool size to %d", pool)
    return {"action": "increase_db_pool", "previous_state": prev, "state": fault_state.to_dict()}


@app.post("/control/restore")
async def control_restore(req: ControlRequest) -> dict[str, Any]:
    if req.snapshot:
        fault_state.restore(req.snapshot)
        logger.warning("Control action: undone remediation and restored prior state snapshot")
    return {"action": "undo", "state": fault_state.to_dict()}
