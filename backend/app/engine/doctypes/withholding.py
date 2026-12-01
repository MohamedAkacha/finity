from datetime import date
from decimal import Decimal

from pydantic import Field

from app.engine.common import (
    EntryContext,
    EntryDraft,
    EntryLineDraft,
    Issue,
    is_valid_tax_id,
    money_eq,
    require_fields,
    same_taxpayer,
    tax_id_core,
    to_date,
    to_decimal,
)
from app.engine.doctypes.base import DocType, SchemaBase


class WithholdingSchema(SchemaBase):
    certificate_number: str | None = None
    date: str | None = Field(None, description="Date du certificat, YYYY-MM-DD")
    payer_name: str | None = Field(None, description="Organisme / personne qui a effectué la retenue")
    payer_tax_id: str | None = None
    beneficiary_name: str | None = Field(None, description="Bénéficiaire du paiement, qui a subi la retenue")
    beneficiary_tax_id: str | None = None
    gross_amount: str | None = Field(None, description="Montant brut payé (avant retenue), TTC")
    rate: float | None = Field(None, description="Taux de retenue en %")
    withheld_amount: str | None = Field(None, description="Montant retenu")
    net_amount: str | None = Field(None, description="Montant net servi")
    related_invoices: list[str] = Field(default_factory=list, description="Numéros de factures mentionnés")


class Withholding(DocType):
    code = "withholding"
    label = "Certificat de retenue à la source"
    schema = WithholdingSchema
    critical_fields = ["date", "payer_tax_id", "beneficiary_tax_id", "gross_amount", "withheld_amount"]
    hint = "Certificat de retenue à la source / شهادة في الخصم من المورد."
    prompt = (
        "Extrais les données de ce certificat de retenue à la source tunisien. "
        "Le payeur est celui qui a retenu l'impôt, le bénéficiaire est celui qui a reçu le paiement. "
        "N'invente aucune valeur."
    )

    @classmethod
    def direction(cls, data: dict, ctx: EntryContext) -> str:
        # received = our client was paid and suffered the withholding
        if same_taxpayer(data.get("beneficiary_tax_id"), ctx.client_tax_id):
            return "received"
        if same_taxpayer(data.get("payer_tax_id"), ctx.client_tax_id):
            return "issued"
        return "unknown"

    @classmethod
    def partner_tax_id(cls, data: dict, ctx: EntryContext) -> str | None:
        key = "payer_tax_id" if cls.direction(data, ctx) != "issued" else "beneficiary_tax_id"
        return tax_id_core(data.get(key))

    @classmethod
    def duplicate_key(cls, data: dict, ctx: EntryContext) -> str | None:
        partner = cls.partner_tax_id(data, ctx)
        if not partner:
            return None
        ident = data.get("certificate_number") or f"{data.get('date')}:{data.get('withheld_amount')}"
        return f"{cls.code}:{partner}:{ident}"

    @classmethod
    def validate(cls, data: dict, tax: dict, ctx: EntryContext) -> list[Issue]:
        issues = require_fields(data, ["date", "payer_tax_id", "beneficiary_tax_id", "gross_amount", "withheld_amount"])
        if data.get("date") and to_date(data["date"]) is None:
            issues.append(Issue("date_format", "error", "Date illisible", "date"))
        for f in ("payer_tax_id", "beneficiary_tax_id"):
            if data.get(f) and not is_valid_tax_id(data[f]):
                issues.append(Issue("tax_id_format", "warning", "Format du matricule fiscal inhabituel", f))
        if cls.direction(data, ctx) == "unknown":
            issues.append(Issue("direction", "warning",
                                "Le client n'est ni payeur ni bénéficiaire : bénéficiaire supposé"))

        gross, withheld = to_decimal(data.get("gross_amount")), to_decimal(data.get("withheld_amount"))
        net, rate = to_decimal(data.get("net_amount")), data.get("rate")
        if gross is not None and withheld is not None and rate:
            expected = (gross * Decimal(str(rate)) / 100).quantize(Decimal("0.001"))
            if not money_eq(expected, withheld, Decimal("0.02")):
                issues.append(Issue("withholding_amount", "error",
                                    f"{gross} × {rate}% = {expected}, le certificat indique {withheld}",
                                    "withheld_amount"))
        if gross is not None and withheld is not None and net is not None and not money_eq(gross - withheld, net):
            issues.append(Issue("net_amount", "error", f"Brut − retenue = {gross - withheld}, net indiqué {net}",
                                "net_amount"))
        known = {float(r) for r in tax.get("withholding_rates", {}).get("rates", [])}
        if rate and known and float(rate) not in known:
            issues.append(Issue("withholding_rate", "warning", f"Taux de retenue inhabituel : {rate}%", "rate"))
        return issues

    @classmethod
    def build_entries(cls, data: dict, ctx: EntryContext) -> list[EntryDraft]:
        withheld = to_decimal(data.get("withheld_amount")) or Decimal("0")
        entry_date = to_date(data.get("date")) or date.today()
        ref = data.get("certificate_number")
        if cls.direction(data, ctx) == "issued":
            label = f"Retenue à la source {data.get('beneficiary_name') or ''}".strip()
            lines = [
                EntryLineDraft(ctx.acc("supplier"), label, debit=withheld),
                EntryLineDraft(ctx.acc("withholding_payable"), label, credit=withheld),
            ]
        else:
            label = f"Retenue à la source subie {data.get('payer_name') or ''}".strip()
            lines = [
                EntryLineDraft(ctx.acc("withholding_receivable"), label, debit=withheld),
                EntryLineDraft(ctx.acc("customer"), label, credit=withheld),
            ]
        return [EntryDraft(journal="OD", entry_date=entry_date, reference=ref, label=label, lines=lines)]
