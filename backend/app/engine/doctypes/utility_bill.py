"""Utility bills: STEG (electricity/gas), SONEDE (water), Tunisie Telecom, Ooredoo, Orange…"""
import re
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
    tax_id_core,
    to_date,
    to_decimal,
)
from app.engine.doctypes.base import DocType, SchemaBase

ZERO = Decimal("0")

# provider keyword -> (category, display name)
PROVIDERS = [
    (r"\bsteg\b|soci[ée]t[ée] tunisienne de l.?[ée]lectricit[ée]|الشركة التونسية للكهرباء", "energy", "STEG"),
    (r"\bsonede\b|exploitation et de distribution des eaux|الشركة الوطنية لاستغلال وتوزيع المياه", "water", "SONEDE"),
    (r"tunisie\s*t[ée]l[ée]com|\btt\b|اتصالات تونس", "telecom", "Tunisie Telecom"),
    (r"ooredoo|tunisiana", "telecom", "Ooredoo"),
    (r"\borange\b", "telecom", "Orange"),
]
CATEGORY_ACCOUNT = {"energy": "utility_energy", "water": "utility_water", "telecom": "utility_telecom"}


def detect_provider(name: str | None) -> tuple[str, str] | None:
    """('energy'|'water'|'telecom', canonical name) from the provider name printed on the bill."""
    if not name:
        return None
    for rx, category, canonical in PROVIDERS:
        if re.search(rx, name, re.I):
            return category, canonical
    return None


class UtilityBillSchema(SchemaBase):
    provider_name: str | None = Field(None, description="STEG, SONEDE, Tunisie Telecom, Ooredoo, Orange…")
    provider_tax_id: str | None = Field(None, description="Matricule fiscal du fournisseur s'il est imprimé")
    number: str | None = Field(None, description="Numéro de facture")
    customer_reference: str | None = Field(None, description="Référence client / n° de contrat / n° de ligne")
    date: str | None = Field(None, description="Date de la facture YYYY-MM-DD")
    due_date: str | None = Field(None, description="Date limite de paiement YYYY-MM-DD")
    period_start: str | None = Field(None, description="Début de la période facturée")
    period_end: str | None = Field(None, description="Fin de la période facturée")
    total_ht: str | None = Field(None, description="Total hors TVA imprimé (« Total hors TVA », « Montant HT ») : "
                                 "consommation, abonnements, redevances et contributions compris")
    total_vat: str | None = Field(None, description="Total TVA")
    other_taxes: str | None = Field(None, description="Seulement les taxes imprimées EN DEHORS du total hors TVA "
                                    "(vide si la facture n'en a pas)")
    stamp_duty: str | None = Field(None, description="Droit de timbre")
    total_ttc: str | None = Field(None, description="Montant total à payer")


class UtilityBill(DocType):
    code = "utility_bill"
    label = "Facture STEG / SONEDE / Télécom"
    schema = UtilityBillSchema
    critical_fields = ["provider_name", "date", "total_vat", "total_ttc"]
    hint = "Facture d'électricité/gaz (STEG), d'eau (SONEDE) ou de téléphone/internet (Tunisie Telecom, Ooredoo, Orange)."
    prompt = (
        "Extrais les données de cette facture de service tunisienne (STEG, SONEDE, Tunisie Telecom, Ooredoo, Orange). "
        "total_ht = le total hors TVA imprimé sur la facture (ligne « Total hors TVA », « Montant HT », « Total HT ») : "
        "il comprend la consommation, les abonnements, les redevances et les contributions ; n'en retire rien. "
        "other_taxes = uniquement les taxes ajoutées après ce total hors TVA et sans TVA ; vide sinon. "
        "Montants en dinars avec 3 décimales. N'invente aucune valeur."
    )

    @classmethod
    def partner_tax_id(cls, data: dict, ctx: EntryContext) -> str | None:
        return tax_id_core(data.get("provider_tax_id"))

    @classmethod
    def fix_with_words(cls, data: dict, words: list) -> dict:
        """Frequent mistake: the consumption alone read as HT and the fees (redevances) as « other taxes », while
        the bill prints a « Total hors TVA » that includes both. If HT + other taxes is that printed total, use it."""
        from app.engine.quality import has_label, locate_value

        ht, other = to_decimal(data.get("total_ht")), to_decimal(data.get("other_taxes"))
        if ht is None or not other or not words:
            return data
        found = locate_value(str(ht + other), words, field="total_ht")
        if found and has_label(found, words, r"hors\s*t\.?v\.?a|\bht\b|montant\s*ht|دون\s*أداء"):
            return {**data, "total_ht": str(ht + other), "other_taxes": None}
        return data

    @classmethod
    def duplicate_key(cls, data: dict, ctx: EntryContext) -> str | None:
        provider = detect_provider(data.get("provider_name"))
        name = provider[1] if provider else (data.get("provider_name") or "").strip().upper()
        ident = data.get("number") or f"{data.get('customer_reference')}:{data.get('period_end') or data.get('date')}"
        return f"{cls.code}:{name}:{ident}" if name and ident and ident != "None:None" else None

    @classmethod
    def validate(cls, data: dict, tax: dict, ctx: EntryContext) -> list[Issue]:
        issues = require_fields(data, ["provider_name", "date", "total_ttc"])
        d = to_date(data.get("date"))
        if data.get("date") and d is None:
            issues.append(Issue("date_format", "error", "Date illisible", "date"))
        if data.get("provider_name") and not detect_provider(data["provider_name"]):
            issues.append(Issue("provider_unknown", "warning",
                                "Fournisseur non reconnu : compte de charge par défaut utilisé", "provider_name"))
        if data.get("provider_tax_id") and not is_valid_tax_id(data["provider_tax_id"]):
            issues.append(Issue("tax_id_format", "warning", "Format du matricule fiscal inhabituel", "provider_tax_id"))
        ht, vat, ttc = (to_decimal(data.get(k)) for k in ("total_ht", "total_vat", "total_ttc"))
        other = to_decimal(data.get("other_taxes")) or ZERO
        stamp = to_decimal(data.get("stamp_duty")) or ZERO
        if ht is not None and vat is not None and ttc is not None:
            expected = ht + vat + other + stamp
            if not money_eq(expected, ttc):
                issues.append(Issue("ttc", "error",
                                    f"HT {ht} + TVA {vat} + taxes {other} + timbre {stamp} = {expected}, "
                                    f"la facture indique {ttc}", "total_ttc"))
        if vat is not None and ttc is not None and vat > ttc:
            issues.append(Issue("vat_gt_total", "error", "La TVA dépasse le total", "total_vat"))
        return issues

    @classmethod
    def build_entries(cls, data: dict, ctx: EntryContext) -> list[EntryDraft]:
        ttc = to_decimal(data.get("total_ttc")) or ZERO
        vat = to_decimal(data.get("total_vat")) or ZERO
        stamp = to_decimal(data.get("stamp_duty")) or ZERO
        provider = detect_provider(data.get("provider_name"))
        name = provider[1] if provider else (data.get("provider_name") or "Fournisseur")
        partner = cls.partner_tax_id(data, ctx)
        expense = ctx.learned_accounts.get(partner or "") or ctx.acc(
            CATEGORY_ACCOUNT[provider[0]] if provider else "purchase_expense")
        label = f"Facture {name} {data.get('number') or data.get('customer_reference') or ''}".strip()
        # everything that is not deductible VAT or stamp is a charge (consumption + other taxes)
        charge = ttc - vat - stamp
        lines = [EntryLineDraft(expense, label, debit=charge)]
        if vat:
            lines.append(EntryLineDraft(ctx.acc("vat_deductible"), f"TVA {label}", debit=vat))
        if stamp:
            lines.append(EntryLineDraft(ctx.acc("stamp_purchase"), f"Timbre {label}", debit=stamp))
        lines.append(EntryLineDraft(ctx.acc("supplier"), label, credit=ttc))
        entry_date = to_date(data.get("date")) or date.today()
        return [EntryDraft("ACH", entry_date, data.get("number"), label, lines)]
