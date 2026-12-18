"""Phase 2 Tests: Async Background Jobs, Secure Download, Segregation-of-Duties Reviewer Sign-Off, and Export."""

from __future__ import annotations


def test_async_upload_and_async_evaluation_workflow(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "phase2_org@fintech.in",
            "full_name": "Phase2 Org User",
            "password": "StrongPassword#2026",
            "role": "org_user",
        },
    )
    assert reg.status_code == 201
    tok = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    org = client.post(
        "/api/v1/organizations",
        headers=headers,
        json={"name": "Phase2 Fintech Ltd", "industry_category": "Fintech"},
    ).json()

    # 1. Async upload (BackgroundTasks runs in TestClient before response completes)
    up = client.post(
        "/api/v1/documents/upload",
        headers=headers,
        data={
            "organization_id": org["org_id"],
            "upload_mode": "GENERIC",
            "title": "Async Payment & Privacy SOP",
            "async_mode": "true",
        },
        files={"file": ("async_sop.txt", b"Payment aggregator escrow reconciliation and DPDP consent notice.", "text/plain")},
    )
    assert up.status_code == 201
    doc_id = up.json()["document_id"]

    # Poll status -> COMPLETED
    st = client.get(f"/api/v1/documents/{doc_id}/status", headers=headers)
    assert st.status_code == 200
    assert st.json()["processing_status"] == "COMPLETED"
    assert st.json()["section_count"] == 1

    # 2. Async evaluation
    ev_req = client.post(
        f"/api/v1/documents/{doc_id}/evaluate",
        headers=headers,
        json={"top_k_rules": 3, "async_mode": True},
    )
    assert ev_req.status_code == 200

    st2 = client.get(f"/api/v1/documents/{doc_id}/status", headers=headers)
    assert st2.status_code == 200
    assert st2.json()["evaluation_status"] == "COMPLETED"


def test_secure_download_reviewer_signoff_and_export(client):
    # Create Org A user
    reg_u = client.post(
        "/api/v1/auth/register",
        json={
            "email": "dl_user@nbfc.in",
            "full_name": "DL User",
            "password": "StrongPassword#2026",
            "role": "org_user",
        },
    )
    u_headers = {"Authorization": f"Bearer {reg_u.json()['access_token']}"}
    org = client.post(
        "/api/v1/organizations",
        headers=u_headers,
        json={"name": "Download Guard NBFC", "industry_category": "NBFC"},
    ).json()

    up = client.post(
        "/api/v1/documents/upload",
        headers=u_headers,
        data={
            "organization_id": org["org_id"],
            "upload_mode": "STRUCTURED",
            "title": "Cyber Incident SOP",
            "industry_category": "NBFC",
            "domain_codes": "ITC",
        },
        files={"file": ("incident_sop.txt", b"CERT-In cyber incident response plan and SIEM monitoring.", "text/plain")},
    )
    assert up.status_code == 201
    doc_id = up.json()["document_id"]

    # 1. Owning org can download
    dl_ok = client.get(f"/api/v1/documents/{doc_id}/download?disposition=attachment", headers=u_headers)
    assert dl_ok.status_code == 200
    assert b"CERT-In cyber incident response plan" in dl_ok.content

    # 2. Other org user is blocked (403) from downloading
    reg_other = client.post(
        "/api/v1/auth/register",
        json={
            "email": "other_dl@bpo.in",
            "full_name": "Other Org",
            "password": "StrongPassword#2026",
            "role": "org_user",
        },
    )
    other_headers = {"Authorization": f"Bearer {reg_other.json()['access_token']}"}
    dl_blocked = client.get(f"/api/v1/documents/{doc_id}/download", headers=other_headers)
    assert dl_blocked.status_code == 403

    # 3. Evaluate and verify segregation of duties on finding review
    ev = client.post(f"/api/v1/documents/{doc_id}/evaluate", headers=u_headers, json={"top_k_rules": 3}).json()
    assert ev["total_findings"] >= 1
    eval_id = ev["findings"][0]["evaluation_id"]

    # org_user CANNOT review/clear their own findings (403)
    bad_rev = client.patch(
        f"/api/v1/documents/{doc_id}/evaluations/{eval_id}/review",
        headers=u_headers,
        json={"compliance_status": "COMPLIANT", "reviewer_notes": "Self-approved"},
    )
    assert bad_rev.status_code == 403

    # Admin provisions a Compliance Reviewer (public /register blocks self-assigning reviewer)
    boot = client.post(
        "/api/v1/auth/bootstrap-admin",
        json={
            "email": "admin_boot@complicheck.in",
            "full_name": "System Admin",
            "password": "StrongPassword#2026",
            "role": "admin",
        },
    )
    if boot.status_code == 201:
        admin_tok = boot.json()["access_token"]
    else:
        admin_tok = client.post(
            "/api/v1/auth/login",
            json={"email": "admin_boot@complicheck.in", "password": "StrongPassword#2026"},
        ).json()["access_token"]

    reg_rev = client.post(
        "/api/v1/auth/users",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={
            "email": "sme_reviewer@complicheck.in",
            "full_name": "Compliance Reviewer",
            "password": "StrongPassword#2026",
            "role": "reviewer",
        },
    )
    assert reg_rev.status_code == 201, reg_rev.text
    rev_headers = {"Authorization": f"Bearer {reg_rev.json()['access_token']}"}
    ok_rev = client.patch(
        f"/api/v1/documents/{doc_id}/evaluations/{eval_id}/review",
        headers=rev_headers,
        json={
            "compliance_status": "COMPLIANT",
            "reviewer_notes": "Verified SIEM logs independently",
            "human_review_required": False,
        },
    )
    assert ok_rev.status_code == 200
    assert ok_rev.json()["reviewed_by"] == "sme_reviewer@complicheck.in"

    # 4. CSV & JSON export
    csv_res = client.get(f"/api/v1/documents/{doc_id}/evaluation/export?format=csv", headers=u_headers)
    assert csv_res.status_code == 200
    assert "Evaluation ID,Document ID" in csv_res.text

    json_res = client.get(f"/api/v1/documents/{doc_id}/evaluation/export?format=json", headers=u_headers)
    assert json_res.status_code == 200
    assert json_res.json()["document_id"] == doc_id
