# Security Controls & Setup Guide

## Implemented Security Controls
1. **Password Hashing (`app/security/auth.py`):** Per-user 16-byte random salt with `PBKDF2-HMAC-SHA256` (200,000 iterations) and constant-time comparison (`hmac.compare_digest`).
2. **JWT Authentication & RBAC (`app/security/auth.py`):** Signed HS256 Bearer tokens with configurable expiry (`COMPLICHECK_JWT_EXPIRE_MINUTES`). Roles: `org_user`, `reviewer`, `admin`.
3. **Cross-Organization / IDOR Protection (`app/security/tenant.py`):** `enforce_org_access()` verifies `user.organization_id == target_org_id` for `org_user`; mismatched requests return `HTTP 403` and log `ACCESS_DENIED_CROSS_TENANT` in `audit_logs`.
4. **Upload Hardening (`app/security/upload_guard.py`):**
   - Filename sanitization (blocks path traversal).
   - UUID-based storage paths inside per-organization directories.
   - Strict extension allowlist (`.pdf`, `.docx`, `.txt`, `.md`) + **magic-byte verification** (`%PDF-`, `PK\x03\x04`, valid UTF-8 without null bytes).
   - 20 MB upload cap (`413 Payload Too Large` on excess).
   - Raw SHA-256 checksum recorded for every file.
5. **PII Redaction (`app/security/pii_redactor.py`):** Masks Indian Aadhaar, PAN, IFSC, phone numbers, and emails in `redacted_text` before forwarding paragraphs to AI services.
6. **HTTP Security Headers (`app/security/headers.py`) & CORS:** `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, and strict origin allowlist for the frontend web application.
7. **Immutable Audit Trail (`audit_logs`):** Logs user registrations, logins/failures, org creation, uploads, tag edits, classification confirmations, evaluations, deletes, and cross-tenant access denials.
8. **Privilege-Escalation & Tenant-Join Hardening (`app/api/routes/auth.py`, `organizations.py`):** Public `POST /api/v1/auth/register` enforces `role="org_user"` and `organization_id=None` (`403` otherwise); elevated roles (`reviewer`, `admin`) require one-time `POST /api/v1/auth/bootstrap-admin` (when 0 admins exist) or admin-authenticated `POST /api/v1/auth/users`. Bound `org_user` accounts are restricted to their assigned organization.

## Production Checklist Before Deployment
- Generate a strong random `COMPLICHECK_JWT_SECRET` (at least 32 bytes) in `.env` — never use the default development secret.
- Switch `COMPLICHECK_DATABASE_URL` to PostgreSQL (`docker-compose.yml` provides `pgvector/pgvector:pg16`).
- Enable TLS/HTTPS at the reverse proxy (Nginx/Caddy/Cloud ALB).
- Restrict `COMPLICHECK_CORS_ORIGINS` to the deployed frontend domain only.
