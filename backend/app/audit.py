from typing import Any

from sqlalchemy.orm import Session

from app.deps import CurrentUser
from app.models import AuditLog


def audit(
    db: Session,
    user: CurrentUser | None,
    action: str,
    object_type: str,
    object_id: Any = None,
    before: dict | None = None,
    after: dict | None = None,
    office_id=None,
) -> None:
    db.add(
        AuditLog(
            office_id=user.office_id if user else office_id,
            user_id=user.id if user else None,
            action=action,
            object_type=object_type,
            object_id=str(object_id) if object_id is not None else None,
            before=before,
            after=after,
            ip=user.ip if user else None,
        )
    )
