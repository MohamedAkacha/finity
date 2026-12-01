"""Generic export of journal entries to CSV or Excel. Columns are configurable per office
until the format of the target accounting software is known."""
import csv
import io
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

DEFAULT_COLUMNS = ["journal", "date", "piece", "account", "label", "debit", "credit"]
COLUMN_TITLES = {
    "journal": "Journal",
    "date": "Date",
    "piece": "N° pièce",
    "account": "Compte",
    "label": "Libellé",
    "debit": "Débit",
    "credit": "Crédit",
    "client": "Client",
    "document": "Document",
}


@dataclass
class ExportRow:
    journal: str
    date: date
    piece: str
    account: str
    label: str
    debit: Decimal
    credit: Decimal
    client: str = ""
    document: str = ""


def piece_number(journal: str, reference: str | None, entry_date: date, source_line: int | None) -> str:
    """N° pièce of an exported entry. Bank lines without a document reference get a stable
    generated number: BQ-YYMM-NN (statement month and line number)."""
    if reference:
        return reference
    if journal == "BQ" and source_line is not None:
        return f"BQ-{entry_date:%y%m}-{source_line + 1:02d}"
    return ""


@dataclass
class ExportOptions:
    columns: list[str] | None = None
    delimiter: str = ";"
    decimal_comma: bool = True
    date_format: str = "%d/%m/%Y"
    header: bool = True


def _fmt(row: ExportRow, col: str, opt: ExportOptions):
    v = getattr(row, col)
    if isinstance(v, date):
        return v.strftime(opt.date_format)
    if isinstance(v, Decimal):
        s = f"{v:.3f}" if v else ""
        return s.replace(".", ",") if opt.decimal_comma else s
    return v or ""


def to_csv(rows: list[ExportRow], opt: ExportOptions | None = None) -> bytes:
    opt = opt or ExportOptions()
    cols = opt.columns or DEFAULT_COLUMNS
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=opt.delimiter, lineterminator="\r\n")
    if opt.header:
        w.writerow([COLUMN_TITLES.get(c, c) for c in cols])
    for r in rows:
        w.writerow([_fmt(r, c, opt) for c in cols])
    return buf.getvalue().encode("utf-8-sig")  # BOM so Excel opens accents correctly


def to_xlsx(rows: list[ExportRow], opt: ExportOptions | None = None) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    opt = opt or ExportOptions()
    cols = opt.columns or DEFAULT_COLUMNS
    wb = Workbook()
    ws = wb.active
    ws.title = "Ecritures"
    ws.append([COLUMN_TITLES.get(c, c) for c in cols])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for r in rows:
        values = []
        for c in cols:
            v = getattr(r, c)
            if isinstance(v, Decimal):
                v = float(v) if v else None  # empty cell instead of 0, like the CSV export
            values.append(v)
        ws.append(values)
    for idx, c in enumerate(cols, start=1):
        letter = ws.cell(row=1, column=idx).column_letter
        if c in ("debit", "credit"):
            for cell in ws[letter][1:]:
                cell.number_format = "#,##0.000"
        if c == "date":
            for cell in ws[letter][1:]:
                cell.number_format = "DD/MM/YYYY"
        ws.column_dimensions[letter].width = 40 if c == "label" else 14
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
