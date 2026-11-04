"""FR-LOAN-07 / FR-LOAN-09: property and ASB at the owner's estimated value appear in net worth as a separate,
labelled estimate (value − secured debt = equity). The recorded (ledger) net worth and spendable cash never change."""

from datetime import date
from decimal import Decimal

import pytest

from finsight.accounts import service as accounts
from finsight.loans import terms
from finsight.reports import service as reports
from finsight.reports.integrity import run_checks

D = lambda x: Decimal(str(x)).quantize(Decimal("0.01"))  # noqa: E731
AS_OF = date(2026, 12, 31)


@pytest.mark.req("FR-LOAN-07", "FR-LOAN-09", "FR-LOAN-06")
def test_estimated_property_and_asb_are_a_separate_labelled_net_worth_figure(db):
    accounts.create_account(db, kind="bank", nickname="Bank", opening_balance=D(10000), opening_date=date(2026, 10, 1))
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
    asb = accounts.create_account(
        db, kind="investment", nickname="ASB", opening_balance=D(20000), opening_date=date(2026, 10, 1)
    )
    db.commit()
    before = reports.position(db, AS_OF)
    assert before["net_worth_with_estimates"] is None and before["estimated_assets"] == []

    terms.add_valuation(db, prop.id, value=D(550000), as_of=date(2026, 11, 1), note="owner estimate")
    terms.add_valuation(db, asb.id, value=D(21000), as_of=date(2026, 11, 30), note="owner estimate")
    db.commit()
    p = reports.position(db, AS_OF)
    # the recorded net worth and spendable cash are exactly as before: estimates never touch the ledger
    assert p["net_worth"]["amount"] == before["net_worth"]["amount"]
    assert p["spendable_cash"] == before["spendable_cash"] == D(10000)
    by = {a["asset"]: a for a in p["estimated_assets"]}
    condo, fund = by["Condo"], by["ASB"]
    assert condo["label"] == fund["label"] == "Estimate"
    assert condo["estimated_value"] == D(550000) and condo["secured_debt"] == D(100000)
    assert condo["equity"] == D(450000)  # value − secured debt
    assert fund["estimate_minus_recorded"] == D(1000)
    gain = (D(550000) - condo["recorded"]) + D(1000)
    nwe = p["net_worth_with_estimates"]
    assert nwe["label"] == "Estimate" and nwe["amount"] == p["net_worth"]["amount"] + gain
    assert nwe["oldest_valuation"] == "2026-11-01"
    assert run_checks(db) == []


@pytest.mark.req("FR-LOAN-07", "FR-LOAN-06", "C-34-NW")
@pytest.mark.parametrize("recorded_cost", [None, "350000.00"])
def test_owner_case_rm10k_cash_rm270k_debt_rm300k_valuation_is_rm40k(db, recorded_cost):
    """Owner check (2026-11-04): estimated net worth = 10,000 + 300,000 − 270,000 = 40,000, whether the property
    was recorded at no cost or at its purchase cost. The secured debt is deducted exactly once."""
    accounts.create_account(db, kind="bank", nickname="Cash", opening_balance=D(10000), opening_date=date(2026, 10, 1))
    prop = accounts.create_account(
        db,
        kind="property",
        nickname="House",
        opening_balance=D(recorded_cost) if recorded_cost else None,
        opening_date=date(2026, 10, 1) if recorded_cost else None,
    )
    hl = accounts.create_account(
        db,
        kind="loan",
        loan_type="housing",
        nickname="Housing loan",
        opening_balance=D(270000),
        opening_date=date(2026, 10, 1),
    )
    terms.set_terms(
        db,
        hl.id,
        lender="Some Bank",
        rate_pct=D(4),
        tenure_months=300,
        first_due_date=date(2026, 11, 1),
        secured_by_account_id=prop.id,
    )
    terms.add_valuation(db, prop.id, value=D(300000), as_of=date(2026, 11, 1), note="owner estimate")
    db.commit()
    p = reports.position(db, AS_OF)
    recorded = D(10000) + (D(recorded_cost) if recorded_cost else D(0)) - D(270000)
    assert p["net_worth"]["amount"] == recorded  # recorded / ledger net worth: unchanged by the estimate
    assert p["spendable_cash"] == D(10000)  # estimates are never spendable
    assert p["net_worth_with_estimates"]["amount"] == D(40000)
    assert p["net_worth_with_estimates"]["label"] == "Estimate"
    (house,) = p["estimated_assets"]
    assert house["secured_debt"] == D(270000) and house["equity"] == D(30000)  # display only, not summed again
