from datetime import date
from decimal import Decimal

from app.engine.office import (
    AutoTask,
    auto_tasks,
    balances,
    clients_to_invoice,
    default_line,
    fee_settings,
    invoice_amounts,
    invoice_number,
    invoice_status,
    sync_plan,
    task_bucket,
)


def test_invoice_amounts_vat_and_stamp():
    a = invoice_amounts([{"label": "Tenue", "amount": "250"}, {"label": "Bilan", "amount": "100.5"}], "19", "1")
    assert a["amount_ht"] == Decimal("350.500")
    assert a["vat"] == Decimal("66.595")
    assert a["total"] == Decimal("418.095")


def test_invoice_number_continues_the_year():
    assert invoice_number("H", 2026, []) == "H-2026-0001"
    assert invoice_number("H", 2026, ["H-2026-0001", "H-2026-0007", "H-2025-0040"]) == "H-2026-0008"
    assert invoice_number("H", 2027, ["H-2026-0008"]) == "H-2027-0001"


def test_invoice_status_counts_withholding_as_paid():
    today = date(2026, 11, 18)
    assert invoice_status("297.5", "280", "17.5", False, date(2026, 12, 1), today) == "paid"
    assert invoice_status("297.5", "100", "0", False, date(2026, 12, 1), today) == "partial"
    assert invoice_status("297.5", "0", "0", False, date(2026, 11, 1), today) == "overdue"
    assert invoice_status("297.5", "0", "0", False, date(2026, 12, 1), today) == "unpaid"
    assert invoice_status("297.5", "0", "0", True, date(2026, 11, 1), today) == "cancelled"


def test_balances_and_clients_to_invoice():
    b = balances([
        {"client_id": "a", "total": "100", "paid": "40", "withheld": "0", "status": "overdue"},
        {"client_id": "a", "total": "50", "paid": "0", "withheld": "0", "status": "unpaid"},
        {"client_id": "a", "total": "999", "paid": "0", "withheld": "0", "status": "cancelled"},
    ])
    assert b["a"]["invoiced"] == Decimal("150.000") and b["a"]["due"] == Decimal("110.000")
    assert b["a"]["overdue"] == Decimal("60.000")
    todo = clients_to_invoice([{"id": "a", "monthly_fee": "250"}, {"id": "b", "monthly_fee": None},
                               {"id": "c", "monthly_fee": "300"}], {"c"})
    assert [c["id"] for c in todo] == ["a"]
    assert fee_settings({"vat_rate": "13", "unknown": 1})["vat_rate"] == "13"
    assert default_line("2026-10") == "Honoraires de tenue comptable — octobre 2026"


def test_auto_tasks_and_sync():
    today = date(2026, 11, 18)
    deadlines = [
        {"client_id": "a", "client": "Alpha", "code": "monthly", "period": "2026-10", "label": "Déclaration mensuelle",
         "due": date(2026, 11, 20), "status": "todo"},
        {"client_id": "a", "client": "Alpha", "code": "acompte", "period": "2026-AP3", "label": "Acompte",
         "due": date(2026, 12, 28), "status": "todo"},  # too far
        {"client_id": "b", "client": "Beta", "code": "monthly", "period": "2026-10", "label": "Déclaration mensuelle",
         "due": date(2026, 11, 20), "status": "filed"},
    ]
    tasks = auto_tasks(today, deadlines, {"a": ("Alpha", 3), "b": ("Beta", 0)}, {"b": ("Beta", ["bank"])}, "2026-10")
    assert [t.kind for t in tasks] == ["deadline", "review", "missing"]
    assert tasks[1].title == "Réviser 3 pièce(s) — Alpha"
    existing = {"review:a:2026-W47": ("t1", "todo", "Réviser 2 pièce(s) — Alpha"), "review:z": ("t2", "todo", "x"),
                "missing:b:2026-10": ("t3", "done", "old")}
    create, close, rename = sync_plan(existing, tasks)
    assert [t.kind for t in create] == ["deadline"]
    assert close == ["t2"] and rename == [("t1", "Réviser 3 pièce(s) — Alpha")]
    assert isinstance(create[0], AutoTask)


def test_task_bucket():
    today = date(2026, 11, 18)
    assert task_bucket(date(2026, 11, 17), "todo", today) == "late"
    assert task_bucket(today, "doing", today) == "today"
    assert task_bucket(date(2026, 11, 24), "todo", today) == "week"
    assert task_bucket(date(2026, 12, 30), "todo", today) == "later"
    assert task_bucket(None, "todo", today) == "none"
    assert task_bucket(None, "done", today) == "done"
