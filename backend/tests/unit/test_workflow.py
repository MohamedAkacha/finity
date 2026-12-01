from datetime import date
from decimal import Decimal as D

from app.engine.workflow import Line, checklist, checklist_item, is_safe_to_approve, ledger, trial_balance


def test_only_clean_confident_documents_are_safe():
    ok = dict(status="to_review", confidence=0.97, errors=0, warnings=0, duplicate=False, entries=1, balanced=True)
    assert is_safe_to_approve(**ok)
    assert not is_safe_to_approve(**{**ok, "confidence": 0.9})
    assert not is_safe_to_approve(**{**ok, "warnings": 1})
    assert not is_safe_to_approve(**{**ok, "errors": 1})
    assert not is_safe_to_approve(**{**ok, "duplicate": True})
    assert not is_safe_to_approve(**{**ok, "entries": 0})
    assert not is_safe_to_approve(**{**ok, "balanced": False})
    assert not is_safe_to_approve(**{**ok, "status": "approved"})
    assert not is_safe_to_approve(**{**ok, "confidence": None})


def test_checklist_counts_by_kind():
    assert checklist_item("invoice", "VTE") == "sales"
    assert checklist_item("invoice", "ACH") == "purchases"
    assert checklist_item("credit_note", None) == "purchases"
    assert checklist_item("utility_bill", "ACH") == "utility_bill"
    assert checklist_item(None, None) is None
    items = checklist(None, [("invoice", "ACH"), ("invoice", "ACH"), ("bank_statement", "BQ")])
    assert [(i["code"], i["count"], i["ok"]) for i in items] == [
        ("bank_statement", 1, True), ("purchases", 2, True), ("sales", 0, False)]
    assert [i["code"] for i in checklist(["utility_bill", "unknown"], [])] == ["utility_bill"]


LINES = [
    Line(date(2026, 11, 12), "ACH", "F-1", "607", "Achat", D("1000"), D(0)),
    Line(date(2026, 11, 12), "ACH", "F-1", "4366", "TVA", D("190"), D(0)),
    Line(date(2026, 11, 12), "ACH", "F-1", "401", "Fournisseur", D(0), D("1190")),
    Line(date(2026, 11, 17), "BQ", "F-1", "401", "Paiement", D("1190"), D(0)),
    Line(date(2026, 11, 17), "BQ", "F-1", "532", "Paiement", D(0), D("1190")),
]


def test_trial_balance_is_balanced_and_sorted():
    rows = trial_balance(LINES)
    assert [r["account"] for r in rows] == ["401", "4366", "532", "607"]
    assert sum(r["debit"] for r in rows) == sum(r["credit"] for r in rows)
    r401 = rows[0]
    assert (r401["debit"], r401["credit"], r401["balance_debit"], r401["balance_credit"]) == (D(1190), D(1190), 0, 0)
    assert rows[2]["balance_credit"] == D(1190)


def test_ledger_running_balance_and_filter():
    acc = ledger(LINES, "40")
    assert [a["account"] for a in acc] == ["401"]
    assert [ln["balance"] for ln in acc[0]["lines"]] == [D(-1190), D(0)]
    assert acc[0]["balance"] == 0
