"""Shared pytest fixtures for Sentra AI backend tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = str(Path(__file__).resolve().parents[1])
if sys.path[0] != BACKEND_DIR:
    sys.path.insert(0, BACKEND_DIR)
for mod_name in list(sys.modules):
    if mod_name == "app" or mod_name.startswith("app."):
        del sys.modules[mod_name]

from app.db import create_db_engine, init_db  # noqa: E402


@pytest.fixture()
def db_session(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'test_sentra.db'}"
    eng = create_db_engine(db_url)
    init_db(eng)
    maker = sessionmaker(autocommit=False, autoflush=False, bind=eng)
    with maker() as session:
        yield session
    eng.dispose()
