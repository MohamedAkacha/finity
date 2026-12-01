"""Productivity rules: safe bulk approval, monthly document checklist, accounting reports.
Pure Python (unit-tested)."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

SAFE_CONFIDENCE = 0.95


def is_safe_to_approve(status: str, confidence: float | None, errors: int, warnings: int,
                       duplicate: bool, entries: int, balanced: bool) -> bool:
    """A document the accountant may approve together with others, without opening it:
    nothing to check, nothing to correct. Everything else still needs a human look."""
    return (status == "to_review" and confidence is not None and confidence >= SAFE_CONFIDENCE
            and errors == 0 and warnings == 0 and not duplicate and entries > 0 and balanced)


# ---------------- monthly checklist of documents to collect ----------------
CHECKLIST = {
    "bank_statement": "Relevé bancaire",
    "purchases": "Factures d'achat",
    "sales": "Factures de vente",
    "utility_bill": "Factures STEG / SONEDE / Télécom",
    "receipt": "Tickets et reçus",
    "withholding": "Certificats de retenue",
}
DEFAULT_EXPECTED = ["bank_statement", "purchases", "sales"]


def checklist_item(doc_type: str | None, journal: str | None) -> str | None:
    """Which checklist line a received document fills."""
    if doc_type in ("invoice", "credit_note"):
        return "sales" if journal == "VTE" else "purchases"
    if doc_type in CHECKLIST:
        return doc_type
    return None


def checklist(expected: list[str] | None, received: list[tuple[str | None, str | None]]) -> list[dict]:
    """received = [(doc_type, journal), …] for the client's documents of the period."""
    counts: dict[str, int] = defaultdict(int)
    for doc_type, journal in received:
        item = checklist_item(doc_type, journal)
        if item:
            counts[item] += 1
    codes = [c for c in (expected or DEFAULT_EXPECTED) if c in CHECKLIST]
    return [{"code": c, "label": CHECKLIST[c], "count": counts[c], "ok": counts[c] > 0} for c in codes]


# ---------------- reports ----------------
@dataclass
class Line:
    date: date
    journal: str
    piece: str
    account: str
    label: str
    debit: Decimal
    credit: Decimal


def trial_balance(lines: list[Line]) -> list[dict]:
    """Balance générale: totals per account, sorted by account number."""
    acc: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal(0), Decimal(0)])
    for ln in lines:
        acc[ln.account][0] += ln.debit or 0
        acc[ln.account][1] += ln.credit or 0
    out = []
    for account in sorted(acc):
        d, c = acc[account]
        out.append({"account": account, "debit": d, "credit": c,
                    "balance_debit": d - c if d > c else Decimal(0),
                    "balance_credit": c - d if c > d else Decimal(0)})
    return out


def ledger(lines: list[Line], account_prefix: str | None = None) -> list[dict]:
    """Grand livre: lines grouped by account, in date order, with a running balance (debit − credit)."""
    groups: dict[str, list[Line]] = defaultdict(list)
    for ln in lines:
        if not account_prefix or ln.account.startswith(account_prefix):
            groups[ln.account].append(ln)
    out = []
    for account in sorted(groups):
        running = Decimal(0)
        rows = []
        for ln in sorted(groups[account], key=lambda x: (x.date, x.journal, x.piece)):
            running += (ln.debit or 0) - (ln.credit or 0)
            rows.append({"date": ln.date.isoformat(), "journal": ln.journal, "piece": ln.piece, "label": ln.label,
                         "debit": ln.debit, "credit": ln.credit, "balance": running})
        out.append({"account": account, "lines": rows,
                    "debit": sum((r["debit"] or 0 for r in rows), Decimal(0)),
                    "credit": sum((r["credit"] or 0 for r in rows), Decimal(0)), "balance": running})
    return out
