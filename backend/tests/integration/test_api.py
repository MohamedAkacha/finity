"""End-to-end tests against a real PostgreSQL (CI service). Skipped when no test DB is configured.

The DB user must NOT be a superuser, otherwise PostgreSQL ignores Row-Level Security.
"""
import io
import os
import uuid

import pytest

pytestmark = pytest.mark.skipif(not os.getenv("FINITY_TEST_DB"), reason="FINITY_TEST_DB not set")

if os.getenv("FINITY_TEST_DB"):
    os.environ["DATABASE_URL"] = os.environ["FINITY_TEST_DB"]
    os.environ.setdefault("LLM_PROVIDER", "fake")
    os.environ.setdefault("OCR_ENGINE", "none")
    os.environ.setdefault("SECRET_KEY", "test-secret")
    os.environ.setdefault("LOGIN_RATE_PER_MINUTE", "0")

    from fastapi.testclient import TestClient
    from openpyxl import load_workbook
    from sqlalchemy import select, text
    from sqlalchemy.exc import DBAPIError

    from app import storage
    from app.db import system_session, tenant_session
    from app.init_db import init_db
    from app.models import Client, CreditLedger, Office, Role, Subscription, User
    from app.pipeline import tasks
    from app.security import hash_password
    from tests.unit.test_parsers_and_services import TEIF_SAMPLE


@pytest.fixture(scope="module")
def client(monkeypatch_module):
    files: dict[str, bytes] = {}
    monkeypatch_module.setattr(storage, "put", lambda k, d, ct="": files.__setitem__(k, d))
    monkeypatch_module.setattr(storage, "get", lambda k: files[k])
    monkeypatch_module.setattr(storage, "exists", lambda k: k in files)
    monkeypatch_module.setattr(storage, "ensure_bucket", lambda: None)
    # run the worker synchronously
    monkeypatch_module.setattr(tasks, "enqueue", lambda d, o, task_id=None: tasks.process_document.apply(
        args=[str(d), str(o)], task_id=task_id))
    import app.routers.documents as documents_router

    monkeypatch_module.setattr(documents_router, "enqueue", tasks.enqueue)
    init_db()
    from app.main import app

    return TestClient(app)


@pytest.fixture(scope="module")
def monkeypatch_module():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


def make_office(name: str, credits: int = 100) -> tuple[str, str]:
    email = f"{uuid.uuid4().hex[:8]}@test.tn"
    with system_session() as db:
        o = Office(name=name, settings={})
        db.add(o)
        db.flush()
        db.add(User(office_id=o.id, email=email, full_name="Admin", role=Role.admin.value,
                    password_hash=hash_password("motdepasse-solide")))
        db.add(CreditLedger(office_id=o.id, kind="purchase", amount=credits))
        return str(o.id), email


def login(client, email) -> dict:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": "motdepasse-solide"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_db_user_is_not_superuser(client):
    with system_session() as db:
        assert db.execute(text("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")).scalar() is False


def test_tenant_isolation(client):
    _, email_a = make_office("Cabinet A")
    _, email_b = make_office("Cabinet B")
    ha, hb = login(client, email_a), login(client, email_b)
    r = client.post("/api/v1/clients", json={"name": "Client secret A", "tax_id": "1234567A/M/000"}, headers=ha)
    assert r.status_code == 201
    cid = r.json()["id"]
    assert client.get(f"/api/v1/clients/{cid}", headers=hb).status_code == 404
    assert all(c["name"] != "Client secret A" for c in client.get("/api/v1/clients", headers=hb).json())


def test_rls_blocks_cross_tenant_queries(client):
    office_a, office_b = (uuid.UUID(make_office(n)[0]) for n in ("Cabinet RLS A", "Cabinet RLS B"))
    with tenant_session(office_a) as db:
        db.add(Client(office_id=office_a, name="Only A"))
    with tenant_session(office_b) as db:
        names = [c.name for c in db.scalars(select(Client)).all()]
        assert "Only A" not in names
    with pytest.raises(DBAPIError):  # WITH CHECK forbids writing into another office
        with tenant_session(office_b) as db:
            db.add(Client(office_id=office_a, name="Intrus"))
            db.flush()


def test_ledger_is_append_only(client):
    office = uuid.UUID(make_office("Cabinet Ledger")[0])
    with pytest.raises(DBAPIError):
        with tenant_session(office) as db:
            db.execute(text("UPDATE credit_ledger SET amount = 999999"))


def test_teif_upload_review_approve_export(client):
    _, email = make_office("Cabinet Flow", credits=10)
    h = login(client, email)
    cid = client.post("/api/v1/clients", json={"name": "Client SA", "tax_id": "1234567A/M/000"}, headers=h).json()["id"]
    bid = client.post("/api/v1/batches", json={"client_id": cid, "period": "2026-03"}, headers=h).json()["id"]
    r = client.post(f"/api/v1/batches/{bid}/files", headers=h,
                    files=[("files", ("facture.xml", io.BytesIO(TEIF_SAMPLE), "application/xml"))])
    assert r.status_code == 200, r.text
    doc_id = r.json()["accepted"][0]["id"]

    doc = client.get(f"/api/v1/documents/{doc_id}", headers=h).json()
    assert doc["status"] == "to_review"
    assert doc["doc_type"] == "invoice"
    assert [i for i in doc["issues"] if i["severity"] == "error"] == []
    assert doc["entries"][0]["journal"] == "ACH"
    assert client.get("/api/v1/credits/balance", headers=h).json()["balance"] == 9

    # same file again = duplicate error
    r2 = client.post(f"/api/v1/batches/{bid}/files", headers=h,
                     files=[("files", ("copie.xml", io.BytesIO(TEIF_SAMPLE), "application/xml"))])
    dup = client.get(f"/api/v1/documents/{r2.json()['accepted'][0]['id']}", headers=h).json()
    assert any(i["rule"] == "duplicate_file" for i in dup["issues"])

    # correction re-runs validation
    bad = client.patch(f"/api/v1/documents/{doc_id}/fields", json={"fields": {"total_ttc": "1500"}}, headers=h).json()
    assert any(i["rule"] == "ttc" for i in bad["issues"])
    assert client.post(f"/api/v1/documents/{doc_id}/approve", json={}, headers=h).status_code == 409
    client.patch(f"/api/v1/documents/{doc_id}/fields", json={"fields": {"total_ttc": "1191.000"}}, headers=h)
    assert client.post(f"/api/v1/documents/{doc_id}/approve", json={}, headers=h).status_code == 200

    r = client.post("/api/v1/exports", headers=h, json={"client_id": cid, "date_from": "2026-03-01",
                                                        "date_to": "2026-03-31", "fmt": "xlsx"})
    assert r.status_code == 201, r.text
    content = client.get(f"/api/v1/exports/{r.json()['id']}/download", headers=h).content
    ws = load_workbook(io.BytesIO(content)).active
    assert ws.max_row >= 4  # header + expense + VAT + stamp + supplier lines
    assert client.get(f"/api/v1/documents/{doc_id}", headers=h).json()["status"] == "exported"


def test_insufficient_credits(client):
    _, email = make_office("Cabinet Pauvre", credits=0)
    h = login(client, email)
    cid = client.post("/api/v1/clients", json={"name": "X"}, headers=h).json()["id"]
    bid = client.post("/api/v1/batches", json={"client_id": cid}, headers=h).json()["id"]
    r = client.post(f"/api/v1/batches/{bid}/files", headers=h,
                    files=[("files", ("scan.jpg", io.BytesIO(b"\xff\xd8\xff"), "image/jpeg"))])
    assert r.json()["accepted"] == [] and "insuffisants" in r.json()["rejected"][0]["reason"]


def test_staff_cannot_approve(client):
    _, email = make_office("Cabinet Roles")
    h = login(client, email)
    r = client.post("/api/v1/users", headers=h, json={"email": f"staff{uuid.uuid4().hex[:6]}@test.tn",
                                                      "full_name": "Employé", "role": "staff",
                                                      "password": "motdepasse-solide"})
    hs = login(client, r.json()["email"])
    assert client.post(f"/api/v1/documents/{uuid.uuid4()}/approve", json={}, headers=hs).status_code == 403
    assert client.get("/api/v1/audit", headers=hs).status_code == 403


def test_dashboard_overview(client):
    """Regression: the 7-day chart query used to fail with a PostgreSQL GroupingError (500)."""
    _, email = make_office("Cabinet Dashboard")
    h = login(client, email)
    cid = client.post("/api/v1/clients", json={"name": "Client SA", "tax_id": "1234567A/M/000"}, headers=h).json()["id"]
    bid = client.post("/api/v1/batches", json={"client_id": cid}, headers=h).json()["id"]
    client.post(f"/api/v1/batches/{bid}/files", headers=h,
                files=[("files", ("facture.xml", io.BytesIO(TEIF_SAMPLE), "application/xml"))])
    r = client.get("/api/v1/stats/overview", headers=h)
    assert r.status_code == 200, r.text
    data = r.json()
    assert len(data["per_day"]) == 14
    assert data["per_day"][-1]["count"] == 1
    assert data["by_status"]["to_review"] == 1
    assert data["recent"][0]["filename"] == "facture.xml"
    assert data["by_type"][0]["doc_type"] == "invoice"
    assert data["credits_used_month"] == 1


def test_bank_reconciliation_flow(client):
    """Invoice + bank statement -> suggestion -> auto match swaps 471 for 401 -> unmatch restores it."""
    _, email = make_office("Cabinet Rappro", credits=20)
    h = login(client, email)
    cid = client.post("/api/v1/clients", json={"name": "Client SA", "tax_id": "1234567A/M/000"}, headers=h).json()["id"]
    bid = client.post("/api/v1/batches", json={"client_id": cid}, headers=h).json()["id"]
    bank_csv = (
        "Date opération;Libellé;Débit;Crédit;Solde\n"
        ";SOLDE PRECEDENT;;;5 000,000\n"
        "20/03/2026;VIREMENT FOURNISSEUR SARL FA-2026-0042;1 191,000;;3 809,000\n"
        "22/03/2026;FRAIS BANCAIRES;5,000;;3 804,000\n"
    ).encode("cp1252")
    r = client.post(f"/api/v1/batches/{bid}/files", headers=h, files=[
        ("files", ("facture.xml", io.BytesIO(TEIF_SAMPLE), "application/xml")),
        ("files", ("releve.csv", io.BytesIO(bank_csv), "text/csv")),
    ])
    assert len(r.json()["accepted"]) == 2, r.text

    data = client.get(f"/api/v1/reconciliation/{cid}", headers=h).json()
    assert data["summary"]["operations"] == 2
    op = next(o for o in data["operations"] if o["index"] == 0)
    assert op["status"] == "suggested" and op["suggestion"]["score"] >= 90
    assert data["summary"]["auto_ready"] == 1

    assert client.post(f"/api/v1/reconciliation/{cid}/auto", headers=h).json() == {"matched": 1}
    data = client.get(f"/api/v1/reconciliation/{cid}", headers=h).json()
    assert data["summary"]["matched"] == 1 and data["summary"]["unmatched"] == 1
    bank_doc = op["document_id"]
    accounts = [ln["account"] for e in client.get(f"/api/v1/documents/{bank_doc}", headers=h).json()["entries"]
                if e["source_line"] == 0 for ln in e["lines"]]
    assert "401" in accounts and "471" not in accounts

    body = {"bank_document_id": bank_doc, "line_index": 0, "target_document_id": op["suggestion"]["document_id"]}
    assert client.post(f"/api/v1/reconciliation/{cid}/unmatch", json=body, headers=h).status_code == 200
    accounts = [ln["account"] for e in client.get(f"/api/v1/documents/{bank_doc}", headers=h).json()["entries"]
                if e["source_line"] == 0 for ln in e["lines"]]
    assert "471" in accounts and "401" not in accounts
    assert client.post(f"/api/v1/reconciliation/{cid}/match", json=body, headers=h).status_code == 201
    assert client.post(f"/api/v1/reconciliation/{cid}/match", json=body, headers=h).status_code == 409


def _upload_teif(client, h, period="2026-03"):
    cid = client.post("/api/v1/clients", json={"name": "Client SA", "tax_id": "1234567A/M/000"}, headers=h).json()["id"]
    bid = client.post("/api/v1/batches", json={"client_id": cid, "period": period}, headers=h).json()["id"]
    r = client.post(f"/api/v1/batches/{bid}/files", headers=h,
                    files=[("files", ("facture.xml", io.BytesIO(TEIF_SAMPLE), "application/xml"))])
    return cid, r.json()["accepted"][0]["id"]


def test_two_factor_login(client):
    import time

    from app.crypto import totp

    _, email = make_office("Cabinet 2FA")
    h = login(client, email)
    setup = client.post("/api/v1/auth/2fa/setup", headers=h).json()
    assert setup["uri"].startswith("otpauth://totp/")
    code = totp(setup["secret"], int(time.time() // 30))
    assert client.post("/api/v1/auth/2fa/enable", json={"code": "000000"}, headers=h).status_code == 400
    assert client.post("/api/v1/auth/2fa/enable", json={"code": code}, headers=h).status_code == 200
    assert client.get("/api/v1/auth/me", headers=h).json()["totp_enabled"] is True

    r = client.post("/api/v1/auth/login", json={"email": email, "password": "motdepasse-solide"}).json()
    assert r["mfa_required"] is True and "access_token" not in r
    assert client.post("/api/v1/auth/mfa", json={"mfa_token": r["mfa_token"], "code": "123456"}).status_code == 401
    # the code used to enable cannot be replayed; the next time step works
    nxt = totp(setup["secret"], int(time.time() // 30) + 1)
    ok = client.post("/api/v1/auth/mfa", json={"mfa_token": r["mfa_token"], "code": nxt})
    assert ok.status_code == 200, ok.text
    assert "access_token" in ok.json()


def test_password_change(client):
    _, email = make_office("Cabinet Pwd")
    h = login(client, email)
    assert client.post("/api/v1/auth/password", headers=h,
                       json={"current_password": "faux", "new_password": "nouveau-mot-de-passe"}).status_code == 400
    assert client.post("/api/v1/auth/password", headers=h,
                       json={"current_password": "motdepasse-solide", "new_password": "court"}).status_code == 400


def test_workflow_checklist_reports_and_bulk(client):
    _, email = make_office("Cabinet Workflow")
    h = login(client, email)
    cid, doc_id = _upload_teif(client, h, "2026-03")

    chk = client.get("/api/v1/workflow/checklist?period=2026-03", headers=h).json()
    row = next(r for r in chk["clients"] if r["client"]["id"] == cid)
    assert {i["code"]: i["ok"] for i in row["items"]} == {"bank_statement": False, "purchases": True, "sales": False}
    client.patch(f"/api/v1/clients/{cid}", json={"expected_docs": ["purchases"], "contact_phone": "+216 20 000 000"},
                 headers=h)
    row = next(r for r in client.get("/api/v1/workflow/checklist?period=2026-03", headers=h).json()["clients"]
               if r["client"]["id"] == cid)
    assert row["missing"] == [] and row["client"]["contact_phone"] == "+216 20 000 000"

    safe = client.get(f"/api/v1/workflow/safe?client_id={cid}", headers=h).json()
    ids = [d["id"] for d in safe["items"]]
    r = client.post("/api/v1/workflow/approve-safe", json={"ids": ids + [str(uuid.uuid4())]}, headers=h).json()
    assert r["approved"] == len(ids) and r["skipped"] == 1
    if not ids:
        client.post(f"/api/v1/documents/{doc_id}/approve", json={"acknowledge_errors": True}, headers=h)

    bal = client.get(f"/api/v1/reports/{cid}/balance?date_from=2026-01-01&date_to=2026-12-31", headers=h).json()
    assert bal["rows"] and bal["totals"]["debit"] == bal["totals"]["credit"]
    led = client.get(f"/api/v1/reports/{cid}/ledger?date_from=2026-01-01&date_to=2026-12-31&account=401", headers=h).json()
    assert [a["account"] for a in led["accounts"]] == ["401"]

    steps = {s["code"]: s["done"] for s in client.get("/api/v1/workflow/onboarding", headers=h).json()["steps"]}
    assert steps["client"] and steps["upload"] and steps["approve"] and not steps["export"]
    assert "items" in client.get("/api/v1/workflow/notifications", headers=h).json()


def test_email_intake_routes_and_waits_for_unknown_senders(client):
    from email.message import EmailMessage

    from app.engine.mail import parse_mail
    from app.services.inbox import store_mail

    office_id, email = make_office("Cabinet Mail")
    h = login(client, email)
    cid = client.post("/api/v1/clients", json={"name": "Boulangerie Sfax", "tax_id": "1234567A/M/000"},
                      headers=h).json()["id"]
    addr = client.get("/api/v1/inbox/addresses", headers=h).json()
    assert addr["clients"][0]["address"] is None  # no mailbox configured yet

    def mail(to, sender, mid):
        m = EmailMessage()
        m["From"], m["To"], m["Subject"], m["Message-ID"] = sender, to, "Factures", mid
        m.set_content("ci-joint")
        m.add_attachment(TEIF_SAMPLE, maintype="application", subtype="xml", filename="facture.xml")
        return parse_mail(m.as_bytes())

    with tenant_session(office_id) as db:
        office = db.get(Office, office_id)
        known, intake = store_mail(db, office, mail("factures+boulangerie-sfax@cab.tn", "a@b.tn", "<m1>"), "factures@cab.tn")
        assert known.status == "imported" and str(known.client_id) == cid and len(intake.accepted) == 1
        unknown, _ = store_mail(db, office, mail("factures@cab.tn", "inconnu@x.tn", "<m2>"), "factures@cab.tn")
        assert unknown.status == "unassigned"
        again, none = store_mail(db, office, mail("factures@cab.tn", "inconnu@x.tn", "<m2>"), "factures@cab.tn")
        assert again.id == unknown.id and none is None  # the same e-mail is never imported twice
        unknown_id = str(unknown.id)

    waiting = client.get("/api/v1/inbox?status=unassigned", headers=h).json()
    assert [m["id"] for m in waiting] == [unknown_id]
    r = client.post(f"/api/v1/inbox/{unknown_id}/assign", json={"client_id": cid}, headers=h)
    assert r.status_code == 200, r.text
    assert len(r.json()["accepted"]) == 1
    assert client.get(f"/api/v1/clients/{cid}", headers=h).json()["contact_email"] == "inconnu@x.tn"


def test_tax_calendar_and_monthly_declaration(client):
    _, email = make_office("Cabinet Fiscal")
    h = login(client, email)
    cid, doc_id = _upload_teif(client, h, "2026-03")
    client.post(f"/api/v1/documents/{doc_id}/approve", json={"acknowledge_errors": True}, headers=h)
    client.patch(f"/api/v1/clients/{cid}", json={"legal_form": "pm"}, headers=h)

    cal = client.get(f"/api/v1/tax/calendar?client_id={cid}&months=12", headers=h).json()
    assert cal["items"] and {i["code"] for i in cal["items"]} >= {"monthly"}

    doc = client.get(f"/api/v1/documents/{doc_id}", headers=h).json()
    period = doc["entries"][0]["date"][:7]
    m = client.get(f"/api/v1/tax/{cid}/monthly?period={period}", headers=h).json()
    assert m["figures"]["documents"] and float(m["figures"]["vat_deductible"]) > 0
    r = client.put(f"/api/v1/tax/{cid}/filings/monthly/{period}", headers=h,
                   json={"status": "filed", "figures": {"credit_to_carry": "0"}})
    assert r.status_code == 200
    assert client.get(f"/api/v1/tax/{cid}/monthly?period={period}", headers=h).json()["status"] == "filed"


def test_fees_invoices_payments_and_tasks(client):
    _, email = make_office("Cabinet Honoraires")
    h = login(client, email)
    cid = client.post("/api/v1/clients", json={"name": "Client Honoraires", "legal_form": "pm"}, headers=h).json()["id"]
    assert client.put(f"/api/v1/fees/clients/{cid}", json={"monthly_fee": "250"}, headers=h).status_code == 200
    gen = client.post("/api/v1/fees/generate", json={"period": "2026-10"}, headers=h).json()
    assert gen["created"] == 1 and gen["numbers"][0].endswith("-0001")
    assert client.post("/api/v1/fees/generate", json={"period": "2026-10"}, headers=h).json()["created"] == 0
    inv = client.get("/api/v1/fees/invoices", headers=h).json()["items"][0]
    assert inv["total"] in ("298.500", 298.5) and inv["status"] in ("unpaid", "overdue")
    r = client.post(f"/api/v1/fees/invoices/{inv['id']}/payments", headers=h,
                    json={"paid_on": "2026-11-10", "amount": "273.5", "withheld": "25", "method": "cheque"})
    assert r.json()["status"] == "paid"
    full = client.get(f"/api/v1/fees/invoices/{inv['id']}", headers=h).json()
    assert full["payments"] and full["office"]["name"] == "Cabinet Honoraires"
    s = client.get("/api/v1/fees/summary?period=2026-10", headers=h).json()
    assert s["clients"][0]["invoice"]["number"] == inv["number"]

    me = client.get("/api/v1/tasks/people", headers=h).json()["items"][0]["id"]
    t = client.post("/api/v1/tasks", headers=h, json={"title": "Préparer le bilan", "client_id": cid,
                                                       "assigned_to": me, "due_date": "2026-01-01"}).json()
    mine = client.get("/api/v1/tasks?scope=mine", headers=h).json()
    assert any(i["id"] == t["id"] and i["bucket"] == "late" for i in mine["items"])
    assert client.patch(f"/api/v1/tasks/{t['id']}", json={"status": "done"}, headers=h).status_code == 200
    kinds = {n["kind"] for n in client.get("/api/v1/workflow/notifications", headers=h).json()["items"]}
    assert "task" not in kinds


def test_subscription_credits_limits_and_read_only(client):
    from datetime import date, timedelta

    office_id, email = make_office("Cabinet Abonné", credits=0)
    h = login(client, email)
    with system_session() as db:
        db.add(Subscription(office_id=uuid.UUID(office_id), plan="essentiel", billing="monthly", started_on=date.today(),
                            paid_until=date.today() + timedelta(days=29), monthly_credits=600, max_clients=1,
                            max_users=2))
    b = client.get("/api/v1/credits/balance", headers=h).json()
    assert b["status"] == "active" and b["balance"] == 600 and b["plan_credits"] == 600
    assert client.get("/api/v1/credits/balance", headers=h).json()["balance"] == 600  # granted once
    assert client.post("/api/v1/clients", json={"name": "Premier"}, headers=h).status_code in (200, 201)
    assert client.post("/api/v1/clients", json={"name": "Deuxième"}, headers=h).status_code == 402

    # a CSV statement costs 1 credit whatever the AI mode; the mode is shown in the estimate
    cid = client.get("/api/v1/clients", headers=h).json()[0]["id"]
    client.patch(f"/api/v1/clients/{cid}", json={"ai_mode": "precise"}, headers=h)
    est = client.post("/api/v1/credits/estimate", headers=h, json={"client_id": cid, "files": [
        {"filename": "releve.csv", "pages": 1}, {"filename": "facture.pdf", "pages": 2}]}).json()
    assert est["mode"] == "precise" and est["estimate"] == 1 + 2 * 3 * 3  # pdf: 3 credits/page worst case × 3

    with system_session() as db:
        sub = db.scalar(select(Subscription).where(Subscription.office_id == uuid.UUID(office_id)))
        sub.paid_until = date.today() - timedelta(days=1)
    r = client.patch(f"/api/v1/clients/{cid}", json={"name": "Renommé"}, headers=h)
    assert r.status_code == 402 and "consultation" in r.json()["detail"]
    assert client.get("/api/v1/clients", headers=h).status_code == 200
    assert client.get("/api/v1/credits/balance", headers=h).json()["status"] == "expired"


def test_starter_plan_has_no_tax_and_no_fees(client):
    from datetime import date, timedelta

    office_id, email = make_office("Cabinet Starter", credits=0)
    h = login(client, email)
    assert client.get("/api/v1/tax/calendar", headers=h).status_code == 200  # trial: everything
    with system_session() as db:
        db.add(Subscription(office_id=uuid.UUID(office_id), plan="starter", billing="monthly", started_on=date.today(),
                            paid_until=date.today() + timedelta(days=29), monthly_credits=300, max_clients=8,
                            max_users=1, discount_percent=30, discount_until=date.today() + timedelta(days=365)))
    assert client.get("/api/v1/tax/calendar", headers=h).status_code == 402
    assert client.get("/api/v1/fees/settings", headers=h).status_code == 402
    sub = client.get("/api/v1/credits/balance", headers=h).json()["subscription"]
    assert sub["without"] == ["tax", "fees"] and sub["price_month"] == 55.3 and sub["discount_percent"] == 30
