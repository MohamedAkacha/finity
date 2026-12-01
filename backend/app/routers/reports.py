"""Accounting reports for one client: trial balance (balance générale) and general ledger (grand livre)."""
from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.deps import ANY_ROLE, CurrentUser, get_db, require
from app.engine.export import piece_number
from app.engine.workflow import Line, ledger, trial_balance
from app.models import Account, Client, DocStatus, Document, JournalEntry

router = APIRouter(prefix="/reports", tags=["reports"])


def _lines(db: Session, client_id: UUID, date_from: date, date_to: date, include_pending: bool) -> list[Line]:
    statuses = [DocStatus.approved.value, DocStatus.exported.value]
    if include_pending:
        statuses.append(DocStatus.to_review.value)
    entries = db.scalars(
        select(JournalEntry).join(Document, Document.id == JournalEntry.document_id)
        .where(JournalEntry.client_id == client_id, Document.status.in_(statuses),
               JournalEntry.entry_date >= date_from, JournalEntry.entry_date <= date_to)
    ).all()
    return [Line(e.entry_date, e.journal, piece_number(e.journal, e.reference, e.entry_date, e.source_line),
                 ln.account, ln.label, ln.debit or 0, ln.credit or 0) for e in entries for ln in e.lines]


def _client(db: Session, client_id: UUID) -> Client:
    c = db.get(Client, client_id)
    if c is None:
        raise HTTPException(404, "Client introuvable")
    return c


def _labels(db: Session, client_id: UUID) -> dict[str, str]:
    return {a.number: a.label for a in db.scalars(select(Account).where(Account.client_id == client_id)).all()}


@router.get("/{client_id}/balance")
def balance(client_id: UUID, date_from: date, date_to: date, include_pending: bool = False,
            user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    c = _client(db, client_id)
    rows = trial_balance(_lines(db, client_id, date_from, date_to, include_pending))
    labels = _labels(db, client_id)
    for r in rows:
        r["label"] = labels.get(r["account"])
    totals = {k: sum((r[k] for r in rows), 0) for k in ("debit", "credit", "balance_debit", "balance_credit")}
    return {"client": {"id": str(c.id), "name": c.name}, "rows": rows, "totals": totals}


@router.get("/{client_id}/ledger")
def general_ledger(client_id: UUID, date_from: date, date_to: date, include_pending: bool = False,
                   account: str | None = Query(None, max_length=20),
                   user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    c = _client(db, client_id)
    accounts = ledger(_lines(db, client_id, date_from, date_to, include_pending), account)
    labels = _labels(db, client_id)
    for a in accounts:
        a["label"] = labels.get(a["account"])
    return {"client": {"id": str(c.id), "name": c.name}, "accounts": accounts}
