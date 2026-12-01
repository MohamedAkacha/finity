from app.engine.doctypes.bank_statement import BankStatement
from app.engine.doctypes.base import DocType
from app.engine.doctypes.credit_note import CreditNote
from app.engine.doctypes.invoice import Invoice
from app.engine.doctypes.receipt import Receipt
from app.engine.doctypes.utility_bill import UtilityBill
from app.engine.doctypes.withholding import Withholding

REGISTRY: dict[str, type[DocType]] = {
    t.code: t for t in (Invoice, CreditNote, Withholding, BankStatement, UtilityBill, Receipt)
}


def get_doctype(code: str) -> type[DocType]:
    try:
        return REGISTRY[code]
    except KeyError:
        raise ValueError(f"Type de document inconnu : {code}") from None


__all__ = ["REGISTRY", "DocType", "get_doctype"]
