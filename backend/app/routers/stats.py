from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.deps import ANY_ROLE, CurrentUser, get_db, require
from app.engine.accuracy import corrections_quality
from app.engine.doctypes import REGISTRY
from app.models import Client, CreditLedger, DocStatus, Document, Extraction, ValidationIssue
from app.services import credits as credit_service

router = APIRouter(prefix="/stats", tags=["stats"])

DAYS = 14


def fill_days(rows: list[tuple[date, int]], start: date, days: int) -> list[dict]:
    """Return one point per day, with 0 for days without documents."""
    counts = {d: c for d, c in rows}
    return [{"day": (start + timedelta(days=i)).isoformat(), "count": counts.get(start + timedelta(days=i), 0)}
            for i in range(days)]


@router.get("/overview")
def overview(user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    now = datetime.now(UTC)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = today.replace(day=1)
    since = today - timedelta(days=DAYS - 1)

    by_status = dict(db.execute(select(Document.status, func.count()).group_by(Document.status)).all())

    with_errors = db.scalar(
        select(func.count(func.distinct(ValidationIssue.document_id)))
        .select_from(ValidationIssue)
        .join(Document, Document.id == ValidationIssue.document_id)
        .where(ValidationIssue.severity == "error", Document.status == "to_review")
    )
    duplicates = db.scalar(select(func.count()).select_from(Document)
                           .where(Document.duplicate_of.is_not(None), Document.status == "to_review"))

    to_review_by_client = db.execute(
        select(Client.id, Client.name, func.count())
        .join(Document, Document.client_id == Client.id)
        .where(Document.status == "to_review")
        .group_by(Client.id, Client.name).order_by(func.count().desc()).limit(6)
    ).all()

    # func.date() has no bound parameter, so SELECT and GROUP BY are the same expression for PostgreSQL
    day = func.date(Document.created_at)
    per_day = db.execute(
        select(day, func.count()).where(Document.created_at >= since).group_by(day).order_by(day)
    ).all()

    by_type = db.execute(
        select(Document.doc_type, func.count()).where(Document.doc_type.is_not(None))
        .group_by(Document.doc_type).order_by(func.count().desc())
    ).all()

    month_imported = db.scalar(select(func.count()).select_from(Document).where(Document.created_at >= month_start))
    month_approved = db.scalar(select(func.count()).select_from(Document).where(
        Document.reviewed_at >= month_start, Document.status.in_(["approved", "exported"])))
    avg_confidence = db.scalar(select(func.avg(Document.confidence)).where(
        Document.confidence.is_not(None), Document.created_at >= month_start))
    credits_used_month = -int(db.scalar(select(func.coalesce(func.sum(CreditLedger.amount), 0)).where(
        CreditLedger.kind == "consume", CreditLedger.created_at >= month_start)) or 0)

    recent = db.execute(
        select(Document, Client.name).join(Client, Client.id == Document.client_id)
        .order_by(Document.created_at.desc()).limit(8)
    ).all()

    return {
        "today": db.scalar(select(func.count()).select_from(Document).where(Document.created_at >= today)),
        "by_status": by_status,
        "to_review_with_errors": with_errors or 0,
        "duplicates": duplicates or 0,
        "credits_balance": credit_service.balance(db, user.office_id),
        "credits_used_month": credits_used_month,
        "month": {"imported": month_imported or 0, "approved": month_approved or 0,
                  "avg_confidence": round(float(avg_confidence), 2) if avg_confidence is not None else None},
        "to_review_by_client": [{"client_id": str(i), "name": n, "count": c} for i, n, c in to_review_by_client],
        "per_day": fill_days(per_day, since.date(), DAYS),
        "by_type": [{"doc_type": t, "label": REGISTRY[t].label if t in REGISTRY else t, "count": c}
                    for t, c in by_type],
        "recent": [{
            "id": str(d.id), "filename": d.filename, "client_name": name, "status": d.status,
            "doc_type_label": REGISTRY[d.doc_type].label if d.doc_type in REGISTRY else None,
            "confidence": d.confidence, "created_at": d.created_at,
        } for d, name in recent],
    }


@router.get("/quality")
def ai_quality(days: int = 90, user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    """Real-life accuracy of the AI: share of fields the accountants did NOT have to correct before approving."""
    since = datetime.now(UTC) - timedelta(days=max(1, min(days, 730)))
    rows = db.execute(
        select(Extraction.model, Document.doc_type, Extraction.fields)
        .join(Document, Document.id == Extraction.document_id)
        .where(Document.status.in_([DocStatus.approved.value, DocStatus.exported.value]),
               Document.source.in_(["ocr", "digital_pdf"]), Document.created_at >= since)
    ).all()
    return {"days": days, "models": corrections_quality([(m, t, f) for m, t, f in rows])}
