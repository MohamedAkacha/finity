from app.engine.analyze import analyze, needs_stronger_model
from app.engine.common import EntryContext
from app.engine.doctypes.utility_bill import UtilityBill
from app.engine.quality import Word, locate_value


def line(texts, y, page=1, x=10):
    out = []
    for t in texts:
        out.append(Word(t, page, (x, y, x + 10 * len(t), y + 12)))
        x += 10 * len(t) + 8
    return out


def test_locate_prefers_the_amount_next_to_its_label():
    words = (line(["Maintenance", "informatique", "1", "300,000", "300,000"], 100)
             + line(["Droit", "de", "timbre", "1,000"], 200))
    found = locate_value("1.000", words, field="stamp_duty")
    assert found.text == "1,000" and found.bbox[1] == 200
    assert locate_value("1.000", words).text == "1,000"  # even without the label: written as an amount


def test_utility_bill_uses_the_printed_total_excluding_vat():
    words = (line(["Consommation", "électricité", "180,000"], 100) + line(["Redevances", "et", "contributions", "20,000"], 120)
             + line(["Total", "hors", "TVA", "200,000"], 140) + line(["TVA", "38,000"], 160)
             + line(["Net", "à", "payer", "238,000"], 180))
    raw = {"provider_name": "STEG", "date": "2026-10-15", "total_ht": "180.000", "other_taxes": "20.000",
           "total_vat": "38.000", "total_ttc": "238.000"}
    fixed = UtilityBill.fix_with_words(UtilityBill.normalize(raw), words)
    assert fixed["total_ht"] == "200.000" and fixed["other_taxes"] is None
    # no printed total: nothing is changed
    assert UtilityBill.fix_with_words(UtilityBill.normalize(raw), words[:6])["total_ht"] == "180.000"


def test_csv_statement_without_balances_is_a_warning_and_fully_trusted():
    raw = {"period_start": "2026-10-08", "period_end": "2026-10-30",
           "lines": [{"date": "2026-10-08", "label": "VIR EMIS", "debit": "834.000"},
                     {"date": "2026-10-18", "label": "VIR RECU", "credit": "3571.000"}]}
    a = analyze("bank_statement", raw, "tabular", EntryContext(None, {}), {})
    assert not [i for i in a.issues if i.severity == "error"]
    assert {i.rule for i in a.issues} == {"balance_absent"}
    assert a.confidence == 1.0 and not needs_stronger_model(a)
    pdf = analyze("bank_statement", raw, "digital_pdf", EntryContext(None, {}), {})
    assert any(i.rule == "required" for i in pdf.issues) and needs_stronger_model(pdf)
