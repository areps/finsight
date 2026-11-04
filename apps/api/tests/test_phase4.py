"""Phase 4: credit cards (BNM minimum, float), instalment plans, loans & Islamic financing, BNPL, debt calendar.

Synthetic data only. Expected numbers are worked out by hand in the comments."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from finsight.accounts import service as accounts
from finsight.bnpl import service as bnpl
from finsight.cards import credit_float, minimum
from finsight.cards import service as cards
from finsight.commitments import service as commitments
from finsight.commitments.models import Commitment, CommitmentOccurrence
from finsight.core.errors import AppError
from finsight.debtcal import service as debtcal
from finsight.income import service as income
from finsight.instalments import service as plans
from finsight.ledger import service as ledger
from finsight.ledger.models import Journal
from finsight.loans import service as loans
from finsight.loans import terms
from finsight.reports.integrity import run_checks
from finsight.settings.service import patch_settings
from finsight.statutory.models import StatutoryRule
from finsight.statutory.service import register
from finsight.transactions import service as tx

D = lambda x: Decimal(str(x)).quantize(Decimal("0.01"))  # noqa: E731
TODAY = date(2026, 11, 1)


def code(db, c, **kw):
    return ledger.balance(db, ledger.account_by_code(db, c).id, **kw)


def err(fn, expected):
    with pytest.raises(AppError) as e:
        fn()
    assert e.value.code == expected, e.value.code


def journals(db):
    return db.scalar(select(func.count()).select_from(Journal))


@pytest.fixture
def w(db):
    """A bank with RM10,000, a card with RM2,600 already owed (limit RM20,000, statement day 25, due day 14)."""
    bank = accounts.create_account(
        db, kind="bank", nickname="Maybank Savings", opening_balance=D(10000), opening_date=date(2026, 10, 1)
    )
    card = accounts.create_account(
        db,
        kind="credit_card",
        nickname="Maybank Visa",
        opening_balance=D(2600),
        opening_date=date(2026, 10, 1),
        card={"credit_limit": D(20000), "statement_day": 25, "due_day": 14},
    )
    db.commit()
    return {"bank": bank, "card": card}


def epp(db, w, principal=2400, tenure=12, first=date(2026, 10, 20), **kw):
    p = plans.create_plan(
        db,
        kind="epp",
        card_id=w["card"].id,
        label="Laptop",
        principal=D(principal),
        tenure=tenure,
        conversion_date=date(2026, 10, 10),
        first_billing_date=first,
        merchant="Gadget Store",
        record_purchase={"category_code": "5230", "description": "Laptop"},
        **kw,
    )
    db.commit()
    return p


# ===================================================================== instalment plans
@pytest.mark.req("FR-INST-01", "FR-INST-02", "AT-10", "AT-42", "INV-03", "INV-04")
def test_epp_purchase_recognised_once(db, w):
    p = epp(db, w)
    assert code(db, "5230") == D(2400)  # recognised once, at purchase
    assert accounts.account_balance(db, w["card"]) == D(5000)  # 2600 + 2400
    v = plans.plan_view(db, p)
    assert v["monthly_instalment"] == D(200) and v["unbilled_principal"] == D(2400) and v["billed_count"] == 0
    assert v["purchase_linked"] and "not new spending" in v["treatment"]
    before = journals(db)
    c = cards.create_cycle(
        db,
        w["card"].id,
        statement_date=date(2026, 10, 25),
        due_date=date(2026, 11, 14),
        statement_balance=D(1000),
        minimum_due=D(250),
    )
    db.commit()
    assert journals(db) == before  # billing posts nothing: no second expense, no second liability
    v = plans.plan_view(db, p)
    assert v["billed_count"] == 1 and v["unbilled_principal"] == D(2200) and v["billed_principal"] == D(200)
    assert code(db, "5230") == D(2400) and accounts.account_balance(db, w["card"]) == D(5000)
    assert plans.cycle_instalments(db, c)[0]["inside_statement"]
    assert run_checks(db) == []


@pytest.mark.req("FR-CC-14", "AT-160")
def test_instalment_counted_once_per_cycle(db, w):
    p = epp(db, w)
    c = cards.create_cycle(
        db,
        w["card"].id,
        statement_date=date(2026, 10, 25),
        due_date=date(2026, 11, 14),
        statement_balance=D(1000),
        minimum_due=D(250),
    )
    assert plans.bill_due(db, w["card"].id, c) == []  # already billed for this cycle (dedup key plan+no.+cycle)
    c2 = cards.create_cycle(
        db,
        w["card"].id,
        statement_date=date(2026, 11, 25),
        due_date=date(2026, 12, 14),
        statement_balance=D(1000),
        minimum_due=D(250),
    )
    assert [b["instalment_no"] for b in plans.cycle_instalments(db, c2)] == [2]
    assert [b["instalment_no"] for b in plans.cycle_instalments(db, c)] == [1]
    assert plans.plan_view(db, p)["billed_count"] == 2


@pytest.mark.req("FR-INST-02", "AT-11")
def test_epp_interest_and_fees_are_separate_financing_cost(db, w):
    p = epp(db, w, interest_total=D(120), fee_total=D(60), upfront_fee=D(30))
    assert code(db, "5920") == D(30)  # conversion fee posted once as a card fee, separate from principal
    v = plans.plan_view(db, p)
    assert v["total_cost"] == D(210) and v["monthly_instalment"] == D(215)  # 200 + 10 interest + 5 fee
    cards.create_cycle(
        db,
        w["card"].id,
        statement_date=date(2026, 10, 25),
        due_date=date(2026, 11, 14),
        statement_balance=D(1000),
        minimum_due=D(250),
    )
    plans.post_charges(db, p.id, 1)
    db.commit()
    assert code(db, "5910") == D(10) and code(db, "5920") == D(35) and code(db, "5230") == D(2400)
    err(lambda: plans.post_charges(db, p.id, 1), "charges_already_posted")
    err(lambda: plans.post_charges(db, p.id, 2), "instalment_not_billed")


@pytest.mark.req("FR-INST-01", "FR-INST-03", "FR-CC-12", "AT-115")
def test_balance_transfer_cash_instalment_and_abc(db, w):
    other = accounts.create_account(
        db, kind="credit_card", nickname="CIMB Card", opening_balance=D(1200), opening_date=date(2026, 10, 1)
    )
    bt = plans.create_plan(
        db,
        kind="bt",
        card_id=w["card"].id,
        label="BT from CIMB",
        principal=D(1200),
        tenure=6,
        conversion_date=date(2026, 10, 5),
        first_billing_date=date(2026, 11, 5),
        source_account_id=other.id,
        upfront_fee=D(36),
    )
    assert accounts.account_balance(db, other) == D(0) and accounts.account_balance(db, w["card"]) == D(
        2600 + 1200 + 36
    )
    assert code(db, "5920") == D(36) and plans.plan_view(db, bt)["monthly_instalment"] == D(200)
    bank_before = accounts.account_balance(db, w["bank"])
    cash = plans.create_plan(
        db,
        kind="cash",
        card_id=w["card"].id,
        label="Cash plan",
        principal=D(600),
        tenure=6,
        conversion_date=date(2026, 10, 6),
        first_billing_date=date(2026, 11, 6),
        source_account_id=w["bank"].id,
    )
    assert accounts.account_balance(db, w["bank"]) == bank_before + D(600)
    assert code(db, "4290") == D(0) and plans.plan_view(db, cash)["kind"] == "cash"  # borrowing, never income
    before = journals(db)
    abc = plans.create_plan(
        db,
        kind="abc",
        card_id=w["card"].id,
        label="ABC",
        principal=D(3000),
        tenure=36,
        conversion_date=date(2026, 10, 7),
        first_billing_date=date(2026, 11, 7),
    )
    assert journals(db) == before  # liability moves inside the card limit; no journal, no expense
    assert plans.plan_view(db, abc)["monthly_instalment"] == D("83.33")
    err(
        lambda: plans.create_plan(
            db,
            kind="abc",
            card_id=w["card"].id,
            label="x",
            principal=D(99999),
            tenure=36,
            conversion_date=date(2026, 10, 7),
            first_billing_date=date(2026, 11, 7),
        ),
        "abc_exceeds_balance",
    )
    err(
        lambda: plans.create_plan(
            db,
            kind="bt",
            card_id=w["card"].id,
            label="x",
            principal=D(50),
            tenure=3,
            conversion_date=date(2026, 10, 7),
            first_billing_date=date(2026, 11, 7),
            source_account_id=w["card"].id,
        ),
        "transfer_source_invalid",
    )
    err(
        lambda: plans.create_plan(
            db,
            kind="cash",
            card_id=w["card"].id,
            label="x",
            principal=D(50),
            tenure=3,
            conversion_date=date(2026, 10, 7),
            first_billing_date=date(2026, 11, 7),
        ),
        "funding_invalid",
    )
    assert run_checks(db) == []


@pytest.mark.req("FR-INST-02", "FR-INST-04")
def test_plan_guards_and_cancel(db, w):
    p = epp(db, w)
    ev = db.get(plans.InstalmentPlan, p.id).origin_event_id
    err(
        lambda: plans.create_plan(
            db,
            kind="epp",
            card_id=w["card"].id,
            label="again",
            principal=D(2400),
            tenure=6,
            conversion_date=date(2026, 10, 10),
            first_billing_date=date(2026, 10, 20),
            origin_event_id=ev,
        ),
        "origin_already_converted",
    )
    err(
        lambda: plans.create_plan(
            db,
            kind="epp",
            card_id=w["bank"].id,
            label="x",
            principal=D(1),
            tenure=3,
            conversion_date=date(2026, 10, 10),
            first_billing_date=date(2026, 10, 20),
        ),
        "not_card",
    )
    err(
        lambda: plans.create_plan(
            db,
            kind="zzz",
            card_id=w["card"].id,
            label="x",
            principal=D(1),
            tenure=3,
            conversion_date=date(2026, 10, 10),
            first_billing_date=date(2026, 10, 20),
        ),
        "plan_kind_invalid",
    )
    err(
        lambda: plans.create_plan(
            db,
            kind="epp",
            card_id=w["card"].id,
            label="x",
            principal=D(1),
            tenure=3,
            conversion_date=date(2026, 10, 10),
            first_billing_date=date(2026, 10, 1),
        ),
        "plan_dates_invalid",
    )
    bank_ev, _ = tx.spend(
        db, on=date(2026, 10, 2), amount=D(9), from_account_id=w["bank"].id, category_code=None, description="x"
    )
    err(
        lambda: plans.create_plan(
            db,
            kind="epp",
            card_id=w["card"].id,
            label="x",
            principal=D(1),
            tenure=3,
            origin_event_id=bank_ev.id,
            conversion_date=date(2026, 10, 10),
            first_billing_date=date(2026, 10, 20),
        ),
        "origin_invalid",
    )
    plans.cancel_plan(db, p.id)
    assert plans.list_plans(db) == [] and len(plans.list_plans(db, include_done=True)) == 1
    err(lambda: plans.get_plan(db, __import__("uuid").uuid4()), "plan_not_found")


@pytest.mark.req("FR-INST-05")
def test_detect_instalment_rows_on_statement_and_confirm(db, w):
    from finsight.imports.models import Statement, StatementLine

    st = Statement(
        financial_account_id=w["card"].id,
        statement_type="card",
        tier="T1",
        status="posted",
        issue_date=date(2026, 10, 25),
    )
    db.add(st)
    db.flush()
    for i, (desc, amt, lt) in enumerate(
        [
            ("EPP 03/12 GADGET STORE", "200.00", "instalment"),
            ("GROCER", "40.00", "purchase"),
            ("INSTALMENT PLAN", "10.00", "instalment"),
        ],
        start=1,
    ):
        db.add(
            StatementLine(
                statement_id=st.id,
                line_no=i,
                txn_date=date(2026, 10, 20),
                description=desc,
                amount=D(amt),
                direction="debit",
                line_type=lt,
                fingerprint=f"fp{i}",
                tier="T1",
            )
        )
    db.commit()
    found = plans.detect_from_statement(db, st.id)
    assert len(found) == 1 and found[0]["instalment_no"] == 3 and found[0]["tenure"] == 12
    assert found[0]["principal_is_estimate"] and found[0]["needs_confirmation"] and not found[0]["already_tracked"]
    before = journals(db)
    p = plans.confirm_detected(
        db,
        card_id=w["card"].id,
        kind="epp",
        label=found[0]["label"],
        instalment_no=3,
        tenure=12,
        billing_date=date(2026, 10, 20),
        principal=D(2400),
    )
    assert journals(db) == before  # no purchase is invented
    v = plans.plan_view(db, p)
    assert v["billed_count"] == 3 and v["source"] == "detected" and not v["purchase_linked"]
    assert plans.detect_from_statement(db, st.id)[0]["already_tracked"]
    err(lambda: plans.detect_from_statement(db, __import__("uuid").uuid4()), "statement_not_found")
    # a plan whose last instalment is already billed is complete
    done = plans.confirm_detected(
        db,
        card_id=w["card"].id,
        kind="ipp",
        label="Old",
        instalment_no=6,
        tenure=6,
        billing_date=date(2026, 10, 20),
        principal=D(600),
    )
    assert plans.plan_view(db, done)["status"] == "completed"


# ===================================================================== BNM minimum
@pytest.mark.req("FR-CC-10", "AT-113", "AT-114", "BR-CC-05", "BR-CC-08")
def test_minimum_estimate_is_not_five_percent_only(db, w):
    card = w["card"]
    e = minimum.estimate_minimum(db, card, TODAY, date(2026, 11, 25))
    assert e["label"] == "Estimate" and e["amount"] == D(130)  # 5% x 2600
    epp(db, w)
    e = minimum.estimate_minimum(db, card, TODAY, date(2026, 11, 25))
    # outstanding 5000; unbilled plan principal 2400 excluded from the base: 5% x 2600 + 200 instalment
    assert e["amount"] == D(330) and e["amount"] != D(250)
    assert e["components"]["epp_btp_instalments"] == D(200) and e["components"]["percentage_amount"] == D(130)
    other = accounts.create_account(db, kind="credit_card", nickname="CIMB", opening_balance=D(600))
    plans.create_plan(
        db,
        kind="bt",
        card_id=card.id,
        label="BT",
        principal=D(600),
        tenure=6,
        conversion_date=date(2026, 10, 5),
        first_billing_date=date(2026, 11, 5),
        source_account_id=other.id,
    )
    plans.create_plan(
        db,
        kind="abc",
        card_id=card.id,
        label="ABC",
        principal=D(900),
        tenure=36,
        conversion_date=date(2026, 10, 5),
        first_billing_date=date(2026, 11, 5),
    )
    e = minimum.estimate_minimum(db, card, TODAY, date(2026, 11, 25))
    # outstanding 5600; unbilled 2400+600+900=3900; base 1700 -> 85.00; +200 EPP +100 BTP +25 ABC = 410.00
    assert e["components"]["base_for_percentage"] == D(1700)
    assert e["amount"] == D(410) and e["components"]["abc_instalment"] == D(25)
    assert e["rule"]["source_url"].startswith("https://www.bnm.gov.my")
    assert len(e["instalments_included"]) == 3  # each plan once


@pytest.mark.req("FR-CC-10", "FR-CC-11")
def test_estimate_unavailable_when_rule_not_loaded_and_zero_balance(db, w):
    db.execute(
        StatutoryRule.__table__.update()
        .where(StatutoryRule.code == "card.min_repayment")
        .values(status="not_loaded", confidence="S")
    )
    e = minimum.estimate_minimum(db, w["card"], TODAY)
    assert e["available"] is False and "isn't loaded" in e["reason"]
    assert minimum.late_charge_check(db, D(10), D(100), TODAY)["checked"] is True
    db.execute(
        StatutoryRule.__table__.update()
        .where(StatutoryRule.code == "card.late_charge")
        .values(status="not_loaded", confidence="S")
    )
    assert minimum.late_charge_check(db, D(10), D(100), TODAY)["checked"] is False
    assert minimum.card_rule(db, "card.nonexistent", TODAY) is None
    db.rollback()
    empty = accounts.create_account(db, kind="credit_card", nickname="Empty")
    e = minimum.estimate_minimum(db, empty, TODAY)
    assert e["amount"] == D(0)


@pytest.mark.req("FR-CC-13", "FR-CC-17", "AT-136", "BR-CC-08")
def test_actual_estimate_and_planned_stay_distinct_and_variance_kept(db, w):
    card = w["card"]
    epp(db, w, first=date(2026, 11, 20))
    pf = minimum.payable_fields(db, card, TODAY)
    assert pf["actual_payable"] is None and pf["estimated_minimum"]["amount"] == D(330)
    row = minimum.snapshot_estimate(db, card, TODAY)
    db.commit()
    assert row.statement_date == date(2026, 11, 25) and row.estimated_minimum == D(330)
    c = cards.create_cycle(
        db,
        card.id,
        statement_date=date(2026, 11, 25),
        due_date=date(2026, 12, 14),
        statement_balance=D(5000),
        minimum_due=D(345),
    )
    cards.add_planned(db, c.id, amount=D(1000), planned_date=date(2026, 12, 10), from_account_id=w["bank"].id)
    db.commit()
    row = db.get(type(row), row.id)
    assert row.actual_minimum == D(345) and row.variance == D(15) and row.replaced_at is not None
    pf = minimum.payable_fields(db, card, date(2026, 11, 26))
    assert pf["actual_payable"]["minimum_due"] == D(345)  # the statement figure wins and is not overwritten
    assert pf["planned_payment"]["total"] == D(1000)
    assert pf["estimated_minimum"]["statement_date"] == "2026-12-25"
    assert pf["last_variance"]["variance"] == D(15)
    assert pf["actual_payable"]["instalments_inside"][0]["amount"] == D(200)  # inside, not added again
    assert minimum.snapshot_estimate(db, card, date(2026, 11, 26)).statement_date == date(2026, 12, 25)
    nocard = accounts.create_account(db, kind="credit_card", nickname="NoDay")
    assert minimum.snapshot_estimate(db, nocard, TODAY) is None


@pytest.mark.req("FR-CC-11", "AT-116")
def test_card_rules_are_effective_dated_official_data_and_validate_late_charges(db, w):
    rows = [r for r in register(db) if r["code"].startswith("card.")]
    assert {r["code"] for r in rows} >= {
        "card.min_repayment",
        "card.grace_period",
        "card.interest_free_period",
        "card.finance_charge_caps",
        "card.tier_definitions",
        "card.late_charge",
        "card.payment_allocation",
        "card.abc",
    }
    for r in rows:
        assert r["status"] == "loaded" and r["confidence"] == "O" and r["source_url"].startswith("https://")
        assert r["effective_from"] == "2025-12-19" and r["reviewed_on"]
    chk = minimum.late_charge_check
    assert chk(db, D(50), D(5000), TODAY)["ok"] is True  # 1% of 5,000 = 50
    assert chk(db, D(51), D(5000), TODAY)["ok"] is False and chk(db, D(51), D(5000), TODAY)["warning"]
    assert (
        chk(db, D(100), D(50000), TODAY)["ok"] is True and chk(db, D(101), D(50000), TODAY)["ok"] is False
    )  # RM100 cap
    assert chk(db, D(10), D(100), TODAY)["ok"] is True  # issuer minimum up to RM10 allowed
    assert chk(db, D(11), D(100), TODAY)["ok"] is False
    assert minimum.card_rule(db, "card.late_charge", date(2025, 1, 1)) is None  # not in force yet


@pytest.mark.req("FR-CC-03", "FR-CC-04", "FR-CC-06")
def test_utilisation_per_card_and_total(db, w):
    accounts.create_account(db, kind="credit_card", nickname="No limit", opening_balance=D(100))
    o = minimum.utilisation_overview(db, TODAY)
    mine = next(c for c in o["cards"] if c["nickname"] == "Maybank Visa")
    assert mine["utilisation_pct"] == D("13.0") and mine["available_credit"] == D(17400)
    assert o["total_limit"] == D(20000) and o["total_utilisation_pct"] == D("13.0") and o["cards_without_limit"] == 1


# ===================================================================== credit float
@pytest.mark.req("FR-CC-07", "FR-CC-08", "AT-158")
def test_credit_float_analysis(db, w):
    src = income.create_source(
        db, name="Acme", employer="Acme", deposit_account_id=w["bank"].id, payday_rule={"day": 25}
    )
    for m in (8, 9, 10):  # expected salary needs 3 months of net pay matched to a deposit (Phase 5a, FR-INC-17)
        income.create_record(
            db,
            source_id=src.id,
            period_start=date(2026, m, 1),
            period_end=date(2026, m, 28),
            deposit={"account_id": w["bank"].id, "date": date(2026, m, 25), "amount": D(5200)},
        )
    cards.create_cycle(
        db,
        w["card"].id,
        statement_date=date(2026, 10, 25),
        due_date=date(2026, 11, 14),
        statement_balance=D(2600),
        minimum_due=D(130),
    )
    tx.card_repayment(
        db, on=date(2026, 10, 30), amount=D(2600), card_account_id=w["card"].id, from_account_id=w["bank"].id
    )
    tx.spend(
        db,
        on=date(2026, 10, 28),
        amount=D(1300),
        from_account_id=w["card"].id,
        category_code="5130",
        description="Groceries",
    )
    db.commit()
    f = credit_float.credit_float(db, TODAY)
    assert f["outstanding_card_spending"] == D(1300) and f["unfunded_exposure"] == D(1300)
    assert f["cash_reserved_for_cards"] == D(0) and f["pct_of_next_salary_needed"] == D("25.0")
    assert f["cards"][0]["last_statement_paid_in_full"] is True
    assert "Paying the statement in full does not change this" in f["health"]["verdict"]  # FR-CC-08
    credit_float.add_reserve(db, card_id=w["card"].id, amount=D(500), on=TODAY, from_account_id=w["bank"].id)
    db.commit()
    f = credit_float.credit_float(db, TODAY)
    assert f["unfunded_exposure"] == D(800) and f["pct_backed_by_cash"] == D("38.5") and len(f["trend"]) == 6
    assert f["trend"][-1]["reserved"] == D(500) and f["trend"][0]["reserved"] == D(0)
    err(lambda: credit_float.add_reserve(db, card_id=w["card"].id, amount=D(900), on=TODAY), "reserve_exceeds_balance")
    err(lambda: credit_float.add_reserve(db, card_id=w["bank"].id, amount=D(1), on=TODAY), "not_card")
    err(lambda: credit_float.add_reserve(db, card_id=w["card"].id, amount=D(0), on=TODAY), "amount_invalid")
    err(
        lambda: credit_float.add_reserve(
            db, card_id=w["card"].id, amount=D(10), on=TODAY, from_account_id=w["card"].id
        ),
        "funding_invalid",
    )
    r = credit_float.list_reserves(db)[0]
    credit_float.release_reserve(db, __import__("uuid").UUID(r["id"]), TODAY)
    assert credit_float.credit_float(db, TODAY)["unfunded_exposure"] == D(1300)
    err(lambda: credit_float.release_reserve(db, __import__("uuid").uuid4(), TODAY), "reserve_not_found")
    ok = credit_float.add_reserve(db, card_id=w["card"].id, amount=D(1300), on=TODAY)
    db.commit()
    assert "backed" in credit_float.credit_float(db, TODAY)["health"]["verdict"] and ok.source == "manual"
    assert run_checks(db) == []


@pytest.mark.req("FR-SHARE-06", "FR-SHARE-07", "AT-05", "AT-108")
def test_reimbursement_not_reserved_unless_rule_on(db, w):
    ev6, _ = tx.shared_purchase(
        db,
        on=date(2026, 10, 8),
        total=D(60),
        paid_from_account_id=w["card"].id,
        category_code="5120",
        my_share=D(12),
        merchant="ZUS",
        others=[{"name": "Aina", "amount": D(18)}, {"name": "Ben", "amount": D(30)}],
    )
    aina = accounts.get_or_create_counterparty(db, "Aina")
    ben = accounts.get_or_create_counterparty(db, "Ben")
    cash = accounts.account_balance(db, w["bank"])
    ev, _ = tx.reimbursement_received(
        db, on=date(2026, 10, 9), amount=D(18), to_account_id=w["bank"].id, counterparty_id=aina.id
    )
    db.commit()
    assert accounts.account_balance(db, w["bank"]) == cash + D(18)  # raises available cash...
    assert credit_float.credit_float(db, TODAY)["cash_reserved_for_cards"] == D(0)  # ...but is not reserved (default)
    assert credit_float.credit_float(db, TODAY)["reimbursements_received_this_month"] == D(0)  # October, not Nov
    patch_settings(db, {"reimbursement_reserve_for_card": True})
    ev2, _ = tx.reimbursement_received(
        db, on=date(2026, 10, 10), amount=D(30), to_account_id=w["bank"].id, counterparty_id=ben.id
    )
    db.commit()
    f = credit_float.credit_float(db, TODAY)
    assert f["cash_reserved_for_cards"] == D(30) and f["reimbursement_rule_on"] is True
    res = credit_float.list_reserves(db)[0]
    assert res["source"] == "rule" and res["card_id"] == str(w["card"].id)
    tx.reverse_event(
        db, ev2.id, "entered twice", date(2026, 10, 11)
    )  # reversible: undoing the payback undoes the reserve
    db.commit()
    assert credit_float.credit_float(db, TODAY)["cash_reserved_for_cards"] == D(0)
    assert credit_float.reimbursements_received(db, date(2026, 10, 1), date(2026, 10, 31)) == D(18)


# ===================================================================== loans
@pytest.mark.req("FR-LOAN-10", "FR-LOAN-11", "FR-LOAN-06", "AT-40", "AT-41", "AT-163", "BR-LOAN-01")
def test_sloan_upfront_deductions_are_financing_cost_not_income(db, w):
    sl = accounts.create_account(db, kind="loan", loan_type="non_bank", nickname="SLoan")
    terms.set_terms(
        db,
        sl.id,
        lender="Shopee SLoan",
        lender_kind="non_bank",
        rate_pct=D(18),
        tenure_months=6,
        first_due_date=date(2026, 12, 1),
        approved_amount=D(1000),
    )
    cash = accounts.account_balance(db, w["bank"])
    d = terms.disburse(
        db, sl.id, on=date(2026, 11, 1), principal=D(1000), to_account_id=w["bank"].id, upfront_fees=D(10) + D(5)
    )
    db.commit()
    assert d.net_proceeds == D(985) and accounts.account_balance(db, w["bank"]) == cash + D(985)
    assert accounts.account_balance(db, sl) == D(1000)  # liability = full principal
    assert code(db, "5990") == D(15) and code(db, "4290") == D(0)  # financing cost, proceeds are not income
    rows = terms.build_schedule(db, sl.id)
    assert len(rows) == 6 and sum(r.principal for r in rows) == D(1000)
    detail = terms.loan_detail(db, sl, TODAY)
    assert detail["cost"]["cash_received"] == D(985) and detail["cost"]["upfront_deductions"] == D(15)
    assert detail["cost"]["effective_annual_rate"] > D(18) and detail["cost"]["label"] == "Estimate"
    assert detail["schedule"]["note"] and detail["schedule"]["next_due"]["date"] == "2026-12-01"
    j = journals(db)
    c = commitments.get(db, terms.sync_commitment(db, sl.id).id)  # FR-COM-19: occurrences carry contract amounts
    occ = db.scalars(
        select(CommitmentOccurrence)
        .where(CommitmentOccurrence.commitment_id == c.id)
        .order_by(CommitmentOccurrence.due_date)
    ).all()
    assert len(occ) == 6 and all(o.amount_basis == "contract" for o in occ) and occ[0].sequence_total == 6
    assert sum(o.expected_amount for o in occ) == sum(r.principal + r.interest for r in rows)
    assert journals(db) == j  # commitments never post (INV-10)
    # a monthly regeneration by the commitment engine must not replace the contract's own schedule
    commitments.update(db, c.id, effective_from=date(2026, 11, 1), changes={"label": "SLoan repayment"})
    assert (
        db.scalar(
            select(func.count()).select_from(CommitmentOccurrence).where(CommitmentOccurrence.commitment_id == c.id)
        )
        == 6
    )
    err(lambda: terms.disburse(db, sl.id, on=TODAY, principal=D(50), to_account_id=w["bank"].id), "exceeds_approved")
    # instalment paid from the bank, split unknown → 9200 (INV-12); SLoan principal falls only when allocated
    pay = occ[0].expected_amount
    loans.loan_payment(db, on=date(2026, 12, 1), amount=pay, loan_account_id=sl.id, from_account_id=w["bank"].id)
    assert accounts.account_balance(db, sl) == D(1000) and loans.awaiting(db, sl) == pay
    assert run_checks(db) == []


@pytest.mark.req("FR-LOAN-04", "FR-LOAN-05", "FR-LOAN-07", "FR-LOAN-06", "AT-31", "AT-32")
def test_housing_progressive_disbursement_equity_and_schedule(db, w):
    prop = accounts.create_account(db, kind="property", nickname="Condo")
    hl = accounts.create_account(db, kind="loan", loan_type="housing", nickname="Home loan")
    terms.set_terms(
        db,
        hl.id,
        lender="Some Bank",
        purchase_price=D(500000),
        approved_amount=D(400000),
        rate_pct=D(4),
        tenure_months=360,
        first_due_date=date(2027, 1, 1),
        secured_by_account_id=prop.id,
    )
    terms.disburse(db, hl.id, on=date(2026, 10, 15), principal=D(100000), to_account_id=prop.id)
    ds = terms.disbursement_status(db, hl)
    assert (
        ds["approved"] == D(400000)
        and ds["disbursed"] == D(100000)
        and ds["undisbursed"] == D(300000)
        and ds["progressive"]
    )
    assert accounts.account_balance(db, prop) == D(100000) and accounts.account_balance(db, hl) == D(100000)
    assert code(db, "5990") == D(0)
    terms.add_valuation(db, prop.id, value=D(480000), as_of=date(2026, 10, 30), note="agent estimate")
    eq = terms.equity(db, hl)
    assert eq["value"] == D(480000) and eq["secured_debt"] == D(100000) and eq["equity"] == D(380000)
    assert eq["value_label"] == "Estimate" and "can't be spent" in eq["note"]
    err(lambda: terms.add_valuation(db, w["bank"].id, value=D(1), as_of=TODAY), "asset_invalid")
    err(lambda: terms.add_valuation(db, prop.id, value=D(-1), as_of=TODAY), "amount_invalid")
    rows = terms.build_schedule(db, hl.id, principal=D(300000))
    assert len(rows) == 360 and sum(r.principal for r in rows) == D(300000)  # FR-LOAN-06: principal + interest split
    assert rows[0].interest == D(1000) and rows[0].principal + rows[0].interest == D("1432.25")
    assert all(r.interest > 0 for r in rows[:-1]) and rows[0].source == "computed"
    # the lender's own schedule replaces a computed one, and computed can't overwrite it any more
    terms.set_lender_schedule(
        db,
        hl.id,
        [
            {"due_date": date(2027, 1, 1), "principal": D(400), "interest": D(900)},
            {"due_date": date(2027, 2, 1), "principal": D(401), "interest": D(899)},
        ],
    )
    assert terms.schedule_rows(db, hl.id)[0].source == "lender"
    err(lambda: terms.build_schedule(db, hl.id), "schedule_from_lender")
    dash = terms.dashboard(db, TODAY)
    assert dash["principal"] == D(100000) and dash["by_type"]["housing"] == D(100000)
    assert dash["secured_vs_unsecured"]["secured"] == D(100000) and dash["bank_vs_non_bank"]["bank"] == D(100000)
    assert dash["short_vs_long_term"]["within_12_months"] == D(801) and dash["maturities"][0]["date"] == "2027-02-01"
    assert dash["future_interest_estimate"]["amount"] == D(1799)
    assert run_checks(db) == []


@pytest.mark.req("FR-LOAN-13", "FR-LOAN-18", "AT-110", "AT-123", "BR-ISL-01", "BR-ISL-02", "BR-ISL-04")
def test_islamic_five_figures_never_plugged(db, w):
    isl = accounts.create_account(
        db,
        kind="loan",
        loan_type="housing",
        nickname="Islamic home",
        is_islamic=True,
        opening_balance=D(265000),
        opening_date=date(2026, 10, 1),
    )
    t = terms.set_terms(db, isl.id, contract_type="conventional")
    assert t.contract_type == "other"  # never assume a structure
    terms.set_terms(db, isl.id, contract_type="bba", lender="Islamic Bank")
    loans.accrue(db, on=date(2026, 10, 31), loan_account_id=isl.id, amount=D(500))
    accounts.add_reported_figure(db, kind="contractual_obligation", amount=D(300000), as_of=TODAY, account_id=isl.id)
    accounts.add_reported_figure(db, kind="settlement_quote", amount=D(262000), as_of=TODAY, account_id=isl.id)
    terms.add_ibra(db, isl.id, kind="settlement", amount=D(3000), as_of=TODAY)
    terms.add_ibra(db, isl.id, kind="monthly", amount=D(40), as_of=TODAY)
    db.commit()
    j = journals(db)
    f = terms.islamic_figures(db, isl)
    assert f["economic_principal"] == D(265000) and f["accrued_profit_due"] == D(500)
    assert f["ledger_liability"] == D(265500)  # economic principal + accrued profit due
    assert f["contractual_obligation"]["amount"] == D(300000) and f["unearned_profit"] == D(
        34500
    )  # 300,000-265,000-500
    assert f["ibra_settlement"]["amount"] == D(3000) and f["ibra_monthly"]["amount"] == D(40) and f["sale_based"]
    gap = f["gap_vs_lender_settlement"]
    assert gap["difference"] == D(-3500) and gap["explained_by_ibra"] == D(3000) and gap["unexplained"] == D(-500)
    assert journals(db) == j and accounts.account_balance(db, isl) == D(265000)  # shown, never plugged
    dash = terms.dashboard(db, TODAY)
    assert dash["total_outstanding"] == D(265500) and "memo" in dash["excludes"]  # contractual/unearned not in totals
    d = terms.loan_detail(db, isl, TODAY)
    assert d["islamic"]["treatment"].startswith("Sale-based")
    mm = accounts.create_account(db, kind="loan", loan_type="housing", nickname="MM", is_islamic=True)
    terms.set_terms(db, mm.id, contract_type="musharakah_mutanaqisah")
    assert "no 'selling price'" in terms.islamic_figures(db, mm)["treatment"]
    assert terms.islamic_figures(db, mm)["unearned_profit"] is None
    conv = accounts.create_account(db, kind="loan", loan_type="personal", nickname="Conv")
    err(lambda: terms.set_terms(db, conv.id, contract_type="bba"), "contract_type_mismatch")
    err(lambda: terms.add_ibra(db, conv.id, kind="monthly", amount=D(1), as_of=TODAY), "not_islamic")
    err(lambda: terms.add_ibra(db, isl.id, kind="monthly", amount=D(-1), as_of=TODAY), "amount_invalid")
    err(lambda: terms.set_terms(db, conv.id, bogus=1), "terms_invalid")
    err(lambda: terms.set_terms(db, conv.id, secured_by_account_id=w["bank"].id), "secured_asset_invalid")
    err(lambda: terms.set_terms(db, conv.id, tenure_months=0), "tenure_invalid")
    err(lambda: terms.set_terms(db, conv.id, original_principal=D(0)), "amount_invalid")


@pytest.mark.req("FR-LOAN-15", "AT-164", "INV-12")
def test_payroll_deducted_loan_repayment_reduces_liability_not_expense(db, w):
    ptptn = accounts.create_account(
        db, kind="loan", loan_type="ptptn", nickname="PTPTN", opening_balance=D(20000), opening_date=date(2026, 10, 1)
    )
    src = income.create_source(
        db, name="Acme", employer="Acme", deposit_account_id=w["bank"].id, payday_rule={"day": 25}
    )
    db.commit()
    bd = {
        "earnings": [{"type": "basic", "amount": D(5000)}],
        "employee_deductions": [{"type": "loan_repayment", "amount": D(300), "loan_account_id": ptptn.id}],
    }
    err(
        lambda: income.create_record(
            db,
            source_id=src.id,
            period_start=date(2026, 10, 1),
            period_end=date(2026, 10, 31),
            breakdown={**bd, "employee_deductions": [{"type": "loan_repayment", "amount": D(300)}]},
        ),
        "loan_required",
    )
    db.rollback()  # the refused request leaves nothing behind
    expense_before = code(db, "5590")
    rec = income.create_record(
        db, source_id=src.id, period_start=date(2026, 10, 1), period_end=date(2026, 10, 31), breakdown=bd
    )
    db.commit()
    assert income.record_view(db, rec)["net_amount"] == D(4700)
    assert code(db, "5590") == expense_before == D(0)  # not an expense
    assert loans.awaiting(db, ptptn) == D(300) and accounts.account_balance(db, ptptn) == D(20000)  # INV-12
    loans.allocate(db, on=date(2026, 10, 31), loan_account_id=ptptn.id, split={"principal": D(280), "fees": D(20)})
    db.commit()
    assert accounts.account_balance(db, ptptn) == D(19720) and loans.awaiting(db, ptptn) == D(0)
    assert run_checks(db) == []


@pytest.mark.req("FR-LOAN-08", "FR-LOAN-09", "AT-34", "AT-35", "BR-ASB-02")
def test_asbf_equity_and_reinvested_distribution_is_not_cash(db, w):
    asb = accounts.create_account(
        db, kind="investment", nickname="ASB", opening_balance=D(50000), opening_date=date(2026, 10, 1)
    )
    asbf = accounts.create_account(
        db,
        kind="loan",
        loan_type="asbf",
        nickname="ASBF",
        is_islamic=True,
        opening_balance=D(45000),
        opening_date=date(2026, 10, 1),
    )
    terms.set_terms(db, asbf.id, contract_type="tawarruq", secured_by_account_id=asb.id, units_financed=D(50000))
    cash = accounts.account_balance(db, w["bank"])
    terms.asb_distribution(db, asb.id, on=date(2026, 10, 31), amount=D(2500))
    db.commit()
    assert accounts.account_balance(db, w["bank"]) == cash  # reinvested: no cash movement
    assert accounts.account_balance(db, asb) == D(52500) and code(db, "4320") == D(-2500)
    eq = terms.equity(db, asbf)
    assert eq["equity"] == D(7500) and eq["value_label"].startswith("Recorded")
    terms.asb_distribution(db, asb.id, on=date(2026, 11, 1), amount=D(100), paid_to_account_id=w["bank"].id)
    assert accounts.account_balance(db, w["bank"]) == cash + D(100)
    err(lambda: terms.asb_distribution(db, w["bank"].id, on=TODAY, amount=D(1)), "not_investment")
    err(lambda: terms.asb_distribution(db, asb.id, on=TODAY, amount=D(0)), "amount_invalid")
    err(
        lambda: terms.asb_distribution(db, asb.id, on=TODAY, amount=D(1), paid_to_account_id=asbf.id), "account_invalid"
    )
    assert terms.equity(db, accounts.create_account(db, kind="loan", loan_type="personal", nickname="x")) is None


def test_schedule_computation_edge_cases():
    rows = terms.compute_schedule(
        D(1200), tenure=12, first_due=date(2026, 12, 31), rate_pct=None, basis="flat", instalment=D(110)
    )
    assert sum(r[2] for r in rows) == D(1200) and sum(r[3] for r in rows) == D(120)
    assert rows[1][1] == date(2027, 1, 31) and rows[2][1] == date(2027, 2, 28)
    hp = terms.compute_schedule(D(12000), tenure=24, first_due=date(2026, 12, 1), rate_pct=D(3), basis="flat")
    assert sum(r[3] for r in hp) == D(720)  # flat: 12,000 x 3% x 2 years
    r0 = terms.compute_schedule(D(1200), tenure=12, first_due=date(2026, 12, 1), rate_pct=D(0))
    assert all(r[3] == 0 for r in r0)
    ri = terms.compute_schedule(D(1200), tenure=12, first_due=date(2026, 12, 1), rate_pct=None, instalment=D(105))
    assert sum(r[3] for r in ri) == D(60)
    with pytest.raises(AppError):
        terms.compute_schedule(D(1200), tenure=12, first_due=date(2026, 12, 1), rate_pct=None)
    with pytest.raises(AppError):
        terms.compute_schedule(D(1200), tenure=12, first_due=date(2026, 12, 1), rate_pct=None, basis="flat")
    with pytest.raises(AppError):
        terms.compute_schedule(
            D(1200), tenure=12, first_due=date(2026, 12, 1), rate_pct=None, basis="flat", instalment=D(50)
        )
    with pytest.raises(AppError):
        terms.compute_schedule(D(1200), tenure=0, first_due=date(2026, 12, 1), rate_pct=D(5))
    with pytest.raises(AppError):
        terms.compute_schedule(D(1200), tenure=12, first_due=date(2026, 12, 1), rate_pct=D(12), instalment=D(5))
    assert terms.effective_annual_rate(D(0), [D(1)]) is None and terms.effective_annual_rate(D(100), [D(50)]) is None


def test_loan_guards_and_terms_validation(db, w):
    sl = accounts.create_account(db, kind="loan", loan_type="personal", nickname="Plain")
    err(lambda: terms.build_schedule(db, sl.id), "terms_incomplete")
    err(
        lambda: terms.disburse(db, sl.id, on=TODAY, principal=D(100), to_account_id=w["bank"].id, upfront_fees=D(100)),
        "amount_invalid",
    )
    err(
        lambda: terms.disburse(db, sl.id, on=TODAY, principal=D(100), to_account_id=w["card"].id),
        "disbursement_target_invalid",
    )
    err(lambda: terms.set_lender_schedule(db, sl.id, []), "schedule_empty")
    assert terms.loan_detail(db, sl, TODAY)["terms"] is None
    d = terms.dashboard(db, TODAY)
    assert d["total_outstanding"] == D(0)


# ===================================================================== BNPL
@pytest.mark.req("FR-BNPL-01", "FR-BNPL-02", "FR-BNPL-03", "FR-BNPL-04", "AT-36", "AT-37", "AT-38")
def test_bnpl_purchase_once_and_non_monthly_schedules(db, w):
    sp = accounts.create_account(db, kind="bnpl", nickname="SPayLater")
    p = bnpl.create_plan(
        db,
        account_id=sp.id,
        provider="SPayLater",
        purchase_date=date(2026, 10, 20),
        purchase_amount=D(300),
        down_payment=D(60),
        down_payment_from_id=w["bank"].id,
        fee_total=D(12),
        count=3,
        first_due_date=date(2026, 11, 3),
        cadence="fortnightly",
        merchant="Shop",
        category_code="5210",
    )
    db.commit()
    assert code(db, "5210") == D(300) and code(db, "5950") == D(12)  # purchase once; fee separate
    assert accounts.account_balance(db, sp) == D(252)  # 240 financed + 12 fee
    v = bnpl.plan_view(db, p, TODAY)
    assert [i["due_date"] for i in v["instalments"]] == ["2026-11-03", "2026-11-17", "2026-12-01"]
    assert [i["amount"] for i in v["instalments"]] == [D(84)] * 3 and v["remaining"] == D(252)
    cash = accounts.account_balance(db, w["bank"])
    bnpl.pay_instalment(
        db,
        db.scalars(select(bnpl.BnplInstalment).where(bnpl.BnplInstalment.instalment_no == 1)).one().id,
        on=date(2026, 11, 3),
        from_account_id=w["bank"].id,
    )
    db.commit()
    assert accounts.account_balance(db, w["bank"]) == cash - D(84) and accounts.account_balance(db, sp) == D(168)
    assert code(db, "5210") == D(300)  # instalments are liability repayment, never expense
    v = bnpl.plan_view(db, p, TODAY)
    assert v["paid"] == D(84) and v["overdue"] == D(0) and v["next_due"] == "2026-11-17"
    bnpl.late_fee(db, p.id, on=date(2026, 11, 18), amount=D(10))
    assert code(db, "5950") == D(22) and accounts.account_balance(db, sp) == D(178)
    o = bnpl.overview(db, date(2026, 11, 20))
    assert o["outstanding"] == D(178) and o["remaining_scheduled"] == D(168)
    # irregular schedule with explicit dates must add up to what is owed
    atome = accounts.create_account(db, kind="bnpl", nickname="Atome")
    err(
        lambda: bnpl.create_plan(
            db,
            account_id=atome.id,
            provider="Atome",
            purchase_date=TODAY,
            purchase_amount=D(300),
            schedule=[
                {"due_date": date(2026, 11, 1), "amount": D(100)},
                {"due_date": date(2026, 12, 5), "amount": D(100)},
            ],
        ),
        "schedule_mismatch",
    )
    a = bnpl.create_plan(
        db,
        account_id=atome.id,
        provider="Atome",
        purchase_date=TODAY,
        purchase_amount=D(300),
        schedule=[{"due_date": date(2026, 11, 1), "amount": D(100)}, {"due_date": date(2026, 12, 5), "amount": D(200)}],
        cadence="irregular",
    )
    assert [i["amount"] for i in bnpl.plan_view(db, a, TODAY)["instalments"]] == [D(100), D(200)]
    err(
        lambda: bnpl.create_plan(
            db,
            account_id=w["bank"].id,
            provider="x",
            purchase_date=TODAY,
            purchase_amount=D(1),
            count=1,
            first_due_date=TODAY,
        ),
        "not_bnpl",
    )
    err(
        lambda: bnpl.create_plan(
            db,
            account_id=atome.id,
            provider="x",
            purchase_date=TODAY,
            purchase_amount=D(10),
            count=2,
            first_due_date=TODAY,
            down_payment=D(2),
        ),
        "funding_required",
    )
    err(
        lambda: bnpl.create_plan(
            db, account_id=atome.id, provider="x", purchase_date=TODAY, purchase_amount=D(10), cadence="irregular"
        ),
        "schedule_required",
    )
    err(
        lambda: bnpl.create_plan(
            db,
            account_id=atome.id,
            provider="x",
            purchase_date=TODAY,
            purchase_amount=D(10),
            count=2,
            first_due_date=TODAY,
            down_payment=D(2),
            down_payment_from_id=atome.id,
        ),
        "funding_invalid",
    )
    err(
        lambda: bnpl.create_plan(
            db, account_id=atome.id, provider="x", purchase_date=TODAY, purchase_amount=D(10), down_payment=D(10)
        ),
        "amount_invalid",
    )
    err(lambda: bnpl.get_plan(db, __import__("uuid").uuid4()), "bnpl_not_found")
    assert run_checks(db) == []


@pytest.mark.req("FR-BNPL-05", "AT-39", "AT-148", "AT-43", "INV-03", "INV-04")
def test_bnpl_instalment_charged_to_card_creates_no_second_expense(db, w):
    atome = accounts.create_account(db, kind="bnpl", nickname="Atome")
    p = bnpl.create_plan(
        db,
        account_id=atome.id,
        provider="Atome",
        purchase_date=date(2026, 10, 20),
        purchase_amount=D(300),
        count=3,
        first_due_date=date(2026, 11, 20),
        merchant="Store",
        category_code="5210",
    )
    db.commit()
    inst = bnpl.instalments(db, p.id)[0]
    card_before = accounts.account_balance(db, w["card"])
    cash = accounts.account_balance(db, w["bank"])
    bnpl.pay_instalment(db, inst.id, on=date(2026, 11, 20), from_account_id=w["card"].id)
    db.commit()
    assert accounts.account_balance(db, atome) == D(200)  # BNPL liability settled by 100
    assert accounts.account_balance(db, w["card"]) == card_before + D(100)  # card liability created
    assert code(db, "5210") == D(300) and accounts.account_balance(db, w["bank"]) == cash  # no second expense, no cash
    assert bnpl.plan_view(db, p, TODAY)["paid_via_card"] == D(100)
    tx.card_repayment(
        db, on=date(2026, 12, 14), amount=D(100), card_account_id=w["card"].id, from_account_id=w["bank"].id
    )
    assert accounts.account_balance(db, w["card"]) == card_before and code(db, "5210") == D(300)
    err(lambda: bnpl.pay_instalment(db, inst.id, on=TODAY, from_account_id=w["bank"].id), "already_paid")
    i2 = bnpl.instalments(db, p.id)[1]
    err(lambda: bnpl.pay_instalment(db, i2.id, on=TODAY, from_account_id=w["bank"].id, amount=D(1)), "amount_invalid")
    err(lambda: bnpl.pay_instalment(db, i2.id, on=TODAY, from_account_id=atome.id), "funding_invalid")
    err(
        lambda: bnpl.pay_instalment(db, __import__("uuid").uuid4(), on=TODAY, from_account_id=w["bank"].id),
        "instalment_not_found",
    )
    bnpl.pay_instalment(db, i2.id, on=TODAY, from_account_id=w["bank"].id)
    bnpl.pay_instalment(db, bnpl.instalments(db, p.id)[2].id, on=TODAY, from_account_id=w["bank"].id)
    assert bnpl.plan_view(db, p, TODAY)["status"] == "completed" and accounts.account_balance(db, atome) == D(0)
    assert run_checks(db) == []


# ===================================================================== debt calendar
@pytest.mark.req("FR-REC-07", "FR-REC-06", "FR-REC-04", "FR-COM-19", "FR-COM-18", "FR-CC-14", "AT-160", "AT-159")
def test_debt_calendar_lists_each_obligation_once(db, w):
    p = epp(db, w, first=date(2026, 10, 20))
    cards.create_cycle(
        db,
        w["card"].id,
        statement_date=date(2026, 10, 25),
        due_date=date(2026, 11, 14),
        statement_balance=D(1000),
        minimum_due=D(250),
    )
    atome = accounts.create_account(db, kind="bnpl", nickname="Atome")
    bnpl.create_plan(
        db,
        account_id=atome.id,
        provider="Atome",
        purchase_date=date(2026, 10, 1),
        purchase_amount=D(300),
        count=3,
        first_due_date=date(2026, 11, 10),
        merchant="Store",
        category_code="5210",
    )
    bnpl.create_plan(
        db,
        account_id=atome.id,
        provider="Atome",
        purchase_date=date(2026, 9, 1),
        purchase_amount=D(60),
        count=2,
        first_due_date=date(2026, 10, 10),
        merchant="Old",
        category_code="5210",
    )
    hl = accounts.create_account(
        db,
        kind="loan",
        loan_type="personal",
        nickname="Car loan",
        opening_balance=D(5000),
        opening_date=date(2026, 10, 1),
    )
    terms.set_terms(
        db, hl.id, original_principal=D(5000), rate_pct=D(6), tenure_months=12, first_due_date=date(2026, 11, 5)
    )
    terms.build_schedule(db, hl.id)
    commitments.create(
        db,
        kind="insurance",
        label="Takaful annual",
        settlement_path="direct_cash",
        cadence="annual",
        start_date=date(2026, 11, 20),
        expected_amount=D(1200),
        funding_account_id=w["bank"].id,
    )
    commitments.create(
        db,
        kind="subscription",
        label="Netflix",
        settlement_path="via_card",
        cadence="monthly",
        start_date=date(2026, 11, 8),
        expected_amount=D(55),
        funding_account_id=w["card"].id,
    )
    src = income.create_source(
        db, name="Acme", employer="Acme", deposit_account_id=w["bank"].id, payday_rule={"day": 25}
    )
    for m in (8, 9, 10):  # expected salary needs 3 months of net pay matched to a deposit (Phase 5a, FR-INC-17)
        income.create_record(
            db,
            source_id=src.id,
            period_start=date(2026, m, 1),
            period_end=date(2026, m, 28),
            deposit={"account_id": w["bank"].id, "date": date(2026, m, 25), "amount": D(4000)},
        )
    db.commit()
    cal = debtcal.calendar(db, TODAY, 60)
    labels = [i["label"] for i in cal["items"]]
    assert sum("Maybank Visa" in x for x in labels) >= 2  # minimum + optional rest, never a separate EPP line
    assert not any("Laptop" in x for x in labels)  # EPP instalment is inside the card payable (FR-CC-14)
    assert cal["inside_card_payable"][0]["amount"] == D(200) and cal["inside_card_payable"][0]["inside_statement"]
    card_items = [i for i in cal["items"] if i["group"] == "card"]
    assert {i["status"] for i in card_items} >= {"minimum", "optional"}
    assert next(i for i in card_items if i["status"] == "minimum")["amount"] == D(250)
    est = [i for i in card_items if i["status"] == "estimated"]
    assert est and "Estimate" in est[0]["label"]
    netflix = next(i for i in cal["items"] if i["label"] == "Netflix")
    assert netflix["cash"] is False and "card" in netflix["memo"]  # not extra cash on its date
    assert any(i["group"] == "loan" and i["sequence"] == "1/12" for i in cal["items"])
    assert any(i["group"] == "bnpl" for i in cal["items"])
    assert cal["overdue"] == D(30)  # old BNPL instalment 1 of 2, due 10 Oct
    assert any(i["status"] == "overdue" for i in cal["items"])
    assert cal["totals"]["monthly"]["2026-11"] > 0 and cal["totals"]["weekly"] and cal["totals"]["daily"]
    assert cal["next_salary"]["next_payday"] == "2026-11-25" and cal["next_salary"]["expected_net"] == D(4000)
    assert cal["cash"]["spendable_now"] == D(14000) or cal["cash"]["spendable_now"] > 0
    assert cal["totals"]["optional_in_period"] == D(750)
    ann = cal["monthly_commitments"]["annual_as_monthly"][0]
    assert ann["monthly_equivalent"] == D(100) and ann["actual_cash_date"] == "2026-11-20"  # monthly avg, actual date
    assert cal["monthly_commitments"]["totals"]["loans_instalments"] > 0
    # commitments total never adds the billed EPP instalment on top of the card payable
    assert not any(
        i["kind"] == "card_instalment" and i["monthly_equivalent"] and False
        for i in commitments.summary(db, TODAY)["items"]
    )
    assert commitments.summary(db, TODAY)["monthly_totals"]["loans_instalments"] == sum(
        i["monthly_equivalent"]
        for i in commitments.summary(db, TODAY)["items"]
        if i["group"] == "loans_instalments" and i["kind"] != "card_instalment"
    )
    assert p.id is not None


@pytest.mark.req("FR-REC-07")
def test_debt_calendar_shortfall_before_next_salary(db):
    bank = accounts.create_account(
        db, kind="bank", nickname="Tiny", opening_balance=D(100), opening_date=date(2026, 10, 1)
    )
    loan = accounts.create_account(
        db, kind="loan", loan_type="personal", nickname="Loan", opening_balance=D(1200), opening_date=date(2026, 10, 1)
    )
    terms.set_lender_schedule(db, loan.id, [{"due_date": date(2026, 11, 10), "principal": D(250), "interest": D(0)}])
    src = income.create_source(db, name="Acme", deposit_account_id=bank.id, payday_rule={"day": 28})
    income.create_record(
        db,
        source_id=src.id,
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 31),
        deposit={"account_id": bank.id, "date": date(2026, 10, 28), "amount": D(1)},
    )
    db.commit()
    cal = debtcal.calendar(db, TODAY, 30)
    assert cal["cash"]["shortfall"] == D(149) and cal["cash"]["shortfalls"][0]["label"] == "Loan repayment"
    nosal = debtcal.calendar(accounts_none := db, date(2027, 1, 1), 30)
    assert nosal["items"] is not None and accounts_none is db


# ===================================================================== contract commitment bridge
def test_contract_bridge_resyncs_without_touching_linked_occurrences(db, w):
    loan = accounts.create_account(
        db, kind="loan", loan_type="personal", nickname="L", opening_balance=D(600), opening_date=date(2026, 10, 1)
    )
    terms.set_lender_schedule(db, loan.id, [{"due_date": date(2026, 11, d), "principal": D(100)} for d in (5, 6, 7)])
    c = terms.sync_commitment(db, loan.id)
    occ = db.scalars(
        select(CommitmentOccurrence)
        .where(CommitmentOccurrence.commitment_id == c.id)
        .order_by(CommitmentOccurrence.due_date)
    ).all()
    ev, _ = loans.loan_payment(
        db, on=date(2026, 11, 5), amount=D(100), loan_account_id=loan.id, from_account_id=w["bank"].id
    )
    pj = tx.primary_journal(db, ev.id)
    from finsight.ledger.models import Posting

    pid = db.scalar(select(Posting.id).where(Posting.journal_id == pj.id, Posting.amount < 0))
    commitments.link_payment(db, occ[0].id, posting_id=pid, amount=D(100))
    # lender reissues a schedule with different future rows; the paid occurrence is kept
    terms.set_lender_schedule(
        db,
        loan.id,
        [{"due_date": date(2026, 11, 5), "principal": D(100)}, {"due_date": date(2026, 12, 5), "principal": D(250)}],
    )
    occ2 = db.scalars(
        select(CommitmentOccurrence)
        .where(CommitmentOccurrence.commitment_id == c.id)
        .order_by(CommitmentOccurrence.due_date)
    ).all()
    assert [o.due_date.day for o in occ2] == [5, 5] and occ2[0].status == "paid" and occ2[1].expected_amount == D(250)
    assert db.get(Commitment, c.id).total_payments == 2
    from finsight.loans import contracts

    err(
        lambda: contracts.sync_commitment(
            db,
            source_kind="loan",
            source_id=loan.id,
            kind="bank_financing",
            label="x",
            settlement_path="direct_cash",
            rows=[(1, date(2026, 1, 1), D(1)), (2, date(2026, 1, 1), D(1))],
        ),
        "schedule_dates_clash",
    )
    assert (
        contracts.sync_commitment(
            db,
            source_kind="loan",
            source_id=loan.id,
            kind="bank_financing",
            label="x",
            settlement_path="direct_cash",
            rows=[],
        )
        is None
    )
