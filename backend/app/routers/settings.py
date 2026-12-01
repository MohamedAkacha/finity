from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.audit import audit
from app.deps import ADMIN, ANY_ROLE, CurrentUser, get_db, require
from app.engine.common import DEFAULT_ACCOUNTS
from app.engine.credits import DEFAULT_MODE_MULTIPLIERS
from app.engine.export import COLUMN_TITLES, DEFAULT_COLUMNS
from app.models import Office

router = APIRouter(prefix="/settings", tags=["settings"])


class ExportSettings(BaseModel):
    columns: list[str] = Field(default_factory=lambda: list(DEFAULT_COLUMNS))
    delimiter: str = Field(";", max_length=1)
    decimal_comma: bool = True
    date_format: str = "%d/%m/%Y"


class OfficePatch(BaseModel):
    name: str | None = None
    tax_id: str | None = None
    accounting_software: str | None = None
    accounts: dict[str, str] | None = None
    fodec_as_cost: bool | None = None
    export: ExportSettings | None = None
    holidays: list[str] | None = None  # extra non-working days for the tax calendar (YYYY-MM-DD)
    ai_mode: str | None = Field(None, pattern=r"^(auto|precise|maximum)$")


def out(o: Office) -> dict:
    s = o.settings or {}
    return {
        "id": str(o.id), "name": o.name, "tax_id": o.tax_id, "accounting_software": o.accounting_software,
        "accounts": {**DEFAULT_ACCOUNTS, **s.get("accounts", {})},
        "default_accounts": DEFAULT_ACCOUNTS,
        "fodec_as_cost": s.get("fodec_as_cost", True),
        "export": {**ExportSettings().model_dump(), **s.get("export", {})},
        "export_columns_available": COLUMN_TITLES,
        "holidays": (s.get("tax") or {}).get("holidays", []),
        "ai_mode": s.get("ai_mode") or "auto",
        "mode_multipliers": {**DEFAULT_MODE_MULTIPLIERS, **(s.get("mode_multipliers") or {})},
    }


@router.get("/office")
def get_office(user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    return out(db.get(Office, user.office_id))


@router.patch("/office")
def update_office(body: OfficePatch, user: CurrentUser = Depends(require(*ADMIN)), db: Session = Depends(get_db)):
    o = db.get(Office, user.office_id)
    before = out(o)
    for k in ("name", "tax_id", "accounting_software"):
        v = getattr(body, k)
        if v is not None:
            setattr(o, k, v)
    s = dict(o.settings or {})
    if body.accounts is not None:
        s["accounts"] = {k: v.strip() for k, v in body.accounts.items() if k in DEFAULT_ACCOUNTS and v.strip()}
    if body.fodec_as_cost is not None:
        s["fodec_as_cost"] = body.fodec_as_cost
    if body.ai_mode is not None:
        s["ai_mode"] = body.ai_mode
    if body.holidays is not None:
        s["tax"] = {**(s.get("tax") or {}), "holidays": sorted({h.strip() for h in body.holidays if h.strip()})}
    if body.export is not None:
        s["export"] = body.export.model_dump()
    o.settings = s  # reassign so SQLAlchemy sees the JSON change
    after = out(o)
    audit(db, user, "settings.update", "office", o.id,
          before={k: before[k] for k in ("name", "accounts", "fodec_as_cost", "export")},
          after={k: after[k] for k in ("name", "accounts", "fodec_as_cost", "export")})
    return after
