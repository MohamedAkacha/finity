import enum
import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

Money = Numeric(14, 3)  # Tunisian dinar: 3 decimals (millimes)


def pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def office_fk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("offices.id", ondelete="CASCADE"), index=True)


def created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


class Role(enum.StrEnum):
    admin = "admin"
    accountant = "accountant"
    staff = "staff"


class DocStatus(enum.StrEnum):
    uploaded = "uploaded"
    processing = "processing"
    to_review = "to_review"
    approved = "approved"
    exported = "exported"
    rejected = "rejected"
    failed = "failed"


class Office(Base):
    __tablename__ = "offices"
    id: Mapped[uuid.UUID] = pk()
    name: Mapped[str] = mapped_column(String(200))
    tax_id: Mapped[str | None] = mapped_column(String(40))
    accounting_software: Mapped[str | None] = mapped_column(String(80))
    # Office-level settings: default accounts, export columns, pricing overrides
    settings: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = created()


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = office_fk()
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    totp_secret: Mapped[str | None] = mapped_column(String(300))  # encrypted (app.crypto.seal_secret)
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    totp_last_step: Mapped[int | None] = mapped_column(BigInteger)  # refuses replaying the same code
    created_at: Mapped[datetime] = created()


class Client(Base):
    __tablename__ = "clients"
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = office_fk()
    name: Mapped[str] = mapped_column(String(200))
    tax_id: Mapped[str | None] = mapped_column(String(40))
    tax_regime: Mapped[str | None] = mapped_column(String(60))
    activity: Mapped[str | None] = mapped_column(String(200))
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    contact_email: Mapped[str | None] = mapped_column(String(200))
    contact_phone: Mapped[str | None] = mapped_column(String(40))
    expected_docs: Mapped[list | None] = mapped_column(JSONB)  # monthly checklist codes (engine.workflow.CHECKLIST)
    inbox_code: Mapped[str | None] = mapped_column(String(40))  # factures+<code>@cabinet.tn (engine.mail)
    legal_form: Mapped[str | None] = mapped_column(String(2))  # pm | pp (engine.tax.legal_form guesses it)
    teledeclaration: Mapped[bool] = mapped_column(Boolean, default=False)  # files online -> earlier deadline
    owner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))  # accountant in charge of the file
    monthly_fee: Mapped[Decimal | None] = mapped_column(Money)  # fees excl. VAT (admin only)
    ai_mode: Mapped[str | None] = mapped_column(String(10))  # auto | precise | maximum (None = office default)
    created_at: Mapped[datetime] = created()


class Account(Base):
    """One line of a client's chart of accounts."""

    __tablename__ = "accounts"
    __table_args__ = (UniqueConstraint("client_id", "number"),)
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = office_fk()
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    number: Mapped[str] = mapped_column(String(20))
    label: Mapped[str] = mapped_column(String(200))


class Partner(Base):
    """Supplier or customer of a client, learned from documents."""

    __tablename__ = "partners"
    __table_args__ = (UniqueConstraint("client_id", "tax_id", "kind"),)
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = office_fk()
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # supplier | customer
    name: Mapped[str] = mapped_column(String(200))
    tax_id: Mapped[str] = mapped_column(String(40))
    default_account: Mapped[str | None] = mapped_column(String(20))


class AccountRule(Base):
    """Learned from accountant corrections: partner + doc type -> expense/revenue account."""

    __tablename__ = "account_rules"
    __table_args__ = (UniqueConstraint("client_id", "partner_tax_id", "doc_type"),)
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = office_fk()
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    partner_tax_id: Mapped[str] = mapped_column(String(40))
    doc_type: Mapped[str] = mapped_column(String(40))
    account: Mapped[str] = mapped_column(String(20))
    times_used: Mapped[int] = mapped_column(Integer, default=0)


class Batch(Base):
    __tablename__ = "batches"
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = office_fk()
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), index=True)
    period: Mapped[str | None] = mapped_column(String(7))  # YYYY-MM
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = created()


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = office_fk()
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), index=True)
    batch_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("batches.id"), index=True)
    filename: Mapped[str] = mapped_column(String(300))
    mime: Mapped[str] = mapped_column(String(100))
    storage_key: Mapped[str] = mapped_column(String(400))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    pages: Mapped[int] = mapped_column(Integer, default=1)
    source: Mapped[str | None] = mapped_column(String(20))  # teif | tabular | digital_pdf | ocr
    doc_type: Mapped[str | None] = mapped_column(String(40), index=True)
    status: Mapped[str] = mapped_column(String(20), default=DocStatus.uploaded.value, index=True)
    confidence: Mapped[float | None] = mapped_column()
    duplicate_of: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    dup_key: Mapped[str | None] = mapped_column(String(200), index=True)
    partner_tax_id: Mapped[str | None] = mapped_column(String(40))
    entry_edited: Mapped[bool] = mapped_column(Boolean, default=False)  # entries must not be regenerated
    entry_manual: Mapped[bool] = mapped_column(Boolean, default=False)  # edited by hand in the review page
    task_id: Mapped[str | None] = mapped_column(String(64))  # the only processing task allowed to run
    processing_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ai_mode: Mapped[str | None] = mapped_column(String(10))  # asked for this document (None = client/office)
    credits_reserved: Mapped[int] = mapped_column(Integer, default=0)
    credits_used: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created()

    extraction: Mapped["Extraction | None"] = relationship(back_populates="document", uselist=False)


class Extraction(Base):
    """Extracted data. `fields` = {name: {value, confidence, page, bbox, corrected}};
    `lines` = invoice lines or bank statement lines."""

    __tablename__ = "extractions"
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = office_fk()
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), unique=True)
    schema_version: Mapped[str] = mapped_column(String(20))
    model: Mapped[str | None] = mapped_column(String(80))
    fields: Mapped[dict] = mapped_column(JSONB, default=dict)
    lines: Mapped[list] = mapped_column(JSONB, default=list)
    raw: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = created()

    document: Mapped[Document] = relationship(back_populates="extraction")


class ValidationIssue(Base):
    __tablename__ = "validation_issues"
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = office_fk()
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    rule: Mapped[str] = mapped_column(String(60))
    severity: Mapped[str] = mapped_column(String(10))  # error | warning
    message: Mapped[str] = mapped_column(Text)
    field: Mapped[str | None] = mapped_column(String(60))
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)


class JournalEntry(Base):
    __tablename__ = "journal_entries"
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = office_fk()
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), index=True)
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    journal: Mapped[str] = mapped_column(String(10))  # ACH, VTE, BQ, OD
    entry_date: Mapped[date] = mapped_column(Date)
    reference: Mapped[str | None] = mapped_column(String(100))
    label: Mapped[str] = mapped_column(String(300))
    source_line: Mapped[int | None] = mapped_column(Integer)  # bank statement operation index
    lines: Mapped[list["EntryLine"]] = relationship(
        back_populates="entry", cascade="all, delete-orphan", order_by="EntryLine.position"
    )


class EntryLine(Base):
    __tablename__ = "entry_lines"
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = office_fk()
    entry_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("journal_entries.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    account: Mapped[str] = mapped_column(String(20))
    label: Mapped[str] = mapped_column(String(300))
    debit: Mapped[Decimal] = mapped_column(Money, default=0)
    credit: Mapped[Decimal] = mapped_column(Money, default=0)
    entry: Mapped[JournalEntry] = relationship(back_populates="lines")


class BankMatch(Base):
    """A bank statement operation reconciled with a document (invoice, bill…)."""

    __tablename__ = "bank_matches"
    __table_args__ = (UniqueConstraint("bank_document_id", "line_index"),)
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = office_fk()
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), index=True)
    bank_document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    line_index: Mapped[int] = mapped_column(Integer)
    target_document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    amount: Mapped[Decimal] = mapped_column(Money)
    score: Mapped[int] = mapped_column(Integer, default=0)
    auto: Mapped[bool] = mapped_column(Boolean, default=False)
    confirmed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = created()


class Export(Base):
    __tablename__ = "exports"
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = office_fk()
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), index=True)
    period_from: Mapped[date] = mapped_column(Date)
    period_to: Mapped[date] = mapped_column(Date)
    fmt: Mapped[str] = mapped_column(String(10))  # csv | xlsx
    storage_key: Mapped[str] = mapped_column(String(400))
    entries_count: Mapped[int] = mapped_column(Integer)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = created()


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = office_fk()
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued|running|done|failed|dead
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TaxFiling(Base):
    """Follow-up of one tax obligation of one client (prepared / filed), with the figures kept."""

    __tablename__ = "tax_filings"
    __table_args__ = (UniqueConstraint("client_id", "code", "period"),)
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = office_fk()
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), index=True)
    code: Mapped[str] = mapped_column(String(30))  # engine.tax.OBLIGATIONS
    period: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20), default="todo")  # todo | prepared | filed
    credit_reported: Mapped[Decimal] = mapped_column(Money, default=0)
    figures: Mapped[dict] = mapped_column(JSONB, default=dict)
    note: Mapped[str | None] = mapped_column(Text)
    filed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


class FeeInvoice(Base):
    """Invoice of the office's fees to one client (engine.office)."""

    __tablename__ = "fee_invoices"
    __table_args__ = (UniqueConstraint("office_id", "number"),)
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = office_fk()
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), index=True)
    number: Mapped[str] = mapped_column(String(30))
    period: Mapped[str | None] = mapped_column(String(7))  # YYYY-MM of the monthly fee
    issue_date: Mapped[date] = mapped_column(Date)
    due_date: Mapped[date] = mapped_column(Date)
    lines: Mapped[list] = mapped_column(JSONB, default=list)  # [{label, amount}]
    amount_ht: Mapped[Decimal] = mapped_column(Money)
    vat_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    vat: Mapped[Decimal] = mapped_column(Money)
    stamp: Mapped[Decimal] = mapped_column(Money)
    total: Mapped[Decimal] = mapped_column(Money)
    cancelled: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = created()


class FeePayment(Base):
    __tablename__ = "fee_payments"
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = office_fk()
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fee_invoices.id", ondelete="CASCADE"), index=True)
    paid_on: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Money, default=0)
    withheld: Mapped[Decimal] = mapped_column(Money, default=0)  # retenue à la source kept by the client
    method: Mapped[str] = mapped_column(String(20))  # cash | cheque | transfer | other
    reference: Mapped[str | None] = mapped_column(String(100))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = created()


class Task(Base):
    """Work of the office team: typed by hand, or created by FINITY (deadline, review, missing documents)."""

    __tablename__ = "tasks"
    __table_args__ = (UniqueConstraint("office_id", "auto_key"),)
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = office_fk()
    client_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clients.id"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    note: Mapped[str | None] = mapped_column(Text)
    due_date: Mapped[date | None] = mapped_column(Date)
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(10), default="todo")  # todo | doing | done
    kind: Mapped[str] = mapped_column(String(20), default="manual")  # manual | deadline | review | missing
    auto_key: Mapped[str | None] = mapped_column(String(160))
    link: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = created()
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InboundMessage(Base):
    """An e-mail received in the office mailbox (documents sent by a client)."""

    __tablename__ = "inbound_messages"
    __table_args__ = (UniqueConstraint("office_id", "message_id"),)
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = office_fk()
    message_id: Mapped[str] = mapped_column(String(300))
    sender: Mapped[str] = mapped_column(String(200))
    subject: Mapped[str] = mapped_column(String(300))
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    client_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clients.id"), index=True)
    batch_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("batches.id"))
    status: Mapped[str] = mapped_column(String(20), index=True)  # imported | unassigned | no_attachment | ignored
    attachments: Mapped[list] = mapped_column(JSONB, default=list)  # [{name, key, size}]
    created_at: Mapped[datetime] = created()


class LlmCall(Base):
    __tablename__ = "llm_calls"
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = office_fk()
    document_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    provider: Mapped[str] = mapped_column(String(30))
    model: Mapped[str] = mapped_column(String(80))
    purpose: Mapped[str] = mapped_column(String(30))  # classify | extract
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = created()


class CreditLedger(Base):
    """Append-only. Balance = SUM(amount)."""

    __tablename__ = "credit_ledger"
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = office_fk()
    kind: Mapped[str] = mapped_column(String(20))  # grant | purchase | reserve | release | consume | adjust | expire
    amount: Mapped[int] = mapped_column(Integer)
    bucket: Mapped[str | None] = mapped_column(String(10))  # plan (subscription) | pack | other — credits added
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reference: Mapped[str | None] = mapped_column(String(120))
    note: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = created()


class Subscription(Base):
    """The office's FINITY subscription (engine.credits.PLANS). Written by the platform operator (CLI)."""

    __tablename__ = "subscriptions"
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("offices.id"), unique=True, index=True)
    plan: Mapped[str] = mapped_column(String(20))
    billing: Mapped[str] = mapped_column(String(10))  # monthly | annual
    started_on: Mapped[date] = mapped_column(Date)  # anchor of the monthly credit periods
    paid_until: Mapped[date] = mapped_column(Date)  # last day covered by a payment
    monthly_credits: Mapped[int] = mapped_column(Integer)
    max_clients: Mapped[int | None] = mapped_column(Integer)
    max_users: Mapped[int | None] = mapped_column(Integer)
    discount_percent: Mapped[int | None] = mapped_column(Integer)  # launch offer
    discount_until: Mapped[date | None] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(String(300))
    updated_at: Mapped[datetime] = created()


class AuditLog(Base):
    """Append-only."""

    __tablename__ = "audit_log"
    id: Mapped[uuid.UUID] = pk()
    office_id: Mapped[uuid.UUID] = office_fk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    action: Mapped[str] = mapped_column(String(60), index=True)
    object_type: Mapped[str] = mapped_column(String(40))
    object_id: Mapped[str | None] = mapped_column(String(60))
    before: Mapped[dict | None] = mapped_column(JSONB)
    after: Mapped[dict | None] = mapped_column(JSONB)
    ip: Mapped[str | None] = mapped_column(String(60))
    created_at: Mapped[datetime] = created()


class TaxSetting(Base):
    """Global, dated tax parameters (not tenant-scoped)."""

    __tablename__ = "tax_settings"
    id: Mapped[uuid.UUID] = pk()
    key: Mapped[str] = mapped_column(String(40), index=True)
    value: Mapped[dict] = mapped_column(JSONB)
    valid_from: Mapped[date] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(String(300))


TENANT_TABLES = [
    "users", "clients", "accounts", "partners", "account_rules", "batches", "documents",
    "extractions", "validation_issues", "journal_entries", "entry_lines", "exports", "jobs", "bank_matches",
    "llm_calls", "credit_ledger", "audit_log", "inbound_messages", "tax_filings",
    "fee_invoices", "fee_payments", "tasks", "subscriptions",
]
APPEND_ONLY_TABLES = ["credit_ledger", "audit_log"]
