"""Database engine, pgvector bootstrap, and session lifecycle."""

from __future__ import annotations

import logging
from collections.abc import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.models import Base, SystemSetting

logger = logging.getLogger("backend.db")


def create_db_engine(database_url: str | None = None):
    url = database_url or settings.database_url
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, connect_args=connect_args, pool_pre_ping=True)


engine = create_db_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def init_db(target_engine=None) -> None:
    eng = target_engine or engine
    if str(eng.url).startswith("postgresql"):
        try:
            with eng.begin() as conn:
                conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        except Exception as exc:
            logger.warning("Could not ensure pgvector extension: %s", exc)

    Base.metadata.create_all(bind=eng)

    # Lightweight additive migrations so existing SQLite/Postgres DBs pick up new columns cleanly
    ddl_statements = [
        "ALTER TABLE incidents ADD COLUMN priority_score FLOAT DEFAULT 50.0",
        "ALTER TABLE incidents ADD COLUMN priority_breakdown_json JSON DEFAULT '{}'",
        "ALTER TABLE audit_logs ADD COLUMN agent_role VARCHAR(32) DEFAULT 'System'",
    ]
    for stmt in ddl_statements:
        try:
            with eng.begin() as conn:
                conn.execute(text(stmt))
        except Exception:
            pass

    # Ensure pgvector native column & index exist on rca_documents in Postgres
    if str(eng.url).startswith("postgresql"):
        try:
            with eng.begin() as conn:
                conn.execute(
                    text(
                        f"ALTER TABLE rca_documents ADD COLUMN IF NOT EXISTS embedding vector({settings.embedding_dim})"
                    )
                )
        except Exception as exc:
            logger.warning("Could not ensure vector column on rca_documents: %s", exc)

    # Seed global kill switch setting if missing
    maker = sessionmaker(bind=eng)
    with maker() as db:
        ks = db.get(SystemSetting, "global_kill_switch")
        if ks is None:
            db.add(
                SystemSetting(
                    key="global_kill_switch",
                    value="true" if settings.global_kill_switch else "false",
                )
            )
            db.commit()


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
