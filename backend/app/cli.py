"""Platform operator commands (you, not the offices).

  python -m app.cli create-office --name "Cabinet X" --email admin@x.tn --admin-name "Ali" --password '...'
  python -m app.cli subscribe --office <uuid> --plan pro --billing annual [--start 2026-12-01] --note "Virement 12/03"
        plans: starter | essentiel | pro | cabinet ; launch offer: --discount 30 --discount-months 12
  python -m app.cli renew --office <uuid> [--months 1]   (payment received: extend the subscription)
  python -m app.cli pack --office <uuid> --credits 500 --note "Virement 12/03"   (credits valid 12 months)
  python -m app.cli topup --office <uuid> --credits 50 --note "Geste commercial"  (credits without expiry)
  python -m app.cli offices
  python -m app.cli costs [--days 30]            (AI cost per office vs credits consumed)
  python -m app.cli status                       (queues, processing time, storage: when to grow the server)
  python -m app.cli bench [--file f.pdf] [--pages 20]   (OCR speed of THIS server and CPU steal; run in worker-ocr)
  python -m app.cli new-key                      (value for FILE_ENCRYPTION_KEY)
  python -m app.cli reset-2fa --email ali@x.tn   (user lost their phone)
  python -m app.cli eval --dir /tmp/golden [--out report.json]   (accuracy on a labeled test set)
"""
import argparse
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select

from app.db import system_session
from app.engine.credits import DEFAULT_PRICING, PLANS, add_months, subscription_status
from app.models import CreditLedger, LlmCall, Office, Role, Subscription, User
from app.security import hash_password
from app.services.credits import add_pack, balance, refresh

USD_TND = 2.97  # approximate rate for the cost report (BCT, Nov. 2026)


def create_office(a) -> None:
    with system_session() as db:
        if db.scalar(select(User.id).where(User.email == a.email.lower())):
            raise SystemExit("Cet email existe déjà")
        office = Office(name=a.name, tax_id=a.tax_id, settings={"pricing": DEFAULT_PRICING})
        db.add(office)
        db.flush()
        db.add(User(office_id=office.id, email=a.email.lower(), full_name=a.admin_name, role=Role.admin.value,
                    password_hash=hash_password(a.password)))
        if a.welcome_credits:
            db.add(CreditLedger(office_id=office.id, kind="adjust", amount=a.welcome_credits, note="Crédits d'essai"))
        print(f"Office created: {office.id}")


def topup(a) -> None:
    with system_session() as db:
        office = db.get(Office, a.office)
        if office is None:
            raise SystemExit("Office introuvable")
        db.add(CreditLedger(office_id=office.id, kind="purchase" if a.credits > 0 else "adjust",
                            amount=a.credits, note=a.note))
        db.flush()
        print(f"{office.name}: new balance {balance(db, office.id)}")


def offices(_a) -> None:
    with system_session() as db:
        for o in db.scalars(select(Office).order_by(Office.created_at)).all():
            sub = db.scalar(select(Subscription).where(Subscription.office_id == o.id))
            plan = f"{sub.plan}/{sub.billing} until {sub.paid_until}" if sub else "trial"
            print(f"{o.id}  {o.name:<34} credits={balance(db, o.id):<6} {plan}")


def _office(db, office_id: str) -> Office:
    office = db.get(Office, office_id)
    if office is None:
        raise SystemExit("Office introuvable")
    return office


def subscribe(a) -> None:
    """Start (or change) the subscription. Paid period: 1 month (monthly) or 12 months (annual)."""
    if a.plan not in PLANS:
        raise SystemExit(f"Formule inconnue. Choix : {', '.join(PLANS)}")
    start = date.fromisoformat(a.start) if a.start else datetime.now(UTC).date()
    months = 12 if a.billing == "annual" else 1
    plan = PLANS[a.plan]
    with system_session() as db:
        office = _office(db, a.office)
        sub = db.scalar(select(Subscription).where(Subscription.office_id == office.id))
        if sub is None:
            sub = Subscription(office_id=office.id, started_on=start)
            db.add(sub)
        sub.plan, sub.billing, sub.note = a.plan, a.billing, a.note
        sub.paid_until = add_months(start, months) - timedelta(days=1)
        sub.monthly_credits = a.credits if a.credits is not None else plan["credits"]
        sub.max_clients, sub.max_users = plan["max_clients"], plan["max_users"]
        if a.discount:  # launch offer: -N % during N months from the start
            sub.discount_percent = a.discount
            sub.discount_until = add_months(start, a.discount_months) - timedelta(days=1)
        db.flush()
        refresh(db, office.id)
        print(f"{office.name}: {plan['label']} ({a.billing}) until {sub.paid_until}, balance {balance(db, office.id)}")


def renew(a) -> None:
    with system_session() as db:
        office = _office(db, a.office)
        sub = db.scalar(select(Subscription).where(Subscription.office_id == office.id))
        if sub is None:
            raise SystemExit("Pas d'abonnement : utilisez subscribe")
        today = datetime.now(UTC).date()
        months = a.months or (12 if sub.billing == "annual" else 1)
        base = sub.paid_until + timedelta(days=1) if subscription_status(sub.paid_until, today) == "active" else today
        sub.paid_until = add_months(base, months) - timedelta(days=1)
        if base == today:  # after a gap, the monthly periods start again from today
            sub.started_on = today
        db.flush()
        refresh(db, office.id)
        print(f"{office.name}: paid until {sub.paid_until}, balance {balance(db, office.id)}")


def pack(a) -> None:
    with system_session() as db:
        office = _office(db, a.office)
        add_pack(db, office.id, a.credits, a.note)
        db.flush()
        print(f"{office.name}: +{a.credits} credits (12 months), balance {balance(db, office.id)}")


def costs(a) -> None:
    """Real AI cost per office (LLM calls) next to the credits it consumed."""
    since = datetime.now(UTC) - timedelta(days=a.days)
    with system_session() as db:
        for o in db.scalars(select(Office).order_by(Office.name)).all():
            usd = db.scalar(select(func.coalesce(func.sum(LlmCall.cost_usd), 0)).where(
                LlmCall.office_id == o.id, LlmCall.created_at >= since)) or 0
            used = -(db.scalar(select(func.coalesce(func.sum(CreditLedger.amount), 0)).where(
                CreditLedger.office_id == o.id, CreditLedger.kind == "consume", CreditLedger.created_at >= since)) or 0)
            per = float(usd) * USD_TND / used if used else 0
            print(f"{o.name:<34} credits={used:<6} AI=${float(usd):.2f} (~{float(usd) * USD_TND:.2f} DT)"
                  f"  per credit ~{per:.3f} DT")


def new_key(_a) -> None:
    from app.crypto import new_file_key

    print(new_file_key())


def reset_2fa(a) -> None:
    with system_session() as db:
        user = db.scalar(select(User).where(User.email == a.email.lower()))
        if user is None:
            raise SystemExit("Utilisateur introuvable")
        user.totp_enabled, user.totp_secret, user.totp_last_step = False, None, None
        print(f"2FA disabled for {user.email}")


def evaluate(a) -> None:
    from app.evaluation import run

    run(a.dir, a.out, a.tier)


def _cpu_times() -> tuple[int, int]:
    """(total, steal) jiffies from /proc/stat: steal = time the shared host gave to other machines."""
    try:
        parts = [int(x) for x in open("/proc/stat").readline().split()[1:]]
        return sum(parts), parts[7] if len(parts) > 7 else 0
    except OSError:
        return 0, 0


def bench(a) -> None:
    """OCR speed on this server. Accuracy is not changed: same engine and settings as production."""
    import time

    from app.config import get_settings
    from app.pipeline.normalize import normalize_image, normalize_pdf
    from app.pipeline.ocr import read_png

    if a.file:
        data = open(a.file, "rb").read()
        norm = normalize_pdf(data, get_settings().render_dpi) if a.file.lower().endswith(".pdf") else normalize_image(data)
        pages = norm.pages
    else:
        pages = [_synthetic_page()]
    pages = (pages * (a.pages // max(1, len(pages)) + 1))[: a.pages]
    read_png(pages[0].png, 1)  # load the models first (not counted)
    t0, (c0, s0) = time.monotonic(), _cpu_times()
    words = sum(len(read_png(p.png, p.number)) for p in pages)
    dt, (c1, s1) = time.monotonic() - t0, _cpu_times()
    steal = 100 * (s1 - s0) / (c1 - c0) if c1 > c0 else 0
    per_min = len(pages) / dt * 60
    print(f"{len(pages)} pages in {dt:.1f} s -> {per_min:.1f} pages/min per OCR process ({words} words read)")
    print(f"CPU steal during the test: {steal:.1f} %  (above 10 %: the shared host is busy, measure again later)")
    print(f"Capacity estimate: {per_min * 60:.0f} scanned pages/hour per OCR process (OCR_CONCURRENCY)")


def _synthetic_page():
    """A scanned-looking invoice page, when no file is given."""
    import cv2
    import numpy as np

    from app.pipeline.normalize import Page

    img = np.full((2339, 1654), 245, np.uint8)
    lines = ["FACTURE N FD-2026-0051", "Date : 06/10/2026", "Delta Fournitures SARL  MF 1111111A/A/M/000",
             "Client : Alpha Distribution SARL", "Ramettes papier A4  20  25,000  500,000",
             "Classeurs a levier  50  4,000  200,000", "Total HT 700,000", "TVA 19 % 133,000",
             "Droit de timbre 1,000", "Total TTC 834,000"]
    for i, text in enumerate(lines * 3):
        cv2.putText(img, text, (120, 180 + i * 70), cv2.FONT_HERSHEY_SIMPLEX, 1.3, 20, 2, cv2.LINE_AA)
    img = cv2.GaussianBlur(img, (3, 3), 0)
    ok, buf = cv2.imencode(".png", img)
    return Page(1, buf.tobytes(), img.shape[1], img.shape[0])


def status(_a) -> None:
    """When to grow the server: waiting documents, processing time, stored data."""
    import redis

    from app import storage
    from app.config import get_settings
    from app.models import Document, Job

    s = get_settings()
    r = redis.Redis.from_url(s.redis_url)
    print(f"Waiting in queue: documents={r.llen('documents')}  ocr={r.llen('ocr')}")
    since = datetime.now(UTC) - timedelta(days=1)
    with system_session() as db:
        busy = db.scalar(select(func.count()).select_from(Document).where(
            Document.status.in_(["uploaded", "processing"]))) or 0
        jobs = db.execute(select(Job.created_at, Job.finished_at).where(
            Job.finished_at.is_not(None), Job.finished_at >= since)).all()
        durations = sorted((f - c).total_seconds() for c, f in jobs)
        print(f"Documents not finished: {busy}")
        if durations:
            mid, p90 = durations[len(durations) // 2], durations[int(len(durations) * 0.9)]
            print(f"Last 24 h: {len(durations)} documents, median {mid:.0f} s, 90 % under {p90:.0f} s")
        total = 0
        token = None
        while True:
            kw = {"Bucket": s.s3_bucket, **({"ContinuationToken": token} if token else {})}
            page = storage._client().list_objects_v2(**kw)
            total += sum(o["Size"] for o in page.get("Contents", []))
            if not page.get("IsTruncated"):
                break
            token = page["NextContinuationToken"]
        print(f"Stored files: {total / 1e9:.2f} GB")
    import shutil

    du = shutil.disk_usage("/")
    print(f"Disk of this container: {du.free / 1e9:.1f} GB free of {du.total / 1e9:.1f} GB")


def main() -> None:
    p = argparse.ArgumentParser(prog="finity")
    sub = p.add_subparsers(required=True)
    c = sub.add_parser("create-office")
    c.add_argument("--name", required=True)
    c.add_argument("--tax-id")
    c.add_argument("--email", required=True)
    c.add_argument("--admin-name", required=True)
    c.add_argument("--password", required=True)
    c.add_argument("--welcome-credits", type=int, default=0)
    c.set_defaults(func=create_office)
    t = sub.add_parser("topup")
    t.add_argument("--office", required=True)
    t.add_argument("--credits", type=int, required=True)
    t.add_argument("--note")
    t.set_defaults(func=topup)
    sb = sub.add_parser("subscribe")
    sb.add_argument("--office", required=True)
    sb.add_argument("--plan", required=True)
    sb.add_argument("--billing", choices=["monthly", "annual"], default="monthly")
    sb.add_argument("--start")
    sb.add_argument("--credits", type=int, help="monthly credits, if different from the plan")
    sb.add_argument("--discount", type=int, help="launch offer in %%, e.g. 30")
    sb.add_argument("--discount-months", type=int, default=12)
    sb.add_argument("--note")
    sb.set_defaults(func=subscribe)
    rn = sub.add_parser("renew")
    rn.add_argument("--office", required=True)
    rn.add_argument("--months", type=int)
    rn.set_defaults(func=renew)
    pk = sub.add_parser("pack")
    pk.add_argument("--office", required=True)
    pk.add_argument("--credits", type=int, required=True)
    pk.add_argument("--note")
    pk.set_defaults(func=pack)
    co = sub.add_parser("costs")
    co.add_argument("--days", type=int, default=30)
    co.set_defaults(func=costs)
    sub.add_parser("offices").set_defaults(func=offices)
    sub.add_parser("new-key").set_defaults(func=new_key)
    r = sub.add_parser("reset-2fa")
    r.add_argument("--email", required=True)
    r.set_defaults(func=reset_2fa)
    e = sub.add_parser("eval")
    e.add_argument("--dir", required=True)
    e.add_argument("--out")
    e.add_argument("--tier", choices=["fast", "main", "strong"], default="main",
                   help="model level: fast = Haiku, main = Sonnet, strong = Opus")
    e.set_defaults(func=evaluate)
    b = sub.add_parser("bench")
    b.add_argument("--file")
    b.add_argument("--pages", type=int, default=20)
    b.set_defaults(func=bench)
    sub.add_parser("status").set_defaults(func=status)
    a = p.parse_args()
    a.func(a)


if __name__ == "__main__":
    main()
