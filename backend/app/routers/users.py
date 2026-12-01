from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import audit
from app.db import system_session
from app.deps import ADMIN, CurrentUser, get_db, require
from app.models import Role, User
from app.security import hash_password
from app.services.credits import check_limit

router = APIRouter(prefix="/users", tags=["users"])


class UserIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=200)
    role: Role
    password: str = Field(min_length=10)


class UserPatch(BaseModel):
    full_name: str | None = None
    role: Role | None = None
    is_active: bool | None = None
    password: str | None = Field(None, min_length=10)


def out(u: User) -> dict:
    return {"id": str(u.id), "email": u.email, "full_name": u.full_name, "role": u.role,
            "is_active": u.is_active, "totp_enabled": bool(u.totp_enabled), "created_at": u.created_at}


@router.get("")
def list_users(user: CurrentUser = Depends(require(*ADMIN)), db: Session = Depends(get_db)):
    return [out(u) for u in db.scalars(select(User).order_by(User.full_name)).all()]


@router.post("", status_code=201)
def create_user(body: UserIn, user: CurrentUser = Depends(require(*ADMIN)), db: Session = Depends(get_db)):
    email = body.email.lower()
    check_limit(db, user.office_id, "users",
                db.scalar(select(func.count()).select_from(User).where(User.is_active.is_(True))) or 0)
    with system_session() as sysdb:  # emails are unique across all offices
        if sysdb.scalar(select(User.id).where(User.email == email)):
            raise HTTPException(409, "Cet email est déjà utilisé")
    u = User(office_id=user.office_id, email=email, full_name=body.full_name, role=body.role.value,
             password_hash=hash_password(body.password))
    db.add(u)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "Cet email est déjà utilisé") from None
    audit(db, user, "user.create", "user", u.id, after={"email": email, "role": body.role.value})
    return out(u)


@router.patch("/{user_id}")
def update_user(user_id: UUID, body: UserPatch, user: CurrentUser = Depends(require(*ADMIN)),
                db: Session = Depends(get_db)):
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(404, "Utilisateur introuvable")
    if u.id == user.id and (body.is_active is False or (body.role and body.role != Role.admin)):
        raise HTTPException(400, "Vous ne pouvez pas désactiver ou rétrograder votre propre compte")
    before = out(u)
    if body.full_name is not None:
        u.full_name = body.full_name
    if body.role is not None:
        u.role = body.role.value
    if body.is_active is not None:
        u.is_active = body.is_active
    if body.password:
        u.password_hash = hash_password(body.password)
    audit(db, user, "user.update", "user", u.id,
          before={k: before[k] for k in ("role", "is_active", "full_name")},
          after={"role": u.role, "is_active": u.is_active, "full_name": u.full_name,
                 "password_changed": bool(body.password)})
    return out(u)


@router.post("/{user_id}/reset-2fa")
def reset_2fa(user_id: UUID, user: CurrentUser = Depends(require(*ADMIN)), db: Session = Depends(get_db)):
    """A member lost their phone: the admin removes 2FA, the member sets it up again."""
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(404, "Utilisateur introuvable")
    u.totp_enabled, u.totp_secret, u.totp_last_step = False, None, None
    audit(db, user, "user.2fa_reset", "user", u.id)
    return out(u)
