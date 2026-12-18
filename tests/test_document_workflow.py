"""End-to-End Tests: Structured Upload, Generic Upload, Multi-Domain Tags, AI Confirm & Evaluation."""

from __future__ import annotations


def test_complete_structured_and_generic_document_workflow(client):
    # 1. Register & login user
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "lead_nbfc@apex.in",
            "full_name": "Compliance Lead",
            "password": "SecurePass#999",
            "role": "org_user",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # 2. Register NBFC organization
    org = client.post(
        "/api/v1/organizations",
        headers=headers,
        json={
            "name": "Apex Consumer Finance Ltd",
            "industry_category": "NBFC",
            "subcategory": "NBFC-ICC",
        },
    )
    assert org.status_code == 201
    org_id = org.json()["org_id"]

    # 3. Structured Document Upload (with multi-domain tags + PII test)
    policy_txt = (
        b"Section 1: Board-approved Risk Management Committee evaluates liquidity risk quarterly.\n\n"
        b"Section 2: Customer contact 9876543210 and PAN ABCDE1234F must be protected under DPDP safeguards.\n\n"
        b"Section 3: Recovery calls are permitted only between 8 AM and 7 PM; no calls after 7 pm."
    )
    up_struct = client.post(
        "/api/v1/documents/upload",
        headers=headers,
        data={
            "organization_id": org_id,
            "upload_mode": "STRUCTURED",
            "title": "NBFC Governance & Recovery Policy",
            "industry_category": "NBFC",
            "domain_codes": "GOV,CRD",
            "document_type_id": "DOC-GOV-02",
        },
        files={"file": ("governance_policy.txt", policy_txt, "text/plain")},
    )
    assert up_struct.status_code == 201, up_struct.text
    s_doc = up_struct.json()
    assert s_doc["processing_status"] == "COMPLETED"
    assert s_doc["section_count"] == 3
    assert len(s_doc["domain_tags"]) == 2

    # 4. Generic Document Upload (not in dropdown -> AI suggests classification -> user confirms)
    generic_txt = (
        b"Our organization maintains a CERT-In cyber incident response plan and MFA access control.\n\n"
        b"Personal data retention and consent notices are reviewed annually by the Data Protection Officer."
    )
    up_gen = client.post(
        "/api/v1/documents/upload",
        headers=headers,
        data={
            "organization_id": org_id,
            "upload_mode": "GENERIC",
            "title": "Custom Internal Cyber & Privacy Standard",
            "custom_description": "Internal security & privacy handbook",
        },
        files={"file": ("custom_cyber_privacy.txt", generic_txt, "text/plain")},
    )
    assert up_gen.status_code == 201, up_gen.text
    g_doc = up_gen.json()
    assert g_doc["upload_mode"] == "GENERIC"
    assert g_doc["classification_status"] == "AI_SUGGESTED_NEEDS_CONFIRMATION"
    assert len(g_doc["ai_classification"]["suggested_domains"]) >= 1

    # Explicitly trigger standalone AI classification endpoint (#6)
    re_cls = client.post(f"/api/v1/documents/{g_doc['document_id']}/classify", headers=headers)
    assert re_cls.status_code == 200
    assert re_cls.json()["classification_status"] == "AI_SUGGESTED_NEEDS_CONFIRMATION"

    # Confirm AI classification
    conf = client.post(
        f"/api/v1/documents/{g_doc['document_id']}/classification/confirm",
        headers=headers,
        json={
            "confirmed_category": "NBFC",
            "confirmed_domains": ["ITC", "DPP"],
            "confirmed_doc_type": "DOC-ITC-01",
            "accept_ai_suggestion": True,
            "reviewer_notes": "Confirmed by compliance team",
        },
    )
    assert conf.status_code == 200
    assert conf.json()["classification_status"] == "CONFIRMED"

    # 5. Evaluate document paragraphs against Master Rules
    ev = client.post(
        f"/api/v1/documents/{s_doc['document_id']}/evaluate",
        headers=headers,
        json={"top_k_rules": 5},
    )
    assert ev.status_code == 200
    ev_data = ev.json()
    assert ev_data["evaluation_status"] == "COMPLETED"
    assert ev_data["total_findings"] >= 1
    first_f = ev_data["findings"][0]
    assert "rule_id" in first_f and "paragraph_id" in first_f and "page_number" in first_f

    # 6. Check lightweight status polling + organization dashboard
    st = client.get(f"/api/v1/documents/{s_doc['document_id']}/status", headers=headers)
    assert st.status_code == 200
    assert st.json()["evaluation_status"] == "COMPLETED"

    dash = client.get(f"/api/v1/organizations/{org_id}/dashboard", headers=headers)
    assert dash.status_code == 200
    assert dash.json()["documents_total"] == 2
