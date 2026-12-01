from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.deps import ADMIN, ANY_ROLE, CurrentUser, get_db, require
from app.engine import credits as credit_rules
from app.models import Client, CreditLedger, Office
from app.services import credits as credit_service

router = APIRouter(prefix="/credits", tags=["credits"])


class EstimateIn(BaseModel):
    files: list[dict]  # [{filename, pages}]
    client_id: UUID | None = None


@router.get("/balance")
def get_balance(user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    office = db.get(Office, user.office_id)
    settings = office.settings or {}
    s = credit_service.summary(db, user.office_id)
    return {
        **s,
        "pricing": {**credit_rules.DEFAULT_PRICING, **settings.get("pricing", {})},
        "mode_multipliers": {**credit_rules.DEFAULT_MODE_MULTIPLIERS, **(settings.get("mode_multipliers") or {})},
        "ai_mode": settings.get("ai_mode") or "auto",
        "purchase_instructions": settings.get("purchase_instructions"),
    }


@router.get("/plans")
def plans(user: CurrentUser = Depends(require(*ADMIN))):
    """The offer, to show the office what it can choose (subscription changes are made by FINITY)."""
    return {"plans": [{"code": k, **v, "price_year": credit_rules.annual_price(v["price_month"])}
                      for k, v in credit_rules.PLANS.items()],
            "packs": [{"code": k, **v} for k, v in credit_rules.PACKS.items()],
            "pack_validity_months": credit_rules.PACK_VALIDITY_MONTHS,
            "annual_free_months": credit_rules.ANNUAL_FREE_MONTHS}


@router.get("/ledger")
def ledger(page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=200),
           user: CurrentUser = Depends(require(*ADMIN)), db: Session = Depends(get_db)):
    total = db.scalar(select(func.count()).select_from(CreditLedger))
    rows = db.scalars(select(CreditLedger).order_by(CreditLedger.created_at.desc())
                      .offset((page - 1) * size).limit(size)).all()
    return {"total": total, "items": [{"id": str(r.id), "kind": r.kind, "amount": r.amount,
                                       "reference": r.reference, "note": r.note, "created_at": r.created_at,
                                       "expires_at": r.expires_at, "bucket": r.bucket}
                                      for r in rows]}


@router.post("/estimate")
def estimate(body: EstimateIn, user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    office = db.get(Office, user.office_id)
    client = db.get(Client, body.client_id) if body.client_id else None
    total, mode = 0, None
    for f in body.files:
        n, mode = credit_service.needed_for(office, client, f.get("filename", ""), int(f.get("pages", 1)))
        total += n
    if mode is None:
        mode = credit_rules.effective_mode(None, getattr(client, "ai_mode", None), (office.settings or {}).get("ai_mode"))
    return {"estimate": total, "balance": credit_service.balance(db, user.office_id), "mode": mode}
