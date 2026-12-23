"""Tests for Unified ComplianceOrchestrator Endpoint, Health Telemetry & Alembic Schema Migrations."""

from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

from sqlalchemy import create_engine


def test_health_reports_orchestrator_and_rules_dataset(client):
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "healthy"
    assert body["orchestrator"] == "ComplianceOrchestrator"
    assert body["rules_dataset_present"] is True
    assert body["processor_adapter"] == "builtin_document_processor"
    assert body["ai_adapter"] == "builtin_rule_grounded_engine"


def test_orchestrate_endpoint_runs_full_pipeline(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "orch.user@finops.in",
            "full_name": "Orchestrator Tester",
            "password": "StrongPassword#2026",
            "role": "org_user",
        },
    )
    assert reg.status_code == 201
    h = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    org = client.post(
        "/api/v1/organizations",
        headers=h,
        json={"name": "FinOps Lending Co", "industry_category": "Lending Companies", "subcategory": "Consumer / Personal Lending"},
    )
    assert org.status_code == 201
    org_id = org.json()["org_id"]

    up = client.post(
        "/api/v1/documents/upload",
        headers=h,
        data={
            "organization_id": org_id,
            "upload_mode": "GENERIC",
            "title": "Digital Lending Controls Manual",
            "custom_description": "KFS and privacy controls",
        },
        files={
            "file": (
                "manual.txt",
                b"Key Facts Statement is issued upfront with a 3-day cooling-off window.\n\nExplicit user consent is recorded before PII processing.",
                "text/plain",
            )
        },
    )
    assert up.status_code == 201
    doc_id = up.json()["document_id"]

    orch = client.post(
        f"/api/v1/documents/{doc_id}/orchestrate",
        headers=h,
        json={"reprocess": True, "top_k_rules": 4},
    )
    assert orch.status_code == 200
    data = orch.json()
    assert data["processing_status"] == "COMPLETED"
    assert data["evaluation_status"] == "COMPLETED"
    assert data["stages"]["extraction"] == "COMPLETED"
    assert data["stages"]["vector_indexing"] == "COMPLETED"
    assert data["stages"]["evaluation"] == "COMPLETED"
    assert data["section_count"] == 2
    assert data["findings_count"] >= 2


def test_alembic_initial_migration_creates_all_expected_tables(tmp_path: Path):
    mig_db = tmp_path / "alembic_schema_test.db"
    orig_cwd = os.getcwd()
    root_dir = Path(__file__).resolve().parent.parent
    orig_url = os.environ.get("COMPLICHECK_DATABASE_URL")
    try:
        # Import alembic package cleanly without namespace shadowing from repo alembic/ folder
        clean_path = [p for p in sys.path if p not in ("", str(root_dir))]
        saved_path = list(sys.path)
        sys.path[:] = clean_path
        from alembic import command
        from alembic.config import Config
        sys.path[:] = saved_path

        os.chdir(root_dir)
        mig_url = f"sqlite:///{mig_db.as_posix()}"
        os.environ["COMPLICHECK_DATABASE_URL"] = mig_url
        cfg = Config(str(root_dir / "alembic.ini"))
        cfg.set_main_option("sqlalchemy.url", mig_url)
        from app.config import settings as _settings
        prev_setting_url = _settings.database_url
        _settings.database_url = mig_url
        try:
            command.upgrade(cfg, "head")
        finally:
            _settings.database_url = prev_setting_url
    finally:
        os.chdir(orig_cwd)
        if orig_url is not None:
            os.environ["COMPLICHECK_DATABASE_URL"] = orig_url

    eng = create_engine(f"sqlite:///{mig_db.as_posix()}")
    eng.dispose()
    conn = sqlite3.connect(str(mig_db))
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    conn.close()

    expected = {
        "organizations",
        "users",
        "industry_categories",
        "compliance_domains",
        "document_groups",
        "document_types",
        "documents",
        "document_domain_tags",
        "document_paragraphs",
        "regulatory_sources",
        "compliance_rules",
        "rule_evidence_mappings",
        "rule_applicability_conditions",
        "rule_ambiguity_logs",
        "rule_embeddings",
        "paragraph_embeddings",
        "evaluation_results",
        "retrieval_logs",
        "audit_logs",
        "alembic_version",
    }
    missing = expected - tables
    assert not missing, f"Missing Alembic tables: {missing}"
