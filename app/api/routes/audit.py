"""Security & Governance Audit Trail Inspection API."""

from __future__ import annotations

import json
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuditLog, User
from app.security.auth import require_roles

router = APIRouter(prefix="/api/v1/audit-logs", tags=["Audit & Security"])


@router.get("")
def list_audit_logs(
    organization_id: Optional[str] = None,
    limit: int = Query(default=50, ge=1, le=200),
    _user: User = Depends(require_roles("admin", "reviewer")),
    db: Session = Depends(get_db),
):
    q = db.query(AuditLog)
    if organization_id:
        q = q.filter_by(organization_id=organization_id)
    logs = q.order_by(AuditLog.id.desc()).limit(limit).all()
    return [
        {
            "log_id": l.log_id,
            "actor_email": l.actor_email,
            "organization_id": l.organization_id,
            "action": l.action,
            "resource_type": l.resource_type,
            "resource_id": l.resource_id,
            "details": json.loads(l.details_json or "{}"),
            "created_at": l.created_at.isoformat(),
        }
        for l in logs
    ]
