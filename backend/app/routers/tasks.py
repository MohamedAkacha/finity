"""Tasks of the office team: typed by hand, or created by FINITY from the tax deadlines, the documents to
review and the documents still missing (engine.office.auto_tasks)."""
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import audit
from app.deps import ANY_ROLE, MANAGERS, CurrentUser, get_db, require
from app.engine.office import auto_tasks, sync_plan, task_bucket
from app.engine.tax import legal_form
from app.models import Client, DocStatus, Document, Task, TaxFiling, User
from app.routers.tax import client_deadlines, office_holidays
from app.services import credits as credit_service

router = APIRouter(prefix="/tasks", tags=["tasks"])


def _today() -> date:
    return datetime.now(UTC).date()


def sync_auto_tasks(db: Session, user: CurrentUser) -> None:
    """Create the automatic tasks that are due, close the ones whose situation is solved."""
    today = _today()
    clients = db.scalars(select(Client).where(Client.archived.is_(False))).all()
    holidays = office_holidays(db, user.office_id)
    filings = {(f.client_id, f.code, f.period): f.status for f in db.scalars(select(TaxFiling)).all()}
    deadlines = []
    with_tax = credit_service.allows(db, user.office_id, "tax")  # Starter: no tax calendar
    for c in clients:
        if not with_tax or legal_form(c.legal_form, c.tax_id) is None:
            continue
        for d in client_deadlines(c, today - timedelta(days=31), today + timedelta(days=15), holidays):
            deadlines.append({"client_id": c.id, "client": c.name, "code": d.code, "period": d.period,
                              "label": d.label, "due": d.due, "status": filings.get((c.id, d.code, d.period), "todo")})
    names = {c.id: c.name for c in clients}
    to_review = {cid: (names[cid], n) for cid, n in db.execute(
        select(Document.client_id, func.count()).where(Document.status == DocStatus.to_review.value)
        .group_by(Document.client_id)).all() if cid in names}
    last_month = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    missing = {}
    from app.routers.workflow import monthly_checklist  # imported here: workflow imports this module

    if today.day >= 10:  # clients have had time to send last month's documents
        for row in monthly_checklist(last_month, user, db)["clients"]:
            missing[UUID(row["client"]["id"])] = (row["client"]["name"], row["missing"])
    wanted = auto_tasks(today, deadlines, to_review, missing, last_month)
    stored = db.scalars(select(Task).where(Task.auto_key.is_not(None))).all()
    create, close, rename = sync_plan({t.auto_key: (t.id, t.status, t.title) for t in stored}, wanted)
    owners = {c.id: c.owner_id for c in clients}
    try:
        with db.begin_nested():  # two pages opened at the same time may create the same task: keep the first
            for a in create:
                db.add(Task(office_id=user.office_id, client_id=a.client_id, title=a.title[:300], due_date=a.due,
                            kind=a.kind, auto_key=a.key, link=a.link, assigned_to=owners.get(a.client_id)))
    except IntegrityError:
        pass
    for tid in close:
        t = db.get(Task, tid)
        t.status, t.done_at = "done", datetime.now(UTC)
    for tid, title in rename:
        db.get(Task, tid).title = title[:300]
    db.flush()


def _out(t: Task, clients: dict, users: dict, today: date) -> dict:
    return {"id": str(t.id), "title": t.title, "note": t.note, "status": t.status, "kind": t.kind,
            "auto": t.auto_key is not None, "auto_key": t.auto_key, "link": t.link,
            "due_date": t.due_date.isoformat() if t.due_date else None,
            "bucket": task_bucket(t.due_date, t.status, today),
            "client": {"id": str(t.client_id), "name": clients.get(t.client_id)} if t.client_id else None,
            "assigned_to": {"id": str(t.assigned_to), "name": users.get(t.assigned_to)} if t.assigned_to else None,
            "created_at": t.created_at, "done_at": t.done_at}


@router.get("")
def list_tasks(scope: str = Query("mine", pattern=r"^(mine|all|unassigned)$"), include_done: bool = False,
               client_id: UUID | None = None, user: CurrentUser = Depends(require(*ANY_ROLE)),
               db: Session = Depends(get_db)):
    sync_auto_tasks(db, user)
    today = _today()
    stmt = select(Task)
    if scope == "mine" or user.role == "staff":
        stmt = stmt.where(Task.assigned_to == user.id)
    elif scope == "unassigned":
        stmt = stmt.where(Task.assigned_to.is_(None))
    if client_id:
        stmt = stmt.where(Task.client_id == client_id)
    if include_done:
        stmt = stmt.where((Task.status != "done") | (Task.done_at >= datetime.now(UTC) - timedelta(days=14)))
    else:
        stmt = stmt.where(Task.status != "done")
    tasks = db.scalars(stmt.order_by(Task.due_date.asc().nulls_last(), Task.created_at)).all()
    clients = {c.id: c.name for c in db.scalars(select(Client)).all()}
    users = {u.id: u.full_name for u in db.scalars(select(User)).all()}
    items = [_out(t, clients, users, today) for t in tasks]
    counts = dict(db.execute(select(Task.status, func.count()).where(Task.assigned_to == user.id)
                             .group_by(Task.status)).all())
    late = sum(1 for i in items if i["bucket"] == "late")
    return {"items": items, "mine_open": counts.get("todo", 0) + counts.get("doing", 0), "late": late}


@router.get("/people")
def people(user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    """Active members of the office, to assign a task or a client file."""
    users = db.scalars(select(User).where(User.is_active.is_(True)).order_by(User.full_name)).all()
    return {"items": [{"id": str(u.id), "name": u.full_name, "role": u.role} for u in users]}


class TaskIn(BaseModel):
    title: str = Field(min_length=2, max_length=300)
    note: str | None = Field(None, max_length=2000)
    client_id: UUID | None = None
    due_date: date | None = None
    assigned_to: UUID | None = None


class TaskPatch(BaseModel):
    title: str | None = Field(None, min_length=2, max_length=300)
    note: str | None = Field(None, max_length=2000)
    client_id: UUID | None = None
    due_date: date | None = None
    assigned_to: UUID | None = None
    status: str | None = Field(None, pattern=r"^(todo|doing|done)$")


def _check_refs(db: Session, client_id: UUID | None, assigned_to: UUID | None) -> None:
    if client_id and db.get(Client, client_id) is None:
        raise HTTPException(404, "Client introuvable")
    if assigned_to and db.get(User, assigned_to) is None:
        raise HTTPException(404, "Utilisateur introuvable")


@router.post("")
def create_task(body: TaskIn, user: CurrentUser = Depends(require(*ANY_ROLE)), db: Session = Depends(get_db)):
    assigned = body.assigned_to if user.role != "staff" else user.id  # staff only creates tasks for themselves
    _check_refs(db, body.client_id, assigned)
    t = Task(office_id=user.office_id, title=body.title, note=body.note, client_id=body.client_id,
             due_date=body.due_date, assigned_to=assigned, created_by=user.id)
    db.add(t)
    db.flush()
    audit(db, user, "task.create", "task", t.id, after={"title": t.title})
    return {"id": str(t.id)}


@router.patch("/{task_id}")
def update_task(task_id: UUID, body: TaskPatch, user: CurrentUser = Depends(require(*ANY_ROLE)),
                db: Session = Depends(get_db)):
    t = db.get(Task, task_id)
    if t is None:
        raise HTTPException(404, "Tâche introuvable")
    changes = body.model_dump(exclude_unset=True)
    if user.role == "staff":
        if t.assigned_to != user.id:
            raise HTTPException(403, "Action non autorisée pour votre rôle")
        if set(changes) - {"status", "note"}:
            raise HTTPException(403, "Action non autorisée pour votre rôle")
    if t.auto_key and set(changes) & {"title", "client_id"}:
        raise HTTPException(409, "Une tâche automatique ne se modifie pas")
    _check_refs(db, changes.get("client_id"), changes.get("assigned_to"))
    for k, v in changes.items():
        setattr(t, k, v)
    if "status" in changes:
        t.done_at = datetime.now(UTC) if changes["status"] == "done" else None
    audit(db, user, "task.update", "task", t.id, after={k: str(v) for k, v in changes.items()})
    return {"ok": True}


@router.delete("/{task_id}")
def delete_task(task_id: UUID, user: CurrentUser = Depends(require(*MANAGERS)), db: Session = Depends(get_db)):
    t = db.get(Task, task_id)
    if t is None:
        raise HTTPException(404, "Tâche introuvable")
    if t.auto_key:
        raise HTTPException(409, "Une tâche automatique se ferme toute seule : marquez-la terminée")
    audit(db, user, "task.delete", "task", t.id, before={"title": t.title})
    db.delete(t)
    return {"ok": True}


def tasks_for_notifications(db: Session, user_id: UUID) -> list[dict]:
    """My open tasks that are late or due within 2 days (for the bell)."""
    today = _today()
    tasks = db.scalars(select(Task).where(Task.assigned_to == user_id, Task.status != "done",
                                          Task.due_date.is_not(None), Task.due_date <= today + timedelta(days=2))
                       .order_by(Task.due_date).limit(20)).all()
    return [{"id": str(t.id), "title": t.title, "kind": t.kind, "auto_key": t.auto_key, "due": t.due_date.isoformat(),
             "days_left": (t.due_date - today).days} for t in tasks]
