"""Read the office mailbox (IMAP) and turn attachments into documents.

Settings (office.settings["inbox"]): host, port, username, password (encrypted), folder, address, enabled.
"""
import imaplib
import logging
import re
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.crypto import open_secret
from app.engine.mail import Mail, parse_mail, route, slugify
from app.models import Batch, Client, InboundMessage, Office, Role, User
from app.services.intake import Intake, add_files

log = logging.getLogger("finity.inbox")
MAX_PER_RUN = 50


def ensure_codes(db: Session) -> dict[str, Client]:
    """Give every client a +code (once), return code -> client."""
    clients = db.scalars(select(Client).where(Client.archived.is_(False))).all()
    taken = {c.inbox_code for c in clients if c.inbox_code}
    for c in clients:
        if not c.inbox_code:
            c.inbox_code = slugify(c.name, taken)
            taken.add(c.inbox_code)
    return {c.inbox_code: c for c in clients}


def office_sender(db: Session, office_id: UUID) -> UUID:
    """Batches need a creator: the first administrator of the office."""
    admin = db.scalar(select(User.id).where(User.office_id == office_id, User.role == Role.admin.value)
                      .order_by(User.created_at))
    return admin or db.scalar(select(User.id).where(User.office_id == office_id))


def import_for_client(db: Session, office_id: UUID, client_id: UUID, period: str,
                      files: list[tuple[str, bytes]], created_by: UUID) -> tuple[Batch, Intake]:
    batch = Batch(office_id=office_id, client_id=client_id, period=period, created_by=created_by)
    db.add(batch)
    db.flush()
    return batch, add_files(db, office_id, batch, files)


def store_mail(db: Session, office: Office, mail: Mail, inbox_address: str) -> tuple[InboundMessage, Intake | None]:
    """Save one received e-mail: imported for its client, or kept for a human to choose the client."""
    existing = db.scalar(select(InboundMessage).where(InboundMessage.message_id == mail.message_id))
    if existing:
        return existing, None
    codes = ensure_codes(db)
    by_email = {c.contact_email.lower(): str(c.id) for c in codes.values() if c.contact_email}
    client_id = route(mail, inbox_address, {k: str(c.id) for k, c in codes.items()}, by_email)
    received = mail.received_at if isinstance(mail.received_at, datetime) else datetime.now(UTC)
    msg = InboundMessage(office_id=office.id, message_id=mail.message_id, sender=mail.sender[:200],
                         subject=mail.subject, received_at=received, attachments=[])
    db.add(msg)
    db.flush()
    if not mail.attachments:
        msg.status = "no_attachment"
        return msg, None
    if client_id:
        batch, intake = import_for_client(db, office.id, UUID(client_id), received.strftime("%Y-%m"), mail.attachments,
                                          office_sender(db, office.id))
        msg.client_id, msg.batch_id, msg.status = UUID(client_id), batch.id, "imported"
        msg.attachments = [{"name": n, "size": len(b)} for n, b in mail.attachments]
        return msg, intake
    stored = []
    for i, (name, data) in enumerate(mail.attachments):
        safe = re.sub(r"[^\w.\-]+", "_", name)[-120:]
        key = f"offices/{office.id}/inbox/{msg.id}/{i}-{safe}"
        storage.put(key, data)
        stored.append({"name": name, "key": key, "size": len(data)})
    msg.attachments, msg.status = stored, "unassigned"
    return msg, None


def connect(cfg: dict) -> imaplib.IMAP4_SSL:
    box = imaplib.IMAP4_SSL(cfg["host"], int(cfg.get("port") or 993), timeout=30)
    box.login(cfg["username"], open_secret(cfg["password"]))
    box.select(cfg.get("folder") or "INBOX")
    return box


def poll_office(office_id: UUID) -> dict:
    """Fetch unread messages of one office. Each message is committed on its own."""
    from app.db import tenant_session
    from app.services.intake import enqueue_all

    with tenant_session(office_id) as db:
        cfg = dict((db.get(Office, office_id).settings or {}).get("inbox") or {})
    if not cfg.get("enabled") or not cfg.get("host"):
        return {"skipped": True}
    box = connect(cfg)
    done = {"imported": 0, "unassigned": 0, "no_attachment": 0}
    try:
        _, data = box.search(None, "UNSEEN")
        for num in (data[0].split() if data and data[0] else [])[:MAX_PER_RUN]:
            _, parts = box.fetch(num, "(RFC822)")
            raw = next((p[1] for p in parts if isinstance(p, tuple)), b"")
            mail = parse_mail(raw)
            with tenant_session(office_id) as db:
                msg, intake = store_mail(db, db.get(Office, office_id), mail, cfg.get("address") or cfg["username"])
                status = msg.status
            if intake:
                enqueue_all(office_id, intake)
            done[status] = done.get(status, 0) + 1
            box.store(num, "+FLAGS", "\\Seen")
    finally:
        try:
            box.logout()
        except Exception:  # noqa: BLE001
            pass
    with tenant_session(office_id) as db:
        office = db.get(Office, office_id)
        settings = dict(office.settings or {})
        settings["inbox"] = {**settings.get("inbox", {}), "last_check": datetime.now(UTC).isoformat(),
                             "last_result": done}
        office.settings = settings
    return done
