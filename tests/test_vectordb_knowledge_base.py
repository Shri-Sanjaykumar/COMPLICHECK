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
