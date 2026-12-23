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


def test_openai_chatgpt_adapter_guardrails_and_no_silent_fake_fallback(client, monkeypatch):
    from types import SimpleNamespace
    import httpx
    from app.config import settings
    from app.integrations import ai_adapter

    monkeypatch.setattr(settings, "openai_api_key", "sk-test-safe-unit-key")
    monkeypatch.setattr(settings, "openai_model", "gpt-4o-mini")
    monkeypatch.setattr(settings, "embedder_mode", "hybrid")

    # 1. Verify /health shows active openai_chatgpt model without leaking key
    health = client.get("/health").json()
    assert health["ai_adapter"] == "openai_chatgpt:gpt-4o-mini"
    assert "sk-test" not in str(health)

    # 2. Verify safety guardrails on ChatGPT JSON output (only redacted text sent, unverified rule_ids ignored)
    captured_payloads = []

    class _FakeResp:
        status_code = 200

        def json(self):
            return {
                "choices": [
                    {
                        "message": {
                            "content": (
                                '{"assessments": ['
                                '{"rule_id": "R-001", "compliance_status": "COMPLIANT", '
                                '"explanation": "Board approves policy.", '
                                '"evidence_quote": "Board approves annual risk policy.", '
                                '"confidence": 0.91, "human_review_required": false},'
                                '{"rule_id": "INVENTED-999", "compliance_status": "COMPLIANT", '
                                '"explanation": "Fake rule", "evidence_quote": "Fake", "confidence": 0.99}'
                                "]}"
                            )
                        }
                    }
                ]
            }

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None):
            captured_payloads.append(json)
            return _FakeResp()

    monkeypatch.setattr(httpx, "Client", _FakeClient)

    doc = SimpleNamespace(industry_category="NBFC")
    para = SimpleNamespace(
        paragraph_id="DOC-1-P001-S0001",
        page_number=1,
        text="Board approves annual risk policy. Contact 9876543210.",
        redacted_text="Board approves annual risk policy. Contact [REDACTED_PHONE].",
    )
    rule_obj = SimpleNamespace(
        rule_id="R-001",
        compliance_domain="Governance",
        clause_reference="Clause 4",
        clause_text="Board must approve risk policy annually.",
        rule_description="Board Risk Management approval",
        source_document="RBI SBR",
        official_source_url="https://rbi.org.in",
        evaluation_type="Policy",
        assessment_limitation="",
        requirement_classification="Directly Verifiable",
        human_review_status="Verified",
    )
    out = ai_adapter._evaluate_paragraph_with_openai(
        document=doc,
        paragraph=para,
        candidate_matches=[
            {
                "rule_id": "R-001",
                "compliance_domain": "Governance",
                "applicability_status": "Applicable",
                "clause_reference": "Clause 4",
                "clause_text": "Board must approve risk policy annually.",
                "rule_description": "Board Risk Management approval",
                "retrieval_log_id": "RTV-TEST1",
                "rule_obj": rule_obj,
            }
        ],
    )
    assert len(out) == 1
    assert out[0]["rule_id"] == "R-001"
    assert out[0]["quote_verified"] is True
    # Ensure raw phone number was never sent to OpenAI
    sent_str = str(captured_payloads[0])
    assert "9876543210" not in sent_str
    assert "[REDACTED_PHONE]" in sent_str

    # 3. Verify API error fails loudly instead of silently returning fake keyword matches
    class _ErrResp:
        status_code = 401
        text = "Invalid API key"

    class _ErrClient(_FakeClient):
        def post(self, url, headers=None, json=None):
            return _ErrResp()

    monkeypatch.setattr(httpx, "Client", _ErrClient)
    with pytest.raises(RuntimeError, match="OpenAI Chat API error \\(401\\)"):
        ai_adapter._evaluate_paragraph_with_openai(
            document=doc,
            paragraph=para,
            candidate_matches=[
                {
                    "rule_id": "R-001",
                    "compliance_domain": "Governance",
                    "applicability_status": "Applicable",
                    "clause_reference": "Clause 4",
                    "rule_description": "Board Risk Management approval",
                    "rule_obj": rule_obj,
                }
            ],
        )


def test_handover_openapi_and_ts_client_full_endpoint_parity():
    import json
    import re
    from pathlib import Path
    from app.api.main import app

    root = Path(__file__).resolve().parent.parent
    spec = app.openapi()
    live_paths = set(spec["paths"].keys())
    live_ops = {(m.upper(), p) for p, d in spec["paths"].items() for m in d}
    assert len(live_ops) == 40

    docs_spec = json.loads((root / "docs" / "openapi.json").read_text(encoding="utf-8"))
    handover_spec = json.loads((root / "handover" / "openapi.json").read_text(encoding="utf-8"))
    assert docs_spec["paths"].keys() == live_paths
    assert handover_spec["paths"].keys() == live_paths

    ts_txt = (root / "handover" / "complicheckClient.ts").read_text(encoding="utf-8")
    ts_literals = re.findall(r"(?:/api/v1/[^\s`\"'?]+|/health|/ready)", ts_txt)
    normalized_ts = {re.sub(r"\$\{[^}]+\}", "{param}", lit.replace("${qs}", "")) for lit in ts_literals}
    for p in live_paths:
        expected_norm = re.sub(r"\{[^}]+\}", "{param}", p)
        assert expected_norm in normalized_ts, f"Endpoint {p} missing from handover/complicheckClient.ts"
