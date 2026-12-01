"""Shared helpers for document types. Pure Python: no database, no network."""
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

TOLERANCE = Decimal("0.010")  # 10 millimes
MILLIMES = Decimal("0.001")

# Default accounts (Système comptable des entreprises).
# PLACEHOLDERS: each office must validate them with its own chart of accounts.
DEFAULT_ACCOUNTS: dict[str, str] = {
    "purchase_expense": "607",
    "supplier": "401",
    "vat_deductible": "4366",
    "stamp_purchase": "637",
    "fodec_purchase": "607",
    "sale_revenue": "707",
    "customer": "411",
    "vat_collected": "4367",
    "stamp_sale": "4368",
    "fodec_sale": "4368",
    "withholding_receivable": "4365",
    "withholding_payable": "4365",
    "bank": "532",
    "suspense": "471",
    "cash": "541",
    "utility_energy": "6061",
    "utility_water": "6062",
    "utility_telecom": "626",
    "receipt_expense": "625",
}


@dataclass
class Issue:
    rule: str
    severity: str  # "error" | "warning"
    message: str
    field: str | None = None


@dataclass
class EntryLineDraft:
    account: str
    label: str
    debit: Decimal = Decimal("0")
    credit: Decimal = Decimal("0")


@dataclass
class EntryDraft:
    journal: str
    entry_date: date
    reference: str | None
    label: str
    lines: list[EntryLineDraft] = field(default_factory=list)
    source_line: int | None = None  # bank statement: index of the operation (used by reconciliation)

    def totals(self) -> tuple[Decimal, Decimal]:
        return (
            sum((ln.debit for ln in self.lines), Decimal("0")),
            sum((ln.credit for ln in self.lines), Decimal("0")),
        )

    def is_balanced(self) -> bool:
        d, c = self.totals()
        return abs(d - c) <= TOLERANCE


@dataclass
class EntryContext:
    """What the entry builder needs to know about the client and the office."""

    client_tax_id: str | None
    accounts: dict[str, str]
    # partner tax id -> account learned from accountant corrections
    learned_accounts: dict[str, str] = field(default_factory=dict)
    fodec_as_cost: bool = True

    def acc(self, key: str) -> str:
        return self.accounts.get(key) or DEFAULT_ACCOUNTS[key]


ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,")


def western_digits(s: str) -> str:
    """Arabic-Indic digits (٠١٢…) and separators as printed on some Tunisian documents -> 0-9."""
    return s.translate(ARABIC_DIGITS)


def to_decimal(value) -> Decimal | None:
    """Parse '1 191,500', '1.191,500', '1191.5', 1191.5 -> Decimal('1191.500')."""
    if value is None or value == "":
        return None
    if isinstance(value, Decimal):
        d = value
    elif isinstance(value, (int, float)):
        d = Decimal(str(value))
    else:
        s = western_digits(str(value)).strip().replace(" ", "").replace(" ", "")
        s = re.sub(r"(TND|DT|DTN|د\.ت)$", "", s, flags=re.IGNORECASE).strip()
        negative = s.startswith("-") or (s.startswith("(") and s.endswith(")"))
        s = s.strip("-()")
        if "," in s and "." in s:
            # the last separator is the decimal one
            if s.rfind(",") > s.rfind("."):
                s = s.replace(".", "").replace(",", ".")
            else:
                s = s.replace(",", "")
        elif "," in s:
            s = s.replace(",", ".")
        elif s.count(".") > 1:
            head, _, tail = s.rpartition(".")
            s = head.replace(".", "") + "." + tail
        try:
            d = Decimal(s)
        except InvalidOperation:
            return None
        if negative:
            d = -d
    return d.quantize(MILLIMES, rounding=ROUND_HALF_UP)


def money_eq(a: Decimal | None, b: Decimal | None, tol: Decimal = TOLERANCE) -> bool:
    if a is None or b is None:
        return False
    return abs(a - b) <= tol


DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d%m%y", "%Y%m%d")


def to_date(value) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = western_digits(str(value)).strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return _date_with_month_name(s)


# French and Arabic (Tunisian and Middle-East) month names: "12 novembre 2026", "12 نوفمبر 2026"
MONTHS = {
    "janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6, "juillet": 7,
    "août": 8, "aout": 8, "septembre": 9, "octobre": 10, "novembre": 11, "décembre": 12, "decembre": 12,
    "جانفي": 1, "فيفري": 2, "مارس": 3, "أفريل": 4, "افريل": 4, "ماي": 5, "جوان": 6, "جويلية": 7, "أوت": 8, "اوت": 8,
    "سبتمبر": 9, "أكتوبر": 10, "اكتوبر": 10, "نوفمبر": 11, "ديسمبر": 12,
    "يناير": 1, "فبراير": 2, "أبريل": 4, "ابريل": 4, "مايو": 5, "يونيو": 6, "يوليو": 7, "أغسطس": 8, "اغسطس": 8,
}


def _date_with_month_name(s: str) -> date | None:
    m = re.match(r"^(\d{1,2})\s*(?:er)?\s+([^\d\s]+)\s+(\d{4})$", s.strip(), re.I)
    if not m:
        return None
    month = MONTHS.get(m.group(2).lower())
    try:
        return date(int(m.group(3)), month, int(m.group(1))) if month else None
    except ValueError:
        return None


# Matricule fiscal: 7 digits + control key letter, optionally followed by the
# TVA code letter, the category letter and a 3-digit establishment number,
# e.g. 1234567A, 1234567A/M/000, 1234567/X/A/M/000. Format check is a warning only.
TAX_ID_RE = re.compile(r"^(\d{7})/?([A-Z])(?:/?([A-Z]))?(?:/?([A-Z]))?(?:/?(\d{3}))?$")


def normalize_tax_id(value: str | None) -> str | None:
    if not value:
        return None
    return re.sub(r"[\s.\-]", "", western_digits(str(value))).upper()


def tax_id_core(value: str | None) -> str | None:
    """The 7 digits + letter that identify a taxpayer, ignoring establishment suffixes."""
    n = normalize_tax_id(value)
    if not n:
        return None
    m = TAX_ID_RE.match(n)
    return f"{m.group(1)}{m.group(2)}" if m else n


def is_valid_tax_id(value: str | None) -> bool:
    n = normalize_tax_id(value)
    return bool(n and TAX_ID_RE.match(n))


def same_taxpayer(a: str | None, b: str | None) -> bool:
    ca, cb = tax_id_core(a), tax_id_core(b)
    return bool(ca and cb and ca == cb)


# Labels shown to accountants in validation messages (never technical keys)
FIELD_LABELS: dict[str, str] = {
    "number": "N° facture", "date": "Date", "seller_name": "Vendeur", "seller_tax_id": "MF vendeur",
    "buyer_name": "Acheteur", "buyer_tax_id": "MF acheteur", "total_ht": "Total HT", "total_vat": "Total TVA",
    "total_ttc": "Total TTC", "fodec": "FODEC", "stamp_duty": "Timbre", "certificate_number": "N° certificat",
    "payer_tax_id": "MF payeur", "beneficiary_tax_id": "MF bénéficiaire", "gross_amount": "Montant brut",
    "withheld_amount": "Montant retenu", "net_amount": "Net servi", "opening_balance": "Solde initial",
    "closing_balance": "Solde final", "lines": "Opérations",
    "provider_name": "Fournisseur", "provider_tax_id": "MF fournisseur", "customer_reference": "Réf. abonné",
    "merchant_name": "Commerçant",
}


def label(name: str) -> str:
    return FIELD_LABELS.get(name, name)


def require_fields(data: dict, names: list[str]) -> list[Issue]:
    return [
        Issue("required", "error", f"Champ obligatoire manquant : {label(n)}", n)
        for n in names
        if data.get(n) in (None, "", [])
    ]
