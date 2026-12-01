"""E-mail intake rules. Pure Python (unit-tested).

Each client gets an address of the office mailbox with a "+code" (plus addressing, supported by
Gmail, Outlook/Microsoft 365, OVH…):  factures+boulangerie-sfax@cabinet.tn  ->  client "Boulangerie Sfax".
A message without a known +code is matched by the sender (the client's contact e-mail),
otherwise it waits in the office inbox for someone to choose the client.
"""
import re
import unicodedata
from dataclasses import dataclass, field
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import getaddresses, parsedate_to_datetime

ATTACHMENT_EXT = (".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".xml", ".csv", ".xlsx", ".xlsm", ".zip")


def slugify(name: str, taken: set[str] | None = None) -> str:
    """'Boulangerie Sfax SARL' -> 'boulangerie-sfax-sarl' (unique among `taken`)."""
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:30].strip("-") or "client"
    out, n = s, 2
    while taken and out in taken:
        out, n = f"{s}-{n}", n + 1
    return out


def client_address(inbox_address: str, code: str) -> str:
    local, _, domain = inbox_address.partition("@")
    return f"{local.split('+')[0]}+{code}@{domain}" if domain else ""


@dataclass
class Mail:
    message_id: str
    sender: str
    recipients: list[str]
    subject: str
    received_at: object | None
    attachments: list[tuple[str, bytes]] = field(default_factory=list)


def parse_mail(raw: bytes) -> Mail:
    msg: EmailMessage = BytesParser(policy=policy.default).parsebytes(raw)
    recipients = [a.lower() for _, a in getaddresses(msg.get_all("to", []) + msg.get_all("cc", []) +
                                                   msg.get_all("delivered-to", []) + msg.get_all("x-original-to", []))]
    sender = (getaddresses(msg.get_all("from", [])) or [("", "")])[0][1].lower()
    try:
        received = parsedate_to_datetime(msg["date"]) if msg["date"] else None
    except (TypeError, ValueError):
        received = None
    attachments = []
    for part in msg.iter_attachments():
        name = part.get_filename() or ""
        if name.lower().endswith(ATTACHMENT_EXT):
            attachments.append((name, part.get_content() if isinstance(part.get_content(), bytes)
                                else part.get_payload(decode=True) or b""))
    mid = (msg["message-id"] or "").strip() or f"no-id:{sender}:{msg['date']}:{msg['subject']}"
    return Mail(mid[:300], sender, recipients, str(msg["subject"] or "")[:300], received, attachments)


def plus_code(recipients: list[str], inbox_address: str) -> str | None:
    local, _, domain = inbox_address.lower().partition("@")
    local = local.split("+")[0]
    for r in recipients:
        m = re.match(rf"^{re.escape(local)}\+([a-z0-9\-]+)@{re.escape(domain)}$", r)
        if m:
            return m.group(1)
    return None


def route(mail: Mail, inbox_address: str, by_code: dict[str, str], by_email: dict[str, str]) -> str | None:
    """Client id for this message, or None (left in the inbox for a human)."""
    code = plus_code(mail.recipients, inbox_address)
    if code and code in by_code:
        return by_code[code]
    return by_email.get(mail.sender)
