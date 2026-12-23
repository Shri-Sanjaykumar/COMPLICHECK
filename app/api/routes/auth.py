"""Authentication endpoints: register (org_user only), admin-managed user creation, login, current user."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import Organization, User
from app.schemas import TokenResponse, UserLoginRequest, UserRegisterRequest
from app.security.auth import (
    create_access_token,
    get_current_user,
    hash_password,
    require_roles,
    verify_password,
)
from app.security.rate_limit import (
    check_login_rate_limit,
    clear_login_attempts,
    record_failed_login,
)
from app.security.tenant import write_audit_log

router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])


def _create_user_record(
    db: Session,
    *,
    payload: UserRegisterRequest,
    actor: User | None = None,
) -> TokenResponse:
    email = payload.email.strip().lower()
    if db.query(User).filter_by(email=email).first():
        raise HTTPException(status_code=409, detail="Email is already registered")

    if payload.organization_id:
        org = db.query(Organization).filter_by(org_id=payload.organization_id).first()
        if not org:
            raise HTTPException(status_code=404, detail=f"Organization '{payload.organization_id}' not found")

    user = User(
        user_id=f"USR-{uuid.uuid4().hex[:10].upper()}",
        email=email,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        role=payload.role,
        organization_id=payload.organization_id,
    )
    db.add(user)
    write_audit_log(
        db,
        action="USER_REGISTERED",
        resource_type="User",
        resource_id=user.user_id,
        user=actor or user,
        organization_id=payload.organization_id,
        details={"role": payload.role, "created_by_admin": actor is not None},
    )
    db.commit()
    db.refresh(user)

    token = create_access_token({"sub": user.user_id, "role": user.role, "org_id": user.organization_id})
    return TokenResponse(
        access_token=token,
        expires_in_minutes=settings.jwt_expire_minutes,
        user={
            "user_id": user.user_id,
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
            "organization_id": user.organization_id,
        },
    )


@router.post("/register", response_model=TokenResponse, status_code=201)
def register_user(payload: UserRegisterRequest, db: Session = Depends(get_db)):
    """Public self-registration: strictly limited to unbound org_user accounts."""
    if payload.role != "org_user":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Self-registration only permits role='org_user'. Admin/reviewer accounts must be provisioned by an admin.",
        )
    if payload.organization_id is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Self-registration cannot attach directly to an existing organization_id.",
        )
    return _create_user_record(db, payload=payload)


@router.post("/bootstrap-admin", response_model=TokenResponse, status_code=201)
def bootstrap_first_admin(payload: UserRegisterRequest, db: Session = Depends(get_db)):
    """One-time bootstrap for the very first admin account when zero admins exist in the database."""
    if db.query(User).filter_by(role="admin").count() > 0:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin bootstrap disabled: an admin account already exists.",
        )
    admin_payload = UserRegisterRequest(
        email=payload.email,
        full_name=payload.full_name,
        password=payload.password,
        role="admin",
        organization_id=None,
    )
    return _create_user_record(db, payload=admin_payload)


@router.post("/users", response_model=TokenResponse, status_code=201)
def admin_create_user(
    payload: UserRegisterRequest,
    admin: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """Admin-only user provisioning (create reviewer, admin, or org-bound users)."""
    return _create_user_record(db, payload=payload, actor=admin)


def _extract_client_ip(request: Request) -> str:
    if settings.trusted_proxy_headers:
        xff = request.headers.get("x-forwarded-for", "").strip()
        if xff:
            return xff.split(",")[0].strip()
        x_real = request.headers.get("x-real-ip", "").strip()
        if x_real:
            return x_real
    return request.client.host if request.client else "unknown"


@router.post("/login", response_model=TokenResponse)
def login_user(payload: UserLoginRequest, request: Request, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    client_ip = _extract_client_ip(request)
    rate_key = f"{client_ip}:{email}"
    check_login_rate_limit(rate_key)

    user = db.query(User).filter_by(email=email, is_active=True).first()
    if not user or not verify_password(payload.password, user.password_hash):
        record_failed_login(rate_key)
        write_audit_log(
            db,
            action="LOGIN_FAILED",
            resource_type="User",
            resource_id=email,
            details={"reason": "Invalid credentials", "client_ip": client_ip},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    clear_login_attempts(rate_key)

    write_audit_log(
        db,
        action="LOGIN_SUCCESS",
        resource_type="User",
        resource_id=user.user_id,
        user=user,
        organization_id=user.organization_id,
    )
    db.commit()

    token = create_access_token({"sub": user.user_id, "role": user.role, "org_id": user.organization_id})
    return TokenResponse(
        access_token=token,
        expires_in_minutes=settings.jwt_expire_minutes,
        user={
            "user_id": user.user_id,
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
            "organization_id": user.organization_id,
        },
    )


@router.get("/me")
def get_me(user: User = Depends(get_current_user)):
    return {
        "user_id": user.user_id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "organization_id": user.organization_id,
    }
