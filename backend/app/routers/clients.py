import csv
import io
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit import audit
from app.deps import ANY_ROLE, MANAGERS, CurrentUser, get_db, require
from app.engine.common import normalize_tax_id
from app.engine.tax import legal_form
from app.engine.workflow import DEFAULT_EXPECTED
from app.models import Account, Client, Document, Partner
from app.services.credits import check_limit

router = APIRouter(prefix="/clients", tags=["clients"])


class ClientIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    tax_id: str | None = None
    tax_regime: str | None = None
    activity: str | None = None
    contact_email: str | None = Field(None, max_length=200)
    contact_phone: str | None = Field(None, max_length=40)
    expected_docs: list[str] | None = None
    legal_form: str | None = Field(None, pattern=r"^(pm|pp)$")
    teledeclaration: bool | None = None
    owner_id: UUID | None = None
    ai_mode: str | None = Field(None, pattern=r"^(auto|precise|maximum)$")


class ClientPatch(ClientIn):
    name: str | None = None
    archived: bool | None = None


class PartnerPatch(BaseModel):
    default_account: str | None = None
    name: str | None = None


def out(c: Client, docs: int | None = None) -> dict:
    d = {"id": str(c.id), "name": c.name, "tax_id": c.tax_id, "tax_regime": c.tax_regime,
         "activity": c.activity, "archived": c.archived, "contact_email": c.contact_email,
         "contact_phone": c.contact_phone, "expected_docs": c.expected_docs or DEFAULT_EXPECTED,
         "legal_form": c.legal_form, "legal_form_guess": legal_form(None, c.tax_id),
         "teledeclaration": bool(c.teledeclaration),
         "owner_id": str(c.owner_id) if c.owner_id else None,
         "ai_mode": c.ai_mode,
         "created_at": c.created_at}
    if docs is not None:
        d["documents"] = docs
    return d


def _get(db: Session, client_id: UUID) -> Client:
    c = db.get(Client, client_id)
    if c is None:
        raise HTTPException(404, "Client introuvable")
    return c


@router.get("")
def list_clients(q: str | None = None, archived: bool = False,
                 user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    counts = select(Document.client_id, func.count().label("n")).group_by(Document.client_id).subquery()
    stmt = (select(Client, func.coalesce(counts.c.n, 0)).outerjoin(counts, counts.c.client_id == Client.id)
            .where(Client.archived == archived).order_by(Client.name))
    if q:
        stmt = stmt.where(Client.name.ilike(f"%{q}%") | Client.tax_id.ilike(f"%{q}%"))
    return [out(c, n) for c, n in db.execute(stmt).all()]


@router.post("", status_code=201)
def create_client(body: ClientIn, user: CurrentUser = Depends(require(*MANAGERS)), db: Session = Depends(get_db)):
    check_limit(db, user.office_id, "clients",
                db.scalar(select(func.count()).select_from(Client).where(Client.archived.is_(False))) or 0)
    c = Client(office_id=user.office_id, name=body.name, tax_id=normalize_tax_id(body.tax_id),
               tax_regime=body.tax_regime, activity=body.activity, contact_email=body.contact_email,
               contact_phone=body.contact_phone, expected_docs=body.expected_docs, legal_form=body.legal_form,
               teledeclaration=bool(body.teledeclaration), owner_id=body.owner_id,
               ai_mode=body.ai_mode)
    db.add(c)
    db.flush()
    audit(db, user, "client.create", "client", c.id, after=out(c) | {"created_at": None})
    return out(c)


@router.get("/{client_id}")
def get_client(client_id: UUID, user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    return out(_get(db, client_id))


@router.patch("/{client_id}")
def update_client(client_id: UUID, body: ClientPatch, user: CurrentUser = Depends(require(*MANAGERS)),
                  db: Session = Depends(get_db)):
    c = _get(db, client_id)
    before = out(c) | {"created_at": None}
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(c, k, normalize_tax_id(v) if k == "tax_id" else v)
    audit(db, user, "client.update", "client", c.id, before=before, after=out(c) | {"created_at": None})
    return out(c)


@router.get("/{client_id}/accounts")
def list_accounts(client_id: UUID, user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    _get(db, client_id)
    rows = db.scalars(select(Account).where(Account.client_id == client_id).order_by(Account.number)).all()
    return [{"number": a.number, "label": a.label} for a in rows]


@router.post("/{client_id}/accounts/import")
async def import_accounts(client_id: UUID, file: UploadFile = File(...),
                          user: CurrentUser = Depends(require(*MANAGERS)), db: Session = Depends(get_db)):
    """CSV with two columns: account number ; label. Replaces existing accounts with the same number."""
    _get(db, client_id)
    raw = (await file.read()).decode("utf-8-sig", errors="replace")
    delimiter = ";" if raw.count(";") >= raw.count(",") else ","
    existing = {a.number: a for a in db.scalars(select(Account).where(Account.client_id == client_id)).all()}
    count = 0
    for row in csv.reader(io.StringIO(raw), delimiter=delimiter):
        if len(row) < 2 or not row[0].strip()[:1].isdigit():
            continue  # header or empty line
        number, label = row[0].strip(), row[1].strip()[:200]
        if number in existing:
            existing[number].label = label
        else:
            db.add(Account(office_id=user.office_id, client_id=client_id, number=number, label=label))
        count += 1
    audit(db, user, "client.accounts_import", "client", client_id, after={"accounts": count})
    return {"imported": count}


@router.get("/{client_id}/partners")
def list_partners(client_id: UUID, user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    _get(db, client_id)
    rows = db.scalars(select(Partner).where(Partner.client_id == client_id).order_by(Partner.name)).all()
    return [{"id": str(p.id), "kind": p.kind, "name": p.name, "tax_id": p.tax_id,
             "default_account": p.default_account} for p in rows]


@router.patch("/{client_id}/partners/{partner_id}")
def update_partner(client_id: UUID, partner_id: UUID, body: PartnerPatch,
                   user: CurrentUser = Depends(require(*MANAGERS)), db: Session = Depends(get_db)):
    p = db.get(Partner, partner_id)
    if p is None or p.client_id != client_id:
        raise HTTPException(404, "Partenaire introuvable")
    before = {"default_account": p.default_account, "name": p.name}
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(p, k, v)
    audit(db, user, "partner.update", "partner", p.id, before=before,
          after={"default_account": p.default_account, "name": p.name})
    return {"id": str(p.id), "default_account": p.default_account, "name": p.name}
