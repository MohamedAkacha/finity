"""FINITY Credits rules. Pure Python; the ledger rows live in the database.

Ledger kinds and signs:
  purchase  +N   credits bought
  reserve   -N   held before processing
  release   +N   hold returned (always the full reserved amount)
  consume   -N   actual cost after processing
  adjust    ±N   manual correction by the platform operator
Balance = SUM(amount).
"""
import math
from dataclasses import dataclass

# Credits per page (or per file for structured inputs). To calibrate after the pilot.
DEFAULT_PRICING = {
    "structured": 1,      # TEIF XML, CSV/Excel bank statement: per file
    "digital_pdf": 1,     # text PDF: per page
    "ocr": 2,             # scanned invoice / certificate: per page
    "ocr_bank": 3,        # scanned bank statement: per page
}
STRUCTURED_EXT = (".xml", ".csv", ".xlsx", ".xlsm")


class InsufficientCredits(Exception):
    def __init__(self, needed: int, balance: int):
        super().__init__(f"Crédits insuffisants : {needed} nécessaires, solde {balance}")
        self.needed, self.balance = needed, balance


@dataclass
class LedgerRow:
    kind: str
    amount: int


def balance(rows: list[LedgerRow]) -> int:
    return sum(r.amount for r in rows)


def estimate(filename: str, pages: int, pricing: dict | None = None) -> int:
    """Upper-bound estimate before we know the document type (worst case: OCR)."""
    p = {**DEFAULT_PRICING, **(pricing or {})}
    if filename.lower().endswith(STRUCTURED_EXT):
        return p["structured"]
    return max(1, pages) * max(p["ocr"], p["ocr_bank"])


def actual_cost(source: str, doc_type: str | None, pages: int, pricing: dict | None = None) -> int:
    p = {**DEFAULT_PRICING, **(pricing or {})}
    pages = max(1, pages)
    if source in ("teif", "tabular"):
        return p["structured"]
    if source == "digital_pdf":
        return pages * p["digital_pdf"]
    if doc_type == "bank_statement":
        return pages * p["ocr_bank"]
    return pages * p["ocr"]


def check_reserve(current_balance: int, needed: int) -> None:
    if needed > current_balance:
        raise InsufficientCredits(needed, current_balance)


def settle(reserved: int, cost: int) -> list[LedgerRow]:
    """Rows to append after processing: release the hold, consume the real cost."""
    return [LedgerRow("release", reserved), LedgerRow("consume", -min(cost, reserved) if reserved else -cost)]


def refund(reserved: int) -> list[LedgerRow]:
    """Technical failure: give everything back."""
    return [LedgerRow("release", reserved)] if reserved else []


def credits_for_dinars(dinars: float, price_per_credit: float) -> int:
    return math.floor(dinars / price_per_credit)


# ---------------- AI modes (Automatique / Précis / Maximum) ----------------
AI_MODES = ("auto", "precise", "maximum")
DEFAULT_MODE_MULTIPLIERS = {"auto": 1, "precise": 3, "maximum": 6}  # TO CALIBRATE with the real costs


def mode_multiplier(mode: str | None, multipliers: dict | None = None) -> int:
    m = {**DEFAULT_MODE_MULTIPLIERS, **(multipliers or {})}
    return int(m.get(mode or "auto", 1))


def effective_mode(document_mode: str | None, client_mode: str | None, office_mode: str | None) -> str:
    """The most specific choice wins: this document, then the client, then the office (default: auto)."""
    for m in (document_mode, client_mode, office_mode):
        if m in AI_MODES:
            return m
    return "auto"


def cost_with_mode(base: int, source: str, mode: str | None, multipliers: dict | None = None) -> int:
    """Structured files never use the AI: the mode does not change their cost."""
    if source in ("teif", "tabular") or base == 0:
        return base
    return base * mode_multiplier(mode, multipliers)


# ---------------- credit lots: subscription credits and packs that expire ----------------
@dataclass
class LedgerEvent:
    id: str
    kind: str  # grant | purchase | adjust | reserve | release | consume | expire
    amount: int
    reference: str | None
    created_at: object  # datetime
    expires_at: object | None = None  # datetime (positive rows only)
    bucket: str | None = None  # plan | pack | other


@dataclass
class Lot:
    id: str
    bucket: str
    granted: int
    remaining: int
    expires_at: object | None
    created_at: object


BUCKET_ORDER = {"plan": 0, "pack": 1, "other": 2}  # subscription credits are used first


def _alloc_order(lot: Lot):
    far = lot.created_at.replace(year=9999) if lot.expires_at is None else lot.expires_at
    return (BUCKET_ORDER.get(lot.bucket, 2), far, lot.created_at)


def replay(events: list[LedgerEvent], now) -> tuple[dict[str, Lot], int]:
    """Rebuild the lots from the ledger. Returns (lots by id, balance not yet covered by a lot).

    Spending takes from the lots that expire first, subscription credits before packs; a release gives back
    to the lots its reservation came from. Old rows written before lots existed are handled as one lot
    without expiry ("other")."""
    lots: dict[str, Lot] = {}
    taken: dict[str, list[tuple[str, int]]] = {}  # reference -> [(lot id, amount)] of its reservations
    loose = 0  # spent with no lot available (should not happen) or legacy balance

    def spend(amount: int, at, reference: str | None) -> None:
        nonlocal loose
        need = amount
        for lot in sorted((x for x in lots.values() if x.remaining > 0 and (x.expires_at is None or x.expires_at > at)),
                          key=_alloc_order):
            if need <= 0:
                break
            t = min(lot.remaining, need)
            lot.remaining -= t
            need -= t
            if reference:
                taken.setdefault(reference, []).append((lot.id, t))
        loose -= need

    for e in sorted(events, key=lambda x: x.created_at):
        if e.kind == "expire":
            lot = lots.get((e.reference or "").removeprefix("expire:"))
            if lot:
                lot.remaining = max(lot.remaining + e.amount, 0)
            continue
        if e.amount > 0 and e.kind != "release":
            lots[e.id] = Lot(e.id, e.bucket or "other", e.amount, e.amount, e.expires_at, e.created_at)
        elif e.amount > 0:  # release: back to where the reservation came from
            give = e.amount
            for lot_id, t in reversed(taken.get(e.reference or "", [])):
                if give <= 0:
                    break
                back = min(t, give)
                lots[lot_id].remaining += back
                give -= back
            if e.reference in taken:
                del taken[e.reference]
            if give > 0:
                lots[e.id] = Lot(e.id, "other", give, give, None, e.created_at)
        else:
            spend(-e.amount, e.created_at, e.reference if e.kind == "reserve" else None)
    return lots, loose


def available(lots: dict[str, Lot], now) -> int:
    return sum(x.remaining for x in lots.values() if x.expires_at is None or x.expires_at > now)


def due_expirations(lots: dict[str, Lot], now) -> list[tuple[str, int]]:
    """[(lot id, credits to expire)] for the lots past their date that still hold credits."""
    return [(x.id, x.remaining) for x in lots.values() if x.expires_at is not None and x.expires_at <= now
            and x.remaining > 0]


# ---------------- subscriptions ----------------
PLANS = {  # prices in dinars excl. VAT — TO CONFIRM after measuring the real costs with the first office
    # Starter: entry offer against low-cost competitors; reading + review + bank + export only
    "starter": {"label": "Starter", "price_month": 79, "credits": 300, "max_clients": 8, "max_users": 1,
                "without": ["tax", "fees"]},
    "essentiel": {"label": "Essentiel", "price_month": 149, "credits": 600, "max_clients": 15, "max_users": 2},
    "pro": {"label": "Pro", "price_month": 299, "credits": 1500, "max_clients": 40, "max_users": 5},
    "cabinet": {"label": "Cabinet+", "price_month": 549, "credits": 4000, "max_clients": None, "max_users": None},
}
PACKS = {"500": {"credits": 500, "price": 40}, "1500": {"credits": 1500, "price": 110},
         "5000": {"credits": 5000, "price": 330}}
PACK_VALIDITY_MONTHS = 12
ANNUAL_FREE_MONTHS = 2  # an annual subscription costs 10 months
LOW_SHARE = 0.20  # alert when less than 20 % of the monthly credits remain


def add_months(d, months: int):
    """Same day N months later (the 31st becomes the last day of a shorter month)."""
    import calendar

    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    return d.replace(year=year, month=month, day=min(d.day, calendar.monthrange(year, month)[1]))


def annual_price(price_month: int) -> int:
    return price_month * (12 - ANNUAL_FREE_MONTHS)


def subscription_status(paid_until, today) -> str:
    """trial (no subscription yet) | active | expired."""
    if paid_until is None:
        return "trial"
    return "active" if paid_until >= today else "expired"


def current_period(started_on, today) -> tuple[object, object, int]:
    """(start, end exclusive, index) of the monthly period containing today, anchored on the start day."""
    k = (today.year - started_on.year) * 12 + today.month - started_on.month
    if add_months(started_on, k) > today:
        k -= 1
    k = max(k, 0)
    return add_months(started_on, k), add_months(started_on, k + 1), k


FEATURE_LABELS = {"tax": "Fiscalité", "fees": "Honoraires"}


def plan_allows(plan: str | None, feature: str) -> bool:
    """Trial (no plan) and the full plans have everything; Starter has no tax calendar and no fees."""
    return feature not in (PLANS.get(plan or "", {}).get("without") or [])


def discounted(price: float, percent: int | None, until, today) -> float:
    """Launch offer: -percent until the given date (included)."""
    if percent and until and today <= until:
        return round(price * (100 - percent) / 100, 3)
    return price


def low_credit_alert(balance: int, monthly_credits: int | None, fallback: int = 20) -> bool:
    if monthly_credits:
        return balance < monthly_credits * LOW_SHARE
    return balance < fallback
