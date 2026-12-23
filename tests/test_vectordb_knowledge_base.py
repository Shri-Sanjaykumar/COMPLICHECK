"""Tests for Normalized Database Tables, Master Workbook Import & Vector Rule Retrieval."""

from __future__ import annotations


def test_regulatory_sources_and_ambiguity_log_seeded(client):
    src_res = client.get("/api/v1/kb/sources")
    assert src_res.status_code == 200
    assert len(src_res.json()) >= 30

    amb_res = client.get("/api/v1/kb/ambiguities")
    assert amb_res.status_code == 200
    assert len(amb_res.json()) >= 20


def test_rule_full_traceability_with_applicability_and_evidence(client):
    res = client.get("/api/v1/kb/rules/CR-NBFC-GOV-002")
    assert res.status_code == 200
    data = res.json()
    assert data["rule"]["rule_id"] == "CR-NBFC-GOV-002"
    assert len(data["applicability_by_category"]) == 4
    assert len(data["evidence_mappings"]) >= 1


def test_vector_semantic_rule_search(client):
    res = client.post(
        "/api/v1/kb/rules/search",
        json={
            "query_text": "Cyber incident must be reported to CERT-In within 6 hours and SIEM logs preserved",
            "industry_category": "NBFC",
            "domain_codes": ["ITC"],
            "top_k": 5,
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["count"] >= 1
    rule_ids = [r["rule_id"] for r in data["results"]]
    assert any("ITC" in rid for rid in rule_ids)
    assert data["results"][0]["similarity_score"] > 0
    assert data["results"][0]["official_source_url"]


def test_validated_v1_1_classification_fields_and_flagging(client):
    res = client.get("/api/v1/taxonomy/rules?limit=200")
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 113
    classes = {r["requirement_classification"] for r in body["rules"]}
    assert "Applicable" in classes
    assert "Conditional" in classes
    assert "Uncertain / Flagged for Verification" in classes
    dpp_detail = client.get("/api/v1/kb/rules/CR-GEN-DPP-001").json()
    assert dpp_detail["rule"]["requirement_classification"] == "Uncertain / Flagged for Verification"
    assert dpp_detail["rule"]["validation_date"] == "18-Dec-2026"
    assert dpp_detail["rule"]["clause_text"]


def test_hybrid_bm25_rrf_modes_retrieval_logs_and_evaluation_trace(client):
    # Test dense, sparse (BM25), and hybrid RRF modes directly
    for mode in ("hybrid", "dense", "sparse"):
        sr = client.post(
            "/api/v1/kb/rules/search",
            json={
                "query_text": "Cyber incident reporting to CERT-In within 6 hours and SIEM logs",
                "industry_category": "NBFC",
                "domain_codes": ["ITC"],
                "top_k": 3,
                "mode": mode,
            },
        )
        assert sr.status_code == 200
        body = sr.json()
        assert body["mode"] == mode
        assert body["retrieval_log_id"].startswith("RTV-")
        assert body["count"] >= 1
        assert "rrf_score" in body["results"][0]
        assert "bm25_score" in body["results"][0]
        assert body["results"][0]["clause_text"]

    # Register user, create org, upload document, orchestrate, and trace evaluation end-to-end
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "trace.verify@nbfc.in",
            "full_name": "Trace Verifier",
            "password": "StrongPassword#2026",
            "role": "org_user",
        },
    )
    assert reg.status_code == 201
    h = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    oid = client.post("/api/v1/organizations", headers=h, json={"name": "Trace NBFC", "industry_category": "NBFC"}).json()["org_id"]
    up = client.post(
        "/api/v1/documents/upload",
        headers=h,
        data={"organization_id": oid, "upload_mode": "STRUCTURED", "title": "Cyber Charter", "domain_codes": "ITC"},
        files={"file": ("cyber.txt", b"Cyber incident reporting to CERT-In within 6 hours is enforced.", "text/plain")},
    )
    assert up.status_code == 201
    doc_id = up.json()["document_id"]

    ev = client.post(f"/api/v1/documents/{doc_id}/evaluate", headers=h, json={"top_k_rules": 3})
    assert ev.status_code == 200
    finding = ev.json()["findings"][0]
    assert finding["retrieval_log_id"]
    assert finding["quote_verified"] is True
    assert finding["evidence_quote"]

    tr = client.get(f"/api/v1/documents/{doc_id}/evaluations/{finding['evaluation_id']}/trace", headers=h)
    assert tr.status_code == 200
    trace = tr.json()
    assert trace["evaluation"]["quote_verified"] is True
    assert trace["paragraph"]["text"]
    assert trace["rule"]["clause_text"]
    assert trace["retrieval_log"]["log_id"] == finding["retrieval_log_id"]
