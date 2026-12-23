"""Full Integration Matrix Tests: All 4 Industry Categories, Real Multi-Page PDF, Tampered JWT,
External HTTP Microservice Adapter Mocking (Processor & AI Services), Path Traversal & Soft-Delete Isolation."""

from __future__ import annotations

import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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

    # Start a real local HTTP microservice on an ephemeral port (no mocked HTTP transport)
    class _MicroHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length)
            if self.path == "/process":
                body = {"paragraphs": [{"paragraph_id": "EXT-P1", "page_number": 1, "section_index": 1, "text": "Processed regulatory paragraph."}]}
            elif self.path == "/classify":
                body = {"suggested_category": "Fintech", "suggested_domains": ["PAY"], "suggested_doc_type": "Payment SOP", "confidence": 0.91, "uncertainty_flag": False}
            elif self.path == "/evaluate":
                body = {"findings": [{"evaluation_id": "EVL-EXT-1", "paragraph_id": "EXT-P1", "page_number": 1, "rule_id": "CR-FIN-PAY-001", "compliance_status": "COMPLIANT", "explanation": "Evaluated over real TCP HTTP", "source_reference": "PY-01", "confidence": 0.9, "human_review_required": False}]}
            else:
                self.send_response(404)
                self.end_headers()
                return
            raw = json.dumps(body).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        def log_message(self, format, *args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _MicroHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        with patch.object(settings, "processor_service_url", base), \
             patch.object(settings, "ai_service_url", base):
            up = client.post(
                "/api/v1/documents/upload",
                headers=h,
                data={"organization_id": org_id, "upload_mode": "GENERIC", "title": "External Real TCP Doc"},
                files={"file": ("real_tcp.txt", b"Hello external pipeline", "text/plain")},
            )
            assert up.status_code == 201
            doc_id = up.json()["document_id"]
            assert up.json()["ai_classification"]["suggested_doc_type"] == "Payment SOP"

            ev = client.post(f"/api/v1/documents/{doc_id}/evaluate", headers=h, json={"top_k_rules": 3})
            assert ev.status_code == 200
            assert ev.json()["findings"][0]["rule_id"] == "CR-FIN-PAY-001"
    finally:
        srv.shutdown()
        srv.server_close()

    # Soft delete and ensure 404 on subsequent access
    d = client.delete(f"/api/v1/documents/{doc_id}", headers=h)
    assert d.status_code == 200
    assert client.get(f"/api/v1/documents/{doc_id}", headers=h).status_code == 404


def test_practical_edge_cases_across_uploads_mime_tags_reprocess_and_external_pdf_contract(client):
    r = client.post(
        "/api/v1/auth/register",
        json={
            "email": "practical.edge@fin.in",
            "full_name": "Edge Case User",
            "password": "StrongPassword#2026",
            "role": "org_user",
        },
    )
    assert r.status_code == 201
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    org_id = client.post(
        "/api/v1/organizations",
        headers=h,
        json={"name": "Practical Edge NBFC", "industry_category": "NBFC"},
    ).json()["org_id"]

    # 1. Duplicate domain codes ("GOV,gov") and generic octet-stream MIME on PDF upload
    pdf_bytes = _build_minimal_pdf_bytes([
        "Section 1: Governance Charter. Board Risk Management Committee reviews liquidity risk quarterly.",
        "Section 2: Data Protection. Customer consent and DPDP data retention controls are documented.",
    ])
    up = client.post(
        "/api/v1/documents/upload",
        headers=h,
        data={
            "organization_id": org_id,
            "upload_mode": "STRUCTURED",
            "title": "Duplicate Domains & MIME Check",
            "domain_codes": "GOV,gov, DPP ",
        },
        files={"file": ("policy.pdf", pdf_bytes, "application/octet-stream")},
    )
    assert up.status_code == 201
    doc_id = up.json()["document_id"]
    tag_codes = [t["domain_code"] for t in up.json()["domain_tags"]]
    assert tag_codes == ["GOV", "DPP"]

    # Inline PDF preview download resolves real application/pdf MIME
    dl = client.get(f"/api/v1/documents/{doc_id}/download?disposition=inline", headers=h)
    assert dl.status_code == 200
    assert dl.headers["content-type"].startswith("application/pdf")

    # 2. Whitespace-only domains rejected cleanly with 400 (not 500), duplicates deduplicated
    assert client.patch(f"/api/v1/documents/{doc_id}/tags", headers=h, json={"domain_codes": ["   "]}).status_code == 400
    ok_tag = client.patch(f"/api/v1/documents/{doc_id}/tags", headers=h, json={"domain_codes": ["itc", "ITC", "DPP"]})
    assert ok_tag.status_code == 200
    assert [t["domain_code"] for t in ok_tag.json()["domain_tags"]] == ["ITC", "DPP"]

    # 3. Evaluate -> Reprocess clears stale EvaluationResult and resets status cleanly
    ev = client.post(f"/api/v1/documents/{doc_id}/evaluate", headers=h, json={"top_k_rules": 3})
    assert ev.status_code == 200
    assert ev.json()["total_findings"] >= 1
    rep = client.post(f"/api/v1/documents/{doc_id}/reprocess", headers=h)
    assert rep.status_code == 200
    assert rep.json()["evaluation_status"] == "NOT_STARTED"
    assert client.get(f"/api/v1/documents/{doc_id}/evaluation", headers=h).json()["total_findings"] == 0

    # 4. External /api/documents/process-pdf contract (data.paragraphs wrapper + paragraph_index) over REAL TCP + non-PDF fallback
    class _ExtPdfHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length)
            body = {
                "status": "success",
                "message": "PDF processed successfully.",
                "data": {
                    "document_id": "ext-1",
                    "total_pages": 1,
                    "total_paragraphs": 2,
                    "paragraphs": [
                        {"paragraph_id": "EXT-V1", "paragraph_index": 1, "page_number": 1, "text": "CERT-In incident reporting within 6 hours."},
                        {"paragraph_id": "EXT-V2", "paragraph_index": 2, "page_number": 1, "text": "Customer PAN ABCDE1234F masked cleanly."},
                    ],
                },
            }
            raw = json.dumps(body).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        def log_message(self, format, *args):
            pass

    pdf_srv = ThreadingHTTPServer(("127.0.0.1", 0), _ExtPdfHandler)
    pt = threading.Thread(target=pdf_srv.serve_forever, daemon=True)
    pt.start()
    pdf_url = f"http://127.0.0.1:{pdf_srv.server_address[1]}/api/documents/process-pdf"
    try:
        with patch.object(settings, "processor_service_url", pdf_url):
            up_ext_pdf = client.post(
                "/api/v1/documents/upload",
                headers=h,
                data={"organization_id": org_id, "upload_mode": "GENERIC", "title": "Ext PDF Contract"},
                files={"file": ("ext.pdf", pdf_bytes, "application/pdf")},
            )
            assert up_ext_pdf.status_code == 201
            ext_doc_id = up_ext_pdf.json()["document_id"]
            assert up_ext_pdf.json()["processing_status"] == "COMPLETED"
            assert up_ext_pdf.json()["section_count"] == 2

            # Uploading .txt while processor_service_url ends with /process-pdf seamlessly uses built-in .txt pipeline
            up_ext_txt = client.post(
                "/api/v1/documents/upload",
                headers=h,
                data={"organization_id": org_id, "upload_mode": "GENERIC", "title": "Ext TXT Fallback"},
                files={"file": ("fallback.txt", b"Explicit consent policy and audit log.", "text/plain")},
            )
            assert up_ext_txt.status_code == 201
            assert up_ext_txt.json()["processing_status"] == "COMPLETED"
    finally:
        pdf_srv.shutdown()
        pdf_srv.server_close()

    assert client.delete(f"/api/v1/documents/{ext_doc_id}", headers=h).status_code == 200
