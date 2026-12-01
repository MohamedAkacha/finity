from app.engine.accuracy import compare_fields, corrections_quality, same_value, summarize


def test_values_are_compared_after_normalization():
    assert same_value("total_ttc", "1 191,000", "1191")
    assert same_value("date", "12/11/2026", "2026-11-12")
    assert same_value("seller_tax_id", "7654321b/a/m/000", "7654321B/A/M/000")
    assert same_value("seller_name", "Société Exemple  SARL", "société exemple sarl")
    assert not same_value("total_ttc", "1191", "1190.999")
    assert not same_value("number", "F-2026-0142", None)
    assert same_value("discount", None, "")
    assert same_value("vat_breakdown", [{"rate": 19, "amount": "190"}], [{"rate": "19", "amount": "190.000"}])
    assert not same_value("vat_breakdown", [{"rate": 19}], [])


def test_summary_of_a_golden_set():
    r1 = compare_fields({"number": "F-1", "total_ttc": "100"}, {"number": "F-1", "total_ttc": "100.000"})
    r2 = compare_fields({"number": "F-2", "total_ttc": "50"}, {"number": "F-2", "total_ttc": "55"})
    s = summarize([r1, r2])
    assert (s["documents"], s["perfect_documents"], s["fields_checked"], s["accuracy"]) == (2, 1, 4, 0.75)
    assert s["fields"][0] == {"field": "total_ttc", "correct": 1, "total": 2, "accuracy": 0.5}
    assert summarize([])["accuracy"] is None


def test_quality_from_accountant_corrections():
    records = [
        ("gemini-flash", "invoice", {"number": {"value": "F-1"}, "total_ttc": {"value": "10", "corrected": True},
                                     "discount": {"value": None}}),
        ("gemini-flash", "invoice", {"number": {"value": "F-2"}, "total_ttc": {"value": "20"}}),
        ("claude", "receipt", {"total_ttc": {"value": "5"}}),
    ]
    q = corrections_quality(records)
    g = q[0]
    assert (g["model"], g["documents"], g["documents_without_correction"], g["fields"], g["corrected"]) == (
        "gemini-flash", 2, 1, 4, 1)
    assert g["accuracy"] == 0.75
    assert g["most_corrected"] == [{"field": "total_ttc", "corrected": 1, "total": 2}]
    assert q[1]["accuracy"] == 1.0
