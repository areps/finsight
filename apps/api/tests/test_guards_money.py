"""Refusal paths of the money modules: each bad request is rejected with a stable code and leaves no trace.
Closes the Phase 1 waiver W-01 coverage gap (money modules ≥ 95%) with behaviour, not line-touching."""

import uuid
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
from finsight.reports import integrity
from finsight.transactions import service as tx

D = lambda x: Decimal(str(x)).quantize(Decimal("0.01"))  # noqa: E731
OCT = lambda dd: date(2026, 10, dd)  # noqa: E731
NOPE = uuid.uuid4()


_db = None


def code_of(fn):
    """Run fn in a savepoint; it must be refused, and the refusal must leave no trace."""
    sp = _db.begin_nested()
    with pytest.raises(AppError) as e:
        fn()
    sp.rollback()
    return e.value.code


@pytest.fixture
def acc(db):
    global _db
    _db = db
    a = {
        "mb": accounts.create_account(
            db, kind="bank", nickname="Maybank", opening_balance=D(5000), opening_date=OCT(1)
        ),
        "amex": accounts.create_account(db, kind="credit_card", nickname="AMEX"),
        "visa": accounts.create_account(db, kind="credit_card", nickname="Visa"),
        "prop": accounts.create_account(
            db, kind="property", nickname="House", opening_balance=D(1), opening_date=OCT(1)
        ),
        "hl": accounts.create_account(
            db, kind="loan", loan_type="housing", nickname="Housing", opening_balance=D(100000), opening_date=OCT(1)
        ),
    }
    db.commit()
    return a


def _journals(db):
    from sqlalchemy import func, select

    from finsight.ledger.models import Journal

    return db.scalar(select(func.count()).select_from(Journal))


@pytest.mark.req("FR-CC-15", "FR-CC-16", "CR-001")
def test_card_guards(db, acc):
    cyc = lambda cid, **kw: cards.create_cycle(  # noqa: E731
        db, cid, statement_date=OCT(5), due_date=OCT(25), statement_balance=D(100), minimum_due=D(5), **kw
    )
    assert code_of(lambda: cyc(acc["mb"].id)) == "not_card"
    visa_cycle = cyc(acc["visa"].id)
    assert code_of(lambda: cards.update_cycle(db, NOPE, {}, None)) == "cycle_not_found"
    assert (
        code_of(lambda: cards.add_planned(db, NOPE, amount=D(1), planned_date=OCT(20), from_account_id=None))
        == "cycle_not_found"
    )
    assert (
        code_of(lambda: cards.add_planned(db, visa_cycle.id, amount=D(0), planned_date=OCT(20), from_account_id=None))
        == "amount_invalid"
    )
    assert code_of(lambda: cards.cancel_planned(db, NOPE)) == "planned_not_found"
    # a payment to AMEX can't be allocated to a Visa statement
    n = _journals(db)
    assert (
        code_of(
            lambda: tx.card_repayment(
                db,
                on=OCT(20),
                amount=D(50),
                card_account_id=acc["amex"].id,
                from_account_id=acc["mb"].id,
                allocations=[{"card_cycle_id": visa_cycle.id, "amount": D(50)}],
            )
        )
        == "cycle_invalid"
    )
    assert _journals(db) == n


@pytest.mark.req("FR-PASS-01", "FR-PASS-05", "F2")
def test_fund_guards(db, acc):
    mb = acc["mb"].id
    assert code_of(lambda: funds.get_fund(db, NOPE)) == "fund_not_found"
    assert (
        code_of(lambda: funds.receive_unknown(db, on=OCT(2), amount=D(0), to_account_id=mb, from_name=None, note=None))
        == "amount_invalid"
    )
    f, _, _ = funds.receive_unknown(db, on=OCT(2), amount=D(300), to_account_id=mb, from_name="Father", note=None)
    spend = lambda fid, amt, **kw: funds.spend_from_fund(  # noqa: E731
        db, fid, on=OCT(3), amount=amt, from_account_id=mb, description="x", **kw
    )
    assert code_of(lambda: spend(f.id, D(0))) == "amount_invalid"
    assert code_of(lambda: spend(f.id, D(301))) == "fund_overdrawn"
    out, _ = spend(f.id, D(100))
    out_posting = next(p for p in ledger_lines(db, out.id) if p["account_code"] == "9100")

    cls = lambda **kw: funds.classify(db, f.id, on=OCT(4), **kw)  # noqa: E731
    assert code_of(lambda: cls(as_="held_for_others", outflows=[{"posting_id": str(NOPE), "as": "on_behalf"}])) == (
        "outflow_invalid"
    )
    assert code_of(lambda: cls(as_="held_for_others", amount=D(0))) == "amount_invalid"
    assert (
        code_of(
            lambda: cls(
                as_="owned_gift_free",
                amount=D(1),
                outflows=[{"posting_id": out_posting["posting_id"], "as": "on_behalf"}],
            )
        )
        == "outflow_invalid"
    )
    assert (
        code_of(
            lambda: cls(
                as_="owned_gift_free",
                amount=D(1),
                outflows=[{"posting_id": out_posting["posting_id"], "as": "my_expense", "category_code": "9999"}],
            )
        )
        == "category_invalid"
    )
    assert (
        code_of(
            lambda: cls(
                as_="owned_gift_free", amount=D(1), outflows=[{"posting_id": out_posting["posting_id"], "as": "?"}]
            )
        )
        == "outflow_invalid"
    )

    e, _, _ = funds.earmark_own(db, on=OCT(5), account_id=mb, amount=D(200), label="Trip")
    assert code_of(lambda: spend(e.id, D(10), category_code="9999")) == "category_invalid"
    assert code_of(lambda: funds.classify(db, e.id, on=OCT(5), as_="income", amount=D(1))) == "not_unresolved"
    assert (
        code_of(lambda: funds.earmark_own(db, on=OCT(5), account_id=acc["amex"].id, amount=D(1), label="x"))
        == "account_invalid"
    )
    assert integrity.run_checks(db) == []


def ledger_lines(db, event_id):
    return ledger.journal_lines(db, tx.primary_journal(db, event_id).id)


@pytest.mark.req("FR-INC-02", "FR-INC-23", "INV-07")
def test_income_guards(db, acc):
    mb = acc["mb"].id
    assert code_of(lambda: income.get_source(db, NOPE)) == "income_source_not_found"
    src = income.create_source(db, name="Acme", deposit_account_id=mb)
    rec = lambda bd=None, dep=None, end=30: income.create_record(  # noqa: E731
        db, source_id=src.id, period_start=OCT(1), period_end=OCT(end), breakdown=bd, deposit=dep
    )
    earn = [{"type": "basic", "amount": D(1000)}]
    assert code_of(lambda: rec({"earnings": earn, "employee_deductions": [{"type": "epf", "amount": D(2000)}]})) in (
        "net_negative",
        "line_type_invalid",
    )
    assert code_of(lambda: rec({"earnings": earn, "employee_deductions": [{"type": "nope", "amount": D(1)}]})) == (
        "line_type_invalid"
    )
    assert code_of(lambda: rec({"earnings": earn, "employer_contributions": [{"type": "nope", "amount": D(1)}]})) == (
        "line_type_invalid"
    )
    assert code_of(lambda: rec(dep={"account_id": acc["amex"].id, "date": OCT(28), "amount": D(1)})) == (
        "account_invalid"
    )
    assert code_of(lambda: rec(dep={"account_id": mb, "date": OCT(28), "amount": D(0)})) == "amount_invalid"
    assert code_of(lambda: income.add_breakdown(db, NOPE, {"earnings": earn})) == "income_record_not_found"
    assert code_of(lambda: income.link_deposit(db, NOPE, {"account_id": mb, "date": OCT(28), "amount": D(1)})) == (
        "income_record_not_found"
    )


@pytest.mark.req("FR-LOAN-16", "INV-12")
def test_loan_guards_and_fee_split(db, acc):
    pay = lambda amt, split=None: loans.loan_payment(  # noqa: E731
        db, on=OCT(10), amount=amt, loan_account_id=acc["hl"].id, from_account_id=acc["mb"].id, split=split
    )
    assert code_of(lambda: pay(D(0))) == "amount_invalid"
    assert code_of(lambda: pay(D(100), {"principal": D(150), "interest_profit": D(-50)})) == "amount_invalid"
    pay(D(1310), {"principal": D(820), "interest_profit": D(480), "fees": D(10)})
    assert ledger.balance(db, ledger.account_by_code(db, "5990").id) == D(10)
    assert integrity.run_checks(db) == []


@pytest.mark.req("FR-COM-01", "INV-10")
def test_commitment_guards(db, acc):
    assert code_of(lambda: commitments.get(db, NOPE)) == "commitment_not_found"
    c = commitments.create(
        db,
        kind="subscription",
        label="Netflix",
        settlement_path="via_card",
        cadence="monthly",
        start_date=OCT(1),
        funding_account_id=acc["amex"].id,
        due_day=15,
        expected_amount=D(55),
    )
    assert code_of(lambda: commitments.update(db, c.id, effective_from=OCT(2), changes={"status": "zombie"})) == (
        "status_invalid"
    )
    assert code_of(lambda: commitments.link_payment(db, NOPE, posting_id=NOPE, amount=D(1))) == "occurrence_not_found"
    assert code_of(lambda: commitments.unlink(db, NOPE)) == "link_not_found"


@pytest.mark.req("INV-11", "FR-SHARE-01", "FR-TXN-01")
def test_transaction_guards(db, acc):
    mb, amex = acc["mb"].id, acc["amex"].id
    assert (
        code_of(
            lambda: tx.spend(
                db, on=OCT(2), amount=D(5), from_account_id=acc["prop"].id, category_code="5110", description="x"
            )
        )
        == "payment_account_invalid"
    )
    assert (
        code_of(
            lambda: tx.shared_purchase(
                db,
                on=OCT(2),
                total=D(60),
                paid_from_account_id=amex,
                category_code="5120",
                my_share=D(12),
                merchant="ZUS",
                others=[{"counterparty_id": NOPE, "amount": D(48)}],
            )
        )
        == "person_invalid"
    )
    assert (
        code_of(
            lambda: tx.shared_purchase(
                db,
                on=OCT(2),
                total=D(60),
                paid_from_account_id=amex,
                category_code="5120",
                my_share=D(10),
                merchant="ZUS",
                others=[{"name": "Ben", "amount": D(48)}],
            )
        )
        == "portions_mismatch"
    )
    ben = accounts.get_or_create_counterparty(db, "Ben")
    assert (
        code_of(
            lambda: tx.reimbursement_received(db, on=OCT(3), amount=D(5), to_account_id=amex, counterparty_id=ben.id)
        )
        == "account_invalid"
    )
    ev, _ = tx.spend(db, on=OCT(2), amount=D(5), from_account_id=mb, category_code="5110", description="x")
    tx.reverse_event(db, ev.id, "wrong entry", OCT(3))
    assert code_of(lambda: tx.reverse_event(db, ev.id, "again", OCT(3))) in ("nothing_to_reverse", "already_reversed")
