"""Phase 4 property tests: EPP / BNPL / loan flows never double count consumption or liabilities and
principal only falls by allocated principal (INV-03, INV-04, INV-12). Each example runs in a savepoint."""

import os
from datetime import date
from decimal import Decimal

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from finsight.accounts import service as accounts
from finsight.bnpl import service as bnpl
from finsight.cards import service as cards
from finsight.instalments import service as plans
from finsight.ledger import service as ledger
from finsight.loans import service as loans
from finsight.loans import terms
from finsight.reports import service as reports
from finsight.reports.integrity import run_checks

EXAMPLES = int(os.environ.get("FINSIGHT_HYPOTHESIS_EXAMPLES", "60"))
SETTINGS = settings(
    max_examples=EXAMPLES,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
INV = ("INV-03", "INV-04", "INV-12", "INV-01")
D = lambda x: Decimal(str(x)).quantize(Decimal("0.01"))  # noqa: E731
cents = lambda lo, hi: st.integers(min_value=lo, max_value=hi).map(lambda c: Decimal(c) / 100)  # noqa: E731


def code(db, c):
    return ledger.balance(db, ledger.account_by_code(db, c).id)


def isolated(db, fn):
    sp = db.begin_nested()
    try:
        fn()
    finally:
        sp.rollback()


@SETTINGS
@given(
    principal=cents(10000, 2000000),
    tenure=st.integers(1, 36),
    interest=cents(0, 50000),
    fee=cents(0, 20000),
    upfront=cents(0, 5000),
    cycles=st.integers(0, 40),
)
@pytest.mark.req(*INV, "FR-INST-02", "FR-CC-14", "AT-10", "AT-11")
def test_epp_never_double_counts_purchase_or_liability(db, principal, tenure, interest, fee, upfront, cycles):
    def run():
        bank = accounts.create_account(
            db, kind="bank", nickname="B", opening_balance=D(1000), opening_date=date(2026, 1, 1)
        )
        card = accounts.create_account(db, kind="credit_card", nickname="C", card={"credit_limit": D(100000)})
        nw0 = reports.position(db, date(2026, 12, 31))["net_worth"]["amount"]
        p = plans.create_plan(
            db,
            kind="epp",
            card_id=card.id,
            label="x",
            principal=principal,
            tenure=tenure,
            conversion_date=date(2026, 1, 5),
            first_billing_date=date(2026, 1, 20),
            interest_total=interest,
            fee_total=fee,
            upfront_fee=upfront,
            record_purchase={"category_code": "5230"},
        )
        sched = plans._rows(db, p.id)
        assert sum(r.principal for r in sched) == principal and sum(r.interest for r in sched) == interest
        assert sum(r.fee for r in sched) == fee and all(r.principal >= 0 for r in sched)
        m, y = 1, 2026
        for _ in range(cycles):  # the same statement is billed at most once per plan, however often it is processed
            c = cards.create_cycle(
                db,
                card.id,
                statement_date=date(y, m, 25),
                due_date=date(y + (m == 12), m % 12 + 1, 10),
                statement_balance=D(0),
                minimum_due=D(0),
            )
            assert plans.bill_due(db, card.id, c) == []
            m, y = (1, y + 1) if m == 12 else (m + 1, y)
        v = plans.plan_view(db, p)
        assert v["billed_count"] == min(cycles, tenure)
        assert v["billed_principal"] + v["unbilled_principal"] == principal
        # consumption once, liability once: card owes the principal + the conversion fee, nothing more
        assert code(db, "5230") == principal
        assert accounts.account_balance(db, card) == principal + upfront
        assert reports.position(db, date(2026, 12, 31))["net_worth"]["amount"] == nw0 - principal - upfront
        assert accounts.account_balance(db, bank) == D(1000)
        assert run_checks(db) == []

    isolated(db, run)


@SETTINGS
@given(
    purchase=cents(5000, 300000),
    down_pct=st.integers(0, 50),
    fee=cents(0, 5000),
    count=st.integers(1, 6),
    cadence=st.sampled_from(["weekly", "fortnightly", "monthly"]),
    pay=st.lists(st.sampled_from(["bank", "card", "skip"]), min_size=6, max_size=6),
)
@pytest.mark.req(*INV, "FR-BNPL-04", "FR-BNPL-05", "AT-148", "AT-39")
def test_bnpl_paid_by_bank_or_card_counts_purchase_once(db, purchase, down_pct, fee, count, cadence, pay):
    def run():
        bank = accounts.create_account(
            db, kind="bank", nickname="B", opening_balance=D(100000), opening_date=date(2026, 1, 1)
        )
        card = accounts.create_account(db, kind="credit_card", nickname="C")
        sp = accounts.create_account(db, kind="bnpl", nickname="SPayLater")
        nw0 = reports.position(db, date(2027, 12, 31))["net_worth"]["amount"]
        down = (purchase * down_pct / 100).quantize(Decimal("0.01"))
        if down >= purchase:
            return
        p = bnpl.create_plan(
            db,
            account_id=sp.id,
            provider="SPayLater",
            purchase_date=date(2026, 2, 1),
            purchase_amount=purchase,
            down_payment=down,
            down_payment_from_id=bank.id if down else None,
            fee_total=fee,
            count=count,
            first_due_date=date(2026, 2, 15),
            cadence=cadence,
            category_code="5210",
        )
        owed = purchase - down + fee
        rows = bnpl.instalments(db, p.id)
        assert sum(r.amount for r in rows) == owed
        via_bank = via_card = Decimal(0)
        for r, how in zip(rows, pay, strict=False):
            if how == "skip":
                continue
            bnpl.pay_instalment(db, r.id, on=r.due_date, from_account_id=bank.id if how == "bank" else card.id)
            if how == "bank":
                via_bank += r.amount
            else:
                via_card += r.amount
        assert code(db, "5210") == purchase  # purchase recognised once, whichever way instalments are paid
        assert code(db, "5950") == fee
        assert accounts.account_balance(db, sp) == owed - via_bank - via_card
        assert accounts.account_balance(db, card) == via_card  # card liability only for what was charged to it
        assert accounts.account_balance(db, bank) == D(100000) - down - via_bank
        # net worth only ever drops by the purchase and fee, however the debt moves between BNPL, card and bank
        assert reports.position(db, date(2027, 12, 31))["net_worth"]["amount"] == nw0 - purchase - fee
        assert run_checks(db) == []

    isolated(db, run)


@SETTINGS
@given(
    principal=cents(100000, 5000000),
    fee_pct=st.integers(0, 10),
    payments=st.lists(cents(10000, 90000), min_size=0, max_size=5),
    allocs=st.lists(st.tuples(st.integers(0, 100), st.integers(0, 100)), min_size=0, max_size=5),
)
@pytest.mark.req(*INV, "FR-LOAN-16", "FR-LOAN-17", "FR-LOAN-11", "AT-40")
def test_loan_principal_falls_only_by_allocated_principal(db, principal, fee_pct, payments, allocs):
    def run():
        bank = accounts.create_account(
            db, kind="bank", nickname="B", opening_balance=D(1000000), opening_date=date(2026, 1, 1)
        )
        loan = accounts.create_account(db, kind="loan", loan_type="non_bank", nickname="L")
        fees = (principal * fee_pct / 100).quantize(Decimal("0.01"))
        if fees >= principal:
            return
        terms.disburse(db, loan.id, on=date(2026, 2, 1), principal=principal, to_account_id=bank.id, upfront_fees=fees)
        assert accounts.account_balance(db, loan) == principal  # proceeds are borrowing; liability is the full amount
        assert code(db, "4290") == 0 and code(db, "5990") == fees
        paid = alloc_principal = Decimal(0)
        for a in payments:
            loans.loan_payment(db, on=date(2026, 3, 1), amount=a, loan_account_id=loan.id, from_account_id=bank.id)
            paid += a
            assert accounts.account_balance(db, loan) == principal - alloc_principal  # INV-12: unchanged by payments
        for ppct, ipct in allocs:
            pending = loans.awaiting(db, loan)
            if pending <= 0:
                break
            pr = (pending * ppct / 200).quantize(Decimal("0.01"))
            it = (pending * ipct / 200).quantize(Decimal("0.01"))
            if pr + it <= 0 or pr + it > pending:
                continue
            loans.allocate(
                db, on=date(2026, 4, 1), loan_account_id=loan.id, split={"principal": pr, "interest_profit": it}
            )
            alloc_principal += pr
        assert accounts.account_balance(db, loan) == principal - alloc_principal
        v = loans.loan_view(db, loan)
        assert v["verified_principal"] == principal - alloc_principal
        assert v["awaiting_allocation"] == loans.awaiting(db, loan) and v["awaiting_allocation"] >= 0
        assert run_checks(db) == []

    isolated(db, run)
