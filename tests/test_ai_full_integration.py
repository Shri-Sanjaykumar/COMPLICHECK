"""Tests for Integrated AI Classification, Cross-Doc Corpus Taxonomy, Gemini Guardrails & Dual-Server /v1/audits/run."""

from __future__ import annotations

import socket
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pymupdf
import pytest


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_finding_kind_review_reasons_document_level_note_and_export(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "ai_int@nbfc.in", "full_name": "AI Integration Tester", "password": "StrongPassword#2026"},
    )
    assert reg.status_code == 201
    h = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    org_id = client.post(
        "/api/v1/organizations",
        headers=h,
        json={"name": "Integrated AI NBFC", "industry_category": "NBFC"},
    ).json()["org_id"]

    pdf = pymupdf.open()
    pg = pdf.new_page()
    pg.insert_text((72, 72), "Short internal note mentioning compliance.")
    pdf_bytes = pdf.tobytes()
    pdf.close()

    up = client.post(
        "/api/v1/documents/upload",
        headers=h,
        data={"organization_id": org_id, "upload_mode": "GENERIC", "title": "Generic Policy Note"},
        files={"file": ("short_note.pdf", pdf_bytes, "application/pdf")},
    )
    assert up.status_code == 201, up.text
    doc_id = up.json()["document_id"]
    assert up.json()["classification_status"] == "AI_SUGGESTED_NEEDS_CONFIRMATION"

    ev = client.post(f"/api/v1/documents/{doc_id}/evaluate", headers=h, json={"top_k_rules": 4})
    assert ev.status_code == 200, ev.text
    body = ev.json()
    assert body["applicability_confirmed"] is False
    assert "document_level_note" in body
    assert "missing_document_count" in body
    assert "missing_information_count" in body
    assert body["total_findings"] >= 1
    first = body["findings"][0]
    assert first["finding_kind"] in {"COMPLIANT", "MISSING_DOCUMENT", "MISSING_INFORMATION", "NON_COMPLIANT", "UNCERTAIN"}
    assert isinstance(first["review_reasons"], list)
    assert isinstance(first["missing_items"], list)

    csv_exp = client.get(f"/api/v1/documents/{doc_id}/evaluation/export?format=csv", headers=h)
    assert csv_exp.status_code == 200
    assert "Finding Kind" in csv_exp.text
    assert "Quote Verified" in csv_exp.text


def test_post_negated_prohibition_clause_not_false_positive():
    from app.integrations.ai_adapter import _text_has_unnegated_breach

    assert _text_has_unnegated_breach("Skipping the KFS or skip the KFS is strictly prohibited.") is False
    assert _text_has_unnegated_breach("Agents will skip the KFS and share without consent.") is True


def test_upload_rejects_unknown_industry_category(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "badcat@nbfc.in", "full_name": "Cat Tester", "password": "StrongPassword#2026"},
    )
    h = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    org_id = client.post(
        "/api/v1/organizations",
        headers=h,
        json={"name": "Valid NBFC", "industry_category": "NBFC"},
    ).json()["org_id"]

    res = client.post(
        "/api/v1/documents/upload",
        headers=h,
        data={"organization_id": org_id, "upload_mode": "STRUCTURED", "title": "Invalid Cat", "industry_category": "Crypto"},
        files={"file": ("ok.txt", b"Valid policy content.", "text/plain")},
    )
    assert res.status_code == 400
    assert "Invalid industry_category" in res.json()["detail"]


def test_gemini_adapter_guardrails_and_fail_loud(monkeypatch):
    from app.config import settings
    from app.integrations import ai_adapter

    monkeypatch.setattr(settings, "openai_api_key", "")
    monkeypatch.setattr(settings, "gemini_api_key", "AIza-test-gemini-key")
    monkeypatch.setattr(settings, "gemini_model", "gemini-2.5-flash")

    captured = []

    class _FakeResp:
        status_code = 200

        def json(self):
            return {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": (
                                        '{"assessments": [{"rule_id": "R-GEM-1", "compliance_status": "COMPLIANT", '
                                        '"finding_kind": "COMPLIANT", "explanation": "Board reviews risk.", '
                                        '"evidence_quote": "Board Risk Committee meets quarterly.", '
                                        '"missing_items": [], "review_reasons": [], "confidence": 0.9, "human_review_required": false}]}'
                                    )
                                }
                            ]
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

        def post(self, url, params=None, headers=None, json=None):
            captured.append(json)
            return _FakeResp()

    monkeypatch.setattr(httpx, "Client", _FakeClient)
    doc = SimpleNamespace(industry_category="NBFC")
    para = SimpleNamespace(
        paragraph_id="DOC-G-1",
        page_number=1,
        text="Board Risk Committee meets quarterly. Contact 9876543210.",
        redacted_text="Board Risk Committee meets quarterly. Contact [REDACTED_PHONE].",
    )
    rule = SimpleNamespace(
        rule_id="R-GEM-1",
        compliance_domain="Governance",
        clause_reference="Clause 2",
        clause_text="Board Committee Charter.",
        rule_description="Board risk review",
        source_document="RBI Master Direction",
        official_source_url="https://rbi.org.in",
        evaluation_type="Policy",
        assessment_limitation="",
        requirement_classification="Directly Verifiable",
        human_review_status="Verified",
    )
    res = ai_adapter._evaluate_paragraph_with_llm(
        document=doc,
        paragraph=para,
        candidate_matches=[
            {
                "rule_id": "R-GEM-1",
                "compliance_domain": "Governance",
                "applicability_status": "Applicable",
                "clause_reference": "Clause 2",
                "clause_text": "Board Committee Charter.",
                "rule_description": "Board risk review",
                "rule_obj": rule,
            }
        ],
    )
    assert res[0]["rule_id"] == "R-GEM-1"
    assert res[0]["finding_kind"] == "COMPLIANT"
    assert res[0]["quote_verified"] is True
    assert "9876543210" not in str(captured[0])


def test_live_dual_server_v1_audits_run_integration(client, monkeypatch, tmp_path: Path):
    """Launch a live FastAPI /v1/audits/run server over HTTP and route COMPLICHECK_AI_SERVICE_URL to it."""
    server_file = tmp_path / "role8_audit_srv.py"
    server_file.write_text(
        '''
from fastapi import FastAPI, Header

app = FastAPI()

@app.get("/health")
def health():
    return {"status": "ok"}

@app.post("/v1/audits/run")
def run_audit(payload: dict, x_organization_id: str = Header(default="ORG_DEFAULT")):
    paras = payload.get("paragraphs") or []
    first_para = paras[0] if paras else {"paragraph_id": "P1", "page_number": 1, "text": ""}
    txt = first_para.get("text", "")
    quote = txt[:120]
    return {
        "classification": {
            "document_id": payload["document_id"],
            "suggested_categories": ["NBFC"],
            "suggested_document_types": ["Policy Document"],
            "suggested_compliance_domains": ["Information Security", "Data Privacy"],
            "confidence": 0.82,
            "uncertainty_signals": [],
            "applicability_confirmed": False,
        },
        "report": {
            "organization_id": x_organization_id,
            "audit_id": payload["audit_id"],
            "applicability_confirmed": False,
            "findings": [
                {
                    "document_id": payload["document_id"],
                    "paragraph_id": first_para["paragraph_id"],
                    "page_number": first_para.get("page_number", 1),
                    "rule_id": "CR-NBFC-ITC-005",
                    "compliance_status": "COMPLIANT",
                    "finding_kind": "COMPLIANT",
                    "confidence": 0.88,
                    "explanation": "CERT-In 6-hour cyber incident reporting control present.",
                    "evidence_excerpt": quote,
                    "evidence_validated": True,
                    "missing_items": [],
                    "needs_human_review": True,
                    "review_reasons": ["applicability_not_confirmed"],
                    "source_reference": {
                        "source_document": "RBI NBFC Cybersecurity Directions, 2026",
                        "clause_reference": "Para 141",
                        "official_source_url": "https://www.rbi.org.in/",
                    },
                }
            ],
        },
    }
''',
        encoding="utf-8",
    )

    port = _free_port()
    env = {**dict(**__import__("os").environ), "PYTHONPATH": str(tmp_path)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "role8_audit_srv:app", "--host", "127.0.0.1", "--port", str(port)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    ai_url = f"http://127.0.0.1:{port}"
    try:
        ready = False
        with httpx.Client(timeout=2.0, trust_env=False) as hc:
            for _ in range(40):
                if proc.poll() is not None:
                    out, _ = proc.communicate(timeout=3)
                    raise AssertionError(f"External AI service exited early:\n{out}")
                try:
                    if hc.get(f"{ai_url}/health").status_code == 200:
                        ready = True
                        break
                except Exception:
                    pass
                time.sleep(0.2)
        assert ready, "External /v1/audits/run FastAPI service failed to become ready"

        from app.config import settings
        monkeypatch.setattr(settings, "ai_service_url", ai_url)

        reg = client.post(
            "/api/v1/auth/register",
            json={"email": "dual_ai@nbfc.in", "full_name": "Dual AI User", "password": "StrongPassword#2026"},
        )
        h = {"Authorization": f"Bearer {reg.json()['access_token']}"}
        org_id = client.post(
            "/api/v1/organizations",
            headers=h,
            json={"name": "Dual Server NBFC", "industry_category": "NBFC"},
        ).json()["org_id"]

        pdf = pymupdf.open()
        pg = pdf.new_page()
        pg.insert_text(
            (72, 72),
            "Information Security Policy: Personal data consent notice and CERT-In 6-hour cyber incident escalation.",
        )
        pdf_bytes = pdf.tobytes()
        pdf.close()

        up = client.post(
            "/api/v1/documents/upload",
            headers=h,
            data={"organization_id": org_id, "upload_mode": "GENERIC", "title": "Cyber & Data Privacy Policy"},
            files={"file": ("cyber_privacy.pdf", pdf_bytes, "application/pdf")},
        )
        assert up.status_code == 201, up.text
        doc_id = up.json()["document_id"]
        # Role-8 domain names "Information Security" & "Data Privacy" normalized cleanly to ["ITC", "DPP"]
        assert up.json()["ai_classification"]["suggested_domains"] == ["ITC", "DPP"]

        orch = client.post(f"/api/v1/documents/{doc_id}/orchestrate", headers=h, json={"top_k_rules": 3})
        assert orch.status_code == 200, orch.text
        assert orch.json()["evaluation_status"] == "COMPLETED"
        ev = client.get(f"/api/v1/documents/{doc_id}/evaluation", headers=h).json()
        assert ev["total_findings"] == 1
        assert ev["findings"][0]["rule_id"] == "CR-NBFC-ITC-005"
        assert ev["findings"][0]["finding_kind"] == "COMPLIANT"
        assert ev["findings"][0]["quote_verified"] is True
        assert "applicability_not_confirmed" in ev["findings"][0]["review_reasons"]
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
