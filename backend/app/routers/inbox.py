"""E-mail intake: mailbox settings, per-client addresses, messages waiting for a client."""
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.audit import audit
from app.crypto import seal_secret
from app.deps import ADMIN, ANY_ROLE, CurrentUser, get_db, require
from app.engine.mail import client_address
from app.models import Client, InboundMessage, Office
from app.services.inbox import ensure_codes, import_for_client
from app.services.intake import IntakeError, enqueue_all

router = APIRouter(prefix="/inbox", tags=["inbox"])


class InboxSettings(BaseModel):
    enabled: bool = False
    address: str = Field("", max_length=200)  # address given to clients, e.g. factures@cabinet.tn
    host: str = Field("", max_length=200)  # imap.gmail.com, outlook.office365.com, ssl0.ovh.net…
    port: int = 993
    username: str = Field("", max_length=200)
    password: str | None = Field(None, max_length=300)  # None = keep the saved one
    folder: str = Field("INBOX", max_length=100)


def _cfg(office: Office) -> dict:
    return dict((office.settings or {}).get("inbox") or {})


def settings_out(cfg: dict) -> dict:
    return {k: cfg.get(k, d) for k, d in (("enabled", False), ("address", ""), ("host", ""), ("port", 993),
                                           ("username", ""), ("folder", "INBOX"), ("last_check", None),
                                           ("last_result", None))} | {"has_password": bool(cfg.get("password"))}


@router.get("/settings")
def get_settings_(user: CurrentUser = Depends(require(*ADMIN)), db: Session = Depends(get_db)):
    return settings_out(_cfg(db.get(Office, user.office_id)))


@router.put("/settings")
def save_settings(body: InboxSettings, user: CurrentUser = Depends(require(*ADMIN)), db: Session = Depends(get_db)):
    office = db.get(Office, user.office_id)
    cfg = _cfg(office)
    data = body.model_dump(exclude={"password"})
    data["address"] = data["address"].strip().lower()
    cfg.update(data)
    if body.password:
        cfg["password"] = seal_secret(body.password)
    if cfg.get("enabled") and not (cfg.get("host") and cfg.get("username") and cfg.get("password") and cfg.get("address")):
        raise HTTPException(400, "Renseignez l'adresse, le serveur, l'utilisateur et le mot de passe de la boîte")
    office.settings = {**(office.settings or {}), "inbox": cfg}
    audit(db, user, "settings.inbox", "office", office.id, after=dict(data))
    return settings_out(cfg)


@router.post("/test")
def test_connection(user: CurrentUser = Depends(require(*ADMIN)), db: Session = Depends(get_db)):
    from app.services.inbox import connect

    cfg = _cfg(db.get(Office, user.office_id))
    if not cfg.get("host") or not cfg.get("password"):
        raise HTTPException(400, "Renseignez l'adresse, le serveur, l'utilisateur et le mot de passe de la boîte")
    try:
        box = connect(cfg)
        _, data = box.search(None, "UNSEEN")
        unread = len(data[0].split()) if data and data[0] else 0
        box.logout()
    except Exception as e:  # noqa: BLE001 - show the server's answer to the admin
        raise HTTPException(400, f"Connexion à la boîte impossible : {str(e)[:200]}") from None
    return {"ok": True, "unread": unread}


@router.post("/check")
def check_now(user: CurrentUser = Depends(require(*ADMIN))):
    from app.pipeline.tasks import poll_inboxes

    poll_inboxes.delay()
    return {"ok": True}


@router.get("/addresses")
def addresses(user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    """The address to give to each client."""
    cfg = _cfg(db.get(Office, user.office_id))
    address = cfg.get("address") or ""
    codes = ensure_codes(db)
    return {"enabled": bool(cfg.get("enabled")), "address": address,
            "clients": [{"id": str(c.id), "name": c.name, "address": client_address(address, code) if address else None}
                        for code, c in sorted(codes.items(), key=lambda x: x[1].name)]}


@router.get("")
def list_messages(status: str | None = None, user: CurrentUser = Depends(require(*ANY_ROLE)),
                  db: Session = Depends(get_db)):
    stmt = select(InboundMessage).order_by(InboundMessage.created_at.desc()).limit(100)
    if status:
        stmt = stmt.where(InboundMessage.status == status)
    names = {c.id: c.name for c in db.scalars(select(Client)).all()}
    return [{"id": str(m.id), "sender": m.sender, "subject": m.subject, "received_at": m.received_at,
             "status": m.status, "client_id": str(m.client_id) if m.client_id else None,
             "client_name": names.get(m.client_id), "batch_id": str(m.batch_id) if m.batch_id else None,
             "attachments": [{"name": a.get("name"), "size": a.get("size")} for a in m.attachments or []]}
            for m in db.scalars(stmt).all()]


class AssignIn(BaseModel):
    client_id: UUID
    period: str | None = Field(None, pattern=r"^\d{4}-\d{2}$")
    remember_sender: bool = True


@router.post("/{message_id}/assign")
def assign(message_id: UUID, body: AssignIn, user: CurrentUser = Depends(require(*ANY_ROLE)),
           db: Session = Depends(get_db)):
    msg = db.get(InboundMessage, message_id)
    if msg is None or msg.status != "unassigned":
        raise HTTPException(404, "Message introuvable")
    client = db.get(Client, body.client_id)
    if client is None:
        raise HTTPException(404, "Client introuvable")
    files = [(a["name"], storage.get(a["key"])) for a in msg.attachments or []]
    period = body.period or (msg.received_at or datetime.now(UTC)).strftime("%Y-%m")
    try:
        batch, intake = import_for_client(db, user.office_id, client.id, period, files, user.id)
    except IntakeError as e:
        raise HTTPException(400, str(e)) from None
    msg.client_id, msg.batch_id, msg.status = client.id, batch.id, "imported"
    if body.remember_sender and msg.sender and not client.contact_email:
        client.contact_email = msg.sender  # next e-mails from this sender go straight to this client
    audit(db, user, "inbox.assign", "inbound_message", msg.id, after={"client": str(client.id)})
    db.commit()
    enqueue_all(user.office_id, intake)
    return {"accepted": intake.accepted, "rejected": intake.rejected}


@router.post("/{message_id}/ignore")
def ignore(message_id: UUID, user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    msg = db.get(InboundMessage, message_id)
    if msg is None:
        raise HTTPException(404, "Message introuvable")
    msg.status = "ignored"
    audit(db, user, "inbox.ignore", "inbound_message", msg.id)
    return {"ok": True}
