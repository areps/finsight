"""Every ledger guard rejects bad input with a stable error code (INV-01, F1–F4, INV-09a/b/c)."""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from finsight.accounts import service as accounts
from finsight.core.errors import AppError
from finsight.funds import service as funds
from finsight.income import service as income
from finsight.ledger import service as ledger
from finsight.ledger.service import JournalDraft, Line
from finsight.settings.service import patch_settings
from finsight.transactions import service as tx

D = lambda x: Decimal(str(x)).quantize(Decimal("0.01"))  # noqa: E731
OCT = lambda dd: date(2026, 10, dd)  # noqa: E731


@pytest.fixture
def mb(db):
    fa = accounts.create_account(db, kind="bank", nickname="Maybank", opening_balance=D(1000), opening_date=OCT(1))
    db.commit()
    return fa


def code_of(fn):
    with pytest.raises(AppError) as e:
        fn()
    return e.value.code


@pytest.mark.req("INV-01", "F1", "F4", "INV-09a")
def test_post_journal_guards(db, mb):
    leaf = mb.ledger_account_id
    post = lambda lines, kind="spend", **kw: ledger.post_journal(db, JournalDraft(OCT(2), kind, lines, **kw))  # noqa
    assert code_of(lambda: post([Line(leaf, D(1))])) == "journal_unbalanced"
    assert code_of(lambda: post([Line(leaf, D(0)), Line("5590", D(0), "accrual")])) == "zero_line"
    assert code_of(lambda: post([Line("5000", D(1), "accrual"), Line(leaf, D(-1))])) == "account_not_postable"
    assert code_of(lambda: post([Line("X999", D(1), "accrual"), Line(leaf, D(-1))])) == "account_not_found"
    assert code_of(lambda: post([Line(uuid.uuid4(), D(1), "accrual"), Line(leaf, D(-1))])) == "account_not_found"
    assert (
        code_of(lambda: post([Line("5590", D(1), "accrual", fund_id=uuid.uuid4()), Line(leaf, D(-1))]))
        == "fund_not_found"
    )
    f, _, _ = funds.receive_unknown(db, on=OCT(2), amount=D(10), to_account_id=mb.id, from_name=None, note="x")
    assert code_of(lambda: post([Line("5590", D(1), "accrual", fund_id=f.id), Line(leaf, D(-1))])) == "fund_not_allowed"
    assert code_of(lambda: post([Line("9200", D(1), "accrual"), Line(leaf, D(-1))])) == "loan_reference_required"
    assert (
        code_of(lambda: post([Line("5590", D(1), "reclassification"), Line(leaf, D(-1))], kind="reclassification"))
        == "cash_line_in_classification"
    )
    assert (
        code_of(
            lambda: post(
                [Line(leaf, D(1), "fund_movement", fund_id=f.id), Line("5590", D(-1), "fund_movement")],
                kind="fund_movement",
            )
        )
        == "fund_movement_unbalanced"
    )
    assert (
        code_of(
            lambda: post(
                [Line(leaf, D(-20), "fund_movement", fund_id=f.id), Line(leaf, D(20), "fund_movement")],
                kind="fund_movement",
            )
        )
        == "fund_overdrawn"
    )
    assert code_of(lambda: ledger.reverse_journal(db, uuid.uuid4(), "why", OCT(2))) == "journal_not_found"
    assert code_of(lambda: ledger.reverse_journal(db, uuid.uuid4(), " ", OCT(2))) == "reason_required"
    assert code_of(lambda: ledger.account_by_code(db, "nope")) == "account_not_found"
    assert ledger.balances_by_account(db, OCT(31))


@pytest.mark.req("FR-INC-21")
def test_epf_withdrawal_and_transfers(db, mb):
    patch_settings(db, {"epf_tracking_enabled": True})
    ev = {"user_confirmed": True}
    income.epf_reconcile(
        db,
        official_balance=D(1000),
        as_of=OCT(10),
        explained=[
            {"kind": "pre_finsight_opening", "amount": D(1200), "evidence": ev},
            {"kind": "withdrawal", "amount": D(300), "evidence": ev, "to_account_id": mb.id},
            {"kind": "transfer_out", "amount": D(100), "evidence": {"statement_reference": "p.2"}},
            {"kind": "dividend", "amount": D(200), "evidence": {"document_id": str(uuid.uuid4())}},
        ],
    )
    db.commit()
    st = income.epf_status(db)
    assert st["ledger_balance"] == D(1000) and st["verified"]
    assert accounts.account_balance(db, mb) == D(1300)  # Fleksibel withdrawal is real cash in
    assert (
        code_of(
            lambda: income.epf_reconcile(
                db, official_balance=D(1), as_of=OCT(11), explained=[{"kind": "magic", "amount": D(1), "evidence": ev}]
            )
        )
        == "explanation_invalid"
    )


def test_misc_transaction_guards(db, mb):
    ev, _ = tx.spend(db, on=OCT(2), amount=D(10), from_account_id=mb.id, category_code="5110", description="Lunch")
    assert code_of(lambda: tx.recategorise(db, ev.id, "5110", OCT(2))) == "nothing_to_change"
    tx.recategorise(db, ev.id, "5120", OCT(2))
    tx.recategorise(db, ev.id, "5130", OCT(2))
    db.commit()
    assert tx.confirm(db, ev.id) >= 1
    tx.reverse_event(db, ev.id, "wrong entry", OCT(3))
    db.commit()
    for c in ("5110", "5120", "5130"):
        assert ledger.balance(db, ledger.account_by_code(db, c).id) == D(0)
    assert code_of(lambda: tx.get_event(db, uuid.uuid4())) == "transaction_not_found"
    assert code_of(lambda: accounts.get_account(db, uuid.uuid4())) == "account_not_found"
    assert (
        code_of(lambda: accounts.create_account(db, kind="bank", nickname="x", masked_number="12345"))
        == "masked_number_invalid"
    )
    assert code_of(lambda: accounts.create_account(db, kind="loan", nickname="x")) == "loan_type_required"
    assert code_of(lambda: accounts.create_account(db, kind="spaceship", nickname="x")) == "account_kind_invalid"
    assert code_of(lambda: accounts.post_opening_balance(db, mb, D(0), OCT(1))) == "amount_invalid"
