from app.engine.splitting import guess_starts, merge_statement_chunks, page_chunks, segments_from_starts


def test_segments_from_ai_starts():
    assert segments_from_starts([1, 3, 5], 6) == [(1, 2), (3, 4), (5, 6)]
    assert segments_from_starts([3], 4) == [(1, 2), (3, 4)]  # page 1 always starts a document
    assert segments_from_starts([], 3) == [(1, 3)]
    assert segments_from_starts([9, 0, "x", 2, 2], 3) == [(1, 1), (2, 3)]


def test_guess_starts_from_document_numbers():
    pages = ["Facture N° F-2026-0142 ...", "suite des lignes", "FACTURE N°: F-2026-0150", "Facture N° F-2026-0150 page 2"]
    assert guess_starts(pages) == [1, 3]
    assert guess_starts(["texte sans numéro", "autre page"]) == [1]


def test_statement_read_two_pages_at_a_time():
    assert page_chunks(5) == [[1, 2], [3, 4], [5]]
    parts = [
        {"bank_name": "BIAT", "opening_balance": "5000", "closing_balance": None,
         "lines": [{"date": "2026-11-03", "label": "VIR", "credit": "100"},
                   {"date": "2026-11-05", "label": "CHQ", "debit": "50"}]},
        {"bank_name": None, "account_number": "08 006", "closing_balance": "5050",
         "lines": [{"date": "2026-11-05", "label": "CHQ", "debit": "50"},
                   {"date": "2026-11-20", "label": "FRAIS", "debit": "0"}]},
    ]
    m = merge_statement_chunks(parts)
    assert m["bank_name"] == "BIAT" and m["account_number"] == "08 006"
    assert m["opening_balance"] == "5000" and m["closing_balance"] == "5050"
    assert [ln["label"] for ln in m["lines"]] == ["VIR", "CHQ", "FRAIS"]
    assert merge_statement_chunks([]) == {}
