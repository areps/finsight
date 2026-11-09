"""End to end: upload → worker → review → post → ledger (Phase 2 design §9, E2E-01..15).
Real API (session + CSRF), real worker code path (`jobs.run_one`), real PostgreSQL, synthetic documents.
After every posting the Phase 1 integrity audit must stay clean and nothing may be posted twice."""

import os
import socket
import stat
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select

from finsight.imports import jobs
from finsight.imports.models import Document, ImportJob, Statement, StatementLineLink
from finsight.ledger import service as ledger
from finsight.ledger.models import Posting
from finsight.reports import integrity
from tests import synthetic as s
from tests.test_api_security import ORIGIN, PW, client, login, write_headers  # noqa: F401

FIX = Path(__file__).parent / "fixtures" / "statements"
API = "/api/v1"
D = s.D
OCT = lambda d: date(2026, 10, d)  # noqa: E731


# ------------------------------------------------------------------ helpers
@pytest.fixture
def api(client):  # noqa: F811
    assert login(client).status_code == 204

    class A:
        c = client

        def get(self, path, **kw):
            r = client.get(API + path, **kw)
            assert r.status_code < 400, (path, r.status_code, r.text)
            return r.json()

        def send(self, method, path, expect=None, **kw):
            r = client.request(method, API + path, headers={**write_headers(client), **kw.pop("headers", {})}, **kw)
            if expect is None:
                assert r.status_code < 400, (path, r.status_code, r.text)
            else:
                assert r.status_code == expect, (path, r.status_code, r.text)
            return r.json() if r.content else None

        def post(self, path, json=None, expect=None, **kw):
            return self.send("POST", path, expect, json=json, **kw)

        def put(self, path, json=None, expect=None):
            return self.send("PUT", path, expect, json=json)

        def upload(self, data: bytes, name: str, expect=201, **form):
            files = {"file": (name, data, "application/octet-stream")}
            return self.send(
                "POST", "/documents", expect, files=files, data={k: str(x) for k, x in form.items() if x is not None}
            )

    return A()


@pytest.fixture
def accts(api):
    mk = lambda **b: api.post("/accounts", b)["id"]  # noqa: E731
    return {
        "mb": mk(
            kind="bank", nickname="Maybank", masked_number="1234", opening_balance="4000.00", opening_date="2026-09-30"
        ),
        "amex": mk(
            kind="credit_card",
            nickname="AMEX",
            masked_number="5678",
            opening_balance="1500.00",
            opening_date="2026-09-25",
        ),
        "tng": mk(kind="ewallet", nickname="TNG", opening_balance="10.00", opening_date="2026-09-30"),
        "cimb": mk(kind="bank", nickname="CIMB", opening_balance="500.00", opening_date="2026-09-30"),
    }


def work() -> int:
    n = 0
    while jobs.run_one():
        n += 1
    return n


def import_doc(api, data: bytes, name: str, **form) -> tuple[dict, dict | None]:
    doc = api.upload(data, name, **form)
    work()
    doc = api.get(f"/documents/{doc['id']}")
    st = api.get(f"/statements/{doc['statement_id']}") if doc["statement_id"] else None
    return doc, st


def line(st, text):
    return next(ln for ln in st["lines"] if text in ln["description"])


def decide(api, st, text, action, **params):
    ln = line(st, text)
    return api.put(f"/statement-lines/{ln['id']}/decision", {"action": action, "params": params})


def code_bal(db, code) -> Decimal:
    return ledger.balance(db, ledger.account_by_code(db, code).id)


def spending(db) -> Decimal:
    from finsight.ledger.chart import SPENDING_CATEGORIES

    return sum((code_bal(db, c) for c in SPENDING_CATEGORIES), D(0))


def n_postings(db) -> int:
    return db.scalar(select(func.count()).select_from(Posting))


def balance(db, account_id) -> Decimal:
    from finsight.accounts.models import FinancialAccount

    fa = db.get(FinancialAccount, uuid.UUID(account_id))
    return ledger.balance(db, fa.ledger_account_id)


@pytest.fixture
def no_network(monkeypatch):
    """AT-78: any outbound connection attempt fails the test."""
    calls = []

    def guard(*a, **k):
        calls.append(a)
        raise AssertionError(f"outbound network call attempted: {a}")

    monkeypatch.setattr(socket.socket, "connect", guard)
    monkeypatch.setattr(socket, "create_connection", guard)
    return calls


def decide_october(api, st, accts, src_id):
    decide(api, st, "PAYMENT TO AMEX", "card_repayment", other_account_id=accts["amex"])
    decide(api, st, "TNG EWALLET RELOAD", "ewallet_reload", other_account_id=accts["tng"])
    decide(
        api, st, "SALARY ACME", "salary", income_source_id=src_id, period_start="2026-09-01", period_end="2026-09-30"
    )
    decide(api, st, "DUITNOW FROM BEN", "unknown_money", from_name="Ben Tan")
    decide(api, st, "TRANSFER FROM FATHER", "unknown_money", from_name="Father")


# ------------------------------------------------------------------ E2E-01 / AT-71 / AT-78 / AT-29
@pytest.mark.req("AT-71", "AT-78", "AT-29", "FR-IMP-12", "FR-IMP-04b", "FR-IMP-22", "INV-01", "INV-03")
def test_bank_pdf_to_ledger_with_ai_off(api, accts, db, no_network):
    src = api.post("/income-sources", {"name": "Acme", "deposit_account_id": accts["mb"]})["id"]
    doc, st = import_doc(api, (FIX / "reference_bank/oct_text.pdf").read_bytes(), "oct.pdf")
    assert (doc["status"], doc["tier"], doc["ai_calls"]) == ("staged", "T1", 0)
    assert st["account_id"] == accts["mb"]  # matched by masked number 1234
    assert (st["readiness"], st["reconciliation_status"]) == ("ready", "reconciled")
    # transfer-like rows are never defaulted to spending; they wait for a decision
    for t in ("PAYMENT TO AMEX", "TNG EWALLET RELOAD", "DUITNOW FROM BEN", "TRANSFER FROM FATHER", "SALARY ACME"):
        assert line(st, t)["proposal"]["needs_decision"], t
    assert line(st, "GRAB FOOD")["proposal"]["action"] == "spend"
    assert line(st, "SERVICE CHARGE")["proposal"] == {**line(st, "SERVICE CHARGE")["proposal"], "action": "charge"}
    assert line(st, "HIBAH")["proposal"]["action"] == "income_other"
    blocked = api.post(f"/statements/{st['id']}/post", {}, expect=409)
    assert blocked["code"] == "lines_need_decision"

    decide_october(api, st, accts, src)
    before = n_postings(db)
    out = api.post(f"/statements/{st['id']}/post", {}, headers={"Idempotency-Key": str(uuid.uuid4())})
    assert out["status"] == "posted" and out["reconciliation_status"] == "reconciled"
    assert out["ledger_check"]["status"] == "agrees", out["ledger_check"]
    db.expire_all()
    assert balance(db, accts["mb"]) == s.october_bank().closing
    assert n_postings(db) > before
    assert integrity.run_checks(db) == []
    # every row is evidence for exactly one posting it created
    links = db.scalars(select(StatementLineLink)).all()
    assert len(links) == 10 and {lk.link_kind for lk in links} == {"created"}
    # imported journals are marked as such, and imported cash is protected from plain reversal (INV-09b)
    p = db.get(Posting, links[0].posting_id)
    from finsight.ledger.models import Journal

    assert db.get(Journal, p.journal_id).source == "import"
    assert ledger.evidence_status(db, p.id) == "statement_reconciled"
    ev = line(api.get(f"/statements/{st['id']}"), "GRAB FOOD")["event_id"]
    r = api.post(f"/transactions/{ev}/reverse", {"reason": "test"}, expect=409)
    assert r["code"] == "reconciled_cash"
    # INV-03: spending = declared consumption only. The TNG reload and card payment are not spending,
    # the bank charge is a financing cost, Father's money is unresolved (not income), Ben's DuitNow likewise.
    assert spending(db) == D("25.50") + D("143.20") + D("2800.00")
    assert code_bal(db, "5990") == D("1.00")
    assert code_bal(db, "9100") == -(D("3000.00") + D("48.00"))
    assert code_bal(db, "4310") == D("-3.12")
    assert not no_network


# ------------------------------------------------------------------ E2E-03 / C4 OCR through the whole pipeline
@pytest.mark.req("AT-72", "AT-83", "FR-IMP-04", "FR-IMP-14")
def test_scanned_statement_goes_through_ocr_to_the_same_rows(api, accts):
    _, text = import_doc(api, (FIX / "reference_card/oct_text.pdf").read_bytes(), "card.pdf")
    api.post(f"/statements/{text['id']}/reject", {"reason": "compare only"})
    doc, scan = import_doc(api, (FIX / "reference_card/oct_scan.pdf").read_bytes(), "card-scan.pdf")
    assert doc["tier"] == "T2" and doc["notes"]["ocr_language"] in ("eng", "eng+msa")
    key = lambda st: [(ln["txn_date"], ln["description"], ln["amount"], ln["direction"]) for ln in st["lines"]]  # noqa: E731
    assert key(scan) == key(text) and scan["readiness"] == "ready"


# ------------------------------------------------------------------ E2E-02 / 02b / C1
@pytest.mark.req("AT-76", "FR-IMP-03", "C1")
def test_encrypted_pdf_decrypted_on_server_and_working_copy_is_temporary(api, accts, db):
    data = (FIX / "reference_bank/oct_encrypted.pdf").read_bytes()
    assert api.upload(data, "enc.pdf", expect=422)["code"] == "pdf_password_required"
    assert api.upload(data, "enc.pdf", expect=422, password="nope")["code"] == "pdf_password_wrong"
    doc = api.upload(data, "enc.pdf", password="synthetic-pdf-pw", account_id=accts["mb"])
    d = db.get(Document, uuid.UUID(doc["id"]))
    from finsight.imports import files

    work_path = files.path_of(d.work_key)
    assert work_path.parent.name == "work" and stat.S_IMODE(os.stat(work_path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(work_path.parent).st_mode) == 0o700
    assert files.read(d.storage_key) == data  # the original stays encrypted as evidence
    work()
    st = api.get(f"/statements/{api.get(f'/documents/{doc["id"]}')['statement_id']}")
    page = api.c.get(f"{API}/documents/{doc['id']}/pages/1")
    assert page.headers["content-type"] == "image/png" and page.content.startswith(b"\x89PNG")
    # the password is nowhere in the database
    import psycopg

    from tests.conftest import TEST_DB

    with psycopg.connect(
        host="127.0.0.1", port=5433, user="finsight_owner", password="finsight_owner_dev", dbname=TEST_DB
    ) as c:
        for (t,) in c.execute("select tablename from pg_tables where schemaname='public'").fetchall():
            hit = c.execute(f"select count(*) from {t} where {t}::text like %s", ("%synthetic-pdf-pw%",)).fetchone()  # noqa: S608
            assert hit[0] == 0, t
    api.post(f"/statements/{st['id']}/reject", {"reason": "not needed"})
    db.expire_all()
    assert db.get(Document, uuid.UUID(doc["id"])).work_key is None and not work_path.exists()


@pytest.mark.req("C1")
def test_idle_working_copies_are_swept(api, accts, db):
    doc = api.upload((FIX / "reference_bank/oct_text.pdf").read_bytes(), "a.pdf", account_id=accts["mb"])
    d = db.get(Document, uuid.UUID(doc["id"]))
    from finsight.imports import files

    p = files.path_of(d.work_key)
    assert jobs.sweep(db, now=datetime.now(UTC) + timedelta(days=13)) == 0
    assert jobs.sweep(db, now=datetime.now(UTC) + timedelta(days=15)) == 1
    db.commit()
    assert not p.exists()
    assert api.send("GET", f"/documents/{doc['id']}/pages/1", expect=409)["code"] == "document_locked"
    api.post(f"/documents/{doc['id']}/unlock", {"password": "unused-for-plain-pdf"})
    assert api.c.get(f"{API}/documents/{doc['id']}/pages/1").headers["content-type"] == "image/png"


# ------------------------------------------------------------------ E2E-07 / 07b / C3 duplicates and overlap
@pytest.mark.req("AT-30", "AT-16", "INV-02", "FR-IMP-09", "C3")
def test_reupload_redownload_and_overlap_never_double_post(api, accts, db):
    src = api.post("/income-sources", {"name": "Acme", "deposit_account_id": accts["mb"]})["id"]
    data = (FIX / "reference_bank/oct_text.pdf").read_bytes()
    _, st = import_doc(api, data, "oct.pdf")
    decide_october(api, st, accts, src)
    api.post(f"/statements/{st['id']}/post", {})
    db.expire_all()
    posted, bal = n_postings(db), balance(db, accts["mb"])

    # 1. same file again → refused outright
    assert api.upload(data, "oct-again.pdf", expect=409)["code"] == "duplicate_document"
    # 2. same statement, different bytes (CSV export of it) → every row is a duplicate, posts nothing new
    _, again = import_doc(
        api, (FIX / "reference_bank/oct_balances.csv").read_bytes(), "oct.csv", account_id=accts["mb"]
    )
    assert again["counts"]["duplicates"] == 10 and again["probable_redownload_of"] is None  # period from rows
    api.post(f"/statements/{again['id']}/post", {})
    db.expire_all()
    assert (n_postings(db), balance(db, accts["mb"])) == (posted, bal)

    # 3. overlapping statement: 3 rows shared with October, 2 new → only the 2 new are posted
    oct_ = s.october_bank()
    shared = oct_.rows[-3:]
    new = [
        s.Row(date(2026, 11, 3), "GRAB FOOD KL", D("18.00"), "debit"),
        s.Row(date(2026, 11, 4), "MYDIN USJ", D("40.00"), "debit"),
    ]
    bal_before_shared = oct_.balances()[-4]
    spec = s.Spec(
        rows=shared + new, opening=bal_before_shared, period_start=date(2026, 10, 15), period_end=date(2026, 11, 5)
    )
    _, ov = import_doc(api, s.bank_csv(spec), "overlap.csv", account_id=accts["mb"])
    assert ov["counts"]["duplicates"] == 3
    dup = line(ov, "LAW FIRM")
    assert dup["proposal"]["params"]["link_kind"] == "duplicate" and "Already imported" in dup["proposal"]["why"]
    api.post(f"/statements/{ov['id']}/post", {})
    db.expire_all()
    assert n_postings(db) == posted + 4  # two new spends × 2 lines
    assert balance(db, accts["mb"]) == bal - D("58.00")
    # provenance: the law-firm posting now has evidence from all three statements
    lk = db.scalars(
        select(StatementLineLink).where(
            StatementLineLink.posting_id == uuid.UUID(dup["proposal"]["params"]["posting_id"])
        )
    ).all()
    assert sorted(x.link_kind for x in lk) == ["created", "duplicate", "duplicate"]
    assert integrity.run_checks(db) == []


@pytest.mark.req("C3", "FR-IMP-09")
def test_overriding_a_duplicate_needs_a_reason(api, accts, db):
    _, st = import_doc(api, (FIX / "reference_bank/oct_balances.csv").read_bytes(), "a.csv", account_id=accts["mb"])
    for ln in st["lines"]:
        if ln["proposal"].get("needs_decision"):
            api.put(
                f"/statement-lines/{ln['id']}/decision",
                {"action": "unknown_money" if ln["direction"] == "credit" else "spend", "params": {}},
            )
    api.post(f"/statements/{st['id']}/post", {})
    two = s.october_bank()
    two.rows = two.rows[:1]
    two.period_end = OCT(2)
    _, st2 = import_doc(api, s.bank_csv(two, balances=False), "b.csv", account_id=accts["mb"])
    ln = st2["lines"][0]
    assert ln["state"] == "duplicate"
    r = api.put(f"/statement-lines/{ln['id']}/decision", {"action": "spend", "params": {}}, expect=422)
    assert r["code"] == "duplicate_override_reason"
    api.put(
        f"/statement-lines/{ln['id']}/decision",
        {"action": "spend", "params": {}, "override_reason": "two separate meals, same price"},
    )


# ------------------------------------------------------------------ E2E-08 manual entry matched, not duplicated
@pytest.mark.req("FR-IMP-09", "INV-03", "AT-09", "D6")
def test_manual_entry_is_matched_after_confirmation(api, accts, db):
    api.post(
        "/transactions",
        {
            "kind": "spend",
            "date": "2026-10-07",
            "amount": "143.20",
            "from_account_id": accts["mb"],
            "category_code": "5130",
            "description": "AEON",
        },
    )
    _, st = import_doc(api, (FIX / "reference_bank/oct_balances.csv").read_bytes(), "a.csv", account_id=accts["mb"])
    aeon = line(st, "AEON BIG")
    assert aeon["proposal"]["action"] == "attach" and aeon["proposal"]["needs_decision"]  # never auto
    assert aeon["proposal"]["candidates"][0]["days_apart"] == -1
    for ln in st["lines"]:
        if ln is not aeon and ln["proposal"].get("needs_decision"):
            api.put(
                f"/statement-lines/{ln['id']}/decision",
                {"action": "unknown_money" if ln["direction"] == "credit" else "spend", "params": {}},
            )
    api.put(f"/statement-lines/{aeon['id']}/decision", {"action": "attach", "params": aeon["proposal"]["params"]})
    before = n_postings(db)
    out = api.post(f"/statements/{st['id']}/post", {})
    db.expire_all()
    assert line(out, "AEON BIG")["link"]["kind"] == "matched"
    assert n_postings(db) == before + 2 * 9  # 9 new rows × 2 lines; the AEON row added nothing
    pid = uuid.UUID(aeon["proposal"]["params"]["posting_id"])
    assert ledger.evidence_status(db, pid) == "statement_reconciled"
    # the owner's category for the manual entry is untouched (5130 groceries), and AEON is counted once
    assert code_bal(db, "5130") == D("143.20")
    assert spending(db) == s.october_bank().total("debit")  # every debit taken as spending here; AEON once


# ------------------------------------------------------------------ E2E-09 / C5 one transfer, two statements
@pytest.mark.req("AT-01", "AT-02", "AT-58", "C5", "INV-03")
def test_manual_reload_then_card_and_ewallet_statements_attach_to_one_event(api, accts, db):
    ev = api.post(
        "/transactions",
        {
            "kind": "ewallet_reload",
            "date": "2026-10-04",
            "amount": "200.00",
            "from_account_id": accts["amex"],
            "to_account_id": accts["tng"],
        },
    )
    before = n_postings(db)
    _, card = import_doc(api, (FIX / "reference_card/oct_text.pdf").read_bytes(), "amex.pdf")
    assert card["account_id"] == accts["amex"]
    reload_ = line(card, "TNG DIGITAL")
    assert reload_["proposal"]["action"] == "attach"
    api.put(f"/statement-lines/{reload_['id']}/decision", {"action": "attach", "params": reload_["proposal"]["params"]})
    decide(api, card, "PAYMENT - THANK YOU", "card_repayment", other_account_id=accts["mb"])
    api.post(f"/statements/{card['id']}/post", {})

    tng = s.Spec(
        rows=[s.Row(OCT(4), "RELOAD FROM AMEX", D(200), "credit"), s.Row(OCT(6), "PARKING MBPJ", D(8), "debit")],
        opening=D(10),
        period_start=OCT(1),
        period_end=OCT(31),
    )
    _, tst = import_doc(api, s.bank_csv(tng), "tng.csv", account_id=accts["tng"])
    t_reload = line(tst, "RELOAD FROM AMEX")
    assert t_reload["proposal"]["action"] == "attach"
    api.put(
        f"/statement-lines/{t_reload['id']}/decision", {"action": "attach", "params": t_reload["proposal"]["params"]}
    )
    decide(api, tst, "PARKING", "spend", category_code="5340")
    api.post(f"/statements/{tst['id']}/post", {})
    db.expire_all()
    # both rows point at legs of the one manual event
    assert line(api.get(f"/statements/{card['id']}"), "TNG DIGITAL")["event_id"] == ev["id"]
    assert line(api.get(f"/statements/{tst['id']}"), "RELOAD FROM AMEX")["event_id"] == ev["id"]
    tx = api.get(f"/transactions/{ev['id']}")
    assert tx["effects"]["your_spending"] in ("0.00", "0")
    assert balance(db, accts["tng"]) == D(10) + D(200) - D(8)
    assert integrity.run_checks(db) == []
    # card statement added 6 new rows (×2 lines) + TNG parking (×2); the reload added nothing
    assert n_postings(db) == before + 2 * 6 + 2


# ------------------------------------------------------------------ E2E-10 salary counted once
@pytest.mark.req("AT-86", "AT-129", "INV-07")
def test_imported_salary_links_to_the_payslip_first_record(api, accts, db):
    src = api.post("/income-sources", {"name": "Acme", "deposit_account_id": accts["mb"]})["id"]
    rec = api.post(
        "/income-records",
        {
            "income_source_id": src,
            "pay_period_start": "2026-09-01",
            "pay_period_end": "2026-09-30",
            "breakdown": {
                "earnings": [{"type": "basic", "amount": "5900.00"}],
                "employee_deductions": [
                    {"type": "employee_epf", "amount": "649.00"},
                    {"type": "pcb", "amount": "251.00"},
                ],
            },
        },
    )
    assert Decimal(rec["net_amount"]) == D(5000)
    _, st = import_doc(api, (FIX / "reference_bank/oct_text.pdf").read_bytes(), "oct.pdf")
    sal = line(st, "SALARY ACME")
    assert sal["proposal"]["action"] == "salary" and sal["proposal"]["params"]["record_id"] == rec["id"]
    api.put(f"/statement-lines/{sal['id']}/decision", {"action": "salary", "params": sal["proposal"]["params"]})
    for t, a, p in (
        ("PAYMENT TO AMEX", "card_repayment", {"other_account_id": accts["amex"]}),
        ("TNG EWALLET", "ewallet_reload", {"other_account_id": accts["tng"]}),
        ("DUITNOW", "unknown_money", {}),
        ("TRANSFER FROM FATHER", "unknown_money", {}),
    ):
        decide(api, st, t, a, **p)
    api.post(f"/statements/{st['id']}/post", {})
    db.expire_all()
    from finsight.income.models import IncomeRecord

    recs = db.scalars(select(IncomeRecord)).all()
    assert len(recs) == 1 and recs[0].deposit_event_id == uuid.UUID(
        line(api.get(f"/statements/{st['id']}"), "SALARY ACME")["event_id"]
    )
    assert code_bal(db, "4110") == D(-5900)  # gross salary once
    assert code_bal(db, "1320") == D(0)  # salary due cleared by the imported deposit
    assert code_bal(db, "4199") == D(0)  # no provisional second salary
    assert integrity.run_checks(db) == []


# ------------------------------------------------------------------ E2E-05 / 05b / C2 exceptions stay visible
@pytest.mark.req("FR-IMP-10", "AT-74", "AT-118", "C2")
def test_failed_statement_needs_an_exception_and_stays_distinguishable(api, accts, db):
    doc, st = import_doc(api, (FIX / "faults/bank_broken_running_balance.pdf").read_bytes(), "bad.pdf")
    assert doc["status"] == "drift" and st["readiness"] == "failed"
    assert st["reconciliation_status"] == "unresolved"
    for ln in st["lines"]:
        if ln["proposal"].get("needs_decision"):
            api.put(
                f"/statement-lines/{ln['id']}/decision",
                {"action": "unknown_money" if ln["direction"] == "credit" else "spend", "params": {}},
            )
    r = api.post(f"/statements/{st['id']}/post", {}, expect=409)
    assert r["code"] == "statement_not_reconciled" and "running_balance" in r["failing"]
    out = api.post(f"/statements/{st['id']}/post", {"exception_reason": "bank misprinted one running balance"})
    assert out["reconciliation_status"] == "exception_approved"
    assert out["exception"]["reason"] == "bank misprinted one running balance" and out["exception"]["approved_at"]
    assert any(c["check"] == "running_balance" and c["status"] == "fail" for c in out["validation"])
    listed = api.get(f"/statements?account_id={accts['mb']}")[0]
    assert listed["reconciliation_status"] == "exception_approved"  # never shown as plain "reconciled"


@pytest.mark.req("AT-132", "FR-IMP-08g")
def test_unanchored_csv_needs_explicit_confirmation(api, accts):
    _, st = import_doc(api, (FIX / "reference_bank/oct_no_balances.csv").read_bytes(), "x.csv", account_id=accts["mb"])
    assert st["readiness"] == "unanchored"
    for ln in st["lines"]:
        if ln["proposal"].get("needs_decision"):
            api.put(
                f"/statement-lines/{ln['id']}/decision",
                {"action": "unknown_money" if ln["direction"] == "credit" else "spend", "params": {}},
            )
    assert api.post(f"/statements/{st['id']}/post", {}, expect=409)["code"] == "unanchored_needs_confirmation"
    out = api.post(f"/statements/{st['id']}/post", {"confirm_unanchored": True})
    assert out["reconciliation_status"] == "unanchored_confirmed"


@pytest.mark.req("FR-IMP-11", "FR-IMP-13", "FR-IMP-07")
def test_owner_edits_are_audited_and_revalidate(api, accts, db):
    _, st = import_doc(api, (FIX / "faults/bank_broken_running_balance.pdf").read_bytes(), "bad.pdf")
    row5 = st["lines"][4]
    fixed = str(D(row5["running_balance"]) - D(10))
    out = api.send("PATCH", f"/statement-lines/{row5['id']}", json={"running_balance": fixed})
    assert out["readiness"] == "ready"
    edited = out["lines"][4]
    assert edited["edited"] and edited["extracted"]["running_balance"] == row5["running_balance"]  # original kept
    assert edited["raw_text"] and edited["page"] == 1  # provenance kept
    from finsight.security.models import AuditEvent

    assert db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.kind == "statement_line_edit")) == 1


# ------------------------------------------------------------------ E2E-06 AI fallback
class StubProvider:
    name = "stub"

    def __init__(self, result: dict):
        self.result, self.calls = result, 0

    def extract_statement(self, data, mime, local_text=None, feedback=None):
        self.local_text = local_text
        self.calls += 1
        return self.result, {"in": 1000, "out": 200}


@pytest.fixture
def ai_on(monkeypatch, api):
    from finsight.core.config import get_settings

    monkeypatch.setenv("FINSIGHT_AI_ENABLED", "true")
    monkeypatch.setenv("FINSIGHT_ANTHROPIC_API_KEY", "test-key-not-real")
    get_settings.cache_clear()
    api.send("PATCH", "/settings", json={"ai_enabled": True})
    from finsight.imports import ai

    yield ai
    ai.set_provider_for_tests(None)
    get_settings.cache_clear()


@pytest.mark.req("AT-121", "FR-IMP-04f", "AT-73", "FR-IMP-04c")
def test_drift_is_never_sent_to_claude_without_approval(api, accts, ai_on):
    est = s.october_bank()
    stub = StubProvider(
        {
            "statement_type": "bank",
            "account_masked": "1234",
            "period_start": "2026-10-01",
            "period_end": "2026-10-31",
            "opening_balance": str(est.opening),
            "closing_balance": str(est.closing),
            "lines": [
                {
                    "txn_date": r.on.isoformat(),
                    "description": r.desc,
                    "amount": str(r.amount),
                    "direction": r.direction,
                    "page": 1,
                }
                for r in est.rows
            ],
        }
    )
    ai_on.set_provider_for_tests(stub)
    api.send("PATCH", "/settings", json={"unknown_layout_ai": "auto"})  # even on auto, drift must ask
    doc, _ = import_doc(api, (FIX / "faults/bank_layout_drift.pdf").read_bytes(), "drift.pdf")
    assert doc["status"] == "drift" and stub.calls == 0
    api.post(f"/documents/{doc['id']}/ai-consent", {"approve": True})
    work()
    doc = api.get(f"/documents/{doc['id']}")
    assert (doc["status"], doc["tier"], doc["ai_calls"], stub.calls) == ("staged", "T3", 1, 1)
    st = api.get(f"/statements/{doc['statement_id']}")
    assert st["tier"] == "T3" and st["readiness"] == "ready" and st["status"] == "staged"  # reviewed, not posted


@pytest.mark.req("AT-24", "AT-23", "FR-IMP-04c")
def test_invalid_ai_output_is_retried_once_then_manual(api, accts, ai_on):
    stub = StubProvider({"statement_type": "bank", "lines": [{"txn_date": "not a date"}]})
    ai_on.set_provider_for_tests(stub)
    doc, _ = import_doc(api, (FIX / "faults/bank_layout_drift.pdf").read_bytes(), "drift.pdf")
    api.post(f"/documents/{doc['id']}/ai-consent", {"approve": True})
    work()
    doc = api.get(f"/documents/{doc['id']}")
    assert doc["status"] == "needs_manual" and stub.calls == 2 and doc["statement_id"] is None


@pytest.mark.req("AT-78", "FR-IMP-04b", "FR-IMP-04g")
def test_unknown_layout_with_ai_off_goes_to_manual_without_any_call(api, accts, no_network):
    from fpdf import FPDF

    p = FPDF()
    p.add_page()
    p.set_font("Helvetica", size=10)
    for i in range(12):
        p.text(20, 20 + 8 * i, f"Unrecognised statement layout line {i} with plenty of text")
    doc, st = import_doc(api, bytes(p.output()), "other.pdf")
    assert doc["status"] == "needs_manual" and st is None and doc["ai_calls"] == 0
    assert api.post(f"/documents/{doc['id']}/ai-consent", {"approve": True}, expect=409)["code"] == "ai_disabled"
    # T4: owner enters the rows by hand
    man = api.post(
        f"/documents/{doc['id']}/manual-statement",
        {
            "account_id": accts["cimb"],
            "opening_balance": "500.00",
            "closing_balance": "480.00",
            "period_start": "2026-10-01",
            "period_end": "2026-10-31",
        },
    )
    out = api.post(
        f"/statements/{man['id']}/lines",
        {"txn_date": "2026-10-09", "description": "PETRONAS", "amount": "20.00", "direction": "debit"},
    )
    assert out["readiness"] == "ready" and out["tier"] == "T4"
    assert not no_network


# ------------------------------------------------------------------ E2E-14 worker behaviour
@pytest.mark.req("AT-25", "FR-IMP-14")
def test_worker_crash_recovery_transient_retry_and_cancel(api, accts, db, monkeypatch):
    from finsight.imports import ocr

    a = api.upload((FIX / "reference_bank/oct_text.pdf").read_bytes(), "a.pdf")
    # a worker claimed it and died: lease expired → claimed again
    job = db.scalar(select(ImportJob).where(ImportJob.document_id == uuid.UUID(a["id"])))
    job.state, job.attempts, job.lease_until = "running", 1, datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    # first real attempt hits a transient OCR failure → requeued with backoff
    real = jobs.extract.extract
    boom = {"n": 0}

    def flaky(*args, **kw):
        if boom["n"] == 0:
            boom["n"] += 1
            raise ocr.OcrFailed("tesseract crashed")
        return real(*args, **kw)

    monkeypatch.setattr(jobs.extract, "extract", flaky)
    assert jobs.run_one()
    db.expire_all()
    job = db.get(ImportJob, job.id)
    assert (job.state, job.attempts, job.error_code) == ("queued", 2, "transient")
    job.run_after = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    work()
    assert api.get(f"/documents/{a['id']}")["status"] == "staged"
    # cancel before it runs
    b = api.upload((FIX / "reference_card/oct_text.pdf").read_bytes(), "b.pdf")
    api.post(f"/documents/{b['id']}/cancel")
    assert work() == 0 and api.get(f"/documents/{b['id']}")["status"] == "cancelled"
    api.post(f"/documents/{b['id']}/retry")
    work()
    assert api.get(f"/documents/{b['id']}")["status"] == "staged"


@pytest.mark.req("FR-IMP-14", "AT-25")
def test_cancel_during_ocr_kills_the_subprocess(monkeypatch):
    from finsight.imports import ocr

    scan = (FIX / "reference_bank/oct_scan.pdf").read_bytes()
    with pytest.raises(ocr.OcrCancelled):
        ocr.ocr_pdf(scan, cancelled=lambda: True)


# ------------------------------------------------------------------ E2E-15 access control
@pytest.mark.req("AT-27", "AT-127", "AT-79")
def test_documents_need_a_session_and_opaque_ids(api, accts, client):  # noqa: F811
    doc = api.upload((FIX / "reference_bank/oct_text.pdf").read_bytes(), "a.pdf")
    ok = client.get(f"{API}/documents/{doc['id']}/pages/1")
    assert ok.status_code == 200 and ok.headers["cache-control"] == "no-store"
    assert client.get(f"{API}/documents/{uuid.uuid4()}/pages/1").status_code == 404
    client.post(f"{API}/auth/logout", headers=write_headers(client))
    for path in (f"/documents/{doc['id']}/pages/1", f"/documents/{doc['id']}", "/documents", "/statements"):
        r = client.get(API + path)
        assert r.status_code == 401 and r.headers["cache-control"] == "no-store", path
    r = client.post(f"{API}/documents", files={"file": ("x.pdf", b"%PDF-1.4", "application/pdf")})
    assert r.status_code in (401, 403)


# ------------------------------------------------------------------ E2E-13 controlled correction (INV-09b, AT-154)
def _post_all_default(api, st):
    st = api.get(f"/statements/{st['id']}")  # current decisions
    for ln in st["lines"]:
        if ln["proposal"].get("needs_decision") and not ln["decision"]:
            api.put(
                f"/statement-lines/{ln['id']}/decision",
                {"action": "unknown_money" if ln["direction"] == "credit" else "spend", "params": {}},
            )
    return api.post(f"/statements/{st['id']}/post", {})


@pytest.mark.req("AT-154", "INV-09b", "INV-08")
def test_wrong_imported_row_is_corrected_by_reversal_plus_replacement(api, accts, db):
    _, st = import_doc(api, (FIX / "reference_bank/oct_balances.csv").read_bytes(), "a.csv", account_id=accts["mb"])
    out = _post_all_default(api, st)  # "TNG EWALLET RELOAD" wrongly posted as spending
    row = line(out, "TNG EWALLET")
    assert api.post(f"/transactions/{row['event_id']}/reverse", {"reason": "oops"}, expect=409)["code"] == (
        "reconciled_cash"
    )
    db.expire_all()
    mb_before, spend_before = balance(db, accts["mb"]), spending(db)
    fixed = api.post(
        f"/statement-lines/{row['id']}/correct",
        {
            "action": "ewallet_reload",
            "params": {"other_account_id": accts["tng"]},
            "reason": "this was a TNG reload, not spending",
        },
    )
    db.expire_all()
    new = line(fixed, "TNG EWALLET")
    assert new["event_id"] != row["event_id"] and new["link"]["kind"] == "created"
    assert balance(db, accts["mb"]) == mb_before  # the bank line is exactly as the statement says
    assert spending(db) == spend_before - D(200)
    assert balance(db, accts["tng"]) == D(10) + D(200)
    assert fixed["ledger_check"]["status"] == "agrees"
    old = api.get(f"/transactions/{row['event_id']}")
    assert old["reversed"]  # history kept: original + mirror, never edited (INV-08)
    assert integrity.run_checks(db) == []


@pytest.mark.req("AT-154", "INV-09b", "D6")
def test_wrong_match_is_unmatched_and_the_manual_entry_is_unverified_again(api, accts, db):
    manual = api.post(
        "/transactions",
        {
            "kind": "spend",
            "date": "2026-10-08",
            "amount": "143.20",
            "from_account_id": accts["mb"],
            "category_code": "5130",
            "description": "AEON",
        },
    )
    _, st = import_doc(api, (FIX / "reference_bank/oct_balances.csv").read_bytes(), "a.csv", account_id=accts["mb"])
    aeon = line(st, "AEON BIG")
    api.put(f"/statement-lines/{aeon['id']}/decision", {"action": "attach", "params": aeon["proposal"]["params"]})
    out = _post_all_default(api, st)
    pid = uuid.UUID(aeon["proposal"]["params"]["posting_id"])
    assert ledger.evidence_status(db, pid) == "statement_reconciled"
    fixed = api.post(
        f"/statement-lines/{line(out, 'AEON BIG')['id']}/correct",
        {"action": "spend", "params": {"category_code": "5210"}, "reason": "different purchase, same amount"},
    )
    db.expire_all()
    assert ledger.evidence_status(db, pid) == "unverified_manual"
    assert line(fixed, "AEON BIG")["event_id"] != manual["id"]
    assert fixed["ledger_check"]["status"] == "differs"  # the manual entry is now extra; shown, never plugged
    assert integrity.run_checks(db) == []


@pytest.mark.req("AT-154", "INV-09c")
def test_manual_entry_with_wrong_amount_is_replaced_in_one_correction_group(api, accts, db):
    manual = api.post(
        "/transactions",
        {
            "kind": "spend",
            "date": "2026-10-02",
            "amount": "25.00",
            "from_account_id": accts["mb"],
            "category_code": "5110",
            "description": "Grab food",
        },
    )
    _, st = import_doc(api, (FIX / "reference_bank/oct_balances.csv").read_bytes(), "a.csv", account_id=accts["mb"])
    grab = line(st, "GRAB FOOD")
    assert grab["proposal"]["action"] == "spend"  # 25.00 ≠ 25.50, so never proposed as a match
    pid = (
        manual["journals"][0]["lines"][1]["posting_id"]
        if manual["journals"][0]["lines"][1]["account_code"] not in ("5110",)
        else manual["journals"][0]["lines"][0]["posting_id"]
    )
    api.put(
        f"/statement-lines/{grab['id']}/decision",
        {
            "action": "replace",
            "params": {"posting_id": pid, "then": {"action": "spend", "params": {"category_code": "5110"}}},
        },
    )
    out = _post_all_default(api, st)
    db.expire_all()
    assert api.get(f"/transactions/{manual['id']}")["reversed"]
    assert code_bal(db, "5110") == D("25.50")
    assert out["ledger_check"]["status"] == "agrees"
    assert integrity.run_checks(db) == []


@pytest.mark.req("C5", "AT-154")
def test_correction_refused_while_another_statement_evidences_the_transaction(api, accts, db):
    _, card = import_doc(api, (FIX / "reference_card/oct_text.pdf").read_bytes(), "amex.pdf")
    decide(api, card, "PAYMENT - THANK YOU", "card_repayment", other_account_id=accts["mb"])
    decide(api, card, "TNG DIGITAL", "ewallet_reload", other_account_id=accts["tng"])
    api.post(f"/statements/{card['id']}/post", {})
    _, bank = import_doc(api, (FIX / "reference_bank/oct_balances.csv").read_bytes(), "a.csv", account_id=accts["mb"])
    pay = line(bank, "PAYMENT TO AMEX")
    assert pay["proposal"]["action"] == "attach"  # the card statement already created the repayment (C5)
    api.put(f"/statement-lines/{pay['id']}/decision", {"action": "attach", "params": pay["proposal"]["params"]})
    _post_all_default(api, api.get(f"/statements/{bank['id']}"))
    card_pay = line(api.get(f"/statements/{card['id']}"), "PAYMENT - THANK YOU")
    r = api.post(
        f"/statement-lines/{card_pay['id']}/correct",
        {"action": "refund", "params": {}, "reason": "trying to change it"},
        expect=409,
    )
    assert r["code"] == "evidenced_elsewhere"


# ------------------------------------------------------------------ E2E-12 card statement → card cycle (AT-136)
@pytest.mark.req("AT-136", "CR-001", "FR-CC-15", "FR-LED-12")
def test_imported_card_statement_becomes_the_cycle_actuals(api, accts, db):
    from finsight.accounts.models import ReportedFigure
    from finsight.cards.models import CardCycle, CardCycleComponent, CardCycleRevision

    manual = api.post(
        f"/cards/{accts['amex']}/cycles",
        {
            "statement_date": "2026-10-25",
            "due_date": "2026-11-15",
            "statement_balance": "1500.00",
            "minimum_due": "75.00",
        },
    )
    _, card = import_doc(api, (FIX / "reference_card/oct_text.pdf").read_bytes(), "amex.pdf")
    decide(api, card, "PAYMENT - THANK YOU", "card_repayment", other_account_id=accts["mb"])
    decide(api, card, "TNG DIGITAL", "ewallet_reload", other_account_id=accts["tng"])
    out = api.post(f"/statements/{card['id']}/post", {})
    assert out["ledger_check"]["card_cycle"] == "recorded" and out["ledger_check"]["status"] == "agrees"
    db.expire_all()
    c = db.scalar(select(CardCycle).where(CardCycle.card_account_id == uuid.UUID(accts["amex"])))
    spec = s.october_card()
    assert (c.source, c.verified, c.statement_balance, c.minimum_due) == ("statement", True, spec.closing, D(50))
    assert manual and db.scalar(select(func.count()).select_from(CardCycle)) == 1  # replaced, not duplicated
    rev = db.scalar(select(CardCycleRevision).where(CardCycleRevision.card_cycle_id == c.id))
    assert rev.previous["minimum_due"] == "75.00"  # the earlier figure (variance) is kept
    comps = {
        x.component: x.amount
        for x in db.scalars(select(CardCycleComponent).where(CardCycleComponent.card_cycle_id == c.id))
    }
    assert comps["purchases"] == D("349.90") and comps["fees"] == D("10.00") and comps["payments"] == D(1200)
    rf = db.scalar(select(ReportedFigure).where(ReportedFigure.source == "statement"))
    assert rf.kind == "statement_balance" and rf.amount == spec.closing and rf.document_id is not None


@pytest.mark.req("CR-F12")
def test_reversed_credit_never_reduces_card_remaining_due(api, accts, db):
    api.send("PATCH", "/settings", json={"card_remaining_due_counts_credits": True})
    api.post(
        f"/cards/{accts['amex']}/cycles",
        {
            "statement_date": "2026-10-25",
            "due_date": "2026-11-15",
            "statement_balance": "1500.00",
            "minimum_due": "75.00",
        },
    )
    before = api.get(f"/cards/{accts['amex']}")
    ref = api.post(
        "/transactions",
        {
            "kind": "refund",
            "date": "2026-10-27",
            "amount": "100.00",
            "to_account_id": accts["amex"],
            "description": "Refund",
        },
    )
    with_refund = api.get(f"/cards/{accts['amex']}")
    api.post(f"/transactions/{ref['id']}/reverse", {"reason": "refund bounced"})
    after = api.get(f"/cards/{accts['amex']}")
    due = lambda v: [c["remaining_due"] for c in v["cycles"]]  # noqa: E731
    assert due(with_refund) != due(before)  # the option is read (it was ignored before CR-F12)
    assert due(after) == due(before)  # and a reversed refund no longer reduces what's due


@pytest.mark.req("D-12", "C3", "INV-02")
def test_identical_rows_on_a_boundary_day_without_balances_are_never_silently_dropped(api, accts, db):
    """Two identical RM12.00 coffees on 10 Oct: the first export ends on 10 Oct with one of them, the second
    starts on 10 Oct with the other. Without printed balances the second can't be proven a duplicate."""
    coffee = lambda: s.Row(OCT(10), "ZUS COFFEE", D(12), "debit")  # noqa: E731
    a = s.Spec(
        rows=[s.Row(OCT(9), "AEON", D(30), "debit"), coffee()], opening=D(0), period_start=OCT(9), period_end=OCT(10)
    )
    b = s.Spec(
        rows=[coffee(), s.Row(OCT(11), "SHELL", D(50), "debit")], opening=D(0), period_start=OCT(10), period_end=OCT(11)
    )
    _, sa = import_doc(api, s.bank_csv(a, balances=False), "a.csv", account_id=accts["cimb"])
    for ln in sa["lines"]:
        api.put(f"/statement-lines/{ln['id']}/decision", {"action": "spend", "params": {}})
    api.post(f"/statements/{sa['id']}/post", {"confirm_unanchored": True})
    _, sb = import_doc(api, s.bank_csv(b, balances=False), "b.csv", account_id=accts["cimb"])
    c = line(sb, "ZUS COFFEE")
    assert c["state"] == "duplicate" and c["proposal"]["needs_decision"]  # asked, not assumed
    assert "can't be told apart" in c["proposal"]["why"]
    # the owner knows it was a second coffee
    api.put(
        f"/statement-lines/{c['id']}/decision",
        {"action": "spend", "params": {}, "override_reason": "second coffee for a colleague"},
    )
    api.put(f"/statement-lines/{line(sb, 'SHELL')['id']}/decision", {"action": "spend", "params": {}})
    api.post(f"/statements/{sb['id']}/post", {"confirm_unanchored": True})
    db.expire_all()
    assert balance(db, accts["cimb"]) == D(500) - D(30) - D(12) - D(12) - D(50)


@pytest.mark.req("D-12", "C3")
def test_identical_rows_with_different_balances_are_different_transactions(api, accts, db):
    a = s.Spec(
        rows=[s.Row(OCT(10), "ZUS COFFEE", D(12), "debit")], opening=D(100), period_start=OCT(1), period_end=OCT(10)
    )
    b = s.Spec(
        rows=[s.Row(OCT(10), "ZUS COFFEE", D(12), "debit")], opening=D(88), period_start=OCT(10), period_end=OCT(20)
    )
    _, sa = import_doc(api, s.bank_csv(a), "a.csv", account_id=accts["cimb"])
    api.put(f"/statement-lines/{sa['lines'][0]['id']}/decision", {"action": "spend", "params": {}})
    api.post(f"/statements/{sa['id']}/post", {})
    _, sb = import_doc(api, s.bank_csv(b), "b.csv", account_id=accts["cimb"])
    assert sb["lines"][0]["state"] == "staged"  # balance 76.00 ≠ 88.00: a second coffee, not a duplicate


@pytest.mark.req("AT-103", "FR-FX")
def test_foreign_card_row_posts_settled_myr_and_fx_fee_separately(api, accts, db):
    spec = s.Spec(
        rows=[
            s.Row(OCT(3), "AMAZON US USD 10.00", D("47.20"), "debit", "purchase"),
            s.Row(OCT(3), "FX FEE", D("0.47"), "debit"),
        ],
        opening=D(0),
        period_start=OCT(1),
        period_end=OCT(25),
        kind="card",
        last4="5678",
    )
    _, st = import_doc(api, s.render(spec), "fx.pdf")
    amz, fee = line(st, "AMAZON"), line(st, "FX FEE")
    assert (amz["original_currency"], amz["original_amount"], amz["amount"]) == ("USD", "10.00", "47.20")
    assert amz["fx_rate_derived"] == "4.7200"  # from the statement's own figures, never a market rate
    assert fee["line_type"] == "fx_fee" and fee["proposal"]["action"] == "charge"
    assert fee["proposal"]["params"]["account_code"] == "5960"
    api.post(f"/statements/{st['id']}/post", {})
    db.expire_all()
    assert code_bal(db, "5599") == D("47.20")  # spending at settled MYR, never an invented rate
    assert code_bal(db, "5960") == D("0.47")  # FX fee separate, a financing cost


@pytest.mark.req("D-16", "C3", "INV-02")
@pytest.mark.parametrize("overlap", [0, 1])
def test_repeated_purchase_at_the_same_balance_is_not_a_duplicate(api, db, overlap):
    """D-16 (found by the property test): buy 0.01, refund 0.01, buy 0.01 on one day. The second purchase repeats
    the first's date, amount, description AND running balance. Only the balance-anchored overlap may count as
    duplicate, so the second purchase must be posted."""
    rows = [
        s.Row(OCT(1), "GRAB FOOD KL", D("0.01"), "debit"),
        s.Row(OCT(1), "GRAB FOOD KL", D("0.01"), "credit"),
        s.Row(OCT(1), "GRAB FOOD KL", D("0.01"), "debit"),
    ]
    full = s.Spec(rows=rows, opening=D(0), period_start=OCT(1), period_end=OCT(1))
    acct = api.post("/accounts", {"kind": "bank", "nickname": "Repeat test"})["id"]
    a = s.Spec(rows=rows[:1], opening=D(0), period_start=OCT(1), period_end=OCT(1))
    b = s.Spec(
        rows=rows[1 - overlap :],
        opening=D(0) if overlap else full.balances()[0],
        period_start=OCT(1),
        period_end=OCT(1),
    )
    for spec, name in ((a, "a.csv"), (b, "b.csv")):
        _, st = import_doc(api, s.bank_csv(spec), name, account_id=acct)
        assert st["readiness"] == "ready", st["validation"]
        for i, ln in enumerate(st["lines"]):
            if ln["proposal"].get("action") and not ln["proposal"].get("needs_decision"):
                continue
            body = {"action": "unknown_money" if ln["direction"] == "credit" else "spend", "params": {}}
            if ln["state"] == "duplicate":  # ambiguous on one day: Finsight asks; the owner knows
                assert name == "b.csv"
                if i < overlap:
                    body = {"action": "attach", "params": ln["proposal"]["params"]}
                else:
                    body["override_reason"] = "second purchase, not the same one"
            api.put(f"/statement-lines/{ln['id']}/decision", body)
        out = api.post(f"/statements/{st['id']}/post", {})
        assert out["ledger_check"]["status"] == "agrees", out["ledger_check"]
        if name == "b.csv":
            assert sum(1 for ln in out["lines"] if ln["link"]["kind"] == "duplicate") == overlap
    db.expire_all()
    assert balance(db, acct) == full.closing == D("-0.01")


@pytest.mark.req("NFR-AI-04", "NFR-AI-03")
def test_ai_result_is_cached_and_never_resent(api, accts, ai_on, db):
    est = s.october_bank()
    stub = StubProvider(
        {
            "statement_type": "bank",
            "account_masked": "1234",
            "period_start": "2026-10-01",
            "period_end": "2026-10-31",
            "opening_balance": str(est.opening),
            "closing_balance": str(est.closing),
            "lines": [
                {
                    "txn_date": r.on.isoformat(),
                    "description": r.desc,
                    "amount": str(r.amount),
                    "direction": r.direction,
                    "page": 1,
                }
                for r in est.rows
            ],
        }
    )
    ai_on.set_provider_for_tests(stub)
    doc, _ = import_doc(api, (FIX / "faults/bank_layout_drift.pdf").read_bytes(), "drift.pdf")
    api.post(f"/documents/{doc['id']}/ai-consent", {"approve": True})
    work()
    assert stub.calls == 1
    usage = api.get("/imports/settings")["ai_usage"]
    assert usage["tokens"] == 1200 and usage["cap"] == 2000000 and usage["cost_usd"] is None  # no guessed prices
    # the owner retries the document: the cached result is reused, nothing is sent again
    d = db.get(Document, uuid.UUID(doc["id"]))
    for st in db.scalars(select(Statement).where(Statement.document_id == d.id)):
        db.delete(st)
    d.status = "uploaded"
    db.add(ImportJob(document_id=d.id, stage="ai_extract"))
    db.commit()
    work()
    assert stub.calls == 1 and api.get(f"/documents/{doc['id']}")["status"] == "staged"


@pytest.mark.req("NFR-AI-03")
def test_monthly_ai_cap_stops_calls(api, accts, ai_on):
    stub = StubProvider({"statement_type": "bank", "lines": []})
    ai_on.set_provider_for_tests(stub)
    api.send("PATCH", "/settings", json={"ai_monthly_token_cap": 0})
    doc, _ = import_doc(api, (FIX / "faults/bank_layout_drift.pdf").read_bytes(), "drift.pdf")
    api.post(f"/documents/{doc['id']}/ai-consent", {"approve": True})
    work()
    d = api.get(f"/documents/{doc['id']}")
    assert stub.calls == 0 and (d["status"], d["error_code"]) == ("needs_manual", "ai_cap_reached")
    assert (
        api.send("PATCH", "/settings", json={"ai_monthly_token_cap": "lots"}, expect=422)["code"] == "setting_invalid"
    )


@pytest.mark.req("FR-UI-08", "FR-DATA-03", "FR-DATA-04", "FR-IMP-07")
def test_transactions_show_verification_and_link_back_to_the_statement_row(api, accts):
    manual = api.post(
        "/transactions",
        {
            "kind": "spend",
            "date": "2026-10-20",
            "amount": "5.00",
            "from_account_id": accts["mb"],
            "description": "Cash snack",
        },
    )
    assert manual["evidence"] == "unverified" and manual["sources"] == []
    _, st = import_doc(api, (FIX / "reference_bank/oct_text.pdf").read_bytes(), "oct.pdf")
    for ln in st["lines"]:
        if ln["proposal"].get("needs_decision"):
            api.put(
                f"/statement-lines/{ln['id']}/decision",
                {"action": "unknown_money" if ln["direction"] == "credit" else "spend", "params": {}},
            )
    out = api.post(f"/statements/{st['id']}/post", {})
    grab = line(out, "GRAB FOOD")
    t = api.get(f"/transactions/{grab['event_id']}")
    assert t["evidence"] == "statement"
    src = t["sources"][0]
    assert (src["statement_id"], src["page"], src["line_no"]) == (st["id"], 1, grab["line_no"])
    assert "GRAB FOOD" in src["printed"] and src["reconciliation_status"] == "reconciled"
    listed = {x["id"]: x["evidence"] for x in api.get("/transactions")}
    assert listed[manual["id"]] == "unverified" and listed[grab["event_id"]] == "statement"
