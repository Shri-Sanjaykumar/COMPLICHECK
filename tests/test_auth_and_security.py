"""Security Tests: JWT Auth, RBAC, Tenant Isolation (IDOR), Magic-Byte Upload Guard, Security Headers."""

from __future__ import annotations


def _register_and_token(client, email: str, role: str = "org_user", org_id: str | None = None):
    res = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "full_name": "Test User",
            "password": "StrongPassword#2026",
            "role": role,
            "organization_id": org_id,
        },
    )
    assert res.status_code == 201, res.text
    return res.json()["access_token"], res.json()["user"]


def test_unauthenticated_requests_rejected_and_security_headers_present(client):
    res = client.get("/api/v1/organizations")
    assert res.status_code == 401
    assert res.headers.get("X-Content-Type-Options") == "nosniff"
    assert res.headers.get("X-Frame-Options") == "DENY"
    assert res.headers.get("Cache-Control") == "no-store"
    assert res.headers.get("X-Request-ID", "").startswith("REQ-")


def test_login_rate_limiter_blocks_bruteforce(client):
    email = "bruteforce_target@nbfc.in"
    _register_and_token(client, email)
    for _ in range(10):
        r = client.post("/api/v1/auth/login", json={"email": email, "password": "wrong-password"})
        assert r.status_code == 401
    blocked = client.post("/api/v1/auth/login", json={"email": email, "password": "wrong-password"})
    assert blocked.status_code == 429


def test_cross_organization_idor_blocked(client):
    tok_a, _ = _register_and_token(client, "org_a@nbfc.in")
    org_a = client.post(
        "/api/v1/organizations",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={"name": "Alpha NBFC Ltd", "industry_category": "NBFC"},
    )
    assert org_a.status_code == 201
    org_a_id = org_a.json()["org_id"]

    tok_b, _ = _register_and_token(client, "org_b@fintech.in")
    org_b = client.post(
        "/api/v1/organizations",
        headers={"Authorization": f"Bearer {tok_b}"},
        json={"name": "Beta Fintech Pvt", "industry_category": "Fintech"},
    )
    assert org_b.status_code == 201

    # Org B user must get 403 trying to view Org A's profile or dashboard
    resp = client.get(
        f"/api/v1/organizations/{org_a_id}",
        headers={"Authorization": f"Bearer {tok_b}"},
    )
    assert resp.status_code == 403


def test_rbac_blocks_org_user_from_audit_logs(client):
    tok, _ = _register_and_token(client, "regular_user@bpo.in")
    res = client.get("/api/v1/audit-logs", headers={"Authorization": f"Bearer {tok}"})
    assert res.status_code == 403


def test_upload_guard_rejects_disguised_pdf_and_bad_extension(client):
    tok, _ = _register_and_token(client, "upload_sec@nbfc.in")
    org = client.post(
        "/api/v1/organizations",
        headers={"Authorization": f"Bearer {tok}"},
        json={"name": "SecureSec NBFC", "industry_category": "NBFC"},
    ).json()

    # Fake .pdf without %PDF- magic header
    bad_pdf = client.post(
        "/api/v1/documents/upload",
        headers={"Authorization": f"Bearer {tok}"},
        data={"organization_id": org["org_id"], "upload_mode": "GENERIC"},
        files={"file": ("malware.pdf", b"#!/bin/sh\nrm -rf /", "application/pdf")},
    )
    assert bad_pdf.status_code == 400
    assert "Invalid PDF signature" in bad_pdf.json()["detail"]

    # Disallowed .exe extension
    bad_ext = client.post(
        "/api/v1/documents/upload",
        headers={"Authorization": f"Bearer {tok}"},
        data={"organization_id": org["org_id"], "upload_mode": "GENERIC"},
        files={"file": ("payload.exe", b"MZ1234", "application/octet-stream")},
    )
    assert bad_ext.status_code == 400
