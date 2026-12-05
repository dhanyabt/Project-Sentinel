"""Configuration for the Sentra ML worker."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _local_url(env_name: str, docker_default: str, local_default: str) -> str:
    val = os.getenv(env_name, "").strip()
    if os.getenv("DATA_SOURCE", "lgtm").lower() == "local":
        if not val or val == docker_default:
            return local_default
    return val or local_default


@dataclass
class MLWorkerConfig:
    data_source: str = os.getenv("DATA_SOURCE", "lgtm").lower()
    demo_app_url: str = _local_url("DEMO_APP_URL", "http://demo-app:8001", "http://localhost:8001")
    local_log_file: str = os.getenv("LOCAL_LOG_FILE", "./logs/demo-app.jsonl")
    prometheus_url: str = os.getenv("PROMETHEUS_URL", "http://prometheus:9090")
    loki_url: str = os.getenv("LOKI_URL", "http://loki:3100")
    backend_url: str = _local_url("BACKEND_URL", "http://backend:8000", "http://localhost:8000")
    grafana_url: str = os.getenv("GRAFANA_URL", "http://grafana:3000")
    grafana_user: str = os.getenv("GRAFANA_ADMIN_USER", "admin")
    grafana_password: str = os.getenv("GRAFANA_ADMIN_PASSWORD", "admin")
    database_url: str = os.getenv("DATABASE_URL", "")
    poll_interval_seconds: int = int(os.getenv("ML_POLL_INTERVAL_SECONDS", "15"))
    state_dir: str = os.getenv(
        "ML_STATE_DIR",
        "./ml_state" if os.getenv("DATA_SOURCE", "lgtm").lower() == "local" else "/var/lib/sentra-ml",
    )
    anomaly_high_threshold: float = float(os.getenv("ANOMALY_HIGH_THRESHOLD", "0.72"))
    anomaly_low_threshold: float = float(os.getenv("ANOMALY_LOW_THRESHOLD", "0.45"))
    hysteresis_count: int = int(os.getenv("HYSTERESIS_COUNT", "2"))
    warmup_ticks: int = int(os.getenv("ML_WARMUP_TICKS", "12"))
    dbscan_eps_time: float = float(os.getenv("DBSCAN_EPS", "0.85"))
    persist_every_n_ticks: int = int(os.getenv("PERSIST_EVERY_N_TICKS", "5"))
