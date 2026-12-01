from datetime import date

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.engine.analyze import Analysis
from app.engine.common import EntryContext, Issue
from app.models import (
    AccountRule,
    Client,
    DocStatus,
    Document,
    EntryLine,
    Extraction,
    JournalEntry,
    Office,
    Partner,
    TaxSetting,
    ValidationIssue,
)


def load_tax(db: Session, on: date | None = None) -> dict:
    on = on or date.today()
    rows = db.scalars(
        select(TaxSetting)
        .where(TaxSetting.valid_from <= on, or_(TaxSetting.valid_to.is_(None), TaxSetting.valid_to >= on))
        .order_by(TaxSetting.valid_from)
    ).all()
    return {r.key: r.value for r in rows}


def build_context(db: Session, doc: Document) -> EntryContext:
    client = db.get(Client, doc.client_id)
    office = db.get(Office, doc.office_id)
    settings = office.settings or {}
    learned = {
        r.partner_tax_id: r.account
        for r in db.scalars(select(AccountRule).where(AccountRule.client_id == doc.client_id)).all()
        if doc.doc_type in (None, r.doc_type)
    }
    for p in db.scalars(select(Partner).where(Partner.client_id == doc.client_id,
                                              Partner.default_account.is_not(None))).all():
        learned.setdefault(p.tax_id, p.default_account)
    return EntryContext(
        client_tax_id=client.tax_id,
        accounts=settings.get("accounts", {}),
        learned_accounts=learned,
        fodec_as_cost=settings.get("fodec_as_cost", True),
    )


def _duplicate_issues(db: Session, doc: Document) -> list[Issue]:
    issues = []
    active = Document.status.notin_([DocStatus.rejected.value, DocStatus.failed.value])
    same_file = db.scalar(select(Document).where(Document.sha256 == doc.sha256, Document.id != doc.id, active))
    if same_file:
        doc.duplicate_of = same_file.id
        issues.append(Issue("duplicate_file", "error", f"Fichier identique déjà importé : {same_file.filename}"))
    elif doc.dup_key:
        same_doc = db.scalar(select(Document).where(Document.dup_key == doc.dup_key, Document.id != doc.id,
                                                    Document.client_id == doc.client_id, active))
        if same_doc:
            doc.duplicate_of = same_doc.id
            issues.append(Issue("duplicate", "error",
                                f"Même document déjà importé ({same_doc.filename}) : même partenaire et même numéro"))
    return issues


def _upsert_partner(db: Session, doc: Document, data: dict, ctx: EntryContext) -> None:
    if not doc.partner_tax_id or doc.doc_type not in ("invoice", "credit_note"):
        return
    from app.engine.doctypes import get_doctype

    sale = get_doctype(doc.doc_type).direction(data, ctx) == "sale"
    kind = "customer" if sale else "supplier"
    name = data.get("buyer_name" if sale else "seller_name") or doc.partner_tax_id
    partner = db.scalar(select(Partner).where(Partner.client_id == doc.client_id,
                                              Partner.tax_id == doc.partner_tax_id, Partner.kind == kind))
    if partner is None:
        db.add(Partner(office_id=doc.office_id, client_id=doc.client_id, kind=kind, name=name,
                       tax_id=doc.partner_tax_id))


def save_analysis(db: Session, doc: Document, analysis: Analysis, ctx: EntryContext,
                  source: str | None = None, model: str | None = None, raw: dict | None = None) -> None:
    from app.engine.doctypes import get_doctype

    doc.doc_type = analysis.doc_type
    doc.confidence = analysis.confidence
    doc.dup_key = analysis.duplicate_key
    doc.partner_tax_id = analysis.partner_tax_id
    doc.duplicate_of = None
    if source:
        doc.source = source

    extraction = db.scalar(select(Extraction).where(Extraction.document_id == doc.id))
    if extraction is None:
        extraction = Extraction(office_id=doc.office_id, document_id=doc.id,
                                schema_version=get_doctype(analysis.doc_type).schema_version)
        db.add(extraction)
    extraction.fields = analysis.fields
    extraction.schema_version = get_doctype(analysis.doc_type).schema_version
    if model:
        extraction.model = model
    if raw is not None:
        extraction.raw = raw

    db.flush()
    issues = analysis.issues + _duplicate_issues(db, doc)
    db.execute(delete(ValidationIssue).where(ValidationIssue.document_id == doc.id))
    for i in issues:
        db.add(ValidationIssue(office_id=doc.office_id, document_id=doc.id, rule=i.rule, severity=i.severity,
                               message=i.message, field=i.field))

    if not doc.entry_edited:
        replace_entries(db, doc, analysis.entries)
    _upsert_partner(db, doc, analysis.data, ctx)


def replace_entries(db: Session, doc: Document, drafts) -> None:
    db.execute(delete(JournalEntry).where(JournalEntry.document_id == doc.id))
    for d in drafts:
        entry = JournalEntry(office_id=doc.office_id, client_id=doc.client_id, document_id=doc.id,
                             journal=d.journal, entry_date=d.entry_date, reference=d.reference, label=d.label[:300],
                             source_line=d.source_line)
        for pos, ln in enumerate(d.lines):
            entry.lines.append(EntryLine(office_id=doc.office_id, position=pos, account=ln.account,
                                         label=ln.label[:300], debit=ln.debit, credit=ln.credit))
        db.add(entry)


def learn_from_approval(db: Session, doc: Document) -> None:
    """Remember the expense/revenue account the accountant approved for this partner."""
    if doc.doc_type not in ("invoice", "credit_note") or not doc.partner_tax_id:
        return
    entry = db.scalar(select(JournalEntry).where(JournalEntry.document_id == doc.id))
    if entry is None or not entry.lines:
        return
    # Entry templates put the expense account first (ACH) and the revenue account second (VTE)
    main = entry.lines[0] if entry.journal == "ACH" or len(entry.lines) < 2 else entry.lines[1]
    rule = db.scalar(select(AccountRule).where(AccountRule.client_id == doc.client_id,
                                               AccountRule.partner_tax_id == doc.partner_tax_id,
                                               AccountRule.doc_type == doc.doc_type))
    if rule is None:
        db.add(AccountRule(office_id=doc.office_id, client_id=doc.client_id, partner_tax_id=doc.partner_tax_id,
                           doc_type=doc.doc_type, account=main.account, times_used=1))
    else:
        rule.account = main.account
        rule.times_used += 1
