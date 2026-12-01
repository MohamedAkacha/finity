from pydantic import Field

from app.engine.doctypes.invoice import Invoice, InvoiceSchema


class CreditNoteSchema(InvoiceSchema):
    original_invoice_number: str | None = Field(None, description="Numéro de la facture d'origine")


class CreditNote(Invoice):
    """Avoir: same data as an invoice, entry reversed."""

    code = "credit_note"
    label = "Avoir"
    schema = CreditNoteSchema
    hint = "Avoir / facture d'avoir / note de crédit annulant tout ou partie d'une facture."
    prompt = (
        "Extrais les données de cet avoir tunisien. Indique les montants en valeur positive. "
        "Relève le numéro de la facture d'origine s'il est mentionné. N'invente aucune valeur."
    )
    sign = -1
