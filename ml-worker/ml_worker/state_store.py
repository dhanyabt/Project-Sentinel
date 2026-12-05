"""Model state persistence for River + Drain3 (disk with optional Postgres backup)."""

from __future__ import annotations

import logging
import os
import pickle
from pathlib import Path
from typing import Any

logger = logging.getLogger("ml-worker.state")


class StateStore:
    """Persists streaming ML model state across restarts."""

    def __init__(self, state_dir: str, database_url: str = "") -> None:
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.state_path = self.state_dir / "adaptive_detector_state.pkl"
        self.database_url = database_url

    def save(self, state: dict[str, Any]) -> None:
        payload = pickle.dumps(state)
        tmp_path = self.state_path.with_suffix(".tmp")
        tmp_path.write_bytes(payload)
        os.replace(tmp_path, self.state_path)

        if self.database_url.startswith("postgresql"):
            try:
                import psycopg

                dsn = self.database_url.replace("postgresql+psycopg://", "postgresql://")
                with psycopg.connect(dsn, connect_timeout=3) as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            CREATE TABLE IF NOT EXISTS ml_model_state (
                                id TEXT PRIMARY KEY,
                                payload BYTEA NOT NULL,
                                updated_at TIMESTAMPTZ DEFAULT NOW()
                            )
                            """
                        )
                        cur.execute(
                            """
                            INSERT INTO ml_model_state (id, payload, updated_at)
                            VALUES ('default', %s, NOW())
                            ON CONFLICT (id) DO UPDATE SET payload = EXCLUDED.payload, updated_at = NOW()
                            """,
                            (psycopg.Binary(payload),),
                        )
                    conn.commit()
            except Exception as exc:
                logger.debug("Postgres state backup skipped: %s", exc)

    def load(self) -> dict[str, Any] | None:
        if self.state_path.exists():
            try:
                return pickle.loads(self.state_path.read_bytes())
            except Exception as exc:
                logger.warning("Failed to load local state file %s: %s", self.state_path, exc)

        if self.database_url.startswith("postgresql"):
            try:
                import psycopg

                dsn = self.database_url.replace("postgresql+psycopg://", "postgresql://")
                with psycopg.connect(dsn, connect_timeout=3) as conn, conn.cursor() as cur:
                    cur.execute("SELECT payload FROM ml_model_state WHERE id = 'default'")
                    row = cur.fetchone()
                    if row and row[0]:
                        return pickle.loads(bytes(row[0]))
            except (ImportError, OSError, ValueError) as exc:
                logger.debug("Postgres state restore skipped: %s", exc)
        return None
