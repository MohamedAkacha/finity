from datetime import date
from decimal import Decimal

from pydantic import Field

from app.engine.common import (
    EntryContext,
    EntryDraft,
    EntryLineDraft,
    Issue,
    money_eq,
    require_fields,
    to_date,
    to_decimal,
)
from app.engine.doctypes.base import DocType, SchemaBase

ZERO = Decimal("0")


class BankLine(SchemaBase):
    date: str | None = Field(None, description="Date d'opération YYYY-MM-DD")
    value_date: str | None = None
    label: str | None = Field(None, description="Libellé de l'opération")
    debit: str | None = Field(None, description="Montant sorti du compte")
    credit: str | None = Field(None, description="Montant entré sur le compte")


class BankStatementSchema(SchemaBase):
    bank_name: str | None = None
    account_number: str | None = Field(None, description="RIB ou numéro de compte")
    period_start: str | None = None
    period_end: str | None = None
    opening_balance: str | None = Field(None, description="Solde initial / ancien solde (négatif si débiteur)")
    closing_balance: str | None = Field(None, description="Solde final / nouveau solde (négatif si débiteur)")
    lines: list[BankLine] = Field(default_factory=list)


class BankStatement(DocType):
    code = "bank_statement"
    label = "Extrait bancaire"
    schema = BankStatementSchema
    critical_fields = ["opening_balance", "closing_balance"]
    hint = "Relevé / extrait de compte bancaire avec une liste d'opérations."
    prompt = (
        "Extrais toutes les opérations de cet extrait bancaire tunisien, dans l'ordre, sans en sauter aucune. "
        "Débit = argent sorti, crédit = argent entré. Relève le solde initial et le solde final. "
        "N'invente aucune valeur."
    )

    @classmethod
    def duplicate_key(cls, data: dict, ctx: EntryContext) -> str | None:
        acc, start, end = data.get("account_number"), data.get("period_start"), data.get("period_end")
        return f"{cls.code}:{acc}:{start}:{end}" if acc and start and end else None

    @classmethod
    def validate(cls, data: dict, tax: dict, ctx: EntryContext) -> list[Issue]:
        issues = require_fields(data, ["opening_balance", "closing_balance", "lines"])
        opening, closing = to_decimal(data.get("opening_balance")), to_decimal(data.get("closing_balance"))
        total_debit, total_credit = ZERO, ZERO
        previous: date | None = None
        for i, ln in enumerate(data.get("lines") or []):
            d = to_date(ln.get("date"))
            debit, credit = to_decimal(ln.get("debit")) or ZERO, to_decimal(ln.get("credit")) or ZERO
            if d is None:
                issues.append(Issue("line_date", "error", f"Ligne {i + 1} : date illisible", f"lines.{i}.date"))
            elif previous and d < previous:
                issues.append(Issue("line_order", "warning", f"Ligne {i + 1} : date antérieure à la précédente",
                                    f"lines.{i}.date"))
            previous = d or previous
            if debit and credit:
                issues.append(Issue("line_both", "error", f"Ligne {i + 1} : débit et crédit à la fois", f"lines.{i}"))
            if not debit and not credit:
                issues.append(Issue("line_empty", "error", f"Ligne {i + 1} : aucun montant", f"lines.{i}"))
            total_debit += debit
            total_credit += credit
        if opening is not None and closing is not None:
            expected = opening + total_credit - total_debit
            if not money_eq(expected, closing):
                issues.append(Issue(
                    "balance", "error",
                    f"Solde initial {opening} + crédits {total_credit} − débits {total_debit} = {expected}, "
                    f"solde final indiqué {closing}. Une ligne manque ou est mal lue.",
                    "closing_balance",
                ))
        return issues

    @classmethod
    def build_entries(cls, data: dict, ctx: EntryContext) -> list[EntryDraft]:
        """One entry per operation: bank vs suspense account (471) until bank reconciliation (V3)."""
        entries = []
        for idx, ln in enumerate(data.get("lines") or []):
            debit, credit = to_decimal(ln.get("debit")) or ZERO, to_decimal(ln.get("credit")) or ZERO
            label = (ln.get("label") or "Opération bancaire")[:300]
            d = to_date(ln.get("date")) or date.today()
            if credit:
                lines = [EntryLineDraft(ctx.acc("bank"), label, debit=credit),
                         EntryLineDraft(ctx.acc("suspense"), label, credit=credit)]
            else:
                lines = [EntryLineDraft(ctx.acc("suspense"), label, debit=debit),
                         EntryLineDraft(ctx.acc("bank"), label, credit=debit)]
            entries.append(EntryDraft(journal="BQ", entry_date=d, reference=None, label=label, lines=lines,
                                      source_line=idx))
        return entries
