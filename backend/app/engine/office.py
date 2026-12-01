"""Office management: fee invoices, payments and the team's tasks. Pure Python (unit-tested).

Fees: each client pays a fixed monthly amount (excl. VAT). A fee invoice adds VAT (19 % by default for
accounting services) and the stamp duty on invoices (1 dinar by default). The client may withhold tax at
source on the fees; the amount withheld counts as paid (the client gives the withholding certificate).
Rates are office settings: TO VERIFY WITH AN ACCOUNTANT and after every finance law.
"""
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

MILLIMES = Decimal("0.001")
DEFAULT_FEES = {"vat_rate": "19", "stamp": "1.000", "payment_days": 30, "prefix": "H",
                "address": "", "phone": "", "rib": "", "footer": ""}
MONTHS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
             "novembre", "décembre"]
TASK_STATUSES = ("todo", "doing", "done")
AUTO_DEADLINE_DAYS = 10  # an automatic task appears this many days before a tax deadline
AUTO_REVIEW_MIN = 1  # documents waiting for review before a task is created for the client


def q(x) -> Decimal:
    return Decimal(str(x or 0)).quantize(MILLIMES, rounding=ROUND_HALF_UP)


def fee_settings(raw: dict | None) -> dict:
    out = dict(DEFAULT_FEES)
    out.update({k: v for k, v in (raw or {}).items() if k in DEFAULT_FEES and v is not None})
    return out


def period_label(period: str) -> str:
    y, m = period.split("-")
    return f"{MONTHS_FR[int(m) - 1]} {y}"


def default_line(period: str) -> str:
    return f"Honoraires de tenue comptable — {period_label(period)}"


def invoice_amounts(lines: list[dict], vat_rate, stamp) -> dict:
    """lines = [{label, amount (excl. VAT)}] -> amounts of the invoice."""
    ht = q(sum((q(ln.get("amount")) for ln in lines), Decimal(0)))
    vat = q(ht * q(vat_rate) / 100)
    st = q(stamp)
    return {"amount_ht": ht, "vat_rate": q(vat_rate), "vat": vat, "stamp": st, "total": q(ht + vat + st)}


def invoice_number(prefix: str, year: int, existing: list[str]) -> str:
    """Next number of the year: H-2026-0001, H-2026-0002… (no gap reuse: max + 1)."""
    head = f"{prefix}-{year}-"
    seqs = [int(n[len(head):]) for n in existing if n.startswith(head) and n[len(head):].isdigit()]
    return f"{head}{(max(seqs) if seqs else 0) + 1:04d}"


def due_date(issued: date, payment_days: int) -> date:
    return issued + timedelta(days=int(payment_days or 0))


def invoice_status(total, paid, withheld, cancelled: bool, due: date, today: date) -> str:
    """paid | partial | overdue | unpaid | cancelled."""
    if cancelled:
        return "cancelled"
    rest = q(total) - q(paid) - q(withheld)
    if rest <= 0:
        return "paid"
    if due < today:
        return "overdue"
    return "partial" if q(paid) + q(withheld) > 0 else "unpaid"


def remaining(total, paid, withheld) -> Decimal:
    return max(q(total) - q(paid) - q(withheld), Decimal(0))


def balances(invoices: list[dict]) -> dict:
    """invoices = [{client_id, total, paid, withheld, status}] -> per client: invoiced, received, due, overdue."""
    out: dict = {}
    for inv in invoices:
        if inv["status"] == "cancelled":
            continue
        b = out.setdefault(inv["client_id"], {"invoiced": Decimal(0), "received": Decimal(0), "due": Decimal(0),
                                              "overdue": Decimal(0)})
        rest = remaining(inv["total"], inv["paid"], inv["withheld"])
        b["invoiced"] += q(inv["total"])
        b["received"] += q(inv["paid"]) + q(inv["withheld"])
        b["due"] += rest
        if inv["status"] == "overdue":
            b["overdue"] += rest
    return out


def clients_to_invoice(clients: list[dict], invoiced_ids: set) -> list[dict]:
    """clients = [{id, monthly_fee}] -> those with a fee and no invoice yet for the period."""
    return [c for c in clients if q(c.get("monthly_fee")) > 0 and c["id"] not in invoiced_ids]


# ---------------- tasks ----------------
@dataclass
class AutoTask:
    key: str  # stable: the same situation gives the same key (no duplicates)
    kind: str  # deadline | review | missing
    title: str
    client_id: object
    due: date | None
    link: str


def auto_tasks(today: date, deadlines: list[dict], to_review: dict, missing: dict, period: str) -> list[AutoTask]:
    """Tasks the office should do now.

    deadlines = [{client_id, client, code, period, label, due, status}]  (tax calendar, status != filed)
    to_review = {client_id: (client name, number of documents waiting for review)}
    missing   = {client_id: (client name, [missing checklist codes])} for `period` (last month)
    """
    out = []
    for d in deadlines:
        if d["status"] == "filed" or d["due"] > today + timedelta(days=AUTO_DEADLINE_DAYS):
            continue
        out.append(AutoTask(f"deadline:{d['client_id']}:{d['code']}:{d['period']}", "deadline",
                            f"{d['label']} {d['period']} — {d['client']}", d["client_id"], d["due"], "/tax"))
    y, w, _ = today.isocalendar()
    for cid, (name, n) in to_review.items():
        if n >= AUTO_REVIEW_MIN:  # one review task per client and per week (it comes back next week if closed)
            out.append(AutoTask(f"review:{cid}:{y}-W{w:02d}", "review", f"Réviser {n} pièce(s) — {name}", cid, None,
                                f"/documents?status=to_review&client_id={cid}"))
    for cid, (name, codes) in missing.items():
        if codes:
            out.append(AutoTask(f"missing:{cid}:{period}", "missing",
                                f"Relancer pour les pièces manquantes de {period_label(period)} — {name}", cid,
                                None, f"/checklist?period={period}"))
    return out


def sync_plan(existing: dict, wanted: list[AutoTask]) -> tuple[list[AutoTask], list, list]:
    """existing = {key: (task id, status, title)} of the automatic tasks already stored.

    Returns (to create, ids to close because the situation is solved, [(id, new title)] to rename).
    A task closed by hand is not reopened while its key stays the same.
    """
    keys = {t.key for t in wanted}
    create = [t for t in wanted if t.key not in existing]
    close = [tid for k, (tid, status, _title) in existing.items() if k not in keys and status != "done"]
    rename = [(existing[t.key][0], t.title) for t in wanted
              if t.key in existing and existing[t.key][2] != t.title and existing[t.key][1] != "done"]
    return create, close, rename


def task_bucket(due: date | None, status: str, today: date) -> str:
    """late | today | week | later | none | done (grouping of the list)."""
    if status == "done":
        return "done"
    if due is None:
        return "none"
    if due < today:
        return "late"
    if due == today:
        return "today"
    return "week" if due <= today + timedelta(days=7) else "later"
