"""Celery worker: the document pipeline.

upload -> route -> (normalize -> OCR -> classify -> extract) -> analyze -> save -> settle credits
Structured files (TEIF XML, CSV/Excel) skip OCR and the LLM entirely.
"""
import hashlib
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID, uuid4

from celery import Celery
from sqlalchemy import select

from app import storage
from app.config import get_settings
from app.db import tenant_session
from app.engine import credits as credit_rules
from app.engine.analyze import analyze, needs_stronger_model, score
from app.engine.doctypes import REGISTRY, get_doctype
from app.engine.parsers.bank_tabular import parse_bank_tabular
from app.engine.parsers.teif import looks_like_teif, parse_teif
from app.engine.splitting import (
    SPLITTABLE,
    STATEMENT_CHUNK_PAGES,
    merge_statement_chunks,
    page_chunks,
    segments_from_starts,
)
from app.llm.base import LlmResult, PageImage, get_provider
from app.llm.schema import inline_refs
from app.models import Client, DocStatus, Document, Job, LlmCall, Office
from app.pipeline.preview import preview_webp
from app.services import credits as credit_service
from app.services.documents import build_context, load_tax, save_analysis

log = logging.getLogger("finity.pipeline")

celery = Celery("finity", broker=get_settings().redis_url, backend=get_settings().redis_url)
celery.conf.update(
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_default_queue="documents",
    task_routes={"finity.ocr": {"queue": "ocr"}},
    task_time_limit=900,
    task_soft_time_limit=840,
    broker_connection_retry_on_startup=True,  # keep retrying Redis at start (silences Celery 6 warning)
    # mailbox of each office checked every 2 minutes (the worker runs with -B, see Dockerfile)
    beat_schedule={"poll-inboxes": {"task": "finity.poll_inboxes", "schedule": 120.0},
                   # subscription credits of the new month, expiry of old lots (also done when the office opens)
                   "refresh-credits": {"task": "finity.refresh_credits", "schedule": 6 * 3600.0}},
)

MAX_RETRIES = 3


class UnsupportedDocument(Exception):
    """Not a technical failure: the document is not one of the supported types."""


def _log_llm(db, doc: Document, r: LlmResult) -> None:
    db.add(LlmCall(office_id=doc.office_id, document_id=doc.id, provider=r.provider, model=r.model,
                   purpose=r.purpose, input_tokens=r.input_tokens, output_tokens=r.output_tokens,
                   cost_usd=r.cost_usd, duration_ms=r.duration_ms))


@dataclass
class Reading:
    source: str
    doc_type: str | None
    data: dict
    words: list
    model: str | None
    results: list
    pages: list = field(default_factory=list)  # normalized page images (PDF / photo)
    segments: list[tuple[int, int]] = field(default_factory=list)  # several documents in one PDF
    calls: list = field(default_factory=list)  # (prompt, schema, text, images) of each extraction call
    tier: str | None = None  # fast | main | strong: the model level that produced `data`


TIER_FOR_MODE = {"auto": "fast", "precise": "main", "maximum": "strong"}
NEXT_TIER = {"fast": "main", "main": "strong"}


def extract_with(reading: Reading, tier: str) -> Reading:
    """Run the same extraction again with another model level (Automatique mode: escalation)."""
    provider = get_provider()
    results, parts = [], []
    for prompt, schema, text, images in reading.calls:
        r = provider.extract(prompt, schema, text, images, tier=tier)
        results.append(r)
        parts.append(r.data)
    data = merge_statement_chunks(parts) if len(parts) > 1 else parts[0]
    return Reading(reading.source, reading.doc_type, data, reading.words, results[-1].model, results,
                   reading.pages, [], reading.calls, tier)


def read_file(content: bytes, filename: str, mime: str | None = None, allow_split: bool = True,
              tier: str = "main") -> Reading:
    """Read one uploaded file: structured parsers, or normalize -> OCR -> classify -> (split) -> extract.
    No database or storage access, so the evaluation command can use it too."""
    name = filename.lower()
    if name.endswith(".xml") or mime in ("application/xml", "text/xml"):
        if not looks_like_teif(content):
            raise UnsupportedDocument("Fichier XML non reconnu comme facture TEIF")
        doc_type, data = parse_teif(content)
        return Reading("teif", doc_type, data, [], None, [])
    if name.endswith((".csv", ".xlsx", ".xlsm")):
        return Reading("tabular", "bank_statement", parse_bank_tabular(content, filename), [], None, [])

    from app.pipeline.normalize import normalize_image, normalize_pdf, words_to_text
    from app.pipeline.ocr import ocr_pages

    s = get_settings()
    norm = normalize_pdf(content, s.render_dpi) if name.endswith(".pdf") else normalize_image(content)
    if norm.is_digital:
        source, words = "digital_pdf", norm.digital_words
    else:
        source, words = "ocr", ocr_pages(norm.pages)
    text = words_to_text(words)
    images = [PageImage(p.png, p.number) for p in norm.pages]

    provider = get_provider()
    results = []
    cls = provider.classify(text, images, {code: t.hint for code, t in REGISTRY.items()})
    results.append(cls)
    doc_type = cls.data.get("doc_type")
    if doc_type not in REGISTRY:
        raise UnsupportedDocument("Type de document non pris en charge")

    if allow_split and doc_type in SPLITTABLE and len(norm.pages) > 1:
        page_texts = [words_to_text([w for w in words if w.page == p.number]) for p in norm.pages]
        sp = provider.split(page_texts)
        results.append(sp)
        segments = segments_from_starts(sp.data.get("starts"), len(norm.pages))
        if len(segments) > 1:
            return Reading(source, doc_type, {}, words, sp.model, results, norm.pages, segments)

    dt = get_doctype(doc_type)
    schema = inline_refs(dt.json_schema())
    if doc_type == "bank_statement" and len(norm.pages) > STATEMENT_CHUNK_PAGES:
        # long statements: a few pages at a time, so no operation is lost to the answer size limit
        parts, model, calls = [], None, []
        for chunk in page_chunks(len(norm.pages)):
            chunk_words = [w for w in words if w.page in chunk]
            call = (dt.prompt + f"\n(Pages {chunk[0]} à {chunk[-1]} d'un relevé plus long.)", schema,
                    words_to_text(chunk_words), [i for i in images if i.page in chunk])
            ext = provider.extract(*call, tier=tier)
            calls.append(call)
            results.append(ext)
            parts.append(ext.data)
            model = ext.model
        return Reading(source, doc_type, merge_statement_chunks(parts), words, model, results, norm.pages, [], calls,
                       tier)

    call = (dt.prompt, schema, text, images)
    ext = provider.extract(*call, tier=tier)
    results.append(ext)
    return Reading(source, doc_type, ext.data, words, ext.model, results, norm.pages, [], [call], tier)


def pdf_pages(content: bytes, first: int, last: int) -> bytes:
    """A new PDF with pages first..last (1-based) of the original."""
    import fitz  # PyMuPDF

    src = fitz.open(stream=content, filetype="pdf")
    out = fitz.open()
    out.insert_pdf(src, from_page=first - 1, to_page=last - 1)
    return out.tobytes(garbage=3, deflate=True)


def _split_document(db, doc: Document, content: bytes, segments: list[tuple[int, int]]) -> tuple[bytes, list]:
    """Keep the first document in `doc`, create one new document per other segment (same batch).
    Returns the content of the first segment and the (id, task_id) of the documents to process."""
    stem = doc.filename.rsplit(".", 1)[0]
    children = []
    for first, last in segments[1:]:
        part = pdf_pages(content, first, last)
        child_id = uuid4()
        name = f"{stem} (p{first}-{last}).pdf"[:300]
        key = storage.document_key(doc.office_id, child_id, name)
        storage.put(key, part, "application/pdf")
        child = Document(id=child_id, office_id=doc.office_id, client_id=doc.client_id, batch_id=doc.batch_id,
                         filename=name, mime="application/pdf", storage_key=key, sha256=hashlib.sha256(part).hexdigest(),
                         size_bytes=len(part), pages=last - first + 1, status=DocStatus.uploaded.value,
                         credits_reserved=0, task_id=new_task_id())  # the parent's reservation covered every page
        db.add(child)
        children.append((child.id, child.task_id))
    first, last = segments[0]
    head = pdf_pages(content, first, last)
    doc.filename = f"{stem} (p{first}-{last}).pdf"[:300]
    # a new key: if this transaction fails, the full original file is still there for the retry
    doc.storage_key = storage.document_key(doc.office_id, doc.id, doc.filename).replace(
        "/original.pdf", f"/part-{first}-{last}.pdf")
    doc.sha256, doc.size_bytes = hashlib.sha256(head).hexdigest(), len(head)
    storage.put(doc.storage_key, head, "application/pdf")
    return head, children


def _route(db, doc: Document, content: bytes, tier: str) -> tuple[Reading, list]:
    """Read the file; returns the reading and the (id, task id) of the documents split off it."""
    r = read_file(content, doc.filename, doc.mime, tier=tier)
    children: list = []
    if r.segments:
        content, children = _split_document(db, doc, content, r.segments)
        first = read_file(content, doc.filename, "application/pdf", allow_split=False, tier=tier)
        first.results = r.results + first.results
        r = first
    if r.pages:
        doc.pages = len(r.pages)
        for p in r.pages:  # preview only: OCR and AI always read the lossless PNG
            storage.put(storage.page_key(doc.office_id, doc.id, p.number, "webp"), preview_webp(p.png), "image/webp")
    return r, children


def _ai_mode(db, doc: Document, office: Office) -> str:
    client = db.get(Client, doc.client_id) if doc.client_id else None
    return credit_rules.effective_mode(doc.ai_mode, client.ai_mode if client else None,
                                       (office.settings or {}).get("ai_mode"))


@celery.task(bind=True, max_retries=MAX_RETRIES, name="finity.process_document")
def process_document(self, document_id: str, office_id: str) -> str:
    doc_id, off_id = UUID(document_id), UUID(office_id)
    key = f"{document_id}:{self.request.id or 'local'}"

    with tenant_session(off_id) as db:
        doc = db.get(Document, doc_id)
        if doc is None or doc.status not in (DocStatus.uploaded.value, DocStatus.processing.value):
            return "skipped"  # idempotency: already processed, rejected or approved
        if doc.task_id and self.request.id and doc.task_id != self.request.id:
            return "superseded"  # an older task came back after the document was sent again
        job = db.scalar(select(Job).where(Job.idempotency_key == key))
        if job is None:
            job = Job(office_id=off_id, document_id=doc_id, idempotency_key=key)
            db.add(job)
        job.status, job.attempts = "running", self.request.retries + 1
        doc.status = DocStatus.processing.value
        doc.processing_started_at = datetime.now(UTC)

    try:
        with tenant_session(off_id) as db:
            doc = db.get(Document, doc_id)
            office = db.get(Office, off_id)
            mode = _ai_mode(db, doc, office)
            content = storage.get(doc.storage_key)
            reading, children = _route(db, doc, content, TIER_FOR_MODE[mode])
            for r in reading.results:
                _log_llm(db, doc, r)
            doc.doc_type = reading.doc_type
            ctx = build_context(db, doc)
            tax = load_tax(db)
            analysis = analyze(reading.doc_type, reading.data, reading.source, ctx, tax, reading.words)
            # Automatique: a cheap model first; a stronger one only when the controls are not satisfied
            while mode == "auto" and reading.calls and reading.tier in NEXT_TIER and needs_stronger_model(analysis):
                better = extract_with(reading, NEXT_TIER[reading.tier])
                for r in better.results:
                    _log_llm(db, doc, r)
                second = analyze(better.doc_type, better.data, better.source, ctx, tax, better.words)
                if score(second) >= score(analysis):
                    reading, analysis = better, second
                else:
                    reading = Reading(**{**reading.__dict__, "tier": better.tier})
            save_analysis(db, doc, analysis, ctx, source=reading.source, model=reading.model, raw=reading.data)
            doc.status = DocStatus.to_review.value
            doc.error = None

            source, doc_type = reading.source, reading.doc_type
            settings = office.settings or {}
            cost = credit_rules.cost_with_mode(
                credit_rules.actual_cost(source, doc_type, doc.pages, settings.get("pricing")), source, mode,
                settings.get("mode_multipliers"))
            credit_service.append(db, off_id, credit_rules.settle(doc.credits_reserved, cost), f"doc:{doc.id}")
            doc.credits_used = min(cost, doc.credits_reserved) if doc.credits_reserved else cost

            job = db.scalar(select(Job).where(Job.idempotency_key == key))
            job.status, job.finished_at = "done", datetime.now(UTC)
        for child_id, child_task in children:  # after the commit: the new documents exist for the worker
            enqueue(child_id, off_id, child_task)
        return "done"

    except UnsupportedDocument as e:
        _fail(off_id, doc_id, key, str(e), dead=True)
        return "unsupported"
    except Exception as e:  # technical failure: retry, then dead-letter
        log.exception("processing failed for %s", document_id)
        if self.request.retries < MAX_RETRIES:
            with tenant_session(off_id) as db:
                job = db.scalar(select(Job).where(Job.idempotency_key == key))
                if job:
                    job.status, job.error = "failed", str(e)[:2000]
            raise self.retry(exc=e, countdown=30 * 2 ** self.request.retries) from e
        _fail(off_id, doc_id, key, "Erreur technique pendant le traitement. Crédits remboursés.", dead=True)
        return "dead"


def _fail(office_id: UUID, doc_id: UUID, key: str, message: str, dead: bool) -> None:
    with tenant_session(office_id) as db:
        doc = db.get(Document, doc_id)
        doc.status = DocStatus.failed.value
        doc.error = message
        credit_service.append(db, office_id, credit_rules.refund(doc.credits_reserved), f"doc:{doc.id}",
                              note="Remboursement automatique")
        doc.credits_used = 0
        job = db.scalar(select(Job).where(Job.idempotency_key == key))
        if job:
            job.status, job.error, job.finished_at = ("dead" if dead else "failed"), message, datetime.now(UTC)


def new_task_id() -> str:
    return str(uuid4())


def enqueue(document_id: UUID, office_id: UUID, task_id: str | None = None) -> None:
    process_document.apply_async((str(document_id), str(office_id)), task_id=task_id)


@celery.task(name="finity.poll_inboxes")
def poll_inboxes() -> dict:
    """Read the mailbox of every office that connected one (Paramètres > Réception par e-mail)."""
    from app.db import system_session
    from app.services.inbox import poll_office

    with system_session() as db:
        offices = [o.id for o in db.scalars(select(Office)).all()
                   if ((o.settings or {}).get("inbox") or {}).get("enabled")]
    results = {}
    for office_id in offices:
        try:
            results[str(office_id)] = poll_office(office_id)
        except Exception as e:  # noqa: BLE001 - one broken mailbox must not block the others
            log.warning("inbox of office %s failed: %s", office_id, e)
            results[str(office_id)] = {"error": str(e)[:200]}
    return results


@celery.task(name="finity.refresh_credits")
def refresh_credits() -> int:
    from app.db import system_session

    with system_session() as db:
        ids = [o.id for o in db.scalars(select(Office)).all()]
        for office_id in ids:
            credit_service.refresh(db, office_id)
    return len(ids)


@celery.task(name="finity.ocr", queue="ocr")
def ocr_task(keys: list) -> list:
    """Runs in worker-ocr: read the stored page images, return the words [text, page, bbox, score]."""
    from app.pipeline.ocr import read_png

    out = []
    for key, page_no in keys:
        for w in read_png(storage.get(key), page_no):
            out.append([w.text, w.page, list(w.bbox), w.score])
    return out
