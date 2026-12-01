"""Rules about document processing jobs. Pure Python (unit-tested)."""
from datetime import datetime, timedelta

STUCK_AFTER = timedelta(minutes=10)
WAITING = ("uploaded", "processing")


def is_stuck(status: str, started_at: datetime | None, created_at: datetime, now: datetime,
             after: timedelta = STUCK_AFTER) -> bool:
    """A document waiting or processing for too long (worker restarted, provider down…)
    can be sent again by the accountant instead of staying blocked."""
    if status not in WAITING:
        return False
    return now - (started_at or created_at) >= after
