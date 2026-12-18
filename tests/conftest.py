"""Pytest fixtures with isolated temporary SQLite DB."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TEST_DB = ROOT / "storage" / "test_complicheck.db"
os.makedirs(TEST_DB.parent, exist_ok=True)
if TEST_DB.exists():
    TEST_DB.unlink()

os.environ["COMPLICHECK_DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"

from app.api.main import app  # noqa: E402
from app.database import init_db, session_scope  # noqa: E402
from app.integrations.seed_loader import seed_taxonomy_and_rules  # noqa: E402


@pytest.fixture(scope="session")
def client():
    init_db()
    with session_scope() as db:
        seed_taxonomy_and_rules(db)
    with TestClient(app) as c:
        yield c
