"""Read a TEIF e-invoice (El Fatoora / TTN XML) without OCR or LLM.

IMPORTANT: the qualifier codes below follow the TEIF structure as we understand
it. Check every code against the official TTN "Guide TEIF" and real XML files
from the offices before production; adjust CODES only, the parser is generic.
"""
from datetime import datetime

from lxml import etree

from app.engine.common import to_decimal

CODES = {
    "doc_type_invoice": {"I-11"},
    "doc_type_credit_note": {"I-12"},
    "date_invoice": {"I-31"},
    "partner_seller": {"I-62"},
    "partner_buyer": {"I-64"},
    "partner_tax_id": {"I-01"},
    "amount_total_ht": {"I-176"},
    "amount_total_ttc": {"I-180"},
    "amount_total_tax": {"I-181"},
    "amount_tax_base": {"I-177"},
    "amount_tax_value": {"I-178"},
    "tax_vat": {"I-1602"},
    "tax_stamp": {"I-1601"},
    "tax_fodec": {"I-161"},
}

DATE_FORMATS = {"ddMMyy": "%d%m%y", "ddMMyyyy": "%d%m%Y", "yyyyMMdd": "%Y%m%d"}


class TeifError(ValueError):
    pass


def _ln(el, name: str):
    """Children (any depth) whose local name is `name`."""
    return el.xpath(f".//*[local-name()='{name}']")


def _first_text(el, name: str) -> str | None:
    found = _ln(el, name)
    return found[0].text.strip() if found and found[0].text else None


def _moa(el, codes: set[str]) -> str | None:
    for moa in _ln(el, "Moa"):
        if moa.get("amountTypeCode") in codes:
            amount = _first_text(moa, "Amount")
            if amount:
                return amount
    return None


def looks_like_teif(content: bytes) -> bool:
    head = content[:4000].decode("utf-8", errors="ignore")
    return "<TEIF" in head or ":TEIF" in head


def parse_teif(content: bytes) -> tuple[str, dict]:
    """Return (doc_type_code, data) with data shaped like InvoiceSchema."""
    try:
        parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
        root = etree.fromstring(content, parser=parser)
    except etree.XMLSyntaxError as e:
        raise TeifError(f"XML invalide : {e}") from e
    if etree.QName(root).localname != "TEIF":
        raise TeifError("Ce fichier XML n'est pas une facture TEIF")

    body = (_ln(root, "InvoiceBody") or [root])[0]
    bgm = (_ln(body, "Bgm") or [body])[0]
    doc_code_el = _ln(bgm, "DocumentType")
    doc_code = doc_code_el[0].get("code") if doc_code_el else None
    doc_type = "credit_note" if doc_code in CODES["doc_type_credit_note"] else "invoice"

    data: dict = {"number": _first_text(bgm, "DocumentIdentifier"), "currency": "TND", "vat_breakdown": [], "lines": []}

    for dt in _ln(body, "DateText"):
        if dt.get("functionCode") in CODES["date_invoice"] and dt.text:
            fmt = DATE_FORMATS.get(dt.get("format", "ddMMyy"), "%d%m%y")
            try:
                data["date"] = datetime.strptime(dt.text.strip(), fmt).date().isoformat()
            except ValueError:
                data["date"] = dt.text.strip()
            break

    for partner in _ln(body, "PartnerDetails"):
        fn = partner.get("functionCode")
        tax_id = None
        for pid in _ln(partner, "PartnerIdentifier"):
            if pid.get("type") in CODES["partner_tax_id"] and pid.text:
                tax_id = pid.text.strip()
        name = _first_text(partner, "PartnerName")
        if fn in CODES["partner_seller"]:
            data["seller_tax_id"], data["seller_name"] = tax_id, name
        elif fn in CODES["partner_buyer"]:
            data["buyer_tax_id"], data["buyer_name"] = tax_id, name

    invoice_moa = (_ln(body, "InvoiceMoa") or [body])[0]
    data["total_ht"] = _moa(invoice_moa, CODES["amount_total_ht"])
    data["total_ttc"] = _moa(invoice_moa, CODES["amount_total_ttc"])
    data["total_vat"] = _moa(invoice_moa, CODES["amount_total_tax"])

    for tax_details in _ln(body, "InvoiceTaxDetails"):
        type_el = _ln(tax_details, "TaxTypeName")
        code = type_el[0].get("code") if type_el else None
        rate = _first_text(tax_details, "TaxRate")
        base = _moa(tax_details, CODES["amount_tax_base"])
        value = _moa(tax_details, CODES["amount_tax_value"])
        if code in CODES["tax_vat"]:
            data["vat_breakdown"].append({"rate": float(rate) if rate else None, "base": base, "amount": value})
        elif code in CODES["tax_stamp"]:
            data["stamp_duty"] = value
        elif code in CODES["tax_fodec"]:
            data["fodec"] = value

    if data["vat_breakdown"] and not data.get("total_vat"):
        data["total_vat"] = str(sum(to_decimal(v["amount"]) or 0 for v in data["vat_breakdown"]))
    return doc_type, data
