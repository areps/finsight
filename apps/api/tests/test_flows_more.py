"""Additional behaviour tests: validation errors, alternate paths and edge cases not covered by S1–S8."""

from datetime import date
from decimal import Decimal

import pytest

from finsight.accounts import service as accounts
from finsight.cards import service as cards
from finsight.commitments import service as commitments
from finsight.core.errors import AppError
from finsight.funds import service as funds
from finsight.income import service as income
from finsight.ledger import service as ledger
from finsight.loans import service as loans
from finsight.reports import service as reports
from finsight.settings import service as settings
from finsight.transactions import service as tx

D = lambda x: Decimal(str(x)).quantize(Decimal("0.01"))  # noqa: E731
OCT = lambda dd: date(2026, 10, dd)  # noqa: E731


def code(db, c, **kw):
    return ledger.balance(db, ledger.account_by_code(db, c).id, **kw)


@pytest.fixture
def acc(db):
    mb = accounts.create_account(db, kind="bank", nickname="Maybank", opening_balance=D(5000), opening_date=OCT(1))
    cimb = accounts.create_account(db, kind="bank", nickname="CIMB")
    tng = accounts.create_account(db, kind="ewallet", nickname="TNG")
    amex = accounts.create_account(db, kind="credit_card", nickname="AMEX", card={"credit_limit": D(5000)})
    hl = accounts.create_account(
        db, kind="loan", loan_type="housing", nickname="Housing", opening_balance=D(100000), opening_date=OCT(1)
    )
    db.commit()
    return dict(mb=mb, cimb=cimb, tng=tng, amex=amex, hl=hl)


def err(fn, code_):
    with pytest.raises(AppError) as e:
        fn()
    assert e.value.code == code_, e.value.code


@pytest.mark.req("AT-157", "FR-CF-03")
def test_transfer_refund_income_and_validation(db, acc):
    mb, cimb, tng, amex = acc["mb"], acc["cimb"], acc["tng"], acc["amex"]
    tx.transfer(db, on=OCT(2), amount=D(500), from_account_id=mb.id, to_account_id=cimb.id)
    r = reports.period_report(db, OCT(1), OCT(31))
    assert r["personal_spending_total"] == D(0) and r["bank_cash_out"] == D(0) and r["bank_cash_in"] == D(0)
    tx.spend(
        db,
        on=OCT(3),
        amount=D(100),
        from_account_id=amex.id,
        category_code="5210",
        description="Shoes",
        merchant="Zalora",
    )
    tx.refund(db, on=OCT(5), amount=D(40), to_account_id=amex.id, category_code="5210", description="Return")
    tx.income_other(db, on=OCT(6), amount=D(300), to_account_id=mb.id, income_code="4210", description="Freelance")
    tx.ewallet_reload(db, on=OCT(7), amount=D(50), ewallet_account_id=tng.id, funding_account_id=amex.id, fee=D(1))
    db.commit()
    assert code(db, "5210") == D(60) and code(db, "5920") == D(1)
    assert accounts.account_balance(db, amex) == D(111)
    err(lambda: tx.transfer(db, on=OCT(2), amount=D(1), from_account_id=mb.id, to_account_id=mb.id), "same_account")
    err(
        lambda: tx.transfer(db, on=OCT(2), amount=D(1), from_account_id=mb.id, to_account_id=amex.id),
        "transfer_accounts_invalid",
    )
    err(
        lambda: tx.spend(db, on=OCT(2), amount=D(0), from_account_id=mb.id, category_code="5110", description="x"),
        "amount_invalid",
    )
    err(
        lambda: tx.spend(db, on=OCT(2), amount=D(1), from_account_id=mb.id, category_code="9999", description="x"),
        "category_invalid",
    )
    err(
        lambda: tx.spend(
            db, on=OCT(2), amount=D(1), from_account_id=acc["hl"].id, category_code="5110", description="x"
        ),
        "payment_account_invalid",
    )
    err(
        lambda: tx.ewallet_reload(db, on=OCT(2), amount=D(1), ewallet_account_id=mb.id, funding_account_id=amex.id),
        "not_ewallet",
    )
    err(
        lambda: tx.ewallet_reload(
            db, on=OCT(2), amount=D(1), ewallet_account_id=tng.id, funding_account_id=acc["hl"].id
        ),
        "funding_invalid",
    )
    err(lambda: tx.card_repayment(db, on=OCT(2), amount=D(1), card_account_id=mb.id, from_account_id=mb.id), "not_card")
    err(
        lambda: tx.card_repayment(db, on=OCT(2), amount=D(1), card_account_id=amex.id, from_account_id=amex.id),
        "funding_invalid",
    )
    err(
        lambda: tx.income_other(db, on=OCT(2), amount=D(1), to_account_id=mb.id, income_code="5110", description="x"),
        "income_code_invalid",
    )
    err(
        lambda: tx.income_other(db, on=OCT(2), amount=D(1), to_account_id=amex.id, income_code="4210", description="x"),
        "account_invalid",
    )
    err(
        lambda: tx.shared_purchase(
            db,
            on=OCT(2),
            total=D(10),
            paid_from_account_id=mb.id,
            category_code="5110",
            my_share=D(3),
            others=[{"name": "A", "amount": D(5)}],
            merchant=None,
        ),
        "portions_mismatch",
    )
    err(
        lambda: tx.shared_purchase(
            db,
            on=OCT(2),
            total=D(10),
            paid_from_account_id=mb.id,
            category_code="5110",
            my_share=D(-1),
            others=[],
            merchant=None,
        ),
        "amount_invalid",
    )


@pytest.mark.req("FR-SHARE-08", "AT-08")
def test_one_payback_settles_two_purchases_and_explicit_settles(db, acc):
    mb, amex = acc["mb"], acc["amex"]
    for dd in (8, 9):
        tx.shared_purchase(
            db,
            on=OCT(dd),
            total=D(30),
            paid_from_account_id=amex.id,
            category_code="5120",
            my_share=D(10),
            others=[{"name": "Ben", "amount": D(20)}],
            merchant="ZUS",
        )
    ben = accounts.get_or_create_counterparty(db, "Ben")
    tx.reimbursement_received(db, on=OCT(10), amount=D(30), to_account_id=mb.id, counterparty_id=ben.id)
    db.commit()
    people = reports.people_owing(db)
    assert people[0]["outstanding"] == D(10)
    p = tx.open_portions(db, ben.id)[0]
    err(
        lambda: tx.reimbursement_received(
            db,
            on=OCT(11),
            amount=D(15),
            to_account_id=mb.id,
            counterparty_id=ben.id,
            settles=[{"portion_id": p.id, "amount": D(15)}],
        ),
        "exceeds_outstanding",
    )
    db.rollback()
    tx.reimbursement_received(
        db,
        on=OCT(11),
        amount=D(10),
        to_account_id=mb.id,
        counterparty_id=ben.id,
        settles=[{"portion_id": p.id, "amount": D(10)}],
    )
    db.commit()
    assert reports.reimbursements(db)["outstanding"] == D(0)
    # a purchase with paybacks can't be reversed until paybacks are reversed
    ev = next(
        e for e in db.scalars(tx.select(tx.TransactionEvent).where(tx.TransactionEvent.kind == "shared_purchase"))
    )
    err(lambda: tx.reverse_event(db, ev.id, "oops", OCT(12)), "has_settlements")


@pytest.mark.req("FR-PASS-07", "FR-PASS-08", "BR-EAR-02")
def test_fund_lifecycles(db, acc):
    mb, tng, hl = acc["mb"], acc["tng"], acc["hl"]
    f, _, _ = funds.earmark_own(db, on=OCT(2), account_id=mb.id, amount=D(1000), label="Insurance")
    db.commit()
    err(lambda: funds.earmark_own(db, on=OCT(2), account_id=mb.id, amount=D(999999), label="x"), "fund_overdrawn")
    db.rollback()
    f = funds.get_fund(db, f.id)
    tx.transfer(db, on=OCT(3), amount=D(200), from_account_id=mb.id, to_account_id=tng.id, fund_id=f.id)  # F5
    funds.spend_from_fund(
        db, f.id, on=OCT(4), amount=D(300), from_account_id=mb.id, description="Premium", category_code="5470"
    )
    funds.release(db, f.id, on=OCT(5), amount=D(100))
    db.commit()
    p = reports.position(db, OCT(31))
    assert p["set_aside"]["owned_earmarks"] == D(600) and p["spendable_cash"] == p["cash_and_bank"] - D(600)
    err(
        lambda: funds.spend_from_fund(db, f.id, on=OCT(5), amount=D(10000), from_account_id=mb.id, description="x"),
        "fund_overdrawn",
    )
    db.rollback()
    funds.return_money(db, f.id, on=OCT(6), amount=D(100), from_account_id=mb.id)  # returning an owned gift
    # unresolved → income / loan / reimbursement / returned
    for as_, kw in (
        ("income", {"income_code": "4290"}),
        ("loan", {"loan_account_id": hl.id}),
        ("reimbursement", {"person": "Aina"}),
    ):
        u, _, _ = funds.receive_unknown(db, on=OCT(7), amount=D(100), to_account_id=mb.id, from_name="X", note=None)
        funds.classify(db, u.id, on=OCT(8), as_=as_, **kw)
    u, _, _ = funds.receive_unknown(db, on=OCT(7), amount=D(50), to_account_id=mb.id, from_name="Wrong", note=None)
    funds.return_money(db, u.id, on=OCT(8), amount=D(50), from_account_id=mb.id)
    db.commit()
    assert all(x["kind"] != "unresolved" for x in funds.list_funds(db, "open"))
    assert code(db, "9100") == D(0)
    u, _, _ = funds.receive_unknown(db, on=OCT(9), amount=D(10), to_account_id=mb.id, from_name=None, note="Mystery")
    err(lambda: funds.classify(db, u.id, on=OCT(9), as_="nonsense"), "classification_invalid")
    err(lambda: funds.classify(db, u.id, on=OCT(9), as_="income", income_code="5110"), "income_code_invalid")
    err(lambda: funds.classify(db, u.id, on=OCT(9), as_="loan"), "loan_required")
    err(lambda: funds.classify(db, u.id, on=OCT(9), as_="reimbursement"), "person_required")
    err(lambda: funds.classify(db, u.id, on=OCT(9), as_="income", amount=D(11), income_code="4290"), "amount_invalid")
    err(lambda: funds.release(db, u.id, on=OCT(9)), "fund_kind_invalid")
    err(
        lambda: funds.receive_unknown(
            db, on=OCT(9), amount=D(1), to_account_id=acc["amex"].id, from_name=None, note=None
        ),
        "account_invalid",
    )


@pytest.mark.req("FR-INC-23", "AT-167", "AT-88", "AT-120")
def test_income_paths(db, acc):
    mb = acc["mb"]
    src = income.create_source(
        db, name="Acme", employer="Acme", deposit_account_id=mb.id, payday_rule={"day": 25}, worker_status="local"
    )
    income.set_status(db, src.id, date(2026, 7, 8), "local", "opted_out")
    assert income.status_on(db, src.id, OCT(1)).skbbk_participation == "opted_out"
    bd = {
        "earnings": [{"type": "basic", "amount": D(5000)}],
        "employee_deductions": [{"type": "employee_epf", "amount": D(550)}, {"type": "pcb", "amount": D(120)}],
    }
    # payslip first (T13), then deposit
    rec = income.create_record(
        db, source_id=src.id, period_start=date(2026, 9, 1), period_end=date(2026, 9, 30), breakdown=bd
    )
    assert code(db, "1320") == D(4330)
    income.link_deposit(db, rec.id, {"account_id": mb.id, "date": OCT(1), "amount": D(4330)})
    db.commit()
    assert code(db, "1320") == D(0)
    err(
        lambda: income.link_deposit(db, rec.id, {"account_id": mb.id, "date": OCT(1), "amount": D(1)}),
        "deposit_already_linked",
    )
    # revision after payslip-first: still balanced, income once
    bd2 = {
        "earnings": [{"type": "basic", "amount": D(5000)}, {"type": "overtime", "amount": D(100)}],
        "employee_deductions": [{"type": "employee_epf", "amount": D(561)}, {"type": "pcb", "amount": D(120)}],
    }
    cash = accounts.account_balance(db, mb)
    income.add_breakdown(db, rec.id, bd2)
    db.commit()
    assert accounts.account_balance(db, mb) == cash
    assert code(db, "4110") == D(-5000) and code(db, "4140") == D(-100)
    view = income.record_view(db, rec)
    assert view["revision"] == 2 and view["unexplained_difference"] == D(4330) - D(4419)
    # deposit differs from net (AT-88)
    rec2 = income.create_record(
        db,
        source_id=src.id,
        period_start=OCT(1),
        period_end=OCT(31),
        deposit={"account_id": mb.id, "date": OCT(25), "amount": D("4300.00")},
        breakdown=bd,
    )
    db.commit()
    assert income.record_view(db, rec2)["unexplained_difference"] == D("-30.00")
    assert code(db, "4199") == D(30)  # RM30 less received than payslip net: stays visible, not plugged
    err(
        lambda: income.create_record(
            db,
            source_id=src.id,
            period_start=OCT(1),
            period_end=OCT(31),
            deposit={"account_id": mb.id, "date": OCT(25), "amount": D(1)},
        ),
        "period_duplicate",
    )
    err(
        lambda: income.create_record(
            db, source_id=src.id, period_start=date(2026, 11, 1), period_end=date(2026, 11, 30)
        ),
        "deposit_or_breakdown_required",
    )
    bad = {
        "earnings": [{"type": "basic", "amount": D(100)}],
        "employee_deductions": [{"type": "pcb", "amount": D(10)}],
        "stated_net": D(95),
    }
    err(
        lambda: income.create_record(
            db, source_id=src.id, period_start=date(2026, 12, 1), period_end=date(2026, 12, 31), breakdown=bad
        ),
        "payslip_does_not_add_up",
    )
    db.rollback()
    err(
        lambda: income.create_record(
            db,
            source_id=src.id,
            period_start=date(2027, 1, 1),
            period_end=date(2027, 1, 31),
            breakdown={"earnings": [{"type": "salary!!", "amount": D(1)}]},
        ),
        "line_type_invalid",
    )
    db.rollback()
    err(
        lambda: income.create_record(
            db,
            source_id=src.id,
            period_start=date(2027, 2, 1),
            period_end=date(2027, 2, 28),
            breakdown={"earnings": []},
        ),
        "earnings_required",
    )
    db.rollback()
    assert settings.resolve_period(db, "salary_cycle", "2026-12") == (date(2026, 12, 25), date(2027, 1, 24))
    err(lambda: settings.resolve_period(db, "weekly", "2026-12"), "period_invalid")
    err(lambda: settings.resolve_period(db, "calendar", "2026/12"), "anchor_invalid")


@pytest.mark.req("FR-CC-15", "FR-CC-16", "P1-10")
def test_card_cycle_edits_overrides_and_reports(db, acc):
    mb, amex = acc["mb"], acc["amex"]
    tx.spend(db, on=OCT(2), amount=D(500), from_account_id=amex.id, category_code="5210", description="TV")
    c1 = cards.create_cycle(
        db, amex.id, statement_date=OCT(5), due_date=OCT(25), statement_balance=D(500), minimum_due=D(25)
    )
    err(
        lambda: cards.create_cycle(
            db, amex.id, statement_date=OCT(5), due_date=OCT(25), statement_balance=D(1), minimum_due=D(0)
        ),
        "cycle_duplicate",
    )
    err(
        lambda: cards.create_cycle(
            db, amex.id, statement_date=OCT(6), due_date=OCT(6), statement_balance=D(1), minimum_due=D(0)
        ),
        "due_date_invalid",
    )
    err(
        lambda: cards.create_cycle(
            db, amex.id, statement_date=OCT(7), due_date=OCT(9), statement_balance=D(1), minimum_due=D(5)
        ),
        "minimum_invalid",
    )
    ev, j = tx.card_repayment(
        db,
        on=OCT(10),
        amount=D(300),
        card_account_id=amex.id,
        from_account_id=mb.id,
        allocations=[{"card_cycle_id": c1.id, "amount": D(100)}],
    )
    cards.update_cycle(db, c1.id, {"verified": True}, None)
    err(lambda: cards.update_cycle(db, c1.id, {"minimum_due": D(30)}, None), "reason_required")
    cards.update_cycle(db, c1.id, {"minimum_due": D(30)}, "typo on minimum")
    cards.set_components(db, c1.id, {"purchases": D(500)})
    err(lambda: cards.set_components(db, c1.id, {"cookies": D(1)}), "component_invalid")
    pp = cards.add_planned(db, c1.id, amount=D(150), planned_date=OCT(20), from_account_id=mb.id)
    accounts.add_reported_figure(db, kind="current_outstanding", amount=D(210), as_of=OCT(11), account_id=amex.id)
    db.commit()
    v = cards.card_view(db, amex, OCT(12))
    cy = v["latest_cycle"]
    assert cy["payments_allocated"] == D(300) and cy["remaining_due"] == D(200) and cy["remaining_minimum_due"] == D(0)
    assert v["bank_reported_outstanding"]["difference_vs_ledger"] == D(10)
    assert cy["planned_total"] == D(150)
    cards.cancel_planned(db, pp.id)
    tx.reverse_event(db, ev.id, "paid the wrong card", OCT(12))
    cards.reallocate(db, amex)
    db.commit()
    assert cards.card_view(db, amex, OCT(12))["latest_cycle"]["remaining_due"] == D(500)
    err(
        lambda: cards.allocate_payment(
            db, amex, db.get(tx.Posting, j.id) or tx.Posting(amount=D(1)), [{"card_cycle_id": c1.id, "amount": D(999)}]
        ),
        "allocation_invalid",
    )


@pytest.mark.req("FR-COM-03", "FR-COM-23")
def test_commitment_cadences_variable_and_summary(db, acc):
    tng = acc["tng"]
    commitments.create(
        db,
        kind="recurring_bill",
        label="TNB",
        settlement_path="direct_cash",
        cadence="monthly",
        start_date=OCT(15),
        amount_kind="variable",
        amount_min=D(80),
        amount_max=D(140),
        funding_account_id=acc["mb"].id,
    )
    w = commitments.create(
        db,
        kind="other_scheduled",
        label="Gym",
        settlement_path="via_ewallet",
        cadence="weekly",
        start_date=OCT(1),
        expected_amount=D(10),
        funding_account_id=tng.id,
        end_date=OCT(31),
    )
    a = commitments.create(
        db,
        kind="subscription",
        label="iCloud",
        settlement_path="direct_cash",
        cadence="annual",
        start_date=OCT(1),
        expected_amount=D(120),
    )
    q = commitments.create(
        db,
        kind="bnpl_plan",
        label="Atome",
        settlement_path="direct_cash",
        cadence="monthly",
        start_date=OCT(5),
        expected_amount=D(100),
        total_payments=3,
    )
    db.commit()
    assert len(commitments.occurrences(db, w.id)) == 5
    assert len(commitments.occurrences(db, q.id)) == 3 and commitments.occurrences(db, q.id)[2]["sequence_no"] == 3
    s = commitments.summary(db, OCT(1))
    assert s["monthly_totals"]["subscriptions"] == D(10) and s["monthly_totals"]["bills"] == D(110)
    assert any(i["label"] == "Gym" for i in s["ending_soon"])
    commitments.update(db, w.id, effective_from=OCT(20), changes={"status": "paused"})
    ev, j = tx.spend(
        db, on=OCT(5), amount=D(100), from_account_id=acc["mb"].id, category_code="5210", description="Atome 1/3"
    )
    p = db.scalar(tx.select(tx.Posting).where(tx.Posting.journal_id == j.id, tx.Posting.amount < 0))
    occ = commitments.occurrences(db, q.id)[0]
    lk = commitments.link_payment(db, occ["id"], posting_id=p.id, amount=D(100))
    assert commitments.occurrences(db, q.id)[0]["status"] == "paid"
    assert commitments.view(db, q, OCT(6))["remaining_payments"] == 2
    commitments.unlink(db, lk.id)
    assert commitments.occurrences(db, q.id)[0]["status"] == "expected"
    err(
        lambda: commitments.create(
            db, kind="subscription", label="x", settlement_path="direct_cash", cadence="monthly", start_date=OCT(1)
        ),
        "amount_invalid",
    )
    err(
        lambda: commitments.create(
            db,
            kind="nope",
            label="x",
            settlement_path="direct_cash",
            cadence="monthly",
            start_date=OCT(1),
            expected_amount=D(1),
        ),
        "commitment_invalid",
    )
    err(
        lambda: commitments.create(
            db,
            kind="recurring_bill",
            label="x",
            settlement_path="direct_cash",
            cadence="monthly",
            start_date=OCT(1),
            amount_kind="variable",
            amount_min=D(5),
            amount_max=D(1),
        ),
        "amount_invalid",
    )
    assert a


@pytest.mark.req("FR-LOAN-16", "INV-12")
def test_loan_validation(db, acc):
    mb, hl, amex = acc["mb"], acc["hl"], acc["amex"]
    err(
        lambda: loans.loan_payment(db, on=OCT(2), amount=D(100), loan_account_id=amex.id, from_account_id=mb.id),
        "not_loan",
    )
    err(
        lambda: loans.loan_payment(db, on=OCT(2), amount=D(100), loan_account_id=hl.id, from_account_id=amex.id),
        "funding_invalid",
    )
    err(
        lambda: loans.loan_payment(
            db, on=OCT(2), amount=D(100), loan_account_id=hl.id, from_account_id=mb.id, split={"principal": D(10)}
        ),
        "split_mismatch",
    )
    err(lambda: loans.accrue(db, on=OCT(2), loan_account_id=hl.id, amount=D(0)), "amount_invalid")
    accounts.add_reported_figure(db, kind="lender_outstanding", amount=D(99000), as_of=OCT(3), account_id=hl.id)
    db.commit()
    v = loans.loan_view(db, hl)
    assert v["gaps"][0]["difference"] == D(-1000)
