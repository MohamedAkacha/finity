"""Speed features: bulk approval of safe documents, monthly checklist, notifications, getting started."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.deps import ANY_ROLE, MANAGERS, CurrentUser, get_db, require
from app.engine.common import TOLERANCE
from app.engine.jobs import is_stuck
from app.engine.workflow import CHECKLIST, checklist, is_safe_to_approve
from app.models import Batch, Client, DocStatus, Document, Export, JournalEntry, Office, User, ValidationIssue
from app.routers.documents import approve_document, summary
from app.routers.tasks import tasks_for_notifications
from app.routers.tax import upcoming_for_notifications
from app.services import credits as credit_service

router = APIRouter(prefix="/workflow", tags=["workflow"])


def _safe_documents(db: Session, client_id: UUID | None) -> list[Document]:
    stmt = select(Document).where(Document.status == DocStatus.to_review.value)
    if client_id:
        stmt = stmt.where(Document.client_id == client_id)
    docs = db.scalars(stmt.order_by(Document.created_at)).all()
    out = []
    for d in docs:
        counts = dict(db.execute(select(ValidationIssue.severity, func.count()).where(
            ValidationIssue.document_id == d.id).group_by(ValidationIssue.severity)).all())
        entries = db.scalars(select(JournalEntry).where(JournalEntry.document_id == d.id)).all()
        balanced = all(abs(sum((ln.debit for ln in e.lines), Decimal(0)) - sum((ln.credit for ln in e.lines), Decimal(0)))
                       <= TOLERANCE for e in entries)
        if is_safe_to_approve(d.status, d.confidence, counts.get("error", 0), counts.get("warning", 0),
                              d.duplicate_of is not None, len(entries), balanced):
            out.append(d)
    return out


@router.get("/safe")
def safe_documents(client_id: UUID | None = None, user: CurrentUser = Depends(require(*ANY_ROLE)),
                   db: Session = Depends(get_db)):
    docs = _safe_documents(db, client_id)
    names = {c.id: c.name for c in db.scalars(select(Client)).all()}
    return {"count": len(docs), "items": [summary(d, names.get(d.client_id)) for d in docs]}


class BulkIn(BaseModel):
    ids: list[UUID]


@router.post("/approve-safe")
def approve_safe(body: BulkIn, user: CurrentUser = Depends(require(*MANAGERS)), db: Session = Depends(get_db)):
    """Approve the documents chosen by the accountant, only if they are still safe right now."""
    safe = {d.id: d for d in _safe_documents(db, None)}
    approved = 0
    for doc_id in body.ids:
        d = safe.get(doc_id)
        if d is not None:
            approve_document(db, user, d, bulk=True)
            approved += 1
    return {"approved": approved, "skipped": len(body.ids) - approved}


@router.get("/checklist")
def monthly_checklist(period: str = Query(pattern=r"^\d{4}-\d{2}$"), user: CurrentUser = Depends(require(*ANY_ROLE)),
                      db: Session = Depends(get_db)):
    """For each client: which documents of the month were received, and which are still missing."""
    clients = db.scalars(select(Client).where(Client.archived.is_(False)).order_by(Client.name)).all()
    rows = db.execute(
        select(Document.client_id, Document.doc_type, func.min(JournalEntry.journal))
        .join(Batch, Batch.id == Document.batch_id)
        .outerjoin(JournalEntry, JournalEntry.document_id == Document.id)
        .where(Batch.period == period,
               Document.status.notin_([DocStatus.rejected.value, DocStatus.failed.value]))
        .group_by(Document.id, Document.client_id, Document.doc_type)
    ).all()
    received: dict[UUID, list] = {}
    for client_id, doc_type, journal in rows:
        received.setdefault(client_id, []).append((doc_type, journal))
    out = []
    for c in clients:
        items = checklist(c.expected_docs, received.get(c.id, []))
        out.append({"client": {"id": str(c.id), "name": c.name, "contact_email": c.contact_email,
                               "contact_phone": c.contact_phone},
                    "items": items, "documents": len(received.get(c.id, [])),
                    "missing": [i["code"] for i in items if not i["ok"]]})
    return {"period": period, "catalog": CHECKLIST, "clients": out,
            "complete": sum(1 for r in out if not r["missing"]), "total": len(out)}


@router.get("/notifications")
def notifications(user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    """What happened recently that needs attention (the bell in the top bar)."""
    now = datetime.now(UTC)
    since = now - timedelta(days=7)
    names = {c.id: c.name for c in db.scalars(select(Client)).all()}
    items = []
    docs = db.scalars(select(Document).where(Document.created_at >= since,
                                             Document.status.in_([DocStatus.to_review.value, DocStatus.failed.value,
                                                                  DocStatus.uploaded.value, DocStatus.processing.value]))
                      .order_by(Document.created_at.desc()).limit(30)).all()
    for d in docs:
        stuck = is_stuck(d.status, d.processing_started_at, d.created_at, now)
        if d.status in (DocStatus.uploaded.value, DocStatus.processing.value) and not stuck:
            continue
        kind = "stuck" if stuck else ("failed" if d.status == DocStatus.failed.value else "to_review")
        items.append({"id": f"{kind}:{d.id}", "kind": kind, "filename": d.filename, "client": names.get(d.client_id),
                      "link": f"/documents/{d.id}", "at": (d.processing_started_at or d.created_at).isoformat()})
    for d in upcoming_for_notifications(db, user.office_id) if credit_service.allows(db, user.office_id, "tax") else []:
        items.insert(0, {"id": f"deadline:{d['client']}:{d['code']}:{d['period']}", "kind": "deadline", "client": d["client"],
                         "code": d["code"], "period": d["period"], "due": d["due"], "days_left": d["days_left"],
                         "link": "/tax", "at": f"{d['due']}T00:00:00+00:00"})
    for t in tasks_for_notifications(db, user.id):
        items.insert(0, {"id": f"task:{t['id']}:{t['due']}", "kind": "task", "title": t["title"], "task_kind": t["kind"],
                         "auto_key": t["auto_key"], "due": t["due"],
                         "days_left": t["days_left"], "link": "/tasks", "at": f"{t['due']}T00:00:00+00:00"})
    if user.role == "admin":
        info = credit_service.summary(db, user.office_id)
        if info["low"]:
            items.insert(0, {"id": f"credits:{info['balance']}", "kind": "credits", "balance": info["balance"],
                             "link": "/credits", "at": now.isoformat()})
        sub = info["subscription"]
        if sub and info["status"] == "expired":
            items.insert(0, {"id": f"subscription:expired:{sub['paid_until']}", "kind": "subscription",
                             "days_left": sub["days_left"], "link": "/credits", "at": now.isoformat()})
        elif sub and sub["days_left"] <= 7:
            items.insert(0, {"id": f"subscription:{sub['paid_until']}", "kind": "subscription",
                             "days_left": sub["days_left"], "link": "/credits", "at": now.isoformat()})
    return {"items": items}


@router.get("/onboarding")
def onboarding(user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    """Getting-started steps, ticked from what the office has really done."""
    office = db.get(Office, user.office_id)
    settings = office.settings or {}
    me = db.get(User, user.id)
    has = lambda stmt: db.scalar(select(func.count()).select_from(stmt.subquery())) > 0  # noqa: E731
    steps = [
        {"code": "settings", "done": bool(office.accounting_software or office.tax_id or settings.get("accounts")),
         "link": "/settings"},
        {"code": "client", "done": has(select(Client.id)), "link": "/clients"},
        {"code": "upload", "done": has(select(Document.id)), "link": "/upload"},
        {"code": "approve", "done": has(select(Document.id).where(
            Document.status.in_([DocStatus.approved.value, DocStatus.exported.value]))), "link": "/documents?status=to_review"},
        {"code": "export", "done": has(select(Export.id)), "link": "/exports"},
        {"code": "security", "done": bool(me and me.totp_enabled), "link": "/account"},
    ]
    return {"steps": steps, "done": sum(s["done"] for s in steps), "total": len(steps)}
