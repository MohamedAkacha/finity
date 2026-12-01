from collections.abc import Iterator
from dataclasses import dataclass
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.db import SessionLocal, set_tenant
from app.models import Role, User
from app.security import decode

bearer = HTTPBearer(auto_error=False)


@dataclass
class CurrentUser:
    id: UUID
    office_id: UUID
    role: Role
    ip: str | None


def current_user(
    request: Request, creds: HTTPAuthorizationCredentials | None = Depends(bearer)
) -> CurrentUser:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Non authentifié")
    try:
        data = decode(creds.credentials, "access")
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expirée") from None
    return CurrentUser(
        id=UUID(data["sub"]),
        office_id=UUID(data["office"]),  # tenant always comes from the token, never the request
        role=Role(data["role"]),
        ip=request.client.host if request.client else None,
    )


# What an office whose subscription has expired can still do: read everything, export, manage its login
READ_ONLY_ALLOWED = ("/auth/", "/exports", "/credits/estimate")
EXPIRED_MESSAGE = "Abonnement expiré : consultation et export uniquement"


def get_db(request: Request, user: CurrentUser = Depends(current_user)) -> Iterator[Session]:
    db = SessionLocal()
    try:
        db.begin()
        set_tenant(db, user.office_id)
        active = db.get(User, user.id)
        if active is None or not active.is_active:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Compte désactivé")
        if request.method not in ("GET", "HEAD", "OPTIONS") and not any(
                p in request.url.path for p in READ_ONLY_ALLOWED):
            from app.services.credits import status as subscription_status

            if subscription_status(db, user.office_id) == "expired":
                raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, EXPIRED_MESSAGE)
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def require(*roles: Role):
    def checker(user: CurrentUser = Depends(current_user)) -> CurrentUser:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Action non autorisée pour votre rôle")
        return user

    return checker


ANY_ROLE = (Role.admin, Role.accountant, Role.staff)
MANAGERS = (Role.admin, Role.accountant)
ADMIN = (Role.admin,)


def feature(name: str):
    """Router dependency: the office's plan must include this part of FINITY (tax, fees)."""
    def checker(user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)) -> None:
        from app.services.credits import check_feature

        check_feature(db, user.office_id, name)

    return checker
