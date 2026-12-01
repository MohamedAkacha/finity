import io
from datetime import date
from decimal import Decimal

from openpyxl import Workbook, load_workbook

from app.engine import credits
from app.engine.analyze import analyze
from app.engine.common import EntryContext
from app.engine.export import ExportOptions, ExportRow, to_csv, to_xlsx
from app.engine.parsers.bank_tabular import parse_bank_tabular
from app.engine.parsers.teif import looks_like_teif, parse_teif
from app.engine.quality import Word, locate_value

TEIF_SAMPLE = b"""<?xml version="1.0" encoding="UTF-8"?>
<TEIF controlingAgency="TTN" version="1.8.8">
  <InvoiceHeader/>
  <InvoiceBody>
    <Bgm>
      <DocumentIdentifier>FA-2026-0042</DocumentIdentifier>
      <DocumentType code="I-11">Facture</DocumentType>
    </Bgm>
    <Dtm><DateText format="ddMMyy" functionCode="I-31">150326</DateText></Dtm>
    <PartnerSection>
      <PartnerDetails functionCode="I-62">
        <Nad><PartnerIdentifier type="I-01">7654321B/A/M/000</PartnerIdentifier><PartnerName>Fournisseur SARL</PartnerName></Nad>
      </PartnerDetails>
      <PartnerDetails functionCode="I-64">
        <Nad><PartnerIdentifier type="I-01">1234567A/M/000</PartnerIdentifier><PartnerName>Client SA</PartnerName></Nad>
      </PartnerDetails>
    </PartnerSection>
    <InvoiceMoa><AmountDetails>
      <Moa amountTypeCode="I-176"><Amount currencyIdentifier="TND">1000.000</Amount></Moa>
      <Moa amountTypeCode="I-181"><Amount currencyIdentifier="TND">190.000</Amount></Moa>
      <Moa amountTypeCode="I-180"><Amount currencyIdentifier="TND">1191.000</Amount></Moa>
    </AmountDetails></InvoiceMoa>
    <InvoiceTax>
      <InvoiceTaxDetails>
        <Tax><TaxTypeName code="I-1602">TVA</TaxTypeName><TaxDetails><TaxRate>19</TaxRate></TaxDetails></Tax>
        <AmountDetails>
          <Moa amountTypeCode="I-177"><Amount>1000.000</Amount></Moa>
          <Moa amountTypeCode="I-178"><Amount>190.000</Amount></Moa>
        </AmountDetails>
      </InvoiceTaxDetails>
      <InvoiceTaxDetails>
        <Tax><TaxTypeName code="I-1601">Droit de timbre</TaxTypeName></Tax>
        <AmountDetails><Moa amountTypeCode="I-178"><Amount>1.000</Amount></Moa></AmountDetails>
      </InvoiceTaxDetails>
    </InvoiceTax>
  </InvoiceBody>
</TEIF>"""

CTX = EntryContext(client_tax_id="1234567A/M/000", accounts={})
TAX = {"vat_rates": {"rates": [19, 13, 7]}}


def test_teif_parse_and_analyze():
    assert looks_like_teif(TEIF_SAMPLE)
    doc_type, data = parse_teif(TEIF_SAMPLE)
    assert doc_type == "invoice"
    assert data["number"] == "FA-2026-0042"
    assert data["date"] == "2026-03-15"
    assert data["seller_tax_id"] == "7654321B/A/M/000"
    assert data["stamp_duty"] == "1.000"
    result = analyze(doc_type, data, "teif", CTX, TAX)
    assert [i for i in result.issues if i.severity == "error"] == []
    assert result.confidence == 1.0
    assert result.entries[0].journal == "ACH"


def test_teif_rejects_external_entities():
    evil = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><TEIF>&e;</TEIF>'
    try:
        parse_teif(evil)
    except Exception:
        pass  # either refused or entity not resolved
    else:
        _, data = parse_teif(evil)
        assert "root:" not in str(data)


def test_bank_csv_french():
    csv_bytes = (
        "Date opération;Libellé;Débit;Crédit;Solde\n"
        "01/03/2026;VIREMENT CLIENT ABC;;1 000,000;1 500,000\n"
        "05/03/2026;CHEQUE 4521;300,000;;1 200,000\n"
    ).encode("cp1252")
    data = parse_bank_tabular(csv_bytes, "releve.csv")
    assert len(data["lines"]) == 2
    assert data["lines"][0]["credit"] == "1000.000"
    assert data["opening_balance"] == "500.000"
    assert data["closing_balance"] == "1200.000"
    result = analyze("bank_statement", data, "tabular", CTX, TAX)
    assert [i for i in result.issues if i.severity == "error"] == []


def test_bank_xlsx_signed_amount():
    wb = Workbook()
    ws = wb.active
    ws.append(["Banque XYZ"])
    ws.append(["Date", "Opération", "Montant"])
    ws.append(["02/03/2026", "Frais", "-12.500"])
    ws.append(["03/03/2026", "Versement", "250"])
    buf = io.BytesIO()
    wb.save(buf)
    data = parse_bank_tabular(buf.getvalue(), "export.xlsx")
    assert data["lines"][0]["debit"] == "12.500"
    assert data["lines"][1]["credit"] == "250.000"


def test_locate_value_matches_formatted_number():
    words = [
        Word("Total", 1, (10, 10, 50, 20)),
        Word("TTC", 1, (55, 10, 80, 20)),
        Word("1", 1, (100, 10, 110, 20), 0.95),
        Word("191,000", 1, (112, 10, 160, 20), 0.9),
    ]
    found = locate_value("1191.000", words)
    assert found is not None and found.bbox == (100, 10, 160, 20) and found.score == 0.9
    assert locate_value("999", words) is None


def test_credits_flow():
    rows = [credits.LedgerRow("purchase", 100)]
    need = credits.estimate("facture.pdf", pages=2)
    credits.check_reserve(credits.balance(rows), need)
    rows.append(credits.LedgerRow("reserve", -need))
    cost = credits.actual_cost("digital_pdf", "invoice", 2)
    rows += credits.settle(need, cost)
    assert credits.balance(rows) == 100 - cost
    rows2 = [credits.LedgerRow("purchase", 10), credits.LedgerRow("reserve", -6)]
    rows2 += credits.refund(6)
    assert credits.balance(rows2) == 10


def test_credits_insufficient():
    import pytest

    with pytest.raises(credits.InsufficientCredits):
        credits.check_reserve(2, credits.estimate("scan.jpg", 1))


def test_export_csv_and_xlsx():
    rows = [
        ExportRow("ACH", date(2026, 3, 10), "F-1", "607", "Facture F-1", Decimal("1000"), Decimal("0")),
        ExportRow("ACH", date(2026, 3, 10), "F-1", "401", "Facture F-1", Decimal("0"), Decimal("1000")),
    ]
    text = to_csv(rows, ExportOptions()).decode("utf-8-sig")
    lines = text.strip().split("\r\n")
    assert lines[0] == "Journal;Date;N° pièce;Compte;Libellé;Débit;Crédit"
    assert lines[1] == "ACH;10/03/2026;F-1;607;Facture F-1;1000,000;"
    wb = load_workbook(io.BytesIO(to_xlsx(rows)))
    assert wb.active["F2"].value == 1000.0
    assert wb.active["G2"].value is None  # zero credit stays an empty cell
    assert wb.active["G3"].value == 1000.0


def test_tool_schema_has_no_refs():
    import json

    from app.engine.doctypes import REGISTRY
    from app.llm.schema import inline_refs

    for dt in REGISTRY.values():
        schema = inline_refs(dt.json_schema())
        dumped = json.dumps(schema)
        assert "$ref" not in dumped and "$defs" not in dumped
        assert schema["type"] == "object" and "properties" in schema


def test_words_to_text_reading_order():
    from app.engine.quality import Word
    from app.pipeline.normalize import words_to_text

    words = [
        Word("TTC", 1, (60, 100, 90, 112)),
        Word("Total", 1, (10, 101, 50, 113)),
        Word("Facture", 1, (10, 10, 70, 22)),
    ]
    assert words_to_text(words).splitlines()[1:] == ["Facture", "Total TTC"]
