from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import audit
from app.deps import ANY_ROLE, CurrentUser, get_db, require
from app.models import Batch, Client, Document
from app.services import credits as credit_service
from app.services.intake import IntakeError, add_files, enqueue_all

router = APIRouter(prefix="/batches", tags=["upload"])


class BatchIn(BaseModel):
    client_id: UUID
    period: str | None = Field(None, pattern=r"^\d{4}-\d{2}$")


@router.post("", status_code=201)
def create_batch(body: BatchIn, user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    client = db.get(Client, body.client_id)
    if client is None or client.archived:
        raise HTTPException(404, "Client introuvable")
    b = Batch(office_id=user.office_id, client_id=client.id, period=body.period, created_by=user.id)
    db.add(b)
    db.flush()
    return {"id": str(b.id), "client_id": str(client.id), "period": b.period}


@router.post("/{batch_id}/files")
async def upload_files(batch_id: UUID, files: list[UploadFile] = File(...),
                       user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    batch = db.get(Batch, batch_id)
    if batch is None:
        raise HTTPException(404, "Lot introuvable")
    files_in = [(f.filename or "document", await f.read()) for f in files]
    try:
        intake = add_files(db, user.office_id, batch, files_in)
    except IntakeError as e:
        raise HTTPException(400, str(e)) from None
    audit(db, user, "documents.upload", "batch", batch.id,
          after={"accepted": len(intake.accepted), "rejected": len(intake.rejected)})
    db.commit()  # documents must exist before the worker picks them up
    enqueue_all(user.office_id, intake)
    return {"accepted": intake.accepted, "rejected": intake.rejected,
            "balance": None if not intake.accepted and not intake.rejected else _safe_balance(user.office_id)}


def _safe_balance(office_id: UUID) -> int:
    from app.db import tenant_session

    with tenant_session(office_id) as db:
        return credit_service.balance(db, office_id)


@router.get("/{batch_id}")
def get_batch(batch_id: UUID, user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    batch = db.get(Batch, batch_id)
    if batch is None:
        raise HTTPException(404, "Lot introuvable")
    docs = db.scalars(select(Document).where(Document.batch_id == batch_id).order_by(Document.created_at)).all()
    return {"id": str(batch.id), "client_id": str(batch.client_id), "period": batch.period,
            "documents": [{"id": str(d.id), "filename": d.filename, "status": d.status, "doc_type": d.doc_type}
                          for d in docs]}
