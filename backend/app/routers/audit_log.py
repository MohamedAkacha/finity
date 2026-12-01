from datetime import date, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.deps import ADMIN, CurrentUser, get_db, require
from app.models import AuditLog, User

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("")
def list_audit(
    user_id: UUID | None = None, action: str | None = None,
    date_from: date | None = None, date_to: date | None = None,
    page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=200),
    user: CurrentUser = Depends(require(*ADMIN)), db: Session = Depends(get_db),
):
    stmt = select(AuditLog, User.full_name).outerjoin(User, User.id == AuditLog.user_id)
    if user_id:
        stmt = stmt.where(AuditLog.user_id == user_id)
    if action:
        stmt = stmt.where(AuditLog.action.startswith(action))
    if date_from:
        stmt = stmt.where(AuditLog.created_at >= date_from)
    if date_to:
        stmt = stmt.where(AuditLog.created_at < date_to + timedelta(days=1))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.execute(stmt.order_by(AuditLog.created_at.desc()).offset((page - 1) * size).limit(size)).all()
    return {"total": total, "items": [{
        "id": str(a.id), "user": name, "action": a.action, "object_type": a.object_type, "object_id": a.object_id,
        "before": a.before, "after": a.after, "ip": a.ip, "created_at": a.created_at,
    } for a, name in rows]}
