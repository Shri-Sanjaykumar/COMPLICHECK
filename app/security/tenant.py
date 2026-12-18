"""Tenant / Organization Isolation Guard & Immutable Audit Logger."""

from __future__ import annotations

import json
import uuid
from typing import Any, Dict, Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models import AuditLog, User


def write_audit_log(
    db: Session,
    *,
    action: str,
    resource_type: str,
    resource_id: str,
    user: Optional[User] = None,
    organization_id: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
) -> AuditLog:
    entry = AuditLog(
        log_id=f"LOG-{uuid.uuid4().hex[:12].upper()}",
        actor_user_id=user.user_id if user else "system",
        actor_email=user.email if user else "system",
        organization_id=organization_id or (user.organization_id if user else None),
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        details_json=json.dumps(details or {}, default=str),
    )
    db.add(entry)
    return entry


def enforce_org_access(
    db: Session,
    *,
    user: User,
    target_org_id: str,
    resource_type: str,
    resource_id: str,
) -> None:
    """Block cross-organization (IDOR) access for organization-scoped users."""
    if user.role in {"admin", "reviewer"}:
        return
    if not user.organization_id or user.organization_id != target_org_id:
        write_audit_log(
            db,
            action="ACCESS_DENIED_CROSS_TENANT",
            resource_type=resource_type,
            resource_id=resource_id,
            user=user,
            organization_id=target_org_id,
            details={
                "user_org": user.organization_id,
                "attempted_org": target_org_id,
            },
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: you cannot access resources belonging to another organization.",
        )
