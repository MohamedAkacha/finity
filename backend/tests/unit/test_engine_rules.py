from decimal import Decimal

import pytest

from app.engine.common import (
    DEFAULT_ACCOUNTS,
    EntryContext,
    is_valid_tax_id,
    same_taxpayer,
    to_date,
    to_decimal,
)
from app.engine.doctypes import get_doctype

CLIENT = "1234567A/M/000"
SUPPLIER = "7654321B/A/M/000"
TAX = {"vat_rates": {"rates": [19, 13, 7]}, "withholding_rates": {"rates": [1, 1.5, 3, 15]}}


def ctx(**kw):
    return EntryContext(client_tax_id=CLIENT, accounts={}, **kw)


def purchase_invoice(**overrides):
    data = {
        "number": "F-2026-001",
        "date": "2026-03-10",
        "seller_name": "Fournisseur SARL",
        "seller_tax_id": SUPPLIER,
        "buyer_name": "Client SA",
        "buyer_tax_id": CLIENT,
        "total_ht": "1000.000",
        "vat_breakdown": [{"rate": 19, "base": "1000.000", "amount": "190.000"}],
        "total_vat": "190.000",
        "stamp_duty": "1.000",
        "total_ttc": "1191.000",
    }
    data.update(overrides)
    return data


@pytest.mark.parametrize("raw,expected", [
    ("1 191,500", "1191.500"),
    ("1.191,500", "1191.500"),
    ("1,191.5", "1191.500"),
    ("1191.5 DT", "1191.500"),
    (1191.5, "1191.500"),
    ("(25,000)", "-25.000"),
    ("abc", None),
    ("", None),
])
def test_to_decimal(raw, expected):
    result = to_decimal(raw)
    assert (str(result) if result is not None else None) == expected


def test_to_date_formats():
    assert str(to_date("10/03/2026")) == "2026-03-10"
    assert str(to_date("2026-03-10")) == "2026-03-10"
    assert to_date("31/02/2026") is None


def test_tax_id():
    assert is_valid_tax_id("1234567A/M/000")
    assert is_valid_tax_id("1234567/A/M/000")
    assert is_valid_tax_id("1234567A")
    assert not is_valid_tax_id("12345")
    assert same_taxpayer("1234567A/M/000", "1234567/A/B/001")


def test_valid_purchase_invoice_has_no_errors():
    inv = get_doctype("invoice")
    data = inv.normalize(purchase_invoice())
    issues = inv.validate(data, TAX, ctx())
    assert [i for i in issues if i.severity == "error"] == []


def test_wrong_ttc_is_detected():
    inv = get_doctype("invoice")
    issues = inv.validate(inv.normalize(purchase_invoice(total_ttc="1200.000")), TAX, ctx())
    assert any(i.rule == "ttc" and i.severity == "error" for i in issues)


def test_wrong_vat_line_is_detected():
    inv = get_doctype("invoice")
    data = purchase_invoice(vat_breakdown=[{"rate": 19, "base": "1000", "amount": "180"}], total_vat="180",
                            total_ttc="1181")
    issues = inv.validate(inv.normalize(data), TAX, ctx())
    assert any(i.rule == "vat_line" for i in issues)


def test_multiple_vat_rates_and_fodec():
    inv = get_doctype("invoice")
    # HT 1000 (600 at 19%, 400 at 7%), FODEC 1% = 10 included in VAT bases
    data = purchase_invoice(
        total_ht="1000",
        fodec="10",
        vat_breakdown=[
            {"rate": 19, "base": "606", "amount": "115.140"},
            {"rate": 7, "base": "404", "amount": "28.280"},
        ],
        total_vat="143.420",
        stamp_duty="1",
        total_ttc="1154.420",
    )
    issues = inv.validate(inv.normalize(data), TAX, ctx())
    assert [i for i in issues if i.severity == "error"] == []


def test_llm_numbers_are_accepted_as_strings():
    inv = get_doctype("invoice")
    data = inv.normalize(purchase_invoice(total_ht=1000, total_vat=190.0, total_ttc=1191))
    assert data["total_ht"] == "1000"


def test_purchase_entry_is_balanced_and_uses_learned_account():
    inv = get_doctype("invoice")
    data = inv.normalize(purchase_invoice())
    [entry] = inv.build_entries(data, ctx(learned_accounts={"7654321B": "6061"}))
    assert entry.journal == "ACH"
    assert entry.is_balanced()
    accounts = {ln.account: (ln.debit, ln.credit) for ln in entry.lines}
    assert accounts["6061"] == (Decimal("1000.000"), Decimal("0"))
    assert accounts[DEFAULT_ACCOUNTS["vat_deductible"]][0] == Decimal("190.000")
    assert accounts[DEFAULT_ACCOUNTS["supplier"]][1] == Decimal("1191.000")


def test_sale_invoice_direction():
    inv = get_doctype("invoice")
    data = inv.normalize(purchase_invoice(seller_tax_id=CLIENT, buyer_tax_id=SUPPLIER))
    [entry] = inv.build_entries(data, ctx())
    assert entry.journal == "VTE"
    assert entry.is_balanced()
    assert entry.lines[0].account == DEFAULT_ACCOUNTS["customer"]


def test_credit_note_reverses_entry():
    cn = get_doctype("credit_note")
    data = cn.normalize(purchase_invoice())
    [entry] = cn.build_entries(data, ctx())
    supplier_line = next(ln for ln in entry.lines if ln.account == DEFAULT_ACCOUNTS["supplier"])
    assert supplier_line.debit == Decimal("1191.000")
    assert entry.is_balanced()


def test_duplicate_key():
    inv = get_doctype("invoice")
    data = inv.normalize(purchase_invoice())
    assert inv.duplicate_key(data, ctx()) == "invoice:7654321B:F-2026-001"


def test_withholding_received():
    wh = get_doctype("withholding")
    data = wh.normalize({
        "date": "2026-04-01", "payer_name": "Société X", "payer_tax_id": SUPPLIER,
        "beneficiary_tax_id": CLIENT, "gross_amount": "1191.000", "rate": 1.5,
        "withheld_amount": "17.865", "net_amount": "1173.135",
    })
    assert [i for i in wh.validate(data, TAX, ctx()) if i.severity == "error"] == []
    [entry] = wh.build_entries(data, ctx())
    assert entry.is_balanced()
    assert entry.lines[0].account == DEFAULT_ACCOUNTS["withholding_receivable"]


def test_withholding_wrong_amount():
    wh = get_doctype("withholding")
    data = wh.normalize({
        "date": "2026-04-01", "payer_tax_id": SUPPLIER, "beneficiary_tax_id": CLIENT,
        "gross_amount": "1000", "rate": 1.5, "withheld_amount": "20",
    })
    assert any(i.rule == "withholding_amount" for i in wh.validate(data, TAX, ctx()))


def test_bank_statement_balance():
    bs = get_doctype("bank_statement")
    data = bs.normalize({
        "opening_balance": "500", "closing_balance": "1200",
        "lines": [
            {"date": "2026-03-01", "label": "VIR CLIENT", "credit": "1000"},
            {"date": "2026-03-05", "label": "CHQ 123", "debit": "300"},
        ],
    })
    assert [i for i in bs.validate(data, TAX, ctx()) if i.severity == "error"] == []
    entries = bs.build_entries(data, ctx())
    assert len(entries) == 2 and all(e.is_balanced() for e in entries)


def test_bank_statement_missing_line_detected():
    bs = get_doctype("bank_statement")
    data = bs.normalize({
        "opening_balance": "500", "closing_balance": "900",
        "lines": [{"date": "2026-03-01", "label": "VIR", "credit": "1000"}],
    })
    assert any(i.rule == "balance" for i in bs.validate(data, TAX, ctx()))


def test_missing_field_message_uses_french_label():
    inv = get_doctype("invoice")
    issues = inv.validate(inv.normalize(purchase_invoice(number=None, total_ttc=None)), TAX, ctx())
    messages = [i.message for i in issues if i.rule == "required"]
    assert "Champ obligatoire manquant : N° facture" in messages
    assert "Champ obligatoire manquant : Total TTC" in messages
    assert not any("number" in m or "total_ttc" in m for m in messages)


def test_utility_bill_steg():
    ub = get_doctype("utility_bill")
    data = ub.normalize({
        "provider_name": "STEG - Société Tunisienne de l'Electricité et du Gaz", "number": "2026-889911",
        "date": "2026-11-05", "total_ht": "100.000", "total_vat": "13.000", "other_taxes": "4.500",
        "stamp_duty": "0", "total_ttc": "117.500",
    })
    assert [i for i in ub.validate(data, TAX, ctx()) if i.severity == "error"] == []
    [entry] = ub.build_entries(data, ctx())
    assert entry.is_balanced()
    assert entry.lines[0].account == DEFAULT_ACCOUNTS["utility_energy"]
    assert entry.lines[0].debit == Decimal("104.500")  # consumption + non-VAT taxes
    assert entry.lines[-1].credit == Decimal("117.500")


def test_utility_bill_telecom_and_wrong_total():
    from app.engine.doctypes.utility_bill import detect_provider

    assert detect_provider("OOREDOO TUNISIE")[0] == "telecom"
    assert detect_provider("SONEDE")[1] == "SONEDE"
    assert detect_provider("Boulangerie") is None
    ub = get_doctype("utility_bill")
    data = ub.normalize({"provider_name": "Tunisie Telecom", "date": "2026-11-01", "total_ht": "50",
                         "total_vat": "9.5", "total_ttc": "70"})
    assert any(i.rule == "ttc" for i in ub.validate(data, TAX, ctx()))


def test_receipt_cash_without_tax_id_does_not_deduct_vat():
    rc = get_doctype("receipt")
    data = rc.normalize({"merchant_name": "Station Agil", "date": "2026-11-10", "category": "carburant",
                         "payment_method": "especes", "total_vat": "9.580", "total_ttc": "60.000"})
    issues = rc.validate(data, TAX, ctx())
    assert any(i.rule == "vat_without_tax_id" for i in issues)
    [entry] = rc.build_entries(data, ctx())
    assert entry.is_balanced()
    assert entry.lines[0].debit == Decimal("60.000")
    assert entry.lines[-1].account == DEFAULT_ACCOUNTS["cash"]


def test_receipt_card_with_tax_id_deducts_vat():
    rc = get_doctype("receipt")
    data = rc.normalize({"merchant_name": "Librairie", "merchant_tax_id": SUPPLIER, "date": "2026-11-10",
                         "payment_method": "carte", "total_vat": "19", "total_ttc": "119"})
    [entry] = rc.build_entries(data, ctx())
    assert entry.is_balanced()
    assert [ln.account for ln in entry.lines] == [DEFAULT_ACCOUNTS["receipt_expense"], DEFAULT_ACCOUNTS["vat_deductible"],
                                                 DEFAULT_ACCOUNTS["bank"]]


def test_bank_entries_keep_line_index():
    bs = get_doctype("bank_statement")
    data = bs.normalize({"opening_balance": "0", "closing_balance": "5",
                         "lines": [{"date": "2026-11-01", "credit": "10"}, {"date": "2026-11-02", "debit": "5"}]})
    assert [e.source_line for e in bs.build_entries(data, ctx())] == [0, 1]


def test_date_is_found_whatever_the_printed_format():
    from app.engine.quality import Word, date_variants, locate_value

    assert {"12/11/2026", "12-11-2026", "12.11.26", "12112026"} <= date_variants("2026-11-12")
    assert date_variants("12/11/2026") == set()
    words = [Word("Date", 1, (0, 0, 10, 10)), Word(":", 1, (11, 0, 12, 10)), Word("12/11/2026", 1, (20, 0, 60, 10))]
    found = locate_value("2026-11-12", words)
    assert found is not None and found.bbox == (20, 0, 60, 10)
    assert locate_value("2026-11-13", words) is None


def test_piece_number_for_bank_lines():
    from datetime import date

    from app.engine.export import piece_number

    assert piece_number("ACH", "F-2026-0142", date(2026, 11, 12), None) == "F-2026-0142"
    assert piece_number("BQ", "FA-2026-0143", date(2026, 11, 17), 1) == "FA-2026-0143"  # reconciled line
    assert piece_number("BQ", None, date(2026, 11, 18), 2) == "BQ-2611-03"
    assert piece_number("OD", None, date(2026, 11, 18), None) == ""


def test_stuck_documents_can_be_sent_again_after_ten_minutes():
    from datetime import UTC, datetime, timedelta

    from app.engine.jobs import is_stuck

    now = datetime(2026, 11, 18, 12, 0, tzinfo=UTC)
    assert is_stuck("processing", now - timedelta(minutes=11), now - timedelta(hours=1), now)
    assert not is_stuck("processing", now - timedelta(minutes=3), now - timedelta(hours=1), now)
    assert is_stuck("uploaded", None, now - timedelta(minutes=15), now)  # never picked up
    assert not is_stuck("to_review", None, now - timedelta(days=1), now)


def test_arabic_digits_and_month_names():
    from datetime import date
    from decimal import Decimal

    from app.engine.common import normalize_tax_id, to_date, to_decimal

    assert to_decimal("١٬١٩١٫٥٠٠") == Decimal("1191.500")
    assert to_date("١٢/١١/٢٠٢٦") == date(2026, 11, 12)
    assert to_date("12 نوفمبر 2026") == date(2026, 11, 12)
    assert to_date("1er novembre 2026") == date(2026, 11, 1)
    assert to_date("12 جانفي 2026") == date(2026, 1, 12)
    assert to_date("31 فيفري 2026") is None
    assert normalize_tax_id("١٢٣٤٥٦٧a/m/٠٠٠") == "1234567A/M/000"
