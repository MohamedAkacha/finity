"""Database engine and tenant-scoped sessions.

Every request runs inside a transaction where `app.office_id` is set with
SET LOCAL. PostgreSQL Row-Level Security policies (see rls.py) only return
rows of that office, so a bug in a query cannot leak another office's data.
"""
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


engine = create_engine(get_settings().database_url, pool_pre_ping=True, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def set_tenant(db: Session, office_id: UUID | str | None, bypass: bool = False) -> None:
    db.execute(text("SELECT set_config('app.office_id', :v, true)"), {"v": str(office_id or "")})
    db.execute(text("SELECT set_config('app.bypass_rls', :v, true)"), {"v": "on" if bypass else "off"})


@contextmanager
def tenant_session(office_id: UUID | str) -> Iterator[Session]:
    """Session for background jobs: scoped to one office, commits on success."""
    db = SessionLocal()
    try:
        db.begin()
        set_tenant(db, office_id)
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@contextmanager
def system_session() -> Iterator[Session]:
    """Session that bypasses RLS. Only for login lookup, CLI and bootstrap."""
    db = SessionLocal()
    try:
        db.begin()
        set_tenant(db, None, bypass=True)
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
