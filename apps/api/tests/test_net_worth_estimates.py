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
    accounts.create_account(
        db, kind="bank", nickname="Bank", opening_balance=D(10000), opening_date=date(2026, 10, 1)
    )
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
