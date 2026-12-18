"""Adversarial Tests Proving Real Security, Logic & Integration Bugs Before Fixes."""

from __future__ import annotations

import json


def test_bug1_self_registration_must_not_grant_admin_or_reviewer_role(client):
    """Any public caller passing role='admin' must NOT get an admin token."""
    res = client.post(
        "/api/v1/auth/register",
        json={
            "email": "attacker_admin@evil.com",
            "full_name": "Evil Attacker",
            "password": "StrongPassword#2026",
            "role": "admin",
        },
    )
    assert res.status_code in {403, 400}, f"SECURITY BUG: self-registered as admin! status={res.status_code}"


def test_bug2_self_registration_must_not_attach_to_existing_organization(client):
    """Attacker registering with victim's organization_id must NOT join victim's org."""
    r1 = client.post(
        "/api/v1/auth/register",
        json={"email": "victim@nbfc.in", "full_name": "Victim", "password": "StrongPassword#2026"},
    )
    assert r1.status_code == 201
    v_tok = r1.json()["access_token"]
    org = client.post(
        "/api/v1/organizations",
        headers={"Authorization": f"Bearer {v_tok}"},
        json={"name": "Victim Confidential NBFC", "industry_category": "NBFC"},
    ).json()

    r2 = client.post(
        "/api/v1/auth/register",
        json={
            "email": "hijacker@evil.com",
            "full_name": "Hijacker",
            "password": "StrongPassword#2026",
            "organization_id": org["org_id"],
        },
    )
    assert r2.status_code in {403, 400}, f"SECURITY BUG: attached to victim org {org['org_id']}!"


def test_bug4_taxonomy_rules_filter_supports_domain_codes_like_DPP_and_ITC(client):
    """GET /api/v1/taxonomy/rules?domain=DPP should return Data Privacy rules, not 0."""
    res = client.get("/api/v1/taxonomy/rules?domain=DPP")
    assert res.status_code == 200
    assert res.json()["total"] > 0, "LOGIC BUG: domain code 'DPP' returned 0 rules!"


def test_bug5_negated_compliant_policy_must_not_be_flagged_non_compliant(client):
    """A compliant policy saying 'no calls after 7 pm' must NOT trigger NON_COMPLIANT false positive."""
    r = client.post(
        "/api/v1/auth/register",
        json={"email": "negtest@nbfc.in", "full_name": "Neg Test", "password": "StrongPassword#2026"},
    )
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    org = client.post(
        "/api/v1/organizations",
        headers=h,
        json={"name": "Negation Test NBFC", "industry_category": "NBFC"},
    ).json()

    up = client.post(
        "/api/v1/documents/upload",
        headers=h,
        data={
            "organization_id": org["org_id"],
            "upload_mode": "STRUCTURED",
            "title": "Compliant Recovery Policy",
            "industry_category": "NBFC",
            "domain_codes": "CRD",
            "document_type_id": "DOC-CRD-04",
        },
        files={
            "file": (
                "compliant_recovery.txt",
                b"Recovery calls are permitted only between 8 AM and 7 PM. No calls after 7 pm are allowed. No pool account is used.",
                "text/plain",
            )
        },
    ).json()

    ev = client.post(
        f"/api/v1/documents/{up['document_id']}/evaluate",
        headers=h,
        json={"top_k_rules": 5},
    ).json()
    assert ev["summary"]["NON_COMPLIANT"] == 0, f"FALSE POSITIVE BUG: {ev['findings']}"


def test_bug6_whitespace_only_upload_must_mark_processing_failed_not_completed(client):
    """Whitespace-only .txt has 0 paragraphs and must NOT falsely report processing_status='COMPLETED'."""
    r = client.post(
        "/api/v1/auth/register",
        json={"email": "emptyfile@bpo.in", "full_name": "Empty Test", "password": "StrongPassword#2026"},
    )
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    org = client.post(
        "/api/v1/organizations",
        headers=h,
        json={"name": "Empty File BPO", "industry_category": "BPO / BPM"},
    ).json()

    up = client.post(
        "/api/v1/documents/upload",
        headers=h,
        data={"organization_id": org["org_id"], "upload_mode": "GENERIC", "title": "Blank Text"},
        files={"file": ("blank.txt", b"   \n\n\t   ", "text/plain")},
    ).json()
    assert up["processing_status"] == "FAILED", f"LOGIC BUG: blank file marked {up['processing_status']} with {up['section_count']} sections!"
