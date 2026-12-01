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

ZERO = Decimal("0")


class VatLine(SchemaBase):
    rate: float | None = Field(None, description="Taux de TVA en %, ex. 19")
    base: str | None = Field(None, description="Base imposable de ce taux")
    amount: str | None = Field(None, description="Montant de TVA de ce taux")


class InvoiceLine(SchemaBase):
    description: str | None = None
    quantity: str | None = None
    unit_price: str | None = None
    total_ht: str | None = None
    vat_rate: float | None = None


class InvoiceSchema(SchemaBase):
    number: str | None = Field(None, description="Numéro de la facture")
    date: str | None = Field(None, description="Date de la facture au format YYYY-MM-DD")
    seller_name: str | None = None
    seller_tax_id: str | None = Field(None, description="Matricule fiscal du vendeur")
    buyer_name: str | None = None
    buyer_tax_id: str | None = Field(None, description="Matricule fiscal de l'acheteur")
    currency: str | None = Field("TND", description="Code devise ISO")
    total_ht: str | None = Field(None, description="Total hors taxes, après remises")
    discount: str | None = Field(None, description="Remise globale si affichée séparément")
    fodec: str | None = Field(None, description="Montant FODEC si présent")
    vat_breakdown: list[VatLine] = Field(default_factory=list, description="Une ligne par taux de TVA")
    total_vat: str | None = Field(None, description="Total TVA")
    stamp_duty: str | None = Field(None, description="Droit de timbre")
    total_ttc: str | None = Field(None, description="Net à payer TTC")
    lines: list[InvoiceLine] = Field(default_factory=list)


class Invoice(DocType):
    code = "invoice"
    label = "Facture"
    schema = InvoiceSchema
    critical_fields = ["number", "date", "seller_tax_id", "total_ht", "total_vat", "total_ttc"]
    hint = "Facture d'achat ou de vente (pas un avoir, pas un bon de livraison)."
    prompt = (
        "Extrais les données de cette facture tunisienne. Les montants sont en dinars avec 3 décimales. "
        "Sépare la TVA par taux (19, 13, 7...). Le FODEC et le droit de timbre sont des champs distincts. "
        "N'invente aucune valeur : laisse le champ vide s'il n'apparaît pas sur le document."
    )
    journal_purchase = "ACH"
    journal_sale = "VTE"
    sign = 1  # avoirs reverse the entry

    # ---------- direction ----------
    @classmethod
    def direction(cls, data: dict, ctx: EntryContext) -> str:
        if same_taxpayer(data.get("buyer_tax_id"), ctx.client_tax_id):
            return "purchase"
        if same_taxpayer(data.get("seller_tax_id"), ctx.client_tax_id):
            return "sale"
        return "unknown"

    @classmethod
    def partner_tax_id(cls, data: dict, ctx: EntryContext) -> str | None:
        side = "seller_tax_id" if cls.direction(data, ctx) != "sale" else "buyer_tax_id"
        return tax_id_core(data.get(side))

    @classmethod
    def duplicate_key(cls, data: dict, ctx: EntryContext) -> str | None:
        partner, number = cls.partner_tax_id(data, ctx), (data.get("number") or "").strip().upper()
        return f"{cls.code}:{partner}:{number}" if partner and number else None

    # ---------- validation ----------
    @classmethod
    def validate(cls, data: dict, tax: dict, ctx: EntryContext) -> list[Issue]:
        issues = require_fields(data, ["number", "date", "total_ttc"])

        d = to_date(data.get("date"))
        if data.get("date") and d is None:
            issues.append(Issue("date_format", "error", "Date illisible", "date"))
        elif d and d > date.today():
            issues.append(Issue("date_future", "warning", "Date dans le futur", "date"))

        for f in ("seller_tax_id", "buyer_tax_id"):
            if data.get(f) and not is_valid_tax_id(data[f]):
                issues.append(Issue("tax_id_format", "warning", "Format du matricule fiscal inhabituel", f))

        if cls.direction(data, ctx) == "unknown":
            issues.append(Issue(
                "direction", "warning",
                "Le matricule du client n'apparaît ni comme vendeur ni comme acheteur : achat supposé",
            ))

        ht, tva, ttc = (to_decimal(data.get(k)) for k in ("total_ht", "total_vat", "total_ttc"))
        fodec = to_decimal(data.get("fodec")) or ZERO
        stamp = to_decimal(data.get("stamp_duty")) or ZERO
        allowed = {float(r) for r in tax.get("vat_rates", {}).get("rates", [19, 13, 7])}

        vat_sum_base, vat_sum_amount = ZERO, ZERO
        for i, v in enumerate(data.get("vat_breakdown") or []):
            rate, base, amount = v.get("rate"), to_decimal(v.get("base")), to_decimal(v.get("amount"))
            if rate is not None and float(rate) not in allowed and float(rate) != 0:
                issues.append(Issue("vat_rate", "warning", f"Taux de TVA inhabituel : {rate}%", f"vat_breakdown.{i}"))
            if rate is not None and base is not None and amount is not None:
                expected = (base * Decimal(str(rate)) / 100).quantize(Decimal("0.001"))
                if not money_eq(expected, amount, Decimal("0.02")):
                    issues.append(Issue(
                        "vat_line", "error",
                        f"TVA {rate}% : {base} × {rate}% = {expected}, la facture indique {amount}",
                        f"vat_breakdown.{i}",
                    ))
            vat_sum_base += base or ZERO
            vat_sum_amount += amount or ZERO

        if data.get("vat_breakdown"):
            if tva is not None and not money_eq(vat_sum_amount, tva):
                issues.append(Issue("vat_total", "error",
                                    f"Somme des TVA par taux ({vat_sum_amount}) ≠ total TVA ({tva})", "total_vat"))
            # In Tunisia the VAT base usually includes FODEC
            if ht is not None and not (money_eq(vat_sum_base, ht) or money_eq(vat_sum_base, ht + fodec)):
                issues.append(Issue("vat_base", "warning",
                                    f"Bases TVA ({vat_sum_base}) ≠ total HT ({ht})", "total_ht"))

        if ht is not None and tva is not None and ttc is not None:
            expected_ttc = ht + fodec + tva + stamp
            if not money_eq(expected_ttc, ttc):
                issues.append(Issue(
                    "ttc", "error",
                    f"HT {ht} + FODEC {fodec} + TVA {tva} + timbre {stamp} = {expected_ttc}, "
                    f"la facture indique {ttc}",
                    "total_ttc",
                ))
        return issues

    # ---------- entries ----------
    @classmethod
    def build_entries(cls, data: dict, ctx: EntryContext) -> list[EntryDraft]:
        ht = to_decimal(data.get("total_ht")) or ZERO
        tva = to_decimal(data.get("total_vat")) or ZERO
        ttc = to_decimal(data.get("total_ttc")) or ZERO
        fodec = to_decimal(data.get("fodec")) or ZERO
        stamp = to_decimal(data.get("stamp_duty")) or ZERO
        entry_date = to_date(data.get("date")) or date.today()
        direction = cls.direction(data, ctx)
        number = data.get("number")

        if direction == "sale":
            partner_name = data.get("buyer_name") or "Client"
            label = f"{cls.label} {number or ''} {partner_name}".strip()
            lines = [
                EntryLineDraft(ctx.acc("customer"), label, debit=ttc),
                EntryLineDraft(ctx.acc("sale_revenue"), label, credit=ht),
            ]
            if fodec:
                lines.append(EntryLineDraft(ctx.acc("fodec_sale"), f"FODEC {label}", credit=fodec))
            if tva:
                lines.append(EntryLineDraft(ctx.acc("vat_collected"), f"TVA {label}", credit=tva))
            if stamp:
                lines.append(EntryLineDraft(ctx.acc("stamp_sale"), f"Timbre {label}", credit=stamp))
            journal = cls.journal_sale
        else:
            partner_name = data.get("seller_name") or "Fournisseur"
            label = f"{cls.label} {number or ''} {partner_name}".strip()
            partner = cls.partner_tax_id(data, ctx)
            expense = ctx.learned_accounts.get(partner or "") or ctx.acc("purchase_expense")
            expense_amount = ht + (fodec if ctx.fodec_as_cost else ZERO)
            lines = [EntryLineDraft(expense, label, debit=expense_amount)]
            if fodec and not ctx.fodec_as_cost:
                lines.append(EntryLineDraft(ctx.acc("fodec_purchase"), f"FODEC {label}", debit=fodec))
            if tva:
                lines.append(EntryLineDraft(ctx.acc("vat_deductible"), f"TVA {label}", debit=tva))
            if stamp:
                lines.append(EntryLineDraft(ctx.acc("stamp_purchase"), f"Timbre {label}", debit=stamp))
            lines.append(EntryLineDraft(ctx.acc("supplier"), label, credit=ttc))
            journal = cls.journal_purchase

        if cls.sign < 0:
            for ln in lines:
                ln.debit, ln.credit = ln.credit, ln.debit
        return [EntryDraft(journal=journal, entry_date=entry_date, reference=number, label=label, lines=lines)]
