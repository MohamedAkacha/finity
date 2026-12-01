"""Encryption at rest (AES-256-GCM) and two-factor codes (TOTP, RFC 6238).

- Stored files: encrypted when FILE_ENCRYPTION_KEY is set. Files written before the key was
  set stay readable (no magic header = plain bytes), so the key can be enabled at any time.
- 2FA secrets: always encrypted, with a key derived from SECRET_KEY.
"""
import base64
import hashlib
import hmac
import os
import struct
import time
from urllib.parse import quote

from app.config import get_settings

MAGIC = b"FNTYENC1"
NONCE = 12


def _aes(key: bytes):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    return AESGCM(key)


def file_key() -> bytes | None:
    raw = get_settings().file_encryption_key.strip()
    if not raw:
        return None
    key = base64.b64decode(raw)
    if len(key) != 32:
        raise RuntimeError("FILE_ENCRYPTION_KEY doit faire 32 octets encodés en base64")
    return key


def new_file_key() -> str:
    """Value to put in FILE_ENCRYPTION_KEY (python -m app.cli new-key)."""
    return base64.b64encode(os.urandom(32)).decode()


def encrypt(data: bytes, key: bytes | None) -> bytes:
    if key is None:
        return data
    nonce = os.urandom(NONCE)
    return MAGIC + nonce + _aes(key).encrypt(nonce, data, MAGIC)


def decrypt(blob: bytes, key: bytes | None) -> bytes:
    if not blob.startswith(MAGIC):
        return blob  # stored before encryption was enabled
    if key is None:
        raise RuntimeError("Fichier chiffré mais FILE_ENCRYPTION_KEY absente")
    nonce = blob[len(MAGIC):len(MAGIC) + NONCE]
    return _aes(key).decrypt(nonce, blob[len(MAGIC) + NONCE:], MAGIC)


def _secret_key() -> bytes:
    return hashlib.sha256(b"finity-2fa|" + get_settings().secret_key.encode()).digest()


def seal_secret(secret: str) -> str:
    return base64.b64encode(encrypt(secret.encode(), _secret_key())).decode()


def open_secret(sealed: str) -> str:
    return decrypt(base64.b64decode(sealed), _secret_key()).decode()


# ---------------- TOTP (Google Authenticator, Microsoft Authenticator…) ----------------
STEP = 30
DIGITS = 6


def new_totp_secret() -> str:
    return base64.b32encode(os.urandom(20)).decode().rstrip("=")


def _b32(secret: str) -> bytes:
    return base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)


def totp(secret: str, step: int) -> str:
    digest = hmac.new(_b32(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 10**DIGITS
    return str(code).zfill(DIGITS)


def verify_totp(secret: str, code: str, last_step: int | None = None, now: float | None = None,
                window: int = 1) -> int | None:
    """Return the matched time step (to refuse a replay of the same code) or None."""
    code = "".join(ch for ch in str(code) if ch.isdigit())
    if len(code) != DIGITS:
        return None
    current = int((now if now is not None else time.time()) // STEP)
    for step in range(current - window, current + window + 1):
        if last_step is not None and step <= last_step:
            continue
        if hmac.compare_digest(totp(secret, step), code):
            return step
    return None


def qr_svg(data: str) -> str | None:
    """QR code as inline SVG (segno); None if the package is missing (the secret can be typed instead)."""
    try:
        import io

        import segno
    except ImportError:
        return None
    buf = io.BytesIO()
    segno.make(data, error="m").save(buf, kind="svg", scale=5, border=2, xmldecl=False, svgns=True)
    return buf.getvalue().decode()


def totp_uri(secret: str, email: str, issuer: str = "FINITY AI") -> str:
    return (f"otpauth://totp/{quote(issuer)}:{quote(email)}?secret={secret}&issuer={quote(issuer)}"
            f"&algorithm=SHA1&digits={DIGITS}&period={STEP}")
