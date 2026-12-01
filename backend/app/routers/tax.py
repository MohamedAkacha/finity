"""Tax obligations of the clients: calendar of deadlines and monthly declaration preparation."""
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import audit
from app.deps import ANY_ROLE, MANAGERS, CurrentUser, feature, get_db, require
from app.engine.analyze import data_from_fields
from app.engine.common import to_date
from app.engine.tax import OBLIGATIONS, DeclDoc, deadlines, legal_form, monthly_declaration
from app.models import Client, DocStatus, Document, Extraction, JournalEntry, Office, TaxFiling

router = APIRouter(prefix="/tax", tags=["tax"], dependencies=[Depends(feature("tax"))])
SOON_DAYS = 5


def office_holidays(db: Session, office_id: UUID) -> set[date]:
    """Extra non-working days (religious holidays…) typed by the office in the settings."""
    raw = ((db.get(Office, office_id).settings or {}).get("tax") or {}).get("holidays") or []
    return {d for d in (to_date(x) for x in raw) if d}


def client_deadlines(c: Client, start: date, end: date, holidays: set[date]):
    return deadlines(legal_form(c.legal_form, c.tax_id), c.tax_regime, bool(c.teledeclaration), start, end, holidays)


@router.get("/calendar")
def calendar(months: int = Query(3, ge=1, le=12), client_id: UUID | None = None,
             user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    """Deadlines of every client, from last month (late ones) to `months` ahead."""
    today = datetime.now(UTC).date()
    start = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
    end = (today.replace(day=1) + timedelta(days=32 * months)).replace(day=1) - timedelta(days=1)
    holidays = office_holidays(db, user.office_id)
    stmt = select(Client).where(Client.archived.is_(False)).order_by(Client.name)
    if client_id:
        stmt = stmt.where(Client.id == client_id)
    clients = db.scalars(stmt).all()
    filings = {(f.client_id, f.code, f.period): f for f in db.scalars(select(TaxFiling)).all()}
    items, unknown = [], []
    for c in clients:
        form = legal_form(c.legal_form, c.tax_id)
        if form is None:
            unknown.append({"id": str(c.id), "name": c.name})
            continue
        for d in client_deadlines(c, start, end, holidays):
            f = filings.get((c.id, d.code, d.period))
            status = f.status if f else "todo"
            if status != "filed" and d.due < today - timedelta(days=31):
                continue  # old and not followed in FINITY: not shown
            items.append({"client": {"id": str(c.id), "name": c.name, "legal_form": form}, "code": d.code,
                          "label": d.label, "period": d.period, "due": d.due.isoformat(), "status": status,
                          "days_left": (d.due - today).days, "late": status != "filed" and d.due < today})
    items.sort(key=lambda i: (i["due"], i["client"]["name"]))
    return {"today": today.isoformat(), "items": items, "clients_without_form": unknown, "obligations": OBLIGATIONS}


def _period_bounds(period: str) -> tuple[date, date]:
    y, m = (int(x) for x in period.split("-"))
    first = date(y, m, 1)
    return first, (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)


@router.get("/{client_id}/monthly")
def monthly(client_id: UUID, period: str = Query(pattern=r"^\d{4}-\d{2}$"),
            user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    """Figures of the monthly declaration, from the documents approved for this month."""
    c = db.get(Client, client_id)
    if c is None:
        raise HTTPException(404, "Client introuvable")
    first, last = _period_bounds(period)
    entries = db.execute(
        select(JournalEntry.document_id, JournalEntry.journal)
        .join(Document, Document.id == JournalEntry.document_id)
        .where(JournalEntry.client_id == client_id, JournalEntry.entry_date >= first, JournalEntry.entry_date <= last,
               Document.status.in_([DocStatus.approved.value, DocStatus.exported.value]))
    ).all()
    journals: dict = {}
    for doc_id, journal in entries:
        journals.setdefault(doc_id, journal)
    docs = []
    for d, ext in db.execute(select(Document, Extraction).join(Extraction, Extraction.document_id == Document.id)
                             .where(Document.id.in_(list(journals)))).all():
        docs.append(DeclDoc(str(d.id), d.filename, d.doc_type or "", journals.get(d.id), data_from_fields(ext.fields)))
    filing = db.scalar(select(TaxFiling).where(TaxFiling.client_id == client_id, TaxFiling.code == "monthly",
                                               TaxFiling.period == period))
    credit = filing.credit_reported if filing else _previous_credit(db, client_id, first)
    pending = db.scalar(select(Document.id).join(JournalEntry, JournalEntry.document_id == Document.id).where(
        JournalEntry.client_id == client_id, JournalEntry.entry_date >= first, JournalEntry.entry_date <= last,
        Document.status == DocStatus.to_review.value).limit(1))
    return {"client": {"id": str(c.id), "name": c.name, "tax_id": c.tax_id}, "period": period,
            "figures": monthly_declaration(docs, c.tax_id, credit),
            "status": filing.status if filing else "todo", "note": filing.note if filing else None,
            "filed_at": filing.filed_at if filing else None, "documents_pending_review": pending is not None}


def _previous_credit(db: Session, client_id: UUID, first: date) -> Decimal:
    """VAT credit carried from the previous month, if that month was prepared in FINITY."""
    prev = (first - timedelta(days=1)).strftime("%Y-%m")
    f = db.scalar(select(TaxFiling).where(TaxFiling.client_id == client_id, TaxFiling.code == "monthly",
                                          TaxFiling.period == prev))
    return Decimal(str((f.figures or {}).get("credit_to_carry") or 0)) if f else Decimal(0)


class FilingIn(BaseModel):
    status: str = Field(pattern=r"^(todo|prepared|filed)$")
    credit_reported: Decimal | None = None
    note: str | None = Field(None, max_length=1000)
    figures: dict | None = None


@router.put("/{client_id}/filings/{code}/{period}")
def save_filing(client_id: UUID, code: str, period: str, body: FilingIn,
                user: CurrentUser = Depends(require(*MANAGERS)), db: Session = Depends(get_db)):
    if code not in OBLIGATIONS or db.get(Client, client_id) is None:
        raise HTTPException(404, "Client introuvable")
    f = db.scalar(select(TaxFiling).where(TaxFiling.client_id == client_id, TaxFiling.code == code,
                                          TaxFiling.period == period))
    if f is None:
        f = TaxFiling(office_id=user.office_id, client_id=client_id, code=code, period=period[:10])
        db.add(f)
    f.status, f.updated_by = body.status, user.id
    if body.credit_reported is not None:
        f.credit_reported = body.credit_reported
    if body.note is not None:
        f.note = body.note
    if body.figures is not None:
        f.figures = body.figures
    f.filed_at = datetime.now(UTC) if body.status == "filed" else None
    audit(db, user, "tax.filing", "client", client_id, after={"code": code, "period": period, "status": body.status})
    return {"ok": True, "status": f.status}


def upcoming_for_notifications(db: Session, office_id: UUID) -> list[dict]:
    """Deadlines in the next days not marked as filed (for the bell)."""
    today = datetime.now(UTC).date()
    holidays = office_holidays(db, office_id)
    filed = {(f.client_id, f.code, f.period) for f in db.scalars(select(TaxFiling).where(TaxFiling.status == "filed")).all()}
    out = []
    for c in db.scalars(select(Client).where(Client.archived.is_(False))).all():
        for d in client_deadlines(c, today - timedelta(days=3), today + timedelta(days=SOON_DAYS), holidays):
            if (c.id, d.code, d.period) not in filed:
                out.append({"client": c.name, "code": d.code, "period": d.period, "due": d.due.isoformat(),
                            "days_left": (d.due - today).days})
    return out
