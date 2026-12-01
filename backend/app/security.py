from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.config import get_settings

_hasher = PasswordHasher()
ALGO = "HS256"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return _hasher.verify(hashed, password)
    except VerifyMismatchError:
        return False


def _token(user_id: UUID, office_id: UUID, role: str, kind: str, ttl: timedelta) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "office": str(office_id),
        "role": role,
        "kind": kind,
        "iat": int(now.timestamp()),
        "exp": int((now + ttl).timestamp()),
    }
    return jwt.encode(payload, get_settings().secret_key, algorithm=ALGO)


def access_token(user_id: UUID, office_id: UUID, role: str) -> str:
    return _token(user_id, office_id, role, "access", timedelta(minutes=get_settings().access_token_minutes))


def refresh_token(user_id: UUID, office_id: UUID, role: str) -> str:
    return _token(user_id, office_id, role, "refresh", timedelta(days=get_settings().refresh_token_days))


def mfa_token(user_id: UUID, office_id: UUID, role: str) -> str:
    """Short-lived proof that the password was right; the 6-digit code is still required."""
    return _token(user_id, office_id, role, "mfa", timedelta(minutes=5))


def decode(token: str, kind: str) -> dict:
    data = jwt.decode(token, get_settings().secret_key, algorithms=[ALGO])
    if data.get("kind") != kind:
        raise jwt.InvalidTokenError("wrong token kind")
    return data
