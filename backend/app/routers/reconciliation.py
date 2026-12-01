"""Bank reconciliation: link bank statement operations to invoices, credit notes and utility bills.

Confirming a match replaces the suspense account (471) of the bank entry with the supplier (401)
or customer (411) account, so the exported bank journal is final.
"""
from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.audit import audit
from app.deps import ANY_ROLE, MANAGERS, CurrentUser, get_db, require
from app.engine.analyze import data_from_fields
from app.engine.common import EntryContext, to_date, to_decimal
from app.engine.doctypes import REGISTRY, get_doctype
from app.engine.reconcile import AUTO_CONFIRM_SCORE, BankOp, OpenItem, suggest
from app.models import BankMatch, Client, DocStatus, Document, Extraction, JournalEntry
from app.services.documents import build_context

router = APIRouter(prefix="/reconciliation", tags=["reconciliation"])

LIVE = (DocStatus.to_review.value, DocStatus.approved.value, DocStatus.exported.value)
MATCHABLE = ("invoice", "credit_note", "utility_bill")


class MatchIn(BaseModel):
    bank_document_id: UUID
    line_index: int
    target_document_id: UUID


def _data(db: Session, doc_id) -> dict:
    ext = db.scalar(select(Extraction).where(Extraction.document_id == doc_id))
    return data_from_fields(ext.fields) if ext else {}


def _period_ok(d: date | None, period: str | None) -> bool:
    return not period or (d is not None and d.strftime("%Y-%m") == period)


def _bank_ops(db: Session, client_id: UUID, period: str | None) -> tuple[list[BankOp], dict, set[str]]:
    docs = db.scalars(select(Document).where(Document.client_id == client_id, Document.doc_type == "bank_statement",
                                             Document.status.in_(LIVE)).order_by(Document.created_at)).all()
    ops, names, locked = [], {}, set()
    for doc in docs:
        names[str(doc.id)] = doc.filename
        if doc.status == DocStatus.exported.value:
            locked.add(str(doc.id))  # its bank journal is already in the accounting software
        for i, ln in enumerate(_data(db, doc.id).get("lines") or []):
            d = to_date(ln.get("date"))
            debit, credit = to_decimal(ln.get("debit")), to_decimal(ln.get("credit"))
            if d is None or not (debit or credit) or not _period_ok(d, period):
                continue
            ops.append(BankOp(str(doc.id), i, d, ln.get("label") or "", abs(debit or credit),
                              "out" if debit else "in"))
    return ops, names, locked


def _open_items(db: Session, client_id: UUID, ctx: EntryContext) -> tuple[list[OpenItem], dict]:
    docs = db.scalars(select(Document).where(Document.client_id == client_id, Document.doc_type.in_(MATCHABLE),
                                             Document.status.in_(LIVE))).all()
    # withholding certificates reduce what is actually paid for the invoices they mention
    withheld: dict[str, Decimal] = {}
    for w in db.scalars(select(Document).where(Document.client_id == client_id, Document.doc_type == "withholding",
                                               Document.status.in_(LIVE))).all():
        wd = _data(db, w.id)
        amount = to_decimal(wd.get("withheld_amount"))
        for number in wd.get("related_invoices") or []:
            if amount:
                withheld[str(number).strip().upper()] = amount
    items, meta = [], {}
    for doc in docs:
        data = _data(db, doc.id)
        ttc = to_decimal(data.get("total_ttc"))
        if not ttc:
            continue
        if doc.doc_type == "utility_bill":
            direction, partner = "out", data.get("provider_name")
        else:
            sale = get_doctype(doc.doc_type).direction(data, ctx) == "sale"
            partner = data.get("buyer_name") if sale else data.get("seller_name")
            direction = "in" if sale else "out"
            if doc.doc_type == "credit_note":
                direction = "out" if direction == "in" else "in"
        number = data.get("number")
        cut = withheld.get(str(number or "").strip().upper())
        items.append(OpenItem(str(doc.id), doc.doc_type, number, partner, to_date(data.get("date")),
                              ttc - cut if cut else ttc, direction, ttc if cut else None))
        meta[str(doc.id)] = {"filename": doc.filename, "doc_type": doc.doc_type,
                             "doc_type_label": REGISTRY[doc.doc_type].label, "number": number, "partner": partner,
                             "date": data.get("date"), "amount": str(ttc), "status": doc.status}
    return items, meta


def _bank_entry(db: Session, bank_doc: Document, index: int, op: BankOp | None) -> JournalEntry | None:
    entry = db.scalar(select(JournalEntry).where(JournalEntry.document_id == bank_doc.id,
                                                 JournalEntry.source_line == index))
    if entry is None and op is not None:
        # entries created before line indexes existed: find by date and amount
        for e in db.scalars(select(JournalEntry).where(JournalEntry.document_id == bank_doc.id,
                                                       JournalEntry.entry_date == op.date)).all():
            if any(abs((ln.debit or ln.credit) - op.amount) <= Decimal("0.01") for ln in e.lines):
                return e
    return entry


def _swap_account(entry: JournalEntry | None, old: str, new: str, suffix: str | None = None) -> None:
    if entry is None:
        return
    for ln in entry.lines:
        if ln.account == old:
            ln.account = new
            if suffix and suffix not in ln.label:
                ln.label = f"{ln.label} · {suffix}"[:300]
            return


def _confirm(db: Session, user: CurrentUser, client_id: UUID, body: MatchIn, score: int = 0, auto: bool = False) -> BankMatch:
    bank = db.get(Document, body.bank_document_id)
    target = db.get(Document, body.target_document_id)
    if bank is None or target is None or bank.client_id != client_id or target.client_id != client_id:
        raise HTTPException(404, "Document introuvable")
    if bank.doc_type != "bank_statement" or target.doc_type not in MATCHABLE:
        raise HTTPException(400, "Rapprochement impossible entre ces documents")
    if bank.status == DocStatus.exported.value:
        raise HTTPException(409, "Ce relevé est déjà exporté : son journal de banque ne peut plus changer")
    if db.scalar(select(BankMatch).where(BankMatch.bank_document_id == bank.id, BankMatch.line_index == body.line_index)):
        raise HTTPException(409, "Cette opération est déjà rapprochée")
    if db.scalar(select(BankMatch).where(BankMatch.target_document_id == target.id)):
        raise HTTPException(409, "Ce document est déjà rapproché avec une autre opération")
    lines = _data(db, bank.id).get("lines") or []
    if not 0 <= body.line_index < len(lines):
        raise HTTPException(400, "Opération introuvable")
    ln = lines[body.line_index]
    debit, credit = to_decimal(ln.get("debit")), to_decimal(ln.get("credit"))
    op = BankOp(str(bank.id), body.line_index, to_date(ln.get("date")) or date.today(), ln.get("label") or "",
                abs(debit or credit or Decimal(0)), "out" if debit else "in")

    ctx = build_context(db, bank)
    partner_account = ctx.acc("supplier" if op.direction == "out" else "customer")
    target_number = _data(db, target.id).get("number")
    entry = _bank_entry(db, bank, body.line_index, op)
    _swap_account(entry, ctx.acc("suspense"), partner_account, f"Rappr. {target_number}" if target_number else None)
    if entry is not None and target_number:
        entry.reference = str(target_number)[:100]  # N° pièce in the export
    bank.entry_edited = True  # a reprocess must not erase the reconciliation

    m = BankMatch(office_id=user.office_id, client_id=client_id, bank_document_id=bank.id, line_index=body.line_index,
                  target_document_id=target.id, amount=op.amount, score=score, auto=auto, confirmed_by=user.id)
    db.add(m)
    audit(db, user, "reconciliation.match", "document", bank.id,
          after={"line": body.line_index, "target": str(target.id), "amount": str(op.amount), "auto": auto})
    return m


@router.get("/{client_id}")
def overview(client_id: UUID, period: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"),
             user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    client = db.get(Client, client_id)
    if client is None:
        raise HTTPException(404, "Client introuvable")
    ops, bank_names, locked = _bank_ops(db, client_id, period)
    some_bank = db.scalar(select(Document).where(Document.client_id == client_id, Document.doc_type == "bank_statement"))
    ctx = build_context(db, some_bank) if some_bank else EntryContext(client.tax_id, {})
    items, meta = _open_items(db, client_id, ctx)

    matches = db.scalars(select(BankMatch).where(BankMatch.client_id == client_id)).all()
    matched_ops = {(str(m.bank_document_id), m.line_index): m for m in matches}
    matched_targets = {str(m.target_document_id) for m in matches}
    free_ops = [o for o in ops if (o.document_id, o.index) not in matched_ops and o.document_id not in locked]
    free_items = [i for i in items if i.document_id not in matched_targets]
    suggestions = {(s.op.document_id, s.op.index): s for s in suggest(free_ops, free_items)}

    rows, matched_amount, total = [], Decimal(0), Decimal(0)
    for o in ops:
        key = (o.document_id, o.index)
        total += o.amount
        row = {"document_id": o.document_id, "filename": bank_names.get(o.document_id), "index": o.index,
               "date": o.date.isoformat(), "label": o.label, "amount": str(o.amount), "direction": o.direction,
               "status": "unmatched", "match": None, "suggestion": None, "locked": o.document_id in locked}
        if key in matched_ops:
            m = matched_ops[key]
            row["status"] = "matched"
            row["match"] = {**meta.get(str(m.target_document_id), {}), "document_id": str(m.target_document_id),
                            "score": m.score, "auto": m.auto}
            matched_amount += o.amount
        elif key in suggestions:
            s = suggestions[key]
            row["status"] = "suggested"
            row["suggestion"] = {**meta[s.item.document_id], "document_id": s.item.document_id, "score": s.score,
                                 "reasons": s.reasons, "expected_amount": str(s.item.amount)}
        rows.append(row)

    # what needs a decision first, then what has no document, then what is done
    order = {"suggested": 0, "unmatched": 1, "matched": 2}
    rows.sort(key=lambda r: (r["locked"], order[r["status"]], r["date"], r["filename"] or "", r["index"]))

    return {
        "client": {"id": str(client.id), "name": client.name},
        "summary": {
            "operations": len(ops),
            "matched": sum(r["status"] == "matched" for r in rows),
            "suggested": sum(r["status"] == "suggested" for r in rows),
            "unmatched": sum(r["status"] == "unmatched" for r in rows),
            "matched_amount": str(matched_amount),
            "total_amount": str(total),
            "auto_ready": sum(1 for s in suggestions.values() if s.score >= AUTO_CONFIRM_SCORE),
        },
        "operations": rows,
        "open_items": [{**meta[i.document_id], "document_id": i.document_id, "direction": i.direction,
                        "expected_amount": str(i.amount)} for i in free_items],
    }


@router.post("/{client_id}/match", status_code=201)
def match(client_id: UUID, body: MatchIn, user: CurrentUser = Depends(require(*MANAGERS)), db: Session = Depends(get_db)):
    m = _confirm(db, user, client_id, body)
    return {"id": str(m.id)}


@router.post("/{client_id}/unmatch")
def unmatch(client_id: UUID, body: MatchIn, user: CurrentUser = Depends(require(*MANAGERS)),
            db: Session = Depends(get_db)):
    m = db.scalar(select(BankMatch).where(BankMatch.client_id == client_id,
                                          BankMatch.bank_document_id == body.bank_document_id,
                                          BankMatch.line_index == body.line_index))
    if m is None:
        raise HTTPException(404, "Aucun rapprochement pour cette opération")
    bank = db.get(Document, m.bank_document_id)
    if bank.status == DocStatus.exported.value:
        raise HTTPException(409, "Ce relevé est déjà exporté : son journal de banque ne peut plus changer")
    ctx = build_context(db, bank)
    entry = _bank_entry(db, bank, m.line_index, None)
    if entry is not None:
        for ln in entry.lines:
            if ln.account != ctx.acc("bank"):
                ln.account = ctx.acc("suspense")
                ln.label = ln.label.split(" · Rappr.")[0]
        entry.reference = None
    audit(db, user, "reconciliation.unmatch", "document", bank.id,
          before={"line": m.line_index, "target": str(m.target_document_id)})
    db.execute(delete(BankMatch).where(BankMatch.id == m.id))
    return {"ok": True}


@router.post("/{client_id}/auto")
def auto_match(client_id: UUID, period: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"),
               user: CurrentUser = Depends(require(*MANAGERS)), db: Session = Depends(get_db)):
    """Confirm every suggestion scoring at least AUTO_CONFIRM_SCORE."""
    data = overview(client_id, period, user, db)
    done = 0
    for row in data["operations"]:
        s = row["suggestion"]
        if row["status"] == "suggested" and s and s["score"] >= AUTO_CONFIRM_SCORE:
            bank = db.get(Document, UUID(row["document_id"]))
            if bank.status == DocStatus.exported.value:
                continue
            _confirm(db, user, client_id, MatchIn(bank_document_id=UUID(row["document_id"]), line_index=row["index"],
                                                  target_document_id=UUID(s["document_id"])), s["score"], auto=True)
            db.flush()
            done += 1
    return {"matched": done}

