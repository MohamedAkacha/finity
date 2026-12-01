"""Read bank statements exported as CSV or Excel. Exact data: no OCR, no LLM.

Columns are detected from French/Arabic/English headers. When a bank uses
unusual headers, add them to HEADERS.
"""
import csv
import io
import re
import unicodedata

from app.engine.common import to_date, to_decimal

HEADERS = {
    "date": ["date operation", "date op", "date", "date opération", "التاريخ", "date d'operation"],
    "value_date": ["date valeur", "valeur", "value date"],
    "label": ["libelle", "libellé", "designation", "description", "operation", "opération", "البيان", "details"],
    "debit": ["debit", "débit", "retrait", "montant debit", "مدين", "sortie"],
    "credit": ["credit", "crédit", "versement", "montant credit", "دائن", "entree", "entrée"],
    "amount": ["montant", "amount", "المبلغ"],
    "balance": ["solde", "balance", "الرصيد"],
}
OPENING_RE = re.compile(r"(solde\s+(initial|pr[ée]c[ée]dent|d[ée]but|ancien)|ancien\s+solde|report)", re.I)
CLOSING_RE = re.compile(r"(solde\s+(final|fin|nouveau)|nouveau\s+solde)", re.I)


class TabularError(ValueError):
    pass


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode() or str(s or "")
    return re.sub(r"\s+", " ", s.strip().lower())


def _match_header(cell: str) -> str | None:
    n = _norm(cell)
    raw = str(cell or "").strip()
    for key, names in HEADERS.items():
        for name in names:
            if n == _norm(name) or raw == name:
                return key
    for key, names in HEADERS.items():
        if any(_norm(name) and _norm(name) in n for name in names if len(_norm(name)) > 4):
            return key
    return None


def _rows_from_bytes(content: bytes, filename: str) -> list[list[str]]:
    name = filename.lower()
    if name.endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        ws = wb.worksheets[0]
        return [["" if v is None else str(v) for v in row] for row in ws.iter_rows(values_only=True)]
    text = None
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = content.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise TabularError("Encodage du fichier non reconnu")
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=";,\t|")
    except csv.Error:
        dialect = csv.excel
        dialect.delimiter = ";" if sample.count(";") >= sample.count(",") else ","
    return [row for row in csv.reader(io.StringIO(text), dialect)]


def parse_bank_tabular(content: bytes, filename: str) -> dict:
    """Return data shaped like BankStatementSchema."""
    rows = _rows_from_bytes(content, filename)
    header_idx, mapping = None, {}
    for i, row in enumerate(rows[:30]):
        m = {}
        for j, cell in enumerate(row):
            key = _match_header(cell)
            if key and key not in m:
                m[key] = j
        if "date" in m and ("debit" in m or "credit" in m or "amount" in m):
            header_idx, mapping = i, m
            break
    if header_idx is None:
        raise TabularError("Colonnes date / débit / crédit introuvables")

    data = {"lines": [], "opening_balance": None, "closing_balance": None}
    last_balance = None
    for row in rows[header_idx + 1:]:
        if not any(c.strip() for c in row):
            continue
        def get(k: str, row: list[str] = row) -> str:
            return row[mapping[k]].strip() if k in mapping and mapping[k] < len(row) else ""

        joined = " ".join(row)
        if OPENING_RE.search(joined) and not to_date(get("date")):
            data["opening_balance"] = str(to_decimal(get("balance") or get("credit") or get("debit") or get("amount")))
            continue
        if CLOSING_RE.search(joined) and not to_date(get("date")):
            data["closing_balance"] = str(to_decimal(get("balance") or get("credit") or get("debit") or get("amount")))
            continue
        d = to_date(get("date"))
        if d is None:
            continue
        debit, credit = to_decimal(get("debit")), to_decimal(get("credit"))
        if "amount" in mapping and debit is None and credit is None:
            amount = to_decimal(get("amount"))
            if amount is not None:
                debit, credit = (-amount, None) if amount < 0 else (None, amount)
        line = {
            "date": d.isoformat(),
            "value_date": (to_date(get("value_date")) or d).isoformat() if "value_date" in mapping else None,
            "label": get("label"),
            "debit": str(abs(debit)) if debit else None,
            "credit": str(abs(credit)) if credit else None,
        }
        data["lines"].append(line)
        bal = to_decimal(get("balance"))
        if bal is not None:
            if last_balance is None and data["opening_balance"] is None:
                # opening = first balance minus first movement
                data["opening_balance"] = str(bal - (credit or 0) + (debit or 0))
            last_balance = bal
    if data["closing_balance"] is None and last_balance is not None:
        data["closing_balance"] = str(last_balance)
    if data["lines"]:
        data["period_start"] = data["lines"][0]["date"]
        data["period_end"] = data["lines"][-1]["date"]
    return data
