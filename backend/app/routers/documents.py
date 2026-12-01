from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import storage
from app.audit import audit
from app.deps import ANY_ROLE, MANAGERS, CurrentUser, get_db, require
from app.engine import credits as credit_rules
from app.engine.analyze import analyze, data_from_fields
from app.engine.common import TOLERANCE
from app.engine.doctypes import REGISTRY
from app.engine.jobs import is_stuck
from app.models import (
    BankMatch,
    Client,
    DocStatus,
    Document,
    Extraction,
    JournalEntry,
    Office,
    ValidationIssue,
)
from app.pipeline.tasks import enqueue, new_task_id
from app.services import credits as credit_service
from app.services.documents import build_context, learn_from_approval, load_tax, replace_entries, save_analysis

router = APIRouter(prefix="/documents", tags=["documents"])

EDITABLE = (DocStatus.to_review.value,)


def summary(d: Document, client_name: str | None = None) -> dict:
    return {
        "id": str(d.id), "filename": d.filename, "client_id": str(d.client_id), "client_name": client_name,
        "doc_type": d.doc_type, "doc_type_label": REGISTRY[d.doc_type].label if d.doc_type in REGISTRY else None,
        "status": d.status, "confidence": d.confidence, "pages": d.pages, "source": d.source,
        "duplicate_of": str(d.duplicate_of) if d.duplicate_of else None, "error": d.error,
        "credits_used": d.credits_used, "created_at": d.created_at, "ai_mode": d.ai_mode,
    }


def _get(db: Session, doc_id: UUID) -> Document:
    d = db.get(Document, doc_id)
    if d is None:
        raise HTTPException(404, "Document introuvable")
    return d


def entries_out(db: Session, doc_id: UUID) -> list[dict]:
    entries = db.scalars(select(JournalEntry).where(JournalEntry.document_id == doc_id)
                         .order_by(JournalEntry.entry_date)).all()
    return [{
        "id": str(e.id), "journal": e.journal, "date": e.entry_date.isoformat(), "reference": e.reference,
        "label": e.label, "source_line": e.source_line,
        "lines": [{"account": ln.account, "label": ln.label, "debit": str(ln.debit), "credit": str(ln.credit)}
                  for ln in e.lines],
    } for e in entries]


def detail(db: Session, d: Document) -> dict:
    ext = db.scalar(select(Extraction).where(Extraction.document_id == d.id))
    issues = db.scalars(select(ValidationIssue).where(ValidationIssue.document_id == d.id)).all()
    client = db.get(Client, d.client_id)
    office = db.get(Office, d.office_id)
    costs = {m: credit_service.needed_for(office, client, d.filename, d.pages, m)[0] for m in credit_rules.AI_MODES}
    return {
        **summary(d, client.name),
        "client_tax_id": client.tax_id,
        "model": ext.model if ext else None,
        "ai_mode_effective": credit_service.needed_for(office, client, d.filename, d.pages, d.ai_mode)[1],
        "mode_costs": costs,
        "fields": ext.fields if ext else {},
        "critical_fields": REGISTRY[d.doc_type].critical_fields if d.doc_type in REGISTRY else [],
        # JSONB does not keep key order: send the schema order explicitly
        "field_order": list(REGISTRY[d.doc_type].schema.model_fields) if d.doc_type in REGISTRY else [],
        "issues": [{"rule": i.rule, "severity": i.severity, "message": i.message, "field": i.field}
                   for i in issues],
        "entries": entries_out(db, d.id),
        "entry_edited": d.entry_edited,
        "entry_manual": d.entry_manual,
        "reconciled_lines": db.scalar(select(func.count()).select_from(BankMatch)
                                      .where(BankMatch.bank_document_id == d.id)) or 0,
        "stuck": is_stuck(d.status, d.processing_started_at, d.created_at, datetime.now(UTC)),
        "reviewed_at": d.reviewed_at,
    }


@router.get("")
def list_documents(
    client_id: UUID | None = None, status: str | None = None, doc_type: str | None = None,
    period: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"), q: str | None = None,
    page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=200),
    user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db),
):
    stmt = select(Document, Client.name).join(Client, Client.id == Document.client_id)
    if client_id:
        stmt = stmt.where(Document.client_id == client_id)
    if status:
        stmt = stmt.where(Document.status.in_(status.split(",")))
    if doc_type:
        stmt = stmt.where(Document.doc_type == doc_type)
    if q:
        stmt = stmt.where(Document.filename.ilike(f"%{q}%"))
    if period:
        y, m = map(int, period.split("-"))
        start = datetime(y, m, 1, tzinfo=UTC)
        end = datetime(y + (m == 12), m % 12 + 1, 1, tzinfo=UTC)
        stmt = stmt.where(Document.created_at >= start, Document.created_at < end)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.execute(stmt.order_by(Document.created_at.desc()).offset((page - 1) * size).limit(size)).all()
    return {"total": total, "page": page, "size": size, "items": [summary(d, name) for d, name in rows]}


@router.get("/next-to-review")
def next_to_review(after: UUID | None = None, client_id: UUID | None = None,
                   user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    """Keyboard flow in the review page: go to the next document waiting for review."""
    stmt = select(Document.id).where(Document.status == DocStatus.to_review.value)
    if client_id:
        stmt = stmt.where(Document.client_id == client_id)
    if after:
        current = db.get(Document, after)
        if current:
            stmt = stmt.where(Document.created_at > current.created_at)
    nxt = db.scalar(stmt.order_by(Document.created_at).limit(1))
    return {"id": str(nxt) if nxt else None}


@router.get("/{doc_id}")
def get_document(doc_id: UUID, user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    d = _get(db, doc_id)
    if d.status not in (DocStatus.uploaded.value, DocStatus.processing.value):  # no audit spam while polling
        audit(db, user, "document.view", "document", d.id)
    return detail(db, d)


@router.get("/{doc_id}/file")
def download_original(doc_id: UUID, user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    d = _get(db, doc_id)
    audit(db, user, "document.download", "document", d.id)
    return Response(storage.get(d.storage_key), media_type=d.mime,
                    headers={"Content-Disposition": f'inline; filename="{d.id}"', "Cache-Control": "private"})


@router.get("/{doc_id}/pages/{page}")
def page_image(doc_id: UUID, page: int, user: CurrentUser = Depends(require(*ANY_ROLE)),
               db: Session = Depends(get_db)):
    d = _get(db, doc_id)
    key, media = storage.page_key(d.office_id, d.id, page, "webp"), "image/webp"
    if not storage.exists(key):  # documents processed before previews were compressed
        key, media = storage.page_key(d.office_id, d.id, page), "image/png"
    if not storage.exists(key):
        raise HTTPException(404, "Aperçu indisponible pour ce document")
    return Response(storage.get(key), media_type=media, headers={"Cache-Control": "private, max-age=300"})


class ReprocessIn(BaseModel):
    mode: str | None = Field(None, pattern=r"^(auto|precise|maximum)$")  # None: keep the current choice


@router.post("/{doc_id}/reprocess")
def reprocess(doc_id: UUID, body: ReprocessIn | None = None, user: CurrentUser = Depends(require(*MANAGERS)),
              db: Session = Depends(get_db)):
    d = _get(db, doc_id)
    stuck = is_stuck(d.status, d.processing_started_at, d.created_at, datetime.now(UTC))
    if d.status not in (DocStatus.failed.value, DocStatus.to_review.value, DocStatus.rejected.value) and not stuck:
        raise HTTPException(400, "Ce document ne peut pas être retraité dans son état actuel")
    if stuck and d.credits_reserved:
        # the blocked attempt never settled its reservation: give it back before reserving again
        credit_service.append(db, user.office_id, credit_rules.refund(d.credits_reserved), f"doc:{d.id}",
                              note="Remboursement automatique")
    office = db.get(Office, user.office_id)
    if body and body.mode:
        d.ai_mode = body.mode
    client = db.get(Client, d.client_id) if d.client_id else None
    needed, _mode = credit_service.needed_for(office, client, d.filename, d.pages, d.ai_mode)
    try:
        credit_service.reserve(db, user.office_id, needed, f"doc:{d.id}")
    except credit_rules.InsufficientCredits as e:
        raise HTTPException(402, str(e)) from None
    d.status, d.error, d.credits_reserved, d.entry_edited = DocStatus.uploaded.value, None, needed, False
    d.entry_manual, d.processing_started_at, d.task_id = False, None, new_task_id()
    audit(db, user, "document.reprocess", "document", d.id, after={"was_stuck": stuck, "mode": d.ai_mode})
    db.commit()
    enqueue(d.id, user.office_id, d.task_id)
    return {"id": str(d.id), "status": d.status}


# ---------------- review ----------------

class FieldsPatch(BaseModel):
    fields: dict  # name -> new value
    doc_type: str | None = None  # change the detected type


class EntryLineIn(BaseModel):
    account: str
    label: str
    debit: Decimal = Decimal("0")
    credit: Decimal = Decimal("0")


class EntryIn(BaseModel):
    journal: str
    date: str
    reference: str | None = None
    label: str
    source_line: int | None = None
    lines: list[EntryLineIn]


class EntriesPut(BaseModel):
    entries: list[EntryIn]


class ApproveIn(BaseModel):
    acknowledge_errors: bool = False
    comment: str | None = None


class RejectIn(BaseModel):
    reason: str


def _editable(d: Document) -> None:
    if d.status not in EDITABLE:
        raise HTTPException(400, "Ce document n'est pas en attente de révision")


@router.patch("/{doc_id}/fields")
def correct_fields(doc_id: UUID, body: FieldsPatch, user: CurrentUser = Depends(require(*ANY_ROLE)),
                   db: Session = Depends(get_db)):
    d = _get(db, doc_id)
    _editable(d)
    ext = db.scalar(select(Extraction).where(Extraction.document_id == d.id))
    previous = dict(ext.fields) if ext else {}
    before = {k: (previous.get(k) or {}).get("value") for k in body.fields}
    doc_type = body.doc_type or d.doc_type
    if doc_type not in REGISTRY:
        raise HTTPException(400, "Type de document inconnu")
    if body.doc_type and body.doc_type != d.doc_type:
        d.doc_type = body.doc_type
    for name, value in body.fields.items():
        previous[name] = {**previous.get(name, {}), "value": value, "corrected": True}
    ctx = build_context(db, d)
    try:
        analysis = analyze(doc_type, data_from_fields(previous), d.source or "ocr", ctx, load_tax(db),
                           previous_fields=previous)
    except ValidationError as e:
        raise HTTPException(400, f"Valeur invalide : {e.errors()[0].get('loc')} {e.errors()[0].get('msg')}") from None
    save_analysis(db, d, analysis, ctx)
    audit(db, user, "document.correct", "document", d.id, before=before,
          after={"fields": body.fields, "doc_type": doc_type})
    db.flush()
    return detail(db, d)


@router.put("/{doc_id}/entries")
def edit_entries(doc_id: UUID, body: EntriesPut, user: CurrentUser = Depends(require(*ANY_ROLE)),
                 db: Session = Depends(get_db)):
    from app.engine.common import EntryDraft, EntryLineDraft, to_date

    d = _get(db, doc_id)
    _editable(d)
    drafts = []
    for e in body.entries:
        entry_date = to_date(e.date)
        if entry_date is None:
            raise HTTPException(400, f"Date invalide : {e.date}")
        draft = EntryDraft(e.journal, entry_date, e.reference, e.label,
                           [EntryLineDraft(ln.account.strip(), ln.label, ln.debit, ln.credit) for ln in e.lines],
                           source_line=e.source_line)
        if not draft.is_balanced():
            dsum, csum = draft.totals()
            raise HTTPException(400, f"Écriture déséquilibrée : débit {dsum} ≠ crédit {csum}")
        if any(not ln.account for ln in draft.lines):
            raise HTTPException(400, "Chaque ligne doit avoir un compte")
        drafts.append(draft)
    before = entries_out(db, d.id)
    replace_entries(db, d, drafts)
    d.entry_edited = d.entry_manual = True
    db.execute(ValidationIssue.__table__.delete().where(
        ValidationIssue.document_id == d.id, ValidationIssue.rule == "entry_unbalanced"))
    audit(db, user, "document.entries_edit", "document", d.id, before={"entries": before},
          after={"entries": [e.model_dump(mode="json") for e in body.entries]})
    db.flush()
    return detail(db, d)


@router.post("/{doc_id}/approve")
def approve(doc_id: UUID, body: ApproveIn, user: CurrentUser = Depends(require(*MANAGERS)),
            db: Session = Depends(get_db)):
    d = _get(db, doc_id)
    approve_document(db, user, d, body.acknowledge_errors, body.comment)
    return summary(d)


def approve_document(db: Session, user: CurrentUser, d: Document, acknowledge_errors: bool = False,
                     comment: str | None = None, bulk: bool = False) -> None:
    _editable(d)
    errors = db.scalars(select(ValidationIssue).where(ValidationIssue.document_id == d.id,
                                                      ValidationIssue.severity == "error")).all()
    if errors and not acknowledge_errors:
        raise HTTPException(409, {"message": "Des erreurs restent à corriger",
                                  "errors": [e.message for e in errors]})
    entries = db.scalars(select(JournalEntry).where(JournalEntry.document_id == d.id)).all()
    if not entries:
        raise HTTPException(400, "Aucune écriture à approuver")
    for e in entries:
        dsum = sum((ln.debit for ln in e.lines), Decimal(0))
        csum = sum((ln.credit for ln in e.lines), Decimal(0))
        if abs(dsum - csum) > TOLERANCE:
            raise HTTPException(400, "Une écriture est déséquilibrée")
    d.status, d.reviewed_by, d.reviewed_at = DocStatus.approved.value, user.id, datetime.now(UTC)
    learn_from_approval(db, d)
    audit(db, user, "document.approve", "document", d.id,
          after={"acknowledged_errors": [e.message for e in errors] if errors else None, "comment": comment,
                 "bulk": bulk or None})


@router.post("/{doc_id}/reject")
def reject(doc_id: UUID, body: RejectIn, user: CurrentUser = Depends(require(*MANAGERS)),
           db: Session = Depends(get_db)):
    d = _get(db, doc_id)
    if d.status not in (DocStatus.to_review.value, DocStatus.failed.value):
        raise HTTPException(400, "Ce document ne peut pas être rejeté")
    d.status, d.reviewed_by, d.reviewed_at, d.error = DocStatus.rejected.value, user.id, datetime.now(UTC), body.reason
    audit(db, user, "document.reject", "document", d.id, after={"reason": body.reason})
    return summary(d)


@router.get("/meta/types")
def document_types(user: CurrentUser = Depends(require(*ANY_ROLE))):
    return [{"code": c, "label": t.label, "critical_fields": t.critical_fields,
             "fields": list(t.schema.model_fields.keys())} for c, t in REGISTRY.items()]

