import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import storage
from app.config import get_settings
from app.init_db import init_db
from app.routers import (
    audit_log,
    auth,
    batches,
    clients,
    credits,
    documents,
    exports,
    fees,
    inbox,
    reconciliation,
    reports,
    settings,
    stats,
    tasks,
    tax,
    users,
    workflow,
)

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="FINITY AI", version="1.0.0", docs_url="/api/docs", openapi_url="/api/openapi.json")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in get_settings().cors_origins.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (auth, users, clients, batches, documents, exports, credits, stats, audit_log, settings, reconciliation,
          reports, workflow, inbox, tax, tasks, fees):
    app.include_router(r.router, prefix="/api/v1")


@app.on_event("startup")
def startup() -> None:
    init_db()
    storage.ensure_bucket()


@app.get("/api/health")
def health():
    return {"status": "ok"}
