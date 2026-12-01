from datetime import UTC, datetime, timedelta

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import audit
from app.crypto import new_totp_secret, open_secret, qr_svg, seal_secret, totp_uri, verify_totp
from app.db import system_session
from app.deps import CurrentUser, current_user, get_db
from app.models import Office, User
from app.ratelimit import limit_login
from app.security import access_token, decode, hash_password, mfa_token, refresh_token, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])

MAX_FAILED = 5
LOCK_MINUTES = 15


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    user: dict


class RefreshIn(BaseModel):
    refresh_token: str


class MfaIn(BaseModel):
    mfa_token: str
    code: str


class CodeIn(BaseModel):
    code: str


class PasswordIn(BaseModel):
    current_password: str
    new_password: str


class DisableIn(BaseModel):
    password: str
    code: str


def _user_out(u: User, office: Office) -> dict:
    return {"id": str(u.id), "email": u.email, "full_name": u.full_name, "role": u.role,
            "totp_enabled": bool(u.totp_enabled), "office": {"id": str(office.id), "name": office.name}}


def _tokens(db: Session, user: User, ip: str | None) -> TokenOut:
    user.failed_logins, user.locked_until = 0, None
    office = db.get(Office, user.office_id)
    cu = CurrentUser(id=user.id, office_id=user.office_id, role=user.role, ip=ip)
    audit(db, cu, "auth.login", "user", user.id, after={"mfa": bool(user.totp_enabled)})
    return TokenOut(
        access_token=access_token(user.id, user.office_id, user.role),
        refresh_token=refresh_token(user.id, user.office_id, user.role),
        user=_user_out(user, office),
    )


def _failed(user: User, now: datetime) -> None:
    user.failed_logins += 1
    if user.failed_logins >= MAX_FAILED:
        user.locked_until, user.failed_logins = now + timedelta(minutes=LOCK_MINUTES), 0


@router.post("/login")
def login(body: LoginIn, request: Request):
    """Password check. With 2FA enabled, answers {mfa_required, mfa_token} and /auth/mfa finishes the login."""
    limit_login(request)
    ip = request.client.host if request.client else None
    error: HTTPException | None = None
    result: TokenOut | None = None
    with system_session() as db:  # tenant is unknown before login
        user = db.scalar(select(User).where(User.email == body.email.lower()))
        now = datetime.now(UTC)
        if user is None:
            error = HTTPException(status.HTTP_401_UNAUTHORIZED, "Email ou mot de passe incorrect")
        elif user.locked_until and user.locked_until > now:
            error = HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Compte bloqué temporairement, réessayez plus tard")
        elif not user.is_active or not verify_password(body.password, user.password_hash):
            # the failed counter must be committed, so the error is raised after the session closes
            _failed(user, now)
            error = HTTPException(status.HTTP_401_UNAUTHORIZED, "Email ou mot de passe incorrect")
        elif user.totp_enabled:
            return {"mfa_required": True, "mfa_token": mfa_token(user.id, user.office_id, user.role)}
        else:
            result = _tokens(db, user, ip)
    if error:
        raise error
    return result


@router.post("/mfa", response_model=TokenOut)
def login_mfa(body: MfaIn, request: Request):
    """Second step of the login: the 6-digit code of the authenticator app."""
    limit_login(request)
    ip = request.client.host if request.client else None
    try:
        data = decode(body.mfa_token, "mfa")
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expirée") from None
    error: HTTPException | None = None
    result: TokenOut | None = None
    with system_session() as db:
        user = db.get(User, data["sub"])
        now = datetime.now(UTC)
        if user is None or not user.is_active or not user.totp_enabled or not user.totp_secret:
            error = HTTPException(status.HTTP_401_UNAUTHORIZED, "Compte désactivé")
        elif user.locked_until and user.locked_until > now:
            error = HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Compte bloqué temporairement, réessayez plus tard")
        else:
            step = verify_totp(open_secret(user.totp_secret), body.code, user.totp_last_step)
            if step is None:
                _failed(user, now)
                error = HTTPException(status.HTTP_401_UNAUTHORIZED, "Code de vérification incorrect")
            else:
                user.totp_last_step = step
                result = _tokens(db, user, ip)
    if error:
        raise error
    return result


@router.post("/2fa/setup")
def setup_2fa(user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    """New secret to scan; 2FA becomes active only after /2fa/enable confirms a code."""
    u = db.get(User, user.id)
    if u.totp_enabled:
        raise HTTPException(400, "La double authentification est déjà active")
    secret = new_totp_secret()
    u.totp_secret, u.totp_last_step = seal_secret(secret), None
    uri = totp_uri(secret, u.email)
    return {"secret": secret, "uri": uri, "qr_svg": qr_svg(uri)}


@router.post("/2fa/enable")
def enable_2fa(body: CodeIn, user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    u = db.get(User, user.id)
    if not u.totp_secret:
        raise HTTPException(400, "Commencez par générer le code QR")
    step = verify_totp(open_secret(u.totp_secret), body.code)
    if step is None:
        raise HTTPException(400, "Code de vérification incorrect")
    u.totp_enabled, u.totp_last_step = True, step
    audit(db, user, "user.2fa_enable", "user", u.id)
    return {"ok": True}


@router.post("/2fa/disable")
def disable_2fa(body: DisableIn, user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    u = db.get(User, user.id)
    if not u.totp_enabled or not u.totp_secret:
        raise HTTPException(400, "La double authentification n'est pas active")
    if not verify_password(body.password, u.password_hash) or verify_totp(open_secret(u.totp_secret), body.code) is None:
        raise HTTPException(400, "Mot de passe ou code incorrect")
    u.totp_enabled, u.totp_secret, u.totp_last_step = False, None, None
    audit(db, user, "user.2fa_disable", "user", u.id)
    return {"ok": True}


@router.post("/refresh", response_model=TokenOut)
def refresh(body: RefreshIn):
    try:
        data = decode(body.refresh_token, "refresh")
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expirée") from None
    with system_session() as db:
        user = db.get(User, data["sub"])
        if user is None or not user.is_active:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Compte désactivé")
        office = db.get(Office, user.office_id)
        return TokenOut(
            access_token=access_token(user.id, user.office_id, user.role),
            refresh_token=refresh_token(user.id, user.office_id, user.role),
            user=_user_out(user, office),
        )


@router.get("/me")
def me(user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    u = db.get(User, user.id)
    return _user_out(u, db.get(Office, user.office_id))


@router.post("/password")
def change_password(body: PasswordIn, user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    u = db.get(User, user.id)
    if not verify_password(body.current_password, u.password_hash):
        raise HTTPException(400, "Mot de passe actuel incorrect")
    if len(body.new_password) < 10:
        raise HTTPException(400, "Le nouveau mot de passe doit contenir au moins 10 caractères")
    u.password_hash = hash_password(body.new_password)
    audit(db, user, "user.password_change", "user", u.id)
    return {"ok": True}
