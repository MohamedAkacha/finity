from datetime import date

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("sqlalchemy")


def test_fill_days_adds_missing_days_with_zero():
    from app.routers.stats import fill_days

    points = fill_days([(date(2026, 11, 2), 5)], date(2026, 11, 1), 3)
    assert points == [
        {"day": "2026-11-01", "count": 0},
        {"day": "2026-11-02", "count": 5},
        {"day": "2026-11-03", "count": 0},
    ]
