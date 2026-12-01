from datetime import date
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.audit import audit
from app.deps import MANAGERS, CurrentUser, get_db, require
from app.engine.export import ExportOptions, ExportRow, piece_number, to_csv, to_xlsx
from app.models import Client, DocStatus, Document, Export, JournalEntry, Office

router = APIRouter(prefix="/exports", tags=["exports"])

MIME = {"csv": "text/csv", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


class ExportIn(BaseModel):
    client_id: UUID
    date_from: date
    date_to: date
    fmt: str = Field("xlsx", pattern="^(csv|xlsx)$")
    include_already_exported: bool = False


def out(e: Export, client_name: str | None = None) -> dict:
    return {"id": str(e.id), "client_id": str(e.client_id), "client_name": client_name,
            "date_from": e.period_from, "date_to": e.period_to, "fmt": e.fmt,
            "entries_count": e.entries_count, "created_at": e.created_at}


@router.post("", status_code=201)
def create_export(body: ExportIn, user: CurrentUser = Depends(require(*MANAGERS)), db: Session = Depends(get_db)):
    if body.date_to < body.date_from:
        raise HTTPException(400, "Période invalide")
    client = db.get(Client, body.client_id)
    if client is None:
        raise HTTPException(404, "Client introuvable")
    statuses = [DocStatus.approved.value] + ([DocStatus.exported.value] if body.include_already_exported else [])
    rows_q = (
        select(JournalEntry, Document)
        .join(Document, Document.id == JournalEntry.document_id)
        .where(JournalEntry.client_id == client.id, Document.status.in_(statuses),
               JournalEntry.entry_date >= body.date_from, JournalEntry.entry_date <= body.date_to)
        .order_by(JournalEntry.journal, JournalEntry.entry_date)
    )
    pairs = db.execute(rows_q).all()
    if not pairs:
        raise HTTPException(404, "Aucune écriture approuvée sur cette période")

    rows, docs = [], {}
    for entry, doc in pairs:
        docs[doc.id] = doc
        for ln in entry.lines:
            piece = piece_number(entry.journal, entry.reference, entry.entry_date, entry.source_line)
            rows.append(ExportRow(journal=entry.journal, date=entry.entry_date, piece=piece,
                                  account=ln.account, label=ln.label, debit=ln.debit, credit=ln.credit,
                                  client=client.name, document=doc.filename))

    office = db.get(Office, user.office_id)
    cfg = (office.settings or {}).get("export", {})
    opt = ExportOptions(columns=cfg.get("columns"), delimiter=cfg.get("delimiter", ";"),
                        decimal_comma=cfg.get("decimal_comma", True), date_format=cfg.get("date_format", "%d/%m/%Y"))
    content = to_xlsx(rows, opt) if body.fmt == "xlsx" else to_csv(rows, opt)

    export_id = uuid4()
    key = storage.export_key(user.office_id, export_id, body.fmt)
    storage.put(key, content, MIME[body.fmt])
    e = Export(id=export_id, office_id=user.office_id, client_id=client.id, period_from=body.date_from,
               period_to=body.date_to, fmt=body.fmt, storage_key=key, entries_count=len({p[0].id for p in pairs}),
               created_by=user.id)
    db.add(e)
    for doc in docs.values():
        doc.status = DocStatus.exported.value
    audit(db, user, "export.create", "export", export_id,
          after={"client": client.name, "from": str(body.date_from), "to": str(body.date_to),
                 "documents": len(docs), "fmt": body.fmt})
    db.flush()
    return out(e, client.name)


@router.get("")
def list_exports(client_id: UUID | None = None, user: CurrentUser = Depends(require(*MANAGERS)),
                 db: Session = Depends(get_db)):
    stmt = select(Export, Client.name).join(Client, Client.id == Export.client_id).order_by(Export.created_at.desc())
    if client_id:
        stmt = stmt.where(Export.client_id == client_id)
    return [out(e, n) for e, n in db.execute(stmt.limit(200)).all()]


@router.get("/{export_id}/download")
def download(export_id: UUID, user: CurrentUser = Depends(require(*MANAGERS)), db: Session = Depends(get_db)):
    e = db.get(Export, export_id)
    if e is None:
        raise HTTPException(404, "Export introuvable")
    client = db.get(Client, e.client_id)
    audit(db, user, "export.download", "export", e.id)
    name = f"finity_{client.name}_{e.period_from}_{e.period_to}.{e.fmt}".replace(" ", "_")
    return Response(storage.get(e.storage_key), media_type=MIME[e.fmt],
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
