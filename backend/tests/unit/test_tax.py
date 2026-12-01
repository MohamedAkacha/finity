from datetime import date
from decimal import Decimal as D

from app.engine.tax import DeclDoc, deadlines, legal_form, monthly_declaration, next_working_day


def test_deadline_moves_to_next_working_day():
    assert next_working_day(date(2026, 10, 15)) == date(2026, 10, 16)  # Evacuation day, as in the DGI calendar
    assert next_working_day(date(2026, 2, 28)) == date(2026, 3, 2)  # Saturday -> Monday (DGI: 2 March 2026)
    assert next_working_day(date(2026, 11, 16)) == date(2026, 11, 16)
    assert next_working_day(date(2026, 4, 15), {date(2026, 4, 15)}) == date(2026, 4, 16)  # office holiday


def test_legal_form_from_tax_id_category():
    assert legal_form(None, "1234567A/A/M/000") == "pm"
    assert legal_form(None, "1234567A/P/000") == "pp"
    assert legal_form("pp", "1234567A/A/M/000") == "pp"
    assert legal_form(None, None) is None


def test_monthly_deadlines_by_kind_of_taxpayer():
    company = deadlines("pm", "Réel", False, date(2026, 11, 1), date(2026, 11, 30))
    assert [(d.code, d.period, d.due) for d in company] == [("monthly", "2026-10", date(2026, 11, 30))]  # 28 = Saturday
    efiling = deadlines("pm", "Réel", True, date(2026, 11, 1), date(2026, 11, 30))
    assert efiling[0].due == date(2026, 11, 20)
    person = deadlines("pp", None, False, date(2026, 9, 1), date(2026, 9, 30))
    assert [(d.code, d.due) for d in person] == [("monthly", date(2026, 9, 15)), ("acompte", date(2026, 9, 25))]
    assert deadlines("pp", "Forfaitaire", False, date(2026, 9, 1), date(2026, 9, 30)) == []
    year = deadlines("pm", None, False, date(2027, 1, 1), date(2027, 12, 31))
    assert {d.code for d in year} == {"monthly", "acompte", "is_annual"}
    assert next(d for d in year if d.code == "is_annual").period == "2026"
    assert deadlines(None, None, False, date(2026, 1, 1), date(2026, 12, 31)) == []


def test_monthly_declaration_figures():
    docs = [
        DeclDoc("1", "vente.pdf", "invoice", "VTE", {"vat_breakdown": [{"rate": 19, "base": "1000", "amount": "190"}],
                                                       "fodec": "10", "stamp_duty": "1.000"}),
        DeclDoc("2", "avoir.pdf", "credit_note", "VTE", {"vat_breakdown": [{"rate": 19, "base": "100", "amount": "19"}]}),
        DeclDoc("3", "achat.pdf", "invoice", "ACH", {"total_vat": "70"}),
        DeclDoc("4", "steg.pdf", "utility_bill", "ACH", {"total_vat": "11"}),
        DeclDoc("5", "ticket.jpg", "receipt", "OD", {"total_vat": "5", "merchant_tax_id": None}),  # not deductible
        DeclDoc("6", "rs.pdf", "withholding", None, {"payer_tax_id": "1234567A/A/M/000", "rate": "1.5",
                                                     "gross_amount": "1000", "withheld_amount": "15"}),
        DeclDoc("7", "rs-subie.pdf", "withholding", None, {"payer_tax_id": "7654321B/A/M/000", "withheld_amount": "9"}),
    ]
    r = monthly_declaration(docs, "1234567A/A/M/000", credit_reported="20")
    assert r["vat_collected"] == [{"rate": "19", "base": D(900), "vat": D(171)}]
    assert r["vat_deductible"] == D(81)
    assert (r["vat_due"], r["credit_to_carry"]) == (D(70), D(0))
    assert r["fodec"] == D(10) and r["stamp_duty"] == {"invoices": 1, "amount": D(1)}
    assert r["withholding"] == [{"rate": "1.5", "gross": D(1000), "withheld": D(15)}]
    assert r["total_to_pay"] == D(70) + D(10) + D(1) + D(15)
    assert {d["id"] for d in r["documents"]} == {"1", "2", "3", "4", "6"}


def test_vat_credit_is_carried_forward():
    r = monthly_declaration([DeclDoc("1", "a", "invoice", "ACH", {"total_vat": "300"})], None, credit_reported=0)
    assert (r["vat_due"], r["credit_to_carry"]) == (D(0), D(300))
