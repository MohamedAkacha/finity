"""The office's fees: monthly amount per client, fee invoices and payments. Administrator only."""
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import audit
from app.deps import ADMIN, CurrentUser, feature, get_db, require
from app.engine.office import (
    balances,
    clients_to_invoice,
    default_line,
    due_date,
    fee_settings,
    invoice_amounts,
    invoice_number,
    invoice_status,
    q,
    remaining,
)
from app.models import Client, FeeInvoice, FeePayment, Office

router = APIRouter(prefix="/fees", tags=["fees"], dependencies=[Depends(feature("fees"))])
METHODS = r"^(cash|cheque|transfer|other)$"


def _today() -> date:
    return datetime.now(UTC).date()


def _settings(db: Session, office_id: UUID) -> dict:
    return fee_settings((db.get(Office, office_id).settings or {}).get("fees"))


def _paid(db: Session, invoice_ids: list[UUID]) -> dict:
    out: dict = {i: (Decimal(0), Decimal(0)) for i in invoice_ids}
    if invoice_ids:
        for p in db.scalars(select(FeePayment).where(FeePayment.invoice_id.in_(invoice_ids))).all():
            a, w = out[p.invoice_id]
            out[p.invoice_id] = (a + p.amount, w + p.withheld)
    return out


def _out(inv: FeeInvoice, client: str | None, paid: tuple[Decimal, Decimal], today: date) -> dict:
    amount, withheld = paid
    return {"id": str(inv.id), "number": inv.number, "client": {"id": str(inv.client_id), "name": client},
            "period": inv.period, "issue_date": inv.issue_date.isoformat(), "due_date": inv.due_date.isoformat(),
            "lines": inv.lines, "amount_ht": inv.amount_ht, "vat_rate": inv.vat_rate, "vat": inv.vat,
            "stamp": inv.stamp, "total": inv.total, "paid": q(amount), "withheld": q(withheld),
            "remaining": remaining(inv.total, amount, withheld), "note": inv.note,
            "status": invoice_status(inv.total, amount, withheld, inv.cancelled, inv.due_date, today)}


def _create(db: Session, user: CurrentUser, client: Client, period: str | None, lines: list[dict],
            issued: date, note: str | None = None) -> FeeInvoice:
    s = _settings(db, user.office_id)
    numbers = list(db.scalars(select(FeeInvoice.number)).all())
    inv = FeeInvoice(office_id=user.office_id, client_id=client.id, period=period, issue_date=issued,
                     due_date=due_date(issued, s["payment_days"]), lines=[
                         {"label": ln["label"], "amount": str(q(ln["amount"]))} for ln in lines],
                     number=invoice_number(s["prefix"], issued.year, numbers), note=note, created_by=user.id,
                     **invoice_amounts(lines, s["vat_rate"], s["stamp"]))
    db.add(inv)
    db.flush()
    audit(db, user, "fees.invoice", "client", client.id, after={"number": inv.number, "total": str(inv.total)})
    return inv


@router.get("/summary")
def summary(period: str = Query(pattern=r"^\d{4}-\d{2}$"), user: CurrentUser = Depends(require(*ADMIN)),
            db: Session = Depends(get_db)):
    """One line per client: monthly fee, invoice of the period, what is still due."""
    today = _today()
    clients = db.scalars(select(Client).where(Client.archived.is_(False)).order_by(Client.name)).all()
    invoices = db.scalars(select(FeeInvoice)).all()
    paid = _paid(db, [i.id for i in invoices])
    rows = [_out(i, None, paid[i.id], today) for i in invoices]
    bal = balances([{"client_id": r["client"]["id"], **r} for r in rows])
    of_period = {r["client"]["id"]: r for r in rows if r["period"] == period and r["status"] != "cancelled"}
    zero = {"invoiced": Decimal(0), "received": Decimal(0), "due": Decimal(0), "overdue": Decimal(0)}
    out = []
    for c in clients:
        inv = of_period.get(str(c.id))
        out.append({"client": {"id": str(c.id), "name": c.name}, "monthly_fee": c.monthly_fee,
                    "invoice": {"id": inv["id"], "number": inv["number"], "status": inv["status"]} if inv else None,
                    **bal.get(str(c.id), zero)})
    totals = {k: sum((r[k] for r in out), Decimal(0)) for k in ("invoiced", "received", "due", "overdue")}
    monthly = sum((q(c.monthly_fee) for c in clients), Decimal(0))
    return {"period": period, "clients": out, "totals": totals | {"monthly_fees": monthly},
            "to_invoice": len(clients_to_invoice([{"id": str(c.id), "monthly_fee": c.monthly_fee} for c in clients],
                                                 set(of_period)))}


class FeeIn(BaseModel):
    monthly_fee: Decimal | None = Field(None, ge=0, le=1_000_000)


@router.put("/clients/{client_id}")
def set_fee(client_id: UUID, body: FeeIn, user: CurrentUser = Depends(require(*ADMIN)), db: Session = Depends(get_db)):
    c = db.get(Client, client_id)
    if c is None:
        raise HTTPException(404, "Client introuvable")
    before = str(c.monthly_fee) if c.monthly_fee is not None else None
    c.monthly_fee = q(body.monthly_fee) if body.monthly_fee else None
    audit(db, user, "fees.monthly_fee", "client", c.id, before={"monthly_fee": before},
          after={"monthly_fee": str(c.monthly_fee) if c.monthly_fee is not None else None})
    return {"ok": True, "monthly_fee": c.monthly_fee}


class GenerateIn(BaseModel):
    period: str = Field(pattern=r"^\d{4}-\d{2}$")


@router.post("/generate")
def generate(body: GenerateIn, user: CurrentUser = Depends(require(*ADMIN)), db: Session = Depends(get_db)):
    """Invoices of the month for every client that has a monthly fee and no invoice for that month yet."""
    clients = db.scalars(select(Client).where(Client.archived.is_(False)).order_by(Client.name)).all()
    done = {str(i.client_id) for i in db.scalars(select(FeeInvoice).where(
        FeeInvoice.period == body.period, FeeInvoice.cancelled.is_(False))).all()}
    todo = {c["id"] for c in clients_to_invoice([{"id": str(c.id), "monthly_fee": c.monthly_fee} for c in clients],
                                                done)}
    created = [_create(db, user, c, body.period, [{"label": default_line(body.period), "amount": c.monthly_fee}],
                       _today()).number for c in clients if str(c.id) in todo]
    return {"created": len(created), "numbers": created}


class LineIn(BaseModel):
    label: str = Field(min_length=1, max_length=200)
    amount: Decimal = Field(ge=0, le=10_000_000)


class InvoiceIn(BaseModel):
    client_id: UUID
    period: str | None = Field(None, pattern=r"^\d{4}-\d{2}$")
    lines: list[LineIn] = Field(min_length=1, max_length=20)
    issue_date: date | None = None
    note: str | None = Field(None, max_length=500)


@router.post("/invoices")
def create_invoice(body: InvoiceIn, user: CurrentUser = Depends(require(*ADMIN)), db: Session = Depends(get_db)):
    c = db.get(Client, body.client_id)
    if c is None:
        raise HTTPException(404, "Client introuvable")
    inv = _create(db, user, c, body.period, [ln.model_dump() for ln in body.lines], body.issue_date or _today(),
                  body.note)
    return _out(inv, c.name, (Decimal(0), Decimal(0)), _today())


@router.get("/invoices")
def list_invoices(client_id: UUID | None = None, status: str | None = None,
                  user: CurrentUser = Depends(require(*ADMIN)), db: Session = Depends(get_db)):
    stmt = select(FeeInvoice).order_by(FeeInvoice.issue_date.desc(), FeeInvoice.number.desc())
    if client_id:
        stmt = stmt.where(FeeInvoice.client_id == client_id)
    invoices = db.scalars(stmt.limit(500)).all()
    names = {c.id: c.name for c in db.scalars(select(Client)).all()}
    paid = _paid(db, [i.id for i in invoices])
    items = [_out(i, names.get(i.client_id), paid[i.id], _today()) for i in invoices]
    if status == "open":
        items = [i for i in items if i["status"] in ("unpaid", "partial", "overdue")]
    elif status:
        items = [i for i in items if i["status"] == status]
    return {"items": items}


def _invoice(db: Session, invoice_id: UUID) -> FeeInvoice:
    inv = db.get(FeeInvoice, invoice_id)
    if inv is None:
        raise HTTPException(404, "Facture introuvable")
    return inv


@router.get("/invoices/{invoice_id}")
def get_invoice(invoice_id: UUID, user: CurrentUser = Depends(require(*ADMIN)), db: Session = Depends(get_db)):
    """The invoice with what is needed to print it (office and client details) and its payments."""
    inv = _invoice(db, invoice_id)
    c = db.get(Client, inv.client_id)
    office = db.get(Office, user.office_id)
    payments = db.scalars(select(FeePayment).where(FeePayment.invoice_id == inv.id).order_by(FeePayment.paid_on)).all()
    s = _settings(db, user.office_id)
    return _out(inv, c.name, _paid(db, [inv.id])[inv.id], _today()) | {
        "client_details": {"name": c.name, "tax_id": c.tax_id, "email": c.contact_email, "phone": c.contact_phone},
        "office": {"name": office.name, "tax_id": office.tax_id, "address": s["address"], "phone": s["phone"],
                   "rib": s["rib"], "footer": s["footer"]},
        "payments": [{"id": str(p.id), "paid_on": p.paid_on.isoformat(), "amount": p.amount, "withheld": p.withheld,
                      "method": p.method, "reference": p.reference} for p in payments]}


class PaymentIn(BaseModel):
    paid_on: date
    amount: Decimal = Field(ge=0, le=10_000_000)
    withheld: Decimal = Field(Decimal(0), ge=0, le=10_000_000)
    method: str = Field(pattern=METHODS)
    reference: str | None = Field(None, max_length=100)


@router.post("/invoices/{invoice_id}/payments")
def add_payment(invoice_id: UUID, body: PaymentIn, user: CurrentUser = Depends(require(*ADMIN)),
                db: Session = Depends(get_db)):
    inv = _invoice(db, invoice_id)
    if inv.cancelled:
        raise HTTPException(409, "Facture annulée")
    if body.amount + body.withheld <= 0:
        raise HTTPException(422, "Montant du règlement manquant")
    db.add(FeePayment(office_id=user.office_id, invoice_id=inv.id, paid_on=body.paid_on, amount=q(body.amount),
                      withheld=q(body.withheld), method=body.method, reference=body.reference, created_by=user.id))
    db.flush()
    audit(db, user, "fees.payment", "client", inv.client_id,
          after={"number": inv.number, "amount": str(body.amount), "withheld": str(body.withheld)})
    return _out(inv, None, _paid(db, [inv.id])[inv.id], _today())


@router.delete("/invoices/{invoice_id}/payments/{payment_id}")
def delete_payment(invoice_id: UUID, payment_id: UUID, user: CurrentUser = Depends(require(*ADMIN)),
                   db: Session = Depends(get_db)):
    p = db.get(FeePayment, payment_id)
    if p is None or p.invoice_id != invoice_id:
        raise HTTPException(404, "Règlement introuvable")
    audit(db, user, "fees.payment_delete", "fee_invoice", invoice_id,
          before={"amount": str(p.amount), "withheld": str(p.withheld), "paid_on": p.paid_on.isoformat()})
    db.delete(p)
    return {"ok": True}


@router.post("/invoices/{invoice_id}/cancel")
def cancel_invoice(invoice_id: UUID, user: CurrentUser = Depends(require(*ADMIN)), db: Session = Depends(get_db)):
    """An issued invoice keeps its number; cancelling it frees the month for a new invoice."""
    inv = _invoice(db, invoice_id)
    amount, withheld = _paid(db, [inv.id])[inv.id]
    if amount + withheld > 0:
        raise HTTPException(409, "Supprimez d'abord les règlements de cette facture")
    inv.cancelled = True
    audit(db, user, "fees.cancel", "client", inv.client_id, after={"number": inv.number})
    return {"ok": True}


class FeeSettingsIn(BaseModel):
    vat_rate: Decimal | None = Field(None, ge=0, le=100)
    stamp: Decimal | None = Field(None, ge=0, le=100)
    payment_days: int | None = Field(None, ge=0, le=365)
    prefix: str | None = Field(None, pattern=r"^[A-Z0-9]{1,6}$")
    address: str | None = Field(None, max_length=300)
    phone: str | None = Field(None, max_length=60)
    rib: str | None = Field(None, max_length=60)
    footer: str | None = Field(None, max_length=300)


@router.get("/settings")
def get_fee_settings(user: CurrentUser = Depends(require(*ADMIN)), db: Session = Depends(get_db)):
    return _settings(db, user.office_id)


@router.put("/settings")
def save_fee_settings(body: FeeSettingsIn, user: CurrentUser = Depends(require(*ADMIN)), db: Session = Depends(get_db)):
    office = db.get(Office, user.office_id)
    s = dict(office.settings or {})
    fees = _settings(db, user.office_id)
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is not None:
            fees[k] = str(v) if isinstance(v, Decimal) else v
    s["fees"] = fees
    office.settings = s
    audit(db, user, "fees.settings", "office", office.id, after=fees)
    return fees
