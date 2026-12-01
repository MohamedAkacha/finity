from email.message import EmailMessage

from app.engine.mail import client_address, parse_mail, plus_code, route, slugify


def make_mail(to="factures+boulangerie-sfax@cabinet.tn", sender="Ali <ali@boulangerie.tn>"):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = sender, to, "Factures novembre"
    m["Message-ID"], m["Date"] = "<abc@mail>", "Wed, 18 Nov 2026 10:00:00 +0100"
    m.set_content("Bonjour, ci-joint les factures.")
    m.add_attachment(b"%PDF-1.7 test", maintype="application", subtype="pdf", filename="steg.pdf")
    m.add_attachment(b"MZ", maintype="application", subtype="octet-stream", filename="virus.exe")
    return m.as_bytes()


def test_slug_and_client_address():
    assert slugify("Boulangerie Sfax SARL") == "boulangerie-sfax-sarl"
    assert slugify("Société Générale") == "societe-generale"
    assert slugify("Société Générale", {"societe-generale"}) == "societe-generale-2"
    assert slugify("شركة") == "client"
    assert client_address("factures@cabinet.tn", "abc") == "factures+abc@cabinet.tn"


def test_parse_keeps_only_document_attachments():
    mail = parse_mail(make_mail())
    assert mail.message_id == "<abc@mail>" and mail.sender == "ali@boulangerie.tn"
    assert [n for n, _ in mail.attachments] == ["steg.pdf"]
    assert mail.attachments[0][1].startswith(b"%PDF")
    assert mail.received_at.year == 2026


def test_route_by_plus_code_then_sender():
    by_code, by_email = {"boulangerie-sfax": "c1"}, {"ali@boulangerie.tn": "c1", "x@alpha.tn": "c2"}
    assert plus_code(["factures+boulangerie-sfax@cabinet.tn"], "factures@cabinet.tn") == "boulangerie-sfax"
    assert route(parse_mail(make_mail()), "factures@cabinet.tn", by_code, by_email) == "c1"
    other = parse_mail(make_mail(to="factures@cabinet.tn", sender="x@alpha.tn"))
    assert route(other, "factures@cabinet.tn", by_code, by_email) == "c2"
    unknown = parse_mail(make_mail(to="factures+inconnu@cabinet.tn", sender="who@x.tn"))
    assert route(unknown, "factures@cabinet.tn", by_code, by_email) is None
