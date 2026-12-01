"""Receipts and till tickets (fuel, restaurant, small purchases), paid cash or by card."""
from datetime import date
from decimal import Decimal

from pydantic import Field

from app.engine.common import (
    EntryContext,
    EntryDraft,
    EntryLineDraft,
    Issue,
    is_valid_tax_id,
    require_fields,
    tax_id_core,
    to_date,
    to_decimal,
)
from app.engine.doctypes.base import DocType, SchemaBase

ZERO = Decimal("0")
CATEGORIES = ["carburant", "restauration", "fournitures", "transport", "hebergement", "autre"]


class ReceiptSchema(SchemaBase):
    merchant_name: str | None = Field(None, description="Nom du commerçant / de la station")
    merchant_tax_id: str | None = Field(None, description="Matricule fiscal du commerçant s'il est imprimé")
    number: str | None = Field(None, description="Numéro du ticket ou du reçu")
    date: str | None = Field(None, description="Date YYYY-MM-DD")
    category: str | None = Field(None, description="carburant, restauration, fournitures, transport, hebergement ou autre")
    payment_method: str | None = Field(None, description="especes, carte, cheque ou inconnu")
    total_vat: str | None = Field(None, description="TVA si elle est indiquée séparément")
    total_ttc: str | None = Field(None, description="Montant total payé")


class Receipt(DocType):
    code = "receipt"
    label = "Reçu / ticket de caisse"
    schema = ReceiptSchema
    critical_fields = ["date", "total_ttc"]
    hint = "Ticket de caisse, reçu, bon de carburant, note de restaurant (petit montant, souvent sans détail client)."
    prompt = (
        "Extrais les données de ce reçu ou ticket de caisse tunisien. Choisis la catégorie la plus proche "
        "parmi : carburant, restauration, fournitures, transport, hebergement, autre. N'invente aucune valeur."
    )

    @classmethod
    def partner_tax_id(cls, data: dict, ctx: EntryContext) -> str | None:
        return tax_id_core(data.get("merchant_tax_id"))

    @classmethod
    def duplicate_key(cls, data: dict, ctx: EntryContext) -> str | None:
        merchant = (data.get("merchant_name") or "").strip().upper()
        if not merchant or not data.get("date") or not data.get("total_ttc"):
            return None
        return f"{cls.code}:{merchant}:{data.get('number') or ''}:{data['date']}:{data['total_ttc']}"

    @classmethod
    def validate(cls, data: dict, tax: dict, ctx: EntryContext) -> list[Issue]:
        issues = require_fields(data, ["date", "total_ttc"])
        if data.get("date") and to_date(data["date"]) is None:
            issues.append(Issue("date_format", "error", "Date illisible", "date"))
        if data.get("category") and data["category"].lower() not in CATEGORIES:
            issues.append(Issue("category", "warning", f"Catégorie inconnue : {data['category']}", "category"))
        vat, ttc = to_decimal(data.get("total_vat")), to_decimal(data.get("total_ttc"))
        if vat and ttc is not None and vat >= ttc:
            issues.append(Issue("vat_gt_total", "error", "La TVA dépasse le total", "total_vat"))
        if vat and not is_valid_tax_id(data.get("merchant_tax_id")):
            issues.append(Issue("vat_without_tax_id", "warning",
                                "TVA indiquée sans matricule fiscal du commerçant : elle ne sera pas déduite",
                                "merchant_tax_id"))
        return issues

    @classmethod
    def build_entries(cls, data: dict, ctx: EntryContext) -> list[EntryDraft]:
        ttc = to_decimal(data.get("total_ttc")) or ZERO
        vat = to_decimal(data.get("total_vat")) or ZERO
        # VAT is only deductible with a supplier tax id on the document
        deductible = vat if vat and is_valid_tax_id(data.get("merchant_tax_id")) else ZERO
        merchant = data.get("merchant_name") or "Commerçant"
        category = (data.get("category") or "autre").lower()
        label = f"{category.capitalize()} {merchant}".strip()
        expense = ctx.learned_accounts.get(cls.partner_tax_id(data, ctx) or "") or ctx.acc("receipt_expense")
        lines = [EntryLineDraft(expense, label, debit=ttc - deductible)]
        if deductible:
            lines.append(EntryLineDraft(ctx.acc("vat_deductible"), f"TVA {label}", debit=deductible))
        paid_by_bank = (data.get("payment_method") or "").lower() in ("carte", "cheque", "virement")
        lines.append(EntryLineDraft(ctx.acc("bank" if paid_by_bank else "cash"), label, credit=ttc))
        entry_date = to_date(data.get("date")) or date.today()
        return [EntryDraft("OD", entry_date, data.get("number"), label, lines)]
