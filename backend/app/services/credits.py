"""Credits of an office: an append-only ledger, read as lots (subscription credits and packs) that expire.

The balance shown everywhere is the ledger sum after `refresh()` has written the monthly subscription grant
and the expirations that are due (engine.credits.replay explains the rules)."""
from datetime import UTC, datetime, time, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.engine import credits as rules
from app.models import CreditLedger, Office, Subscription


def _ledger_sum(db: Session, office_id: UUID) -> int:
    return int(db.scalar(select(func.coalesce(func.sum(CreditLedger.amount), 0))
                         .where(CreditLedger.office_id == office_id)) or 0)


def events(db: Session, office_id: UUID) -> list[rules.LedgerEvent]:
    rows = db.scalars(select(CreditLedger).where(CreditLedger.office_id == office_id)).all()
    return [rules.LedgerEvent(str(r.id), r.kind, r.amount, r.reference, r.created_at, r.expires_at, r.bucket)
            for r in rows]


def lots(db: Session, office_id: UUID, now: datetime | None = None) -> dict[str, rules.Lot]:
    return rules.replay(events(db, office_id), now or datetime.now(UTC))[0]


def _at_midnight(d) -> datetime:
    return datetime.combine(d, time.min, tzinfo=UTC)


def refresh(db: Session, office_id: UUID, now: datetime | None = None) -> None:
    """Write what is due: this month's subscription credits, then the expiration of past lots."""
    now = now or datetime.now(UTC)
    db.execute(select(Office.id).where(Office.id == office_id).with_for_update())  # one writer at a time
    sub = db.scalar(select(Subscription).where(Subscription.office_id == office_id))
    if sub is not None and rules.subscription_status(sub.paid_until, now.date()) == "active":
        start, end, k = rules.current_period(sub.started_on, now.date())
        ref = f"plan:{sub.started_on.isoformat()}:{k}"
        exists = db.scalar(select(func.count()).select_from(CreditLedger).where(
            CreditLedger.office_id == office_id, CreditLedger.reference == ref))
        if not exists and sub.monthly_credits > 0:
            db.add(CreditLedger(office_id=office_id, kind="grant", amount=sub.monthly_credits, reference=ref,
                                bucket="plan", expires_at=_at_midnight(end),
                                note=f"Crédits de l'abonnement — période du {start.strftime('%d/%m/%Y')}"))
            db.flush()
    for lot_id, amount in rules.due_expirations(lots(db, office_id, now), now):
        db.add(CreditLedger(office_id=office_id, kind="expire", amount=-amount, reference=f"expire:{lot_id}",
                            note="Crédits expirés"))
    db.flush()


def balance(db: Session, office_id: UUID) -> int:
    refresh(db, office_id)
    return _ledger_sum(db, office_id)


def reserve(db: Session, office_id: UUID, amount: int, reference: str) -> None:
    # Lock the office row so two uploads cannot spend the same credits
    db.execute(select(Office.id).where(Office.id == office_id).with_for_update())
    rules.check_reserve(balance(db, office_id), amount)
    db.add(CreditLedger(office_id=office_id, kind="reserve", amount=-amount, reference=reference))


def append(db: Session, office_id: UUID, rows: list[rules.LedgerRow], reference: str, note: str | None = None) -> None:
    for r in rows:
        if r.amount:
            db.add(CreditLedger(office_id=office_id, kind=r.kind, amount=r.amount, reference=reference, note=note))


def add_pack(db: Session, office_id: UUID, credits: int, note: str | None, now: datetime | None = None) -> None:
    """Credits bought: valid PACK_VALIDITY_MONTHS months."""
    now = now or datetime.now(UTC)
    expires = _at_midnight(rules.add_months(now.date(), rules.PACK_VALIDITY_MONTHS))
    db.add(CreditLedger(office_id=office_id, kind="purchase", amount=credits, bucket="pack", expires_at=expires,
                        reference=f"pack:{now.isoformat()}", note=note))


def summary(db: Session, office_id: UUID) -> dict:
    """What the office sees on its « Abonnement & crédits » page."""
    now = datetime.now(UTC)
    refresh(db, office_id, now)
    current = [x for x in lots(db, office_id, now).values()
               if x.remaining > 0 and (x.expires_at is None or x.expires_at > now)]
    sub = db.scalar(select(Subscription).where(Subscription.office_id == office_id))
    status = rules.subscription_status(sub.paid_until if sub else None, now.date())
    out = {"status": status, "balance": _ledger_sum(db, office_id),
           "plan_credits": sum(x.remaining for x in current if x.bucket == "plan"),
           "lots": [{"bucket": x.bucket, "remaining": x.remaining, "granted": x.granted,
                     "expires_at": x.expires_at.isoformat() if x.expires_at else None}
                    for x in sorted(current, key=rules._alloc_order)],
           "subscription": None}
    if sub:
        start, end, _ = rules.current_period(sub.started_on, now.date())
        plan = rules.PLANS.get(sub.plan, {})
        out["subscription"] = {
            "plan": sub.plan, "label": plan.get("label", sub.plan), "billing": sub.billing,
            "paid_until": sub.paid_until.isoformat(), "monthly_credits": sub.monthly_credits,
            "max_clients": sub.max_clients, "max_users": sub.max_users,
            "period_start": start.isoformat(), "period_end": (end - timedelta(days=1)).isoformat(),
            "days_left": (sub.paid_until - now.date()).days, "without": plan.get("without") or [],
            "price_month": rules.discounted(plan.get("price_month", 0), sub.discount_percent, sub.discount_until,
                                            now.date()),
            "discount_percent": sub.discount_percent if sub.discount_until and sub.discount_until >= now.date()
            else None,
            "discount_until": sub.discount_until.isoformat() if sub.discount_until else None}
    out["low"] = rules.low_credit_alert(out["balance"], sub.monthly_credits if sub else None)
    return out


def status(db: Session, office_id: UUID) -> str:
    sub = db.scalar(select(Subscription).where(Subscription.office_id == office_id))
    return rules.subscription_status(sub.paid_until if sub else None, datetime.now(UTC).date())


LIMIT_MESSAGES = {
    "clients": "Limite de clients de votre abonnement atteinte ({n}). Passez à la formule supérieure.",
    "users": "Limite d'utilisateurs de votre abonnement atteinte ({n}). Passez à la formule supérieure.",
}


def check_limit(db: Session, office_id: UUID, kind: str, current: int) -> None:
    """Refuse a new client or user beyond the subscription's limit (no limit during the trial)."""
    from fastapi import HTTPException

    sub = db.scalar(select(Subscription).where(Subscription.office_id == office_id))
    limit = (sub.max_clients if kind == "clients" else sub.max_users) if sub else None
    if limit is not None and current >= limit:
        raise HTTPException(402, LIMIT_MESSAGES[kind].format(n=limit))


def needed_for(office: Office, client, filename: str, pages: int, doc_mode: str | None = None) -> tuple[int, str]:
    """Credits to reserve for one file and the AI mode that will be used (document > client > office)."""
    settings = office.settings or {}
    mode = rules.effective_mode(doc_mode, getattr(client, "ai_mode", None), settings.get("ai_mode"))
    base = rules.estimate(filename, pages, settings.get("pricing"))
    source = "tabular" if filename.lower().endswith(rules.STRUCTURED_EXT) else "llm"
    return rules.cost_with_mode(base, source, mode, settings.get("mode_multipliers")), mode


FEATURE_MESSAGE = "Fonction non incluse dans votre formule : passez à la formule Essentiel ou supérieure"


def allows(db: Session, office_id: UUID, feature: str) -> bool:
    sub = db.scalar(select(Subscription).where(Subscription.office_id == office_id))
    return sub is None or rules.plan_allows(sub.plan, feature)


def check_feature(db: Session, office_id: UUID, feature: str) -> None:
    from fastapi import HTTPException

    if not allows(db, office_id, feature):
        raise HTTPException(402, FEATURE_MESSAGE)
