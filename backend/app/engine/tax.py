"""Tunisian tax obligations: deadlines calendar and monthly declaration preparation. Pure Python (unit-tested).

TO VERIFY WITH AN ACCOUNTANT before production, and every January (finance law). Rules used here,
from the DGI calendars published in 2025-2026:
- monthly declaration (TVA, retenues à la source, FODEC, droit de timbre…) of month M, due in month M+1:
  natural persons (personnes physiques) on the 15th; companies (personnes morales) on the 28th, or the
  20th when they use e-filing (télédéclaration);
- provisional instalments (acomptes provisionnels, régime réel): 25 June / 25 September / 25 December for
  natural persons, 28 June / 28 September / 28 December for companies;
- annual corporate tax return (IS) on 25 March; annual income tax return of natural persons with a
  business on 25 April (25 May for e-filers is announced by the DGI each year: adjust if needed);
- a deadline falling on a weekend or public holiday moves to the next working day.
FINITY prepares the figures; the accountant checks them and files on the DGI platform.
"""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.engine.common import tax_id_core, to_decimal

# Fixed-date public holidays (religious holidays move every year: add them in the office settings)
FIXED_HOLIDAYS = {(1, 1), (3, 20), (4, 9), (5, 1), (7, 25), (8, 13), (10, 15), (12, 17)}

OBLIGATIONS = {
    "monthly": "Déclaration mensuelle",
    "acompte": "Acompte provisionnel",
    "is_annual": "Déclaration annuelle de l'IS",
    "irpp_annual": "Déclaration annuelle de l'IRPP",
}


def is_working_day(d: date, extra_holidays: set[date] | None = None) -> bool:
    return d.weekday() < 5 and (d.month, d.day) not in FIXED_HOLIDAYS and d not in (extra_holidays or set())


def next_working_day(d: date, extra_holidays: set[date] | None = None) -> date:
    while not is_working_day(d, extra_holidays):
        d += timedelta(days=1)
    return d


def legal_form(explicit: str | None, tax_id: str | None) -> str | None:
    """'pm' (personne morale) or 'pp' (personne physique). Without an explicit choice, the category letter of
    the matricule fiscal is used: 1234567A/M/000 -> M = personne morale; P/C/N -> personne physique."""
    if explicit in ("pm", "pp"):
        return explicit
    parts = (tax_id or "").upper().replace(" ", "").split("/")
    if len(parts) >= 3 and parts[-2] in ("M", "P", "C", "N"):
        return "pm" if parts[-2] == "M" else "pp"
    return None


@dataclass
class Deadline:
    code: str
    period: str  # what is declared: "2026-11", "2026-AP2", "2025"
    due: date
    label: str


def _month_after(period: date) -> tuple[int, int]:
    return (period.year + (period.month == 12), period.month % 12 + 1)


def deadlines(form: str | None, regime: str | None, teledeclaration: bool, start: date, end: date,
              extra_holidays: set[date] | None = None) -> list[Deadline]:
    """Every obligation of one client whose due date falls between start and end (inclusive)."""
    if form not in ("pm", "pp"):
        return []
    forfait = (regime or "").lower().startswith("forf")
    out: list[Deadline] = []
    # monthly declarations: periods from 2 months before start
    y, m = start.year, start.month
    y, m = (y - 1, m + 10) if m <= 2 else (y, m - 2)
    while date(y, m, 1) <= end and not forfait:
        ny, nm = _month_after(date(y, m, 1))
        day = 15 if form == "pp" else (20 if teledeclaration else 28)
        due = next_working_day(date(ny, nm, day), extra_holidays)
        out.append(Deadline("monthly", f"{y}-{m:02d}", due, OBLIGATIONS["monthly"]))
        y, m = ny, nm
    for year in range(start.year - 1, end.year + 1):
        if not forfait:
            day = 25 if form == "pp" else 28
            for i, month in enumerate((6, 9, 12), start=1):
                out.append(Deadline("acompte", f"{year}-AP{i}", next_working_day(date(year, month, day), extra_holidays),
                                    f"{OBLIGATIONS['acompte']} n°{i}"))
        if form == "pm":
            out.append(Deadline("is_annual", str(year - 1), next_working_day(date(year, 3, 25), extra_holidays),
                                OBLIGATIONS["is_annual"]))
        else:
            out.append(Deadline("irpp_annual", str(year - 1), next_working_day(date(year, 4, 25), extra_holidays),
                                OBLIGATIONS["irpp_annual"]))
    return sorted((d for d in out if start <= d.due <= end), key=lambda d: (d.due, d.code))


# ---------------- monthly declaration preparation ----------------
@dataclass
class DeclDoc:
    id: str
    filename: str
    doc_type: str
    journal: str | None  # ACH or VTE (from the approved entries)
    data: dict


def _d(v) -> Decimal:
    return to_decimal(v) or Decimal(0)


def monthly_declaration(docs: list[DeclDoc], client_tax_id: str | None, credit_reported=0) -> dict:
    """Figures of the monthly declaration from the approved documents of the month."""
    sign = {"credit_note": Decimal(-1)}
    collected: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal(0), Decimal(0)])  # rate -> base, vat
    deductible = Decimal(0)
    fodec_sales = Decimal(0)
    stamps_sales, stamp_total = 0, Decimal(0)
    withheld: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal(0), Decimal(0)])  # rate -> gross, withheld
    used = []
    me = tax_id_core(client_tax_id)
    for doc in docs:
        s, data = sign.get(doc.doc_type, Decimal(1)), doc.data or {}
        if doc.doc_type in ("invoice", "credit_note") and doc.journal == "VTE":
            rows = [r for r in data.get("vat_breakdown") or [] if isinstance(r, dict)]
            if rows:
                for r in rows:
                    key = str(to_decimal(r.get("rate")).normalize()) if to_decimal(r.get("rate")) is not None else "?"
                    collected[key][0] += s * _d(r.get("base"))
                    collected[key][1] += s * _d(r.get("amount"))
            elif _d(data.get("total_vat")):
                collected["?"][0] += s * _d(data.get("total_ht"))
                collected["?"][1] += s * _d(data.get("total_vat"))
            fodec_sales += s * _d(data.get("fodec"))
            if _d(data.get("stamp_duty")) and doc.doc_type == "invoice":
                stamps_sales += 1
                stamp_total += _d(data.get("stamp_duty"))
            used.append(doc)
        elif doc.doc_type in ("invoice", "credit_note", "utility_bill") and doc.journal != "VTE":
            deductible += s * _d(data.get("total_vat"))
            used.append(doc)
        elif doc.doc_type == "receipt" and tax_id_core(data.get("merchant_tax_id")):
            deductible += _d(data.get("total_vat"))  # without the merchant's tax id the VAT is not deductible
            used.append(doc)
        elif doc.doc_type == "withholding" and me and tax_id_core(data.get("payer_tax_id")) == me:
            key = str(to_decimal(data.get("rate")).normalize()) if to_decimal(data.get("rate")) is not None else "?"
            withheld[key][0] += _d(data.get("gross_amount"))
            withheld[key][1] += _d(data.get("withheld_amount"))
            used.append(doc)
    vat_collected = sum((v for _, v in collected.values()), Decimal(0))
    credit = _d(credit_reported)
    balance = vat_collected - deductible - credit
    withheld_total = sum((w for _, w in withheld.values()), Decimal(0))
    return {
        "vat_collected": [{"rate": k, "base": v[0], "vat": v[1]} for k, v in sorted(collected.items())],
        "vat_collected_total": vat_collected,
        "vat_deductible": deductible,
        "credit_reported": credit,
        "vat_due": balance if balance > 0 else Decimal(0),
        "credit_to_carry": -balance if balance < 0 else Decimal(0),
        "fodec": fodec_sales,
        "stamp_duty": {"invoices": stamps_sales, "amount": stamp_total},
        "withholding": [{"rate": k, "gross": v[0], "withheld": v[1]} for k, v in sorted(withheld.items())],
        "withholding_total": withheld_total,
        "total_to_pay": (balance if balance > 0 else Decimal(0)) + fodec_sales + stamp_total + withheld_total,
        "documents": [{"id": d.id, "filename": d.filename, "doc_type": d.doc_type, "journal": d.journal} for d in used],
    }
