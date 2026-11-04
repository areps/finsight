"""AT-43 / FR-BNPL-04 / INV-03: a BNPL instalment that arrives as an imported card-statement row is a repayment, not
new spending. With a matching due instalment the importer proposes settling it; without one it never defaults to
spending. Synthetic card statement (reference layout)."""

import uuid
from datetime import date

import pytest

from finsight.bnpl import service as bnpl
from finsight.ledger import service as ledger
from finsight.reports import integrity
from tests import synthetic as s
from tests.test_api_security import client, login, write_headers  # noqa: F401
from tests.test_imports_e2e import api, import_doc, line, work  # noqa: F401

D = s.D
NOV = lambda d: date(2026, 11, d)  # noqa: E731


def _spend(db, code="5210"):
    return ledger.balance(db, ledger.account_by_code(db, code).id)


def _card_statement(api, card, rows):  # noqa: F811
    spec = s.Spec(
        rows=rows, opening=D("0.00"), period_start=date(2026, 10, 26), period_end=NOV(25), kind="card", last4="5678"
    )
    _, st = import_doc(api, s.render(spec), f"card-{uuid.uuid4().hex[:6]}.pdf", account_id=card)
    assert st["readiness"] == "ready", st["validation"]
    return st


@pytest.fixture
def setup(api, db):  # noqa: F811
    card = api.post(
        "/accounts",
        {
            "kind": "credit_card",
            "nickname": "Card",
            "masked_number": "5678",
            "opening_balance": "0.00",
            "opening_date": "2026-10-25",
            "card": {"credit_limit": "9000.00", "statement_day": 25, "due_day": 14},
        },
    )["id"]
    atome = api.post(
        "/accounts", {"kind": "bnpl", "nickname": "Atome", "opening_balance": "0.00", "opening_date": "2026-10-01"}
    )["id"]
    plan = bnpl.create_plan(
        db,
        account_id=uuid.UUID(atome),
        provider="Atome",
        purchase_date=date(2026, 10, 20),
        purchase_amount=D("300.00"),
        count=3,
        first_due_date=NOV(20),
        merchant="Store",
        category_code="5210",
    )
    db.commit()
    return {"card": card, "atome": atome, "plan": plan}


@pytest.mark.req("AT-43", "FR-BNPL-04", "INV-03", "INV-04")
def test_bnpl_row_on_card_statement_settles_the_instalment_once(api, setup, db):  # noqa: F811
    assert _spend(db) == D("300.00")  # purchase recognised once, when the plan was recorded
    st = _card_statement(api, setup["card"], [s.Row(NOV(20), "ATOME MY PAYMENT", D("100.00"), "debit", "purchase")])
    ln = line(st, "ATOME")
    assert ln["proposal"]["action"] == "bnpl_instalment" and ln["proposal"]["needs_decision"]
    assert "not new spending" in ln["proposal"]["why"]
    api.put(f"/statement-lines/{ln['id']}/decision", {"action": "bnpl_instalment", "params": ln["proposal"]["params"]})
    out = api.post(f"/statements/{st['id']}/post", {})
    assert out["status"] == "posted" and out["reconciliation_status"] == "reconciled"
    db.expire_all()
    assert _spend(db) == D("300.00")  # still once: no second expense
    from finsight.accounts.models import FinancialAccount

    atome = db.get(FinancialAccount, uuid.UUID(setup["atome"]))
    card = db.get(FinancialAccount, uuid.UUID(setup["card"]))
    from finsight.accounts.service import account_balance

    assert account_balance(db, atome) == D("200.00")  # BNPL liability settled by the instalment
    assert account_balance(db, card) == D("100.00")  # the card now owes it
    assert bnpl.instalments(db, setup["plan"].id)[0].status == "card_settled"
    assert integrity.run_checks(db) == []


@pytest.mark.req("AT-43", "FR-BNPL-04", "AT-09")
def test_bnpl_row_without_a_matching_plan_is_never_defaulted_to_spending(api, setup, db):  # noqa: F811
    st = _card_statement(
        api,
        setup["card"],
        [
            s.Row(NOV(20), "SPAYLATER SHOPEE", D("45.00"), "debit", "purchase"),  # no SPayLater plan in Finsight
            s.Row(NOV(21), "ATOME MY PAYMENT", D("99.00"), "debit", "purchase"),  # Atome, but no 99.00 instalment
        ],
    )
    for text in ("SPAYLATER", "ATOME"):
        p = line(st, text)["proposal"]
        assert p["action"] is None and p["needs_decision"] and "count the purchase twice" in p["why"]
    assert _spend(db) == D("300.00")


@pytest.mark.req("AT-43", "FR-BNPL-04")
def test_instalment_already_paid_by_card_is_matched_not_reposted(api, setup, db):  # noqa: F811
    inst = bnpl.instalments(db, setup["plan"].id)[0]
    bnpl.pay_instalment(db, inst.id, on=NOV(20), from_account_id=uuid.UUID(setup["card"]))
    db.commit()
    st = _card_statement(api, setup["card"], [s.Row(NOV(20), "ATOME MY PAYMENT", D("100.00"), "debit", "purchase")])
    p = line(st, "ATOME")["proposal"]
    assert p["action"] == "attach" and p["source"] == "match"  # links to the recorded settlement
    assert _spend(db) == D("300.00")


def _balances(db, setup, extra=None):
    from finsight.accounts.models import FinancialAccount
    from finsight.accounts.service import account_balance

    db.expire_all()
    out = {k: account_balance(db, db.get(FinancialAccount, uuid.UUID(setup[k]))) for k in ("atome", "card")}
    if extra:
        out["bank"] = account_balance(db, db.get(FinancialAccount, uuid.UUID(extra)))
    return out


@pytest.mark.req("AT-43", "FR-BNPL-04", "INV-03", "INV-04")
def test_rm100_instalment_to_card_moves_liability_exactly(api, setup, db):  # noqa: F811
    """Owner check (2026-11-04): BNPL −100, card +100, personal expense +0."""
    before = _balances(db, setup)
    st = _card_statement(api, setup["card"], [s.Row(NOV(20), "ATOME MY PAYMENT", D("100.00"), "debit", "purchase")])
    ln = line(st, "ATOME")
    api.put(f"/statement-lines/{ln['id']}/decision", {"action": "bnpl_instalment", "params": ln["proposal"]["params"]})
    api.post(f"/statements/{st['id']}/post", {})
    after = _balances(db, setup)
    assert after["atome"] - before["atome"] == D("-100.00")  # BNPL liability down 100
    assert after["card"] - before["card"] == D("100.00")  # card liability up 100
    assert _spend(db) == D("300.00")  # no additional personal expense


@pytest.mark.req("AT-43", "FR-BNPL-02", "INV-03")
def test_direct_bank_repayment_imported_from_the_bank_statement(api, setup, db):  # noqa: F811
    bank = api.post(
        "/accounts", {"kind": "bank", "nickname": "Bank", "opening_balance": "1000.00", "opening_date": "2026-10-31"}
    )["id"]
    spec = s.Spec(
        rows=[s.Row(NOV(20), "ATOME MY PAYMENT", D("100.00"), "debit")],
        opening=D("1000.00"),
        period_start=NOV(1),
        period_end=NOV(30),
    )
    _, st = import_doc(api, s.bank_csv(spec), "bank-nov.csv", account_id=bank)
    ln = line(st, "ATOME")
    assert ln["proposal"]["action"] == "bnpl_instalment"
    api.put(f"/statement-lines/{ln['id']}/decision", {"action": "bnpl_instalment", "params": ln["proposal"]["params"]})
    api.post(f"/statements/{st['id']}/post", {})
    b = _balances(db, setup, bank)
    assert b["atome"] == D("200.00") and b["bank"] == D("900.00") and b["card"] == D("0.00")
    assert _spend(db) == D("300.00")
    assert bnpl.instalments(db, setup["plan"].id)[0].status == "paid"
    assert integrity.run_checks(db) == []


@pytest.mark.req("AT-43", "FR-IMP-10", "AT-07")
def test_repeated_and_overlapping_imports_never_settle_twice(api, setup, db):  # noqa: F811
    rows = [s.Row(NOV(20), "ATOME MY PAYMENT", D("100.00"), "debit", "purchase")]
    st = _card_statement(api, setup["card"], rows)
    ln = line(st, "ATOME")
    api.put(f"/statement-lines/{ln['id']}/decision", {"action": "bnpl_instalment", "params": ln["proposal"]["params"]})
    api.post(f"/statements/{st['id']}/post", {})
    once = _balances(db, setup)
    # the very same file again is refused outright
    spec = s.Spec(
        rows=rows, opening=D("0.00"), period_start=date(2026, 10, 26), period_end=NOV(25), kind="card", last4="5678"
    )
    api.upload(s.render(spec), "again.pdf", expect=409, account_id=setup["card"])
    # an overlapping re-download (same row, plus a new one): the BNPL row is a duplicate, kept as evidence only
    over = _card_statement(api, setup["card"], rows + [s.Row(NOV(22), "SYNTH CAFE", D("10.00"), "debit", "purchase")])
    dup = line(over, "ATOME")
    assert dup["state"] == "duplicate" and dup["proposal"]["action"] == "attach"
    cafe = line(over, "SYNTH CAFE")
    api.put(f"/statement-lines/{cafe['id']}/decision", {"action": "spend", "params": {"category_code": "5110"}})
    api.put(f"/statement-lines/{dup['id']}/decision", {"action": "attach", "params": dup["proposal"]["params"]})
    api.post(f"/statements/{over['id']}/post", {})
    twice = _balances(db, setup)
    assert twice["atome"] == once["atome"] == D("200.00")  # settled once only
    assert twice["card"] == once["card"] + D("10.00")  # only the new café row
    assert [i.status for i in bnpl.instalments(db, setup["plan"].id)][:2] == ["card_settled", "due"]
    assert integrity.run_checks(db) == []


@pytest.mark.req("AT-43", "INV-04")
def test_matching_an_already_recorded_instalment_keeps_both_liabilities(api, setup, db):  # noqa: F811
    inst = bnpl.instalments(db, setup["plan"].id)[0]
    bnpl.pay_instalment(db, inst.id, on=NOV(20), from_account_id=uuid.UUID(setup["card"]))
    db.commit()
    before = _balances(db, setup)
    assert before == {"atome": D("200.00"), "card": D("100.00")}
    st = _card_statement(api, setup["card"], [s.Row(NOV(20), "ATOME MY PAYMENT", D("100.00"), "debit", "purchase")])
    ln = line(st, "ATOME")
    api.put(f"/statement-lines/{ln['id']}/decision", {"action": "attach", "params": ln["proposal"]["params"]})
    api.post(f"/statements/{st['id']}/post", {})
    assert _balances(db, setup) == before  # matched as evidence: no liability disappears, nothing reposted
    assert _spend(db) == D("300.00")
    assert integrity.run_checks(db) == []
