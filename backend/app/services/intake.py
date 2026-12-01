"""Turn received files into documents waiting for the worker (web upload and e-mail inbox)."""
import hashlib
import io
import mimetypes
import zipfile
from dataclasses import dataclass, field
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app import storage
from app.config import get_settings
from app.engine import credits as credit_rules
from app.models import Batch, Client, DocStatus, Document, Office
from app.pipeline.tasks import new_task_id
from app.services import credits as credit_service

ALLOWED = (".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".xml", ".csv", ".xlsx", ".xlsm")
MAX_FILES_PER_ZIP = 200


class IntakeError(ValueError):
    """The whole upload is refused (e.g. a ZIP that is too big)."""


@dataclass
class Intake:
    accepted: list[dict] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)
    to_enqueue: list[tuple[UUID, str]] = field(default_factory=list)


def count_pages(name: str, content: bytes) -> int:
    if name.lower().endswith(".pdf"):
        from app.pipeline.normalize import count_pdf_pages

        return count_pdf_pages(content)
    return 1


def expand(filename: str, content: bytes) -> list[tuple[str, bytes]]:
    """A ZIP becomes its files; anything else stays as is."""
    if not filename.lower().endswith(".zip"):
        return [(filename, content)]
    out = []
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        infos = [i for i in z.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX")]
        if len(infos) > MAX_FILES_PER_ZIP:
            raise IntakeError(f"ZIP trop volumineux (max {MAX_FILES_PER_ZIP} fichiers)")
        limit = get_settings().max_upload_mb * 1024 * 1024
        for info in infos:
            if info.file_size > limit:  # zip-bomb guard
                raise IntakeError(f"{info.filename} dépasse la taille maximale")
            out.append((info.filename.rsplit("/", 1)[-1], z.read(info)))
    return out


def add_files(db: Session, office_id: UUID, batch: Batch, files: list[tuple[str, bytes]]) -> Intake:
    """Store each file, reserve its credits and create its document. Call enqueue_all() after the commit."""
    office = db.get(Office, office_id)
    client = db.get(Client, batch.client_id) if batch.client_id else None
    limit = get_settings().max_upload_mb * 1024 * 1024
    result = Intake()
    for filename, content in files:
        if len(content) > limit:
            result.rejected.append({"filename": filename, "reason": f"Taille maximale {get_settings().max_upload_mb} Mo"})
            continue
        for name, data in expand(filename or "document", content):
            if not name.lower().endswith(ALLOWED):
                result.rejected.append({"filename": name, "reason": "Format non pris en charge"})
                continue
            pages = count_pages(name, data)
            needed, _mode = credit_service.needed_for(office, client, name, pages)
            doc_id = uuid4()
            try:
                credit_service.reserve(db, office_id, needed, f"doc:{doc_id}")
            except credit_rules.InsufficientCredits as e:
                result.rejected.append({"filename": name, "reason": str(e)})
                continue
            key = storage.document_key(office_id, doc_id, name)
            mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
            storage.put(key, data, mime)
            doc = Document(id=doc_id, office_id=office_id, client_id=batch.client_id, batch_id=batch.id,
                           filename=name[:300], mime=mime, storage_key=key, sha256=hashlib.sha256(data).hexdigest(),
                           size_bytes=len(data), pages=pages, status=DocStatus.uploaded.value,
                           credits_reserved=needed, task_id=new_task_id())
            db.add(doc)
            result.accepted.append({"id": str(doc_id), "filename": name, "pages": pages, "credits_reserved": needed})
            result.to_enqueue.append((doc_id, doc.task_id))
    return result


def enqueue_all(office_id: UUID, intake: Intake) -> None:
    from app.pipeline import tasks

    for doc_id, task_id in intake.to_enqueue:
        tasks.enqueue(doc_id, office_id, task_id)
