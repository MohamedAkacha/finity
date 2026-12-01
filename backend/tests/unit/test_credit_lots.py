from datetime import UTC, date, datetime, timedelta

from app.engine.credits import (
    LedgerEvent,
    add_months,
    annual_price,
    available,
    cost_with_mode,
    current_period,
    due_expirations,
    effective_mode,
    low_credit_alert,
    replay,
    subscription_status,
)

T0 = datetime(2026, 11, 1, tzinfo=UTC)


def ev(i, kind, amount, ref=None, days=0, expires=None, bucket=None):
    return LedgerEvent(str(i), kind, amount, ref, T0 + timedelta(days=days, seconds=i), expires, bucket)


def test_subscription_credits_are_used_before_packs_and_expire():
    month_end = T0 + timedelta(days=30)
    events = [
        ev(1, "purchase", 500, days=0, expires=T0 + timedelta(days=365), bucket="pack"),
        ev(2, "grant", 100, days=0, expires=month_end, bucket="plan"),
        ev(3, "reserve", -30, "doc:a", days=1),
        ev(4, "release", 30, "doc:a", days=1),
        ev(5, "consume", -20, "doc:a", days=1),
    ]
    lots, loose = replay(events, T0 + timedelta(days=2))
    assert loose == 0
    assert lots["2"].remaining == 80 and lots["1"].remaining == 500
    assert available(lots, T0 + timedelta(days=2)) == 580
    after = T0 + timedelta(days=31)
    assert available(lots, after) == 500
    assert due_expirations(lots, after) == [("2", 80)]
    lots2, _ = replay([*events, ev(6, "expire", -80, "expire:2", days=31)], after)
    assert lots2["2"].remaining == 0 and available(lots2, after) == 500


def test_release_goes_back_to_the_lot_it_came_from():
    events = [
        ev(1, "grant", 10, expires=T0 + timedelta(days=30), bucket="plan"),
        ev(2, "purchase", 100, expires=T0 + timedelta(days=365), bucket="pack"),
        ev(3, "reserve", -15, "doc:x", days=1),  # 10 from the plan, 5 from the pack
        ev(4, "release", 15, "doc:x", days=1),
    ]
    lots, _ = replay(events, T0 + timedelta(days=1))
    assert lots["1"].remaining == 10 and lots["2"].remaining == 100


def test_legacy_rows_without_lots_still_count():
    lots, loose = replay([ev(1, "adjust", 100), ev(2, "reserve", -6, "doc:z", days=1)], T0 + timedelta(days=1))
    assert available(lots, T0 + timedelta(days=1)) == 94 and loose == 0


def test_periods_status_and_prices():
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert current_period(date(2026, 10, 15), date(2026, 11, 19)) == (date(2026, 11, 15), date(2026, 12, 15), 1)
    assert current_period(date(2026, 10, 15), date(2026, 11, 10))[0] == date(2026, 10, 15)
    assert subscription_status(None, date(2026, 11, 19)) == "trial"
    assert subscription_status(date(2026, 11, 18), date(2026, 11, 19)) == "expired"
    assert subscription_status(date(2026, 11, 19), date(2026, 11, 19)) == "active"
    assert annual_price(299) == 2990
    assert low_credit_alert(250, 1500) and not low_credit_alert(400, 1500)


def test_ai_modes():
    assert effective_mode(None, "precise", "auto") == "precise"
    assert effective_mode("maximum", "precise", None) == "maximum"
    assert effective_mode(None, None, None) == "auto"
    assert cost_with_mode(2, "ocr", "precise") == 6
    assert cost_with_mode(1, "tabular", "maximum") == 1


def test_starter_plan_and_launch_offer():
    from app.engine.credits import PLANS, discounted, plan_allows

    assert PLANS["starter"]["price_month"] == 79
    assert not plan_allows("starter", "tax") and not plan_allows("starter", "fees")
    assert plan_allows("starter", "reconciliation") and plan_allows("pro", "tax") and plan_allows(None, "fees")
    assert discounted(299, 30, date(2027, 11, 30), date(2026, 12, 1)) == 209.3
    assert discounted(299, 30, date(2026, 11, 30), date(2026, 12, 1)) == 299
