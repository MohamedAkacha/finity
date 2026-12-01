"""2FA codes (RFC 6238 test vectors), encryption at rest and rate limiting."""
import base64

import pytest

from app.config import get_settings
from app.crypto import decrypt, encrypt, new_file_key, open_secret, seal_secret, totp, totp_uri, verify_totp

# RFC 6238 appendix B, SHA1 secret "12345678901234567890"
RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()


def test_totp_matches_rfc_6238_vectors():
    assert totp(RFC_SECRET, 59 // 30) == "287082"
    assert totp(RFC_SECRET, 1111111109 // 30) == "081804"
    assert totp(RFC_SECRET, 1234567890 // 30) == "005924"


def test_verify_totp_window_and_replay():
    now = 1234567890
    step = verify_totp(RFC_SECRET, "005 924", now=now)
    assert step == now // 30
    assert verify_totp(RFC_SECRET, "005924", last_step=step, now=now) is None  # same code twice
    assert verify_totp(RFC_SECRET, totp(RFC_SECRET, now // 30 - 1), now=now) == now // 30 - 1  # 30 s clock drift
    assert verify_totp(RFC_SECRET, "123456", now=now) is None
    assert verify_totp(RFC_SECRET, "12", now=now) is None


def test_totp_uri_for_authenticator_apps():
    uri = totp_uri("ABCDEF", "ali@cabinet.tn")
    assert uri.startswith("otpauth://totp/FINITY%20AI:ali%40cabinet.tn?secret=ABCDEF")


def test_file_encryption_roundtrip_and_old_files():
    pytest.importorskip("cryptography")
    key = base64.b64decode(new_file_key())
    blob = encrypt(b"%PDF-1.7 facture", key)
    assert blob != b"%PDF-1.7 facture" and blob.startswith(b"FNTYENC1")
    assert decrypt(blob, key) == b"%PDF-1.7 facture"
    assert decrypt(b"%PDF plain old file", key) == b"%PDF plain old file"  # stored before encryption
    assert encrypt(b"x", None) == b"x"
    with pytest.raises(RuntimeError):
        decrypt(blob, None)


def test_2fa_secret_is_sealed():
    pytest.importorskip("cryptography")
    get_settings.cache_clear()
    sealed = seal_secret("JBSWY3DPEHPK3PXP")
    assert "JBSWY3DPEHPK3PXP" not in sealed
    assert open_secret(sealed) == "JBSWY3DPEHPK3PXP"


class FakeRedis:
    def __init__(self, broken=False):
        self.n, self.broken = {}, broken

    def incr(self, k):
        if self.broken:
            raise ConnectionError("down")
        self.n[k] = self.n.get(k, 0) + 1
        return self.n[k]

    def expire(self, k, s):
        pass


def test_rate_limit_counts_and_fails_open():
    from app.ratelimit import hit

    r = FakeRedis()
    assert [hit("login:1.2.3.4", 3, client=r) for _ in range(4)] == [False, False, False, True]
    assert hit("login:1.2.3.4", 0, client=r) is False  # disabled
    assert hit("login:x", 1, client=FakeRedis(broken=True)) is False  # Redis down: never block
