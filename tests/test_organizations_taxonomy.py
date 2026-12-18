"""Tests for Taxonomy (4 Categories, 12 Domains, 5-Level Hierarchy, Generic Options) & 113 Master Rules."""

from __future__ import annotations


def test_four_industry_categories_and_twelve_domains(client):
    cats = client.get("/api/v1/taxonomy/categories")
    assert cats.status_code == 200
    cat_codes = {c["code"] for c in cats.json()}
    assert cat_codes == {"NBFC", "Lending Companies", "BPO / BPM", "Fintech"}

    doms = client.get("/api/v1/taxonomy/domains")
    assert doms.status_code == 200
    assert len(doms.json()) == 12


def test_document_hierarchy_always_includes_generic_and_other_options(client):
    res = client.get("/api/v1/taxonomy/document-hierarchy?category=NBFC&domain=DPP")
    assert res.status_code == 200
    all_ids = {
        dt["doc_type_id"]
        for grp in res.json()["groups"]
        for dt in grp["document_types"]
    }
    assert "DOC-DPP-01" in all_ids
    assert "OTHER_ORG_SPECIFIC" in all_ids
    assert "GENERIC_UPLOAD" in all_ids


def test_master_compliance_rules_seeded_from_xlsx(client):
    res = client.get("/api/v1/taxonomy/rules?category=NBFC&limit=200")
    assert res.status_code == 200
    assert res.json()["total"] >= 100
