from datetime import date
from decimal import Decimal as D

from app.engine.reconcile import BankOp, OpenItem, score, suggest


def op(i, amount, direction="out", label="CHEQUE 4512", d=date(2026, 11, 5)):
    return BankOp("bank1", i, d, label, D(amount), direction)


def item(doc, amount, number="F-2026-0142", partner="Société Exemple Fournitures SARL", direction="out",
         d=date(2026, 11, 1), gross=None):
    return OpenItem(doc, "invoice", number, partner, d, D(amount), direction, D(gross) if gross else None)


def test_exact_amount_number_and_name_scores_high():
    s, reasons = score(op(0, "1191.000", label="VIR SOCIETE EXEMPLE F-2026-0142"), item("inv1", "1191.000"))
    assert s == 100
    assert "Montant identique" in reasons
    assert any("F-2026-0142" in r for r in reasons)


def test_direction_and_amount_are_mandatory():
    assert score(op(0, "1191", direction="in"), item("inv1", "1191"))[0] == 0
    assert score(op(0, "500", label="EXEMPLE F-2026-0142"), item("inv1", "1191"))[0] == 0


def test_net_of_withholding_matches_gross_too():
    s, reasons = score(op(0, "1191"), item("inv1", "1173.135", gross="1191"))
    assert s >= 55 and "Montant TTC identique" in reasons


def test_far_date_lowers_score():
    near = score(op(0, "100", d=date(2026, 11, 5)), item("a", "100", d=date(2026, 11, 1)))[0]
    far = score(op(0, "100", d=date(2026, 11, 5)), item("a", "100", d=date(2025, 6, 1)))[0]
    assert near > far


def test_one_to_one_assignment_picks_best_pair():
    ops = [op(0, "1191", label="CHEQUE 4512 EXEMPLE"), op(1, "1191", label="DIVERS")]
    items = [item("inv1", "1191"), item("inv2", "1191", number="F-9", partner="Autre", d=date(2026, 10, 1))]
    result = suggest(ops, items)
    pairs = {(s.op.index, s.item.document_id) for s in result}
    assert (0, "inv1") in pairs
    assert len({s.op.index for s in result}) == len(result)
    assert len({s.item.document_id for s in result}) == len(result)


def test_incoming_payment_matches_sale():
    result = suggest([op(0, "2380", direction="in", label="VIREMENT RECU CLIENT ALPHA")],
                     [item("sale1", "2380", number="V-12", partner="Client Alpha SARL", direction="in")])
    assert result and result[0].item.document_id == "sale1"
    assert any("Alpha" in r for r in result[0].reasons)
