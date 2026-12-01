"""Bank reconciliation: match bank statement operations with open documents. Pure Python.

Each suggestion carries a score (0-100) and human-readable reasons, so the accountant
understands why FINITY proposes it. Assignment is one-to-one, best scores first.
"""
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

TOLERANCE = Decimal("0.010")
AUTO_CONFIRM_SCORE = 90


@dataclass
class BankOp:
    document_id: str
    index: int
    date: date
    label: str
    amount: Decimal  # always positive
    direction: str  # "out" (debit) | "in" (credit)


@dataclass
class OpenItem:
    document_id: str
    doc_type: str
    number: str | None
    partner_name: str | None
    date: date | None
    amount: Decimal  # amount expected on the bank (TTC, or net of withholding)
    direction: str  # "out" = we pay (purchase), "in" = we receive (sale)
    gross_amount: Decimal | None = None  # TTC when amount is net of withholding


@dataclass
class Suggestion:
    op: BankOp
    item: OpenItem
    score: int
    reasons: list[str] = field(default_factory=list)


def _norm(s: str | None) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().upper()
    return re.sub(r"[^A-Z0-9 ]+", " ", s)


STOP = {"SARL", "SA", "SUARL", "STE", "SOCIETE", "ETS", "LA", "LE", "DE", "DES", "DU", "ET", "TUNISIE", "TUNIS"}


def _tokens(name: str | None) -> set[str]:
    return {t for t in _norm(name).split() if len(t) >= 3 and t not in STOP}


def score(op: BankOp, item: OpenItem) -> tuple[int, list[str]]:
    if op.direction != item.direction:
        return 0, []
    reasons: list[str] = []
    points = 0
    diff = abs(op.amount - item.amount)
    if diff <= TOLERANCE:
        points += 60
        reasons.append("Montant identique")
    elif item.gross_amount is not None and abs(op.amount - item.gross_amount) <= TOLERANCE:
        points += 55
        reasons.append("Montant TTC identique")
    elif item.amount and diff / item.amount <= Decimal("0.02"):
        points += 25
        reasons.append("Montant proche (écart ≤ 2 %)")
    else:
        return 0, []  # amounts must agree: never suggest on name or date alone

    label = _norm(op.label)
    if item.number and len(_norm(item.number).strip()) >= 3 and _norm(item.number).strip() in label:
        points += 30
        reasons.append(f"N° {item.number} dans le libellé")
    common = _tokens(item.partner_name) & set(label.split())
    if common:
        points += 15
        reasons.append(f"Nom « {sorted(common)[0].title()} » dans le libellé")

    if item.date:
        days = (op.date - item.date).days
        if 0 <= days <= 45:
            points += 10
            reasons.append(f"{days} jour(s) après le document")
        elif -5 <= days < 0 or 45 < days <= 120:
            points += 3
        else:
            points -= 15
            reasons.append("Date éloignée du document")
    return max(0, min(100, points)), reasons


def suggest(ops: list[BankOp], items: list[OpenItem], min_score: int = 50) -> list[Suggestion]:
    """Best one-to-one suggestions, highest scores first."""
    candidates: list[Suggestion] = []
    for op in ops:
        for item in items:
            s, reasons = score(op, item)
            if s >= min_score:
                candidates.append(Suggestion(op, item, s, reasons))
    candidates.sort(key=lambda c: (-c.score, abs((c.op.date - (c.item.date or c.op.date)).days)))
    used_ops: set[tuple[str, int]] = set()
    used_items: set[str] = set()
    result = []
    for c in candidates:
        key = (c.op.document_id, c.op.index)
        if key in used_ops or c.item.document_id in used_items:
            continue
        used_ops.add(key)
        used_items.add(c.item.document_id)
        result.append(c)
    return result
