"""Fixed-window rate limit in Redis (per IP). Fails open: if Redis is down, requests pass."""
import logging
import time

from app.config import get_settings

log = logging.getLogger(__name__)
_redis = None


def _client():
    global _redis
    if _redis is None:
        import redis

        _redis = redis.Redis.from_url(get_settings().redis_url, socket_timeout=0.5, socket_connect_timeout=0.5)
    return _redis


def hit(key: str, limit: int, window: int = 60, client=None) -> bool:
    """Count one request; True when the limit is exceeded."""
    if limit <= 0:
        return False
    bucket = f"rl:{key}:{int(time.time() // window)}"
    try:
        r = client or _client()
        count = r.incr(bucket)
        if count == 1:
            r.expire(bucket, window + 5)
        return count > limit
    except Exception:  # noqa: BLE001 - never block logins because Redis is unavailable
        log.warning("rate limit unavailable", exc_info=True)
        return False


def client_ip(request) -> str:
    """Real visitor IP behind the nginx proxy of docker-compose (X-Real-IP is set by nginx)."""
    real = request.headers.get("x-real-ip")
    if real:
        return real.strip()
    return request.client.host if request.client else "unknown"


def limit_login(request) -> None:
    from fastapi import HTTPException, status

    ip = client_ip(request)
    if hit(f"login:{ip}", get_settings().login_rate_per_minute):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Trop de tentatives, réessayez dans une minute")
