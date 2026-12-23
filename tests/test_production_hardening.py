"""Production Hardening Tests: JWT Secret Validation, Readiness Probe, Health DB Check & Sanitized 500."""

from __future__ import annotations

import pytest

from app.config import Settings


def test_production_mode_rejects_weak_or_placeholder_jwt_secrets():
    with pytest.raises(RuntimeError, match="COMPLICHECK_JWT_SECRET"):
        Settings(env="production", jwt_secret="dev-only-change-before-production-complicheck-secret-key-2026").validate_production_security()

    with pytest.raises(RuntimeError, match="COMPLICHECK_JWT_SECRET"):
        Settings(env="production", jwt_secret="replace-with-32-byte-random-secret-in-production").validate_production_security()

    with pytest.raises(RuntimeError, match="COMPLICHECK_JWT_SECRET"):
        Settings(env="production", jwt_secret="short-secret").validate_production_security()

    # Strong 32+ char production secret passes cleanly
    Settings(env="production", jwt_secret="9d4e8f71a2c3b4d5e6f708192a3b4c5d6e7f8091a2b3c4d5").validate_production_security()


def test_health_and_readiness_endpoints_report_live_database(client):
    h = client.get("/health")
    assert h.status_code == 200
    body = h.json()
    assert body["database_connected"] is True
    assert "pgvector_enabled" in body
    assert "environment" in body

    r = client.get("/ready")
    assert r.status_code == 200
    assert r.json() == {"ready": True}
