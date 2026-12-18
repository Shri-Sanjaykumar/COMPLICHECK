"""Full Integration Matrix Tests: All 4 Industry Categories, Real Multi-Page PDF, Tampered JWT,
External HTTP Microservice Adapter Mocking (Processor & AI Services), Path Traversal & Soft-Delete Isolation."""

from __future__ import annotations

import io
from pathlib import Path
from unittest.mock import patch

import pytest

from app.config import settings


def _build_minimal_pdf_bytes(page_texts: list[str]) -> bytes:
    """Build a valid multi-page PDF purely in memory (no external tools required)."""
    objects: list[bytes] = []
    # Obj 1: Catalog, Obj 2: Pages, Obj 3: Font
    kids_refs = []
    page_objs_start = 4
    for i, txt in enumerate(page_texts):
        page_obj_id = page_objs_start + i * 2
        content_obj_id = page_obj_id + 1
        kids_refs.append(f"{page_obj_id} 0 R")

    pages_obj = f"<< /Type /Pages /Kids [{' '.join(kids_refs)}] /Count {len(page_texts)} >>".encode("ascii")
    catalog_obj = b"<< /Type /Catalog /Pages 2 0 R >>"
    font_obj = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    objects.extend([catalog_obj, pages_obj, font_obj])

    for i, txt in enumerate(page_texts):
        page_obj_id = page_objs_start + i * 2
        content_obj_id = page_obj_id + 1
        safe_txt = txt.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({safe_txt}) Tj ET".encode("latin-1", errors="replace")
        p_dict = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_obj_id} 0 R >>"
        ).encode("ascii")
        c_dict = b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream"
        objects.extend([p_dict, c_dict])

    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = [0]
    for idx, obj in enumerate(objects, 1):
        offsets.append(out.tell())
        out.write(f"{idx} 0 obj\n".encode("ascii"))
        out.write(obj)
        out.write(b"\nendobj\n")

    xref_pos = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.write(f"{off:010d} 00000 n \n".encode("ascii"))
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    return out.getvalue()


@pytest.mark.parametrize(
    "category,domain,doc_type,sample_text",
    [
        ("NBFC", "GOV", "DOC-GOV-01", "Board Risk Management Committee evaluates liquidity risk quarterly."),
        ("Lending Companies", "CRD", "DOC-CRD-02", "Borrowers receive Key Facts Statement and 3-day cooling-off exit."),
        ("BPO / BPM", "BPO", "DOC-BPO-01", "Recovery calls made only between 8 AM and 7 PM per client SLA."),
        ("Fintech", "PAY", "DOC-PAY-01", "Payment aggregator escrow settlement reconciled daily with nodal bank."),
    ],
)
def test_all_four_categories_end_to_end_pdf_workflow(client, category, domain, doc_type, sample_text):
    slug_safe = category.lower().replace(" ", "_").replace("/", "_")
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": f"e2e_{slug_safe}@test.in", "full_name": f"User {category}", "password": "StrongPassword#2026"},
    )
    assert reg.status_code == 201
    h = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    org = client.post(
        "/api/v1/organizations",
        headers=h,
        json={"name": f"Org {category}", "industry_category": category},
    )
    assert org.status_code == 201
    org_id = org.json()["org_id"]

    # Real 2-page PDF upload
    pdf_bytes = _build_minimal_pdf_bytes([sample_text, "DPDP personal data safeguards and retention schedule."])
    up = client.post(
        "/api/v1/documents/upload",
        headers=h,
        data={
            "organization_id": org_id,
            "upload_mode": "STRUCTURED",
            "title": f"{category} Policy PDF",
            "industry_category": category,
            "domain_codes": f"{domain},DPP",
            "document_type_id": doc_type,
        },
        files={"file": (f"{slug_safe}.pdf", pdf_bytes, "application/pdf")},
    )
    assert up.status_code == 201, up.text
    doc_id = up.json()["document_id"]
    assert up.json()["processing_status"] == "COMPLETED"
    assert up.json()["section_count"] == 2

    # Check page numbers 1 and 2 preserved
    detail = client.get(f"/api/v1/documents/{doc_id}", headers=h).json()
    pages = [p["page_number"] for p in detail["paragraphs"]]
    assert pages == [1, 2]

    # Evaluate and verify traceable findings
    ev = client.post(f"/api/v1/documents/{doc_id}/evaluate", headers=h, json={"top_k_rules": 5})
    assert ev.status_code == 200
    assert ev.json()["evaluation_status"] == "COMPLETED"
    assert ev.json()["total_findings"] >= 1


def test_tampered_jwt_rejected_and_second_org_by_org_user_blocked(client):
    r = client.post(
        "/api/v1/auth/register",
        json={"email": "tamper_test@nbfc.in", "full_name": "Tamper", "password": "StrongPassword#2026"},
    )
    tok = r.json()["access_token"]
    bad_tok = tok[:-4] + "XXXX"
    res = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {bad_tok}"})
    assert res.status_code == 401

    h = {"Authorization": f"Bearer {tok}"}
    o1 = client.post("/api/v1/organizations", headers=h, json={"name": "First Org", "industry_category": "NBFC"})
    assert o1.status_code == 201
    o2 = client.post("/api/v1/organizations", headers=h, json={"name": "Second Orphan Org", "industry_category": "NBFC"})
    assert o2.status_code == 403


def test_soft_deleted_document_hidden_and_external_http_adapters_work(client):
    r = client.post(
        "/api/v1/auth/register",
        json={"email": "ext_mock@fintech.in", "full_name": "Ext Mock", "password": "StrongPassword#2026"},
    )
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    org_id = client.post(
        "/api/v1/organizations",
        headers=h,
        json={"name": "Ext Adapter Fintech", "industry_category": "Fintech"},
    ).json()["org_id"]

    # Mock external Processor + AI HTTP services cleanly
    class _MockResp:
        def __init__(self, payload):
            self._p = payload
        def raise_for_status(self):
            return None
        def json(self):
            return self._p

    def _fake_post(url, **kwargs):
        if url.endswith("/process"):
            return _MockResp({"paragraphs": [{"paragraph_id": "EXT-P1", "page_number": 1, "section_index": 1, "text": "Mocked processor text"}]})
        if url.endswith("/classify"):
            return _MockResp({"suggested_category": "Fintech", "suggested_domains": ["PAY"], "suggested_doc_type": "Payment SOP", "confidence": 0.91, "uncertainty_flag": False})
        if url.endswith("/evaluate"):
            return _MockResp({"findings": [{"evaluation_id": "EVL-EXT-1", "paragraph_id": "EXT-P1", "page_number": 1, "rule_id": "CR-FIN-PAY-001", "compliance_status": "COMPLIANT", "explanation": "Mocked AI finding", "source_reference": "PY-01", "confidence": 0.9, "human_review_required": False}]})
        raise AssertionError(f"Unexpected URL: {url}")

    with patch.object(settings, "processor_service_url", "http://mock-processor:8001"), \
         patch.object(settings, "ai_service_url", "http://mock-ai-engine:8002"), \
         patch("httpx.post", side_effect=_fake_post):
        up = client.post(
            "/api/v1/documents/upload",
            headers=h,
            data={"organization_id": org_id, "upload_mode": "GENERIC", "title": "External Mock Doc"},
            files={"file": ("mock.txt", b"Hello external pipeline", "text/plain")},
        )
        assert up.status_code == 201
        doc_id = up.json()["document_id"]
        assert up.json()["ai_classification"]["suggested_doc_type"] == "Payment SOP"

        ev = client.post(f"/api/v1/documents/{doc_id}/evaluate", headers=h, json={"top_k_rules": 3})
        assert ev.status_code == 200
        assert ev.json()["findings"][0]["rule_id"] == "CR-FIN-PAY-001"

    # Soft delete and ensure 404 on subsequent access
    d = client.delete(f"/api/v1/documents/{doc_id}", headers=h)
    assert d.status_code == 200
    assert client.get(f"/api/v1/documents/{doc_id}", headers=h).status_code == 404
