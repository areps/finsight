"""Regression tests for the independent Phase 1 code review (docs/qa/phase-1-code-review.md, CR-F1..F19).
Each test reproduces the reviewer's failure scenario and asserts the corrected behaviour."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from finsight.accounts import service as accounts
from finsight.commitments import service as commitments
from finsight.core.errors import AppError
from finsight.funds import service as funds
from finsight.income import service as income
from finsight.income.models import IncomeRecord
from finsight.ledger import service as ledger
from finsight.ledger.service import JournalDraft, Line
from finsight.loans import service as loans
from finsight.reports import service as reports
from finsight.transactions import service as tx
from tests.test_api_security import PW, login, write_headers

D = lambda x: Decimal(str(x)).quantize(Decimal("0.01"))  # noqa: E731
OCT = lambda dd: date(2026, 10, dd)  # noqa: E731


def code_of(fn):
    with pytest.raises(AppError) as e:
        fn()
    return e.value.code


def code_bal(db, code, **kw):
    return ledger.balance(db, ledger.account_by_code(db, code).id, **kw)


@pytest.fixture
def acc(db):
    a = {
        "mb": accounts.create_account(
            db, kind="bank", nickname="Maybank", opening_balance=D(5000), opening_date=OCT(1)
        ),
        "cimb": accounts.create_account(db, kind="bank", nickname="CIMB", opening_balance=D(500), opening_date=OCT(1)),
        "tng": accounts.create_account(db, kind="ewallet", nickname="TNG"),
        "amex": accounts.create_account(db, kind="credit_card", nickname="AMEX"),
        "hl": accounts.create_account(
            db, kind="loan", loan_type="housing", nickname="Housing", opening_balance=D(100000), opening_date=OCT(1)
        ),
    }
    db.commit()
    return a


def _zus(db, acc):
    ev, _ = tx.shared_purchase(
        db,
        on=OCT(8),
        total=D(60),
        paid_from_account_id=acc["amex"].id,
        category_code="5120",
        my_share=D(12),
        merchant="ZUS Coffee",
        others=[{"name": "Ben", "amount": D(48)}],
    )
    return ev, accounts.get_or_create_counterparty(db, "Ben")


@pytest.mark.req("CR-F1", "FR-SHARE-08", "INV-09c")
def test_reversed_payback_reopens_what_is_owed(db, acc):
    purchase, ben = _zus(db, acc)
    pay, _ = tx.reimbursement_received(db, on=OCT(9), amount=D(48), to_account_id=acc["mb"].id, counterparty_id=ben.id)
    assert reports.reimbursements(db)["outstanding"] == D(0)
    tx.reverse_event(db, pay.id, "bounced transfer", OCT(10))
    assert code_bal(db, "1310", counterparty_id=ben.id) == D(48)
    assert reports.reimbursements(db)["outstanding"] == D(48)
    assert reports.people_owing(db)[0]["outstanding"] == D(48)
    # the purchase is no longer blocked by a payback that was undone
    tx.reverse_event(db, purchase.id, "wrong entry", OCT(10))
    assert code_bal(db, "1310", counterparty_id=ben.id) == D(0)


@pytest.mark.req("CR-F2", "INV-12")
def test_allocated_loan_payment_cannot_be_reversed_until_breakdown_is(db, acc):
    pay, _ = loans.loan_payment(
        db, on=OCT(27), amount=D(1300), loan_account_id=acc["hl"].id, from_account_id=acc["mb"].id
    )
    alloc, _ = loans.allocate(
        db, on=OCT(28), loan_account_id=acc["hl"].id, split={"principal": D(1000), "interest_profit": D(300)}
    )
    assert code_of(lambda: tx.reverse_event(db, pay.id, "wrong", OCT(29))) == "loan_payment_allocated"
    tx.reverse_event(db, alloc.id, "wrong split", OCT(29))
    tx.reverse_event(db, pay.id, "wrong", OCT(29))
    assert accounts.account_balance(db, acc["hl"]) == D(100000)
    assert loans.awaiting(db, acc["hl"]) == D(0) and code_bal(db, "5940") == D(0)
    assert accounts.account_balance(db, acc["mb"]) == D(5000)


def _breakdown(gross, epf, pcb):
    return {
        "earnings": [{"type": "basic", "amount": D(gross)}],
        "employee_deductions": [{"type": "employee_epf", "amount": D(epf)}, {"type": "pcb", "amount": D(pcb)}],
    }


@pytest.mark.req("CR-F3", "INV-07", "INV-09c")
def test_reverse_salary_after_payslip_revision_provisional_path(db, acc):
    src = income.create_source(db, name="Acme", employer="Acme", deposit_account_id=acc["mb"].id)
    rec = income.create_record(
        db,
        source_id=src.id,
        period_start=OCT(1),
        period_end=OCT(31),
        deposit={"account_id": acc["mb"].id, "date": OCT(25), "amount": D(4330)},
    )
    income.add_breakdown(db, rec.id, _breakdown(5000, 550, 120))
    income.add_breakdown(db, rec.id, _breakdown(5000, 500, 170))  # revision
    tx.reverse_event(db, rec.deposit_event_id, "entered against the wrong month", OCT(30))
    for c in ("4110", "4199", "1410", "5850"):
        assert code_bal(db, c) == D(0), c
    assert accounts.account_balance(db, acc["mb"]) == D(5000)
    assert db.get(IncomeRecord, rec.id) is None  # the period can be entered again
    income.create_record(
        db,
        source_id=src.id,
        period_start=OCT(1),
        period_end=OCT(31),
        deposit={"account_id": acc["mb"].id, "date": OCT(25), "amount": D(4330)},
    )


@pytest.mark.req("CR-F3", "CR-F18", "INV-07")
def test_reverse_deposit_after_payslip_first_revision_keeps_latest_payslip(db, acc):
    src = income.create_source(db, name="Acme", employer="Acme", deposit_account_id=acc["mb"].id)
    rec = income.create_record(
        db, source_id=src.id, period_start=OCT(1), period_end=OCT(31), breakdown=_breakdown(5000, 550, 120)
    )
    income.link_deposit(db, rec.id, {"account_id": acc["mb"].id, "date": OCT(25), "amount": D(4330)})
    income.add_breakdown(db, rec.id, _breakdown(5000, 500, 170))  # revision after the deposit
    payslip_events = db.execute(
        __import__("sqlalchemy").text("select count(*) from transaction_event where kind = 'payslip'")
    ).scalar()
    assert payslip_events == 1  # CR-F18: a revision does not create a second payslip event
    tx.reverse_event(db, rec.deposit_event_id, "duplicate deposit", OCT(30))
    db.refresh(rec)
    assert rec.deposit_event_id is None and rec.status == "breakdown"
    assert code_bal(db, "1410") == D(500) and code_bal(db, "5850") == D(170)  # latest payslip, not rev 1
    assert code_bal(db, "1320") == D(4330)  # salary due again
    income.link_deposit(db, rec.id, {"account_id": acc["mb"].id, "date": OCT(26), "amount": D(4330)})
    assert code_bal(db, "1320") == D(0)


@pytest.mark.req("CR-F3")
def test_payslip_cannot_be_reversed_while_its_deposit_is_linked(db, acc):
    src = income.create_source(db, name="Acme", employer="Acme", deposit_account_id=acc["mb"].id)
    rec = income.create_record(
        db, source_id=src.id, period_start=OCT(1), period_end=OCT(31), breakdown=_breakdown(5000, 550, 120)
    )
    payslip = db.execute(
        __import__("sqlalchemy").text("select id from transaction_event where kind = 'payslip'")
    ).scalar()
    income.link_deposit(db, rec.id, {"account_id": acc["mb"].id, "date": OCT(25), "amount": D(4330)})
    assert code_of(lambda: tx.reverse_event(db, payslip, "wrong", OCT(30))) == "deposit_linked"


@pytest.mark.req("CR-F4", "INV-09c")
def test_reversed_transaction_cannot_be_recategorised(db, acc):
    ev, _ = tx.spend(
        db, on=OCT(2), amount=D(60), from_account_id=acc["mb"].id, category_code="5110", description="Lunch"
    )
    tx.reverse_event(db, ev.id, "wrong", OCT(3))
    assert code_of(lambda: tx.recategorise(db, ev.id, "5120", OCT(3))) == "already_reversed"
    assert code_bal(db, "5110") == D(0) and code_bal(db, "5120") == D(0)


@pytest.mark.req("CR-F5", "FR-SHARE-08")
def test_payback_against_reversed_purchase_is_refused(db, acc):
    purchase, ben = _zus(db, acc)
    portion = tx.open_portions(db, ben.id)[0]
    tx.reverse_event(db, purchase.id, "wrong", OCT(9))
    assert tx.open_portions(db, ben.id) == []
    pay = lambda **kw: tx.reimbursement_received(  # noqa: E731
        db, on=OCT(9), amount=D(48), to_account_id=acc["mb"].id, counterparty_id=ben.id, **kw
    )
    assert code_of(pay) == "exceeds_outstanding"
    assert code_of(lambda: pay(settles=[{"portion_id": portion.id, "amount": D(48)}])) == "portion_invalid"
    assert code_bal(db, "1310", counterparty_id=ben.id) == D(0)


@pytest.mark.req("CR-F6", "FR-PASS-09", "FR-PASS-10")
def test_reversed_classification_reopens_unresolved_money(db, acc):
    f, _, _ = funds.receive_unknown(
        db, on=OCT(12), amount=D(3000), to_account_id=acc["mb"].id, from_name="Father", note=None
    )
    out, _ = funds.spend_from_fund(
        db, f.id, on=OCT(13), amount=D(2800), from_account_id=acc["mb"].id, description="Law firm"
    )
    posting = funds.unattached_outflows(db, f)[0]
    cls_ev, _, _ = funds.classify(
        db,
        f.id,
        on=OCT(14),
        as_="held_for_others",
        person="Father",
        outflows=[{"posting_id": str(posting.id), "as": "on_behalf"}],
    )
    assert db.get(type(f), f.id).status == "resolved"
    tx.reverse_event(db, cls_ev.id, "classified wrongly", OCT(15))
    assert db.get(type(f), f.id).status == "open"
    assert any(x["id"] == str(f.id) for x in funds.list_funds(db))
    assert [p.id for p in funds.unattached_outflows(db, f)] == [posting.id]  # outflow can be attached again
    funds.classify(
        db,
        f.id,
        on=OCT(16),
        as_="owned_gift_free",
        person="Father",
        outflows=[{"posting_id": str(posting.id), "as": "my_expense", "category_code": "5590"}],
    )
    assert code_bal(db, "9100") == D(0)


@pytest.mark.req("CR-F7", "FR-CF-03")
def test_period_report_ignores_reversed_salary_and_repayments(db, acc):
    src = income.create_source(db, name="Acme", employer="Acme", deposit_account_id=acc["mb"].id)
    rec = income.create_record(
        db,
        source_id=src.id,
        period_start=OCT(1),
        period_end=OCT(31),
        deposit={"account_id": acc["mb"].id, "date": OCT(25), "amount": D(4000)},
    )
    rp, _ = tx.card_repayment(
        db, on=OCT(26), amount=D(500), card_account_id=acc["amex"].id, from_account_id=acc["mb"].id
    )
    tx.reverse_event(db, rec.deposit_event_id, "wrong", OCT(27))
    tx.reverse_event(db, rp.id, "wrong", OCT(27))
    r = reports.period_report(db, OCT(1), OCT(31))
    assert r["income"]["take_home"] == D(0)
    assert r["debt_service_total"] == D(0)
    assert r["bank_cash_in"] == D(0) and r["bank_cash_out"] == D(0)


@pytest.mark.req("CR-F8", "FR-CF-03")
def test_transfer_fee_stays_in_cash_flow(db, acc):
    tx.ewallet_reload(
        db, on=OCT(3), amount=D(200), ewallet_account_id=acc["tng"].id, funding_account_id=acc["mb"].id, fee=D(1)
    )
    r = reports.period_report(db, OCT(1), OCT(31))
    assert r["bank_cash_out"] == D(1) and r["bank_cash_in"] == D(0)


@pytest.mark.req("CR-F9", "INV-09a")
def test_classification_journal_cannot_move_cash_with_another_role(db, acc):
    draft = JournalDraft(
        OCT(2),
        "reclassification",
        [Line(acc["mb"].ledger_account_id, D(10), "reclassification"), Line("5590", D(-10), "reclassification")],
    )
    assert code_of(lambda: ledger.post_journal(db, draft)) == "cash_line_in_classification"


@pytest.mark.req("CR-F9", "INV-09a")
def test_db_refuses_liquid_reclassification_line(db, acc):
    import sqlalchemy as sa

    j = uuid.uuid4()
    mb = acc["mb"].ledger_account_id
    other = ledger.account_by_code(db, "5590").id
    db.execute(
        sa.text(
            "insert into journal (id, effective_date, kind, source) values (:j, '2026-10-02', "
            "'reclassification', 'manual')"
        ),
        {"j": j},
    )
    for amt, a in ((10, mb), (-10, other)):
        db.execute(
            sa.text(
                "insert into posting (id, journal_id, ledger_account_id, amount, currency, line_role) "
                "values (:i, :j, :a, :m, 'MYR', 'reclassification')"
            ),
            {"i": uuid.uuid4(), "j": j, "a": a, "m": amt},
        )
    with pytest.raises(sa.exc.DBAPIError, match="INV-09a"):
        db.execute(sa.text("SET CONSTRAINTS ALL IMMEDIATE"))
    db.rollback()


@pytest.mark.req("CR-F11", "F1", "F2")
def test_fund_money_spent_only_from_the_account_holding_it(db, acc):
    f, _, _ = funds.receive_unknown(
        db, on=OCT(12), amount=D(300), to_account_id=acc["mb"].id, from_name="Father", note=None
    )
    _, _, held = funds.classify(db, f.id, on=OCT(13), as_="held_for_others", person="Father")
    assert (
        code_of(
            lambda: funds.spend_from_fund(
                db, held.id, on=OCT(14), amount=D(200), from_account_id=acc["cimb"].id, description="x"
            )
        )
        == "fund_overdrawn"
    )
    assert (
        code_of(lambda: funds.return_money(db, held.id, on=OCT(14), amount=D(200), from_account_id=acc["cimb"].id))
        == "fund_overdrawn"
    )
    funds.return_money(db, held.id, on=OCT(14), amount=D(300), from_account_id=acc["mb"].id)
    assert accounts.account_balance(db, acc["cimb"]) == D(500)


@pytest.mark.req("CR-F19")
def test_refund_only_to_a_payment_instrument(db, acc):
    assert (
        code_of(
            lambda: tx.refund(
                db, on=OCT(2), amount=D(10), to_account_id=acc["hl"].id, category_code="5110", description="x"
            )
        )
        == "payment_account_invalid"
    )


@pytest.mark.req("CR-F19", "INV-10")
def test_reversed_payment_no_longer_marks_commitment_paid(db, acc):
    c = commitments.create(
        db,
        kind="subscription",
        label="Netflix",
        settlement_path="via_card",
        cadence="monthly",
        start_date=OCT(1),
        funding_account_id=acc["amex"].id,
        due_day=1,
        expected_amount=D(55),
    )
    ev, j = tx.spend(
        db, on=OCT(1), amount=D(55), from_account_id=acc["amex"].id, category_code="5590", description="Netflix"
    )
    occ = commitments.occurrences(db, c.id)[0]
    card_line = next(p for p in ledger.journal_lines(db, j.id) if D(p["amount"]) < 0)
    commitments.link_payment(db, uuid.UUID(occ["id"]), posting_id=uuid.UUID(card_line["posting_id"]), amount=D(55))
    assert commitments.occurrences(db, c.id)[0]["status"] == "paid"
    tx.reverse_event(db, ev.id, "wrong", OCT(2))
    occ = commitments.occurrences(db, c.id)[0]
    assert occ["status"] == "expected" and occ["paid"] == D(0)


# ------------------------------------------------------------------ API-level findings
@pytest.fixture
def client(db):
    from finsight.main import create_app
    from finsight.security.service import set_password

    set_password(db, PW)
    db.commit()
    with TestClient(create_app(check_credential=False), base_url="http://localhost:3000") as c:
        yield c


@pytest.mark.req("CR-F13", "ADR-0002")
def test_absurd_money_is_a_validation_error_not_a_crash(client):
    login(client)
    for bad in ("1e30", "1" + "0" * 16 + ".00", "NaN", "Infinity"):
        r = client.post(
            "/api/v1/accounts",
            headers=write_headers(client),
            json={"kind": "bank", "nickname": "x", "opening_balance": bad, "opening_date": "2026-10-01"},
        )
        assert r.status_code == 422 and r.json()["code"] == "validation_failed", bad


@pytest.mark.req("CR-F14", "BR-EPF-06")
def test_boolean_settings_reject_strings(client):
    login(client)
    r = client.patch("/api/v1/settings", json={"epf_tracking_enabled": "false"}, headers=write_headers(client))
    assert r.status_code == 422 and r.json()["code"] == "setting_invalid"
    r = client.patch("/api/v1/settings", json={"epf_tracking_enabled": True}, headers=write_headers(client))
    assert r.status_code == 200 and r.json()["epf_tracking_enabled"] is True


@pytest.mark.req("CR-F15", "FR-AUTH-01")
def test_api_schema_not_published_without_login(client):
    for path in ("/api/docs", "/api/openapi.json", "/docs", "/openapi.json"):
        assert client.get(path).status_code in (401, 404), path


@pytest.mark.req("CR-F17", "P1-07")
def test_idempotency_key_must_be_a_uuid(client):
    login(client)
    h = write_headers(client)
    mb = client.post("/api/v1/accounts", headers=h, json={"kind": "bank", "nickname": "Maybank"}).json()
    body = {
        "kind": "spend",
        "date": "2026-10-04",
        "amount": "8.00",
        "from_account_id": mb["id"],
        "category_code": "5340",
        "description": "Parking",
    }
    r = client.post("/api/v1/transactions", json=body, headers={**h, "idempotency-key": "not-a-uuid"})
    assert r.status_code == 422 and r.json()["code"] == "idempotency_key_invalid"


@pytest.mark.req("D-09", "INV-07", "AT-129")
def test_payslip_breakdown_is_never_future_dated(db, acc):
    """Found by UAT on 2026-11-01: a breakdown took the pay-period end as its date, so a payslip entered before
    the period ended was future-dated and EPF/PCB stayed invisible until then."""
    from sqlalchemy import select

    from finsight.core import clock
    from finsight.ledger.models import Journal

    src = income.create_source(db, name="Acme", employer="Acme", deposit_account_id=acc["mb"].id)
    future_end = date(2099, 12, 31)
    rec = income.create_record(
        db,
        source_id=src.id,
        period_start=date(2099, 12, 1),
        period_end=future_end,
        deposit={"account_id": acc["mb"].id, "date": OCT(25), "amount": D(4330)},
    )
    income.add_breakdown(db, rec.id, _breakdown(5000, 550, 120))
    j = db.get(Journal, rec.current_breakdown_journal_id)
    assert j.effective_date == OCT(25)  # same date as the provisional deposit it reclassifies
    assert reports.position(db, OCT(25))["retirement_epf"]["amount"] == D(550)
    rec2 = income.create_record(
        db,
        source_id=src.id,
        period_start=date(2099, 11, 1),
        period_end=date(2099, 11, 30),
        breakdown=_breakdown(5000, 550, 120),
    )
    j2 = db.scalar(select(Journal).where(Journal.id == rec2.current_breakdown_journal_id))
    assert j2.effective_date == clock.today()  # payslip on its own: not after today


@pytest.mark.req("CR-F19", "NFR-SEC-07")
def test_statement_must_belong_to_the_card_in_the_url(client):
    login(client)
    h = write_headers(client)
    a = client.post("/api/v1/accounts", headers=h, json={"kind": "credit_card", "nickname": "AMEX"}).json()
    b = client.post("/api/v1/accounts", headers=h, json={"kind": "credit_card", "nickname": "UOB"}).json()
    cyc = client.post(
        f"/api/v1/cards/{a['id']}/cycles",
        headers=h,
        json={
            "statement_date": "2026-10-25",
            "due_date": "2026-11-14",
            "statement_balance": "100.00",
            "minimum_due": "5.00",
        },
    ).json()
    r = client.patch(f"/api/v1/cards/{b['id']}/cycles/{cyc['id']}", headers=h, json={"minimum_due": "1.00"})
    assert r.status_code == 404 and r.json()["code"] == "cycle_not_found"
    r = client.patch(f"/api/v1/cards/{a['id']}/cycles/{cyc['id']}", headers=h, json={"minimum_due": "6.00"})
    assert r.status_code == 200
