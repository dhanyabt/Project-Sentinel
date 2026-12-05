"""Backend configuration loaded from .env and environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _default_database_url() -> str:
    data_source = os.getenv("DATA_SOURCE", "lgtm").lower()
    explicit = os.getenv("DATABASE_URL", "").strip()
    if data_source == "local":
        # In local mode, force SQLite unless caller explicitly passed a sqlite URL
        if explicit.startswith("sqlite"):
            return explicit
        return "sqlite:///./sentra_local.db"
    return explicit or "sqlite:///./sentra_local.db"


@dataclass
class BackendSettings:
    data_source: str = os.getenv("DATA_SOURCE", "lgtm").lower()
    database_url: str = _default_database_url()
    local_log_file: str = os.getenv("LOCAL_LOG_FILE", "./logs/demo-app.jsonl")
    local_traces_db: str = os.getenv("LOCAL_TRACES_DB", "./sentra_local.db")

    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_flash_model: str = os.getenv("GEMINI_FLASH_MODEL", "gemini-2.5-flash")
    gemini_pro_model: str = os.getenv("GEMINI_PRO_MODEL", "gemini-2.5-pro")
    gemini_embed_model: str = os.getenv("GEMINI_EMBED_MODEL", "gemini-embedding-001")
    embedding_dim: int = int(os.getenv("EMBEDDING_DIM", "384"))

    prometheus_url: str = os.getenv("PROMETHEUS_URL", "http://prometheus:9090")
    loki_url: str = os.getenv("LOKI_URL", "http://loki:3100")
    tempo_url: str = os.getenv("TEMPO_URL", "http://tempo:3200")
    grafana_url: str = os.getenv("GRAFANA_URL", "http://grafana:3000")
    grafana_user: str = os.getenv("GRAFANA_ADMIN_USER", "admin")
    grafana_password: str = os.getenv("GRAFANA_ADMIN_PASSWORD", "admin")
    blackbox_url: str = os.getenv("BLACKBOX_URL", "http://blackbox-exporter:9115")
    demo_app_url: str = (
        "http://localhost:8001"
        if os.getenv("DATA_SOURCE", "lgtm").lower() == "local"
        and os.getenv("DEMO_APP_URL", "") in {"", "http://demo-app:8001"}
        else os.getenv("DEMO_APP_URL", "http://localhost:8001")
    )

    runner_dry_run: bool = os.getenv("RUNNER_DRY_RUN", "false").lower() == "true"
    runner_timeout_seconds: int = int(os.getenv("RUNNER_TIMEOUT_SECONDS", "60"))
    global_kill_switch: bool = os.getenv("GLOBAL_KILL_SWITCH", "false").lower() == "true"
    ansible_project_dir: str = os.getenv("ANSIBLE_PROJECT_DIR", "/app/infra/ansible")
    kubeconfig_path: str = os.getenv("KUBECONFIG_PATH", "")

    verification_window_seconds: int = int(os.getenv("VERIFICATION_WINDOW_SECONDS", "300"))
    verification_poll_seconds: int = int(os.getenv("VERIFICATION_POLL_SECONDS", "15"))


settings = BackendSettings()
