"""CR-009 / Phase 4.5 assistant (docs/design/phase-4-5/README.md). A scripted provider stands in for Claude
(mocked AI — no network). Covers the owner's mandatory safeguards (G1 approval 2026-11-02): drafts only, strict
schemas, domain services, idempotent and concurrency-safe confirm, revalidation (stale / conflicting / dependent),
no invented values, preview of gross / personal / accounts / liabilities / receivables, immutable audit, shared
token cap, AI off = zero calls, secrets never stored, minimum context, and the canonical financial examples."""

import socket
import threading
import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text

import finsight.models  # noqa: F401
from finsight.accounts import service as accounts
from finsight.assistant import provider as providers
from finsight.assistant import service as chat
from finsight.assistant.models import ChatConfirmation, ChatMessage, ChatProposal
from finsight.core.errors import AppError
from finsight.ledger import service as ledger
from finsight.ledger.models import Journal
from finsight.reports.integrity import run_checks
from finsight.transactions.models import TransactionEvent

D = lambda x: Decimal(str(x)).quantize(Decimal("0.01"))  # noqa: E731
ON = "2026-10-05"


def acct(ref, kind, nickname, opening="0.00", **kw):
    return {
        "name": "propose_account",
        "input": {
            "ref": ref,
            "why": "test",
            "kind": kind,
            "nickname": nickname,
            "opening_balance": opening,
            "opening_date": "2026-10-01",
            **kw,
        },
    }


def txn(ref, action, **kw):
    return {"name": "propose_transaction", "input": {"ref": ref, "why": "test", "action": action, "date": ON, **kw}}


@pytest.fixture
def ai(monkeypatch, db):
    from finsight.core.config import get_settings
    from finsight.settings import service as settings

    monkeypatch.setenv("FINSIGHT_AI_ENABLED", "true")
    monkeypatch.setenv("FINSIGHT_ANTHROPIC_API_KEY", "test-key-not-real")
    get_settings.cache_clear()
    settings.patch_settings(db, {"ai_enabled": True})
    db.commit()
    stub = providers.ScriptedProvider()
    providers.set_provider_for_tests(stub)
    yield stub
    providers.set_provider_for_tests(None)
    get_settings.cache_clear()


def say(db, ai, script: list[dict], text_="please draft this"):
    ai.script = {text_: script}
    s = chat.new_session(db)
    chat.send(db, s.id, text_)
    db.commit()
    return s


def props(db, s):
    return {p.ref: p for p in db.scalars(select(ChatProposal).where(ChatProposal.session_id == s.id))}


def code(fn):
    with pytest.raises(AppError) as e:
        fn()
    return e.value.code


def bal(db, code_):
    return ledger.balance(db, ledger.account_by_code(db, code_).id)


def spending(db):
    from finsight.ledger.chart import SPENDING_CATEGORIES

    return sum((bal(db, c) for c in SPENDING_CATEGORIES), D(0))


# ------------------------------------------------------------------ AI off, cap, minimum context, secrets
@pytest.mark.req("CR-009", "NFR-AI-01", "AT-78")
def test_ai_off_means_zero_calls_and_nothing_stored(db, monkeypatch):
    def guard(*a, **k):
        raise AssertionError("outbound network call attempted")

    monkeypatch.setattr(socket.socket, "connect", guard)
    s = chat.new_session(db)
    assert code(lambda: chat.send(db, s.id, "add my Maybank account")) == "ai_disabled"
    db.rollback()
    assert db.scalar(select(func.count()).select_from(ChatMessage)) == 0
    # manual workflows untouched
    accounts.create_account(
        db, kind="bank", nickname="Manual still works", opening_balance=D(1), opening_date=date(2026, 10, 1)
    )
    db.commit()


@pytest.mark.req("CR-009", "NFR-AI-03")
def test_chat_tokens_count_against_the_shared_monthly_cap(db, ai):
    from finsight.imports.ai import usage_this_month
    from finsight.settings import service as settings

    say(db, ai, [], "hello")
    u = usage_this_month(db)
    assert u["chat_tokens"] == 200 and u["tokens"] >= 200
    settings.patch_settings(db, {"ai_monthly_token_cap": 150})
    db.commit()
    s = chat.new_session(db)
    assert code(lambda: chat.send(db, s.id, "hello again")) == "ai_cap_reached"
    assert len(ai.calls) == 1  # the second message never reached the provider


@pytest.mark.req("CR-009", "NFR-SEC")
def test_secrets_are_never_stored_or_sent(db, ai):
    key = "sk-ant-" + "x" * 24
    card = " ".join(["4111"] * 4)
    s = say(db, ai, [], f"my password is hunter2 and key {key} card {card}")
    stored = " ".join(m.text for m in db.scalars(select(ChatMessage)))
    sent = str(ai.calls[-1])
    for secret in ("hunter2", key, card):
        assert secret not in stored and secret not in sent
    assert any(m.role == "notice" for m in db.scalars(select(ChatMessage).where(ChatMessage.session_id == s.id)))


@pytest.mark.req("CR-009", "NFR-AI-04")
def test_only_minimum_context_is_sent(db, ai):
    accounts.create_account(
        db,
        kind="bank",
        nickname="Savings",
        masked_number="1234",
        opening_balance=D("4321.77"),
        opening_date=date(2026, 10, 1),
    )
    db.commit()
    say(db, ai, [], "hi")
    system = ai.calls[-1]["system"]
    assert "Savings" in system and "1234" in system
    assert "4321" not in system  # no balances, statements or history


# ------------------------------------------------------------------ invalid AI output
@pytest.mark.req("CR-009", "FR-AI-05")
def test_invalid_ai_output_becomes_an_unconfirmable_card_and_saves_nothing(db, ai):
    s = say(
        db,
        ai,
        [
            txn("t1", "spend", amount="12.555", from_account="x", description="bad cents"),
            {"name": "delete_everything", "input": {"ref": "x1", "why": "?"}},
            txn("t2", "spend", amount="10.00", description="extra", evil=True),
            txn("t3", "spend", amount="10.00", description="sneaky", allow_duplicate=True),  # owner-only field
        ],
    )
    p = props(db, s)
    assert p["t1"].status == p["x1"].status == p["t2"].status == "invalid"
    assert p["t3"].status == "draft" and p["t3"].payload["allow_duplicate"] is False
    jc = db.scalar(select(func.count()).select_from(Journal))
    assert code(lambda: chat.confirm(db, p["t1"].id)) == "proposal_not_open"
    assert code(lambda: chat.confirm(db, p["t3"].id)) == "proposal_incomplete"  # no account: never guessed
    assert db.scalar(select(func.count()).select_from(Journal)) == jc


# ------------------------------------------------------------------ never invent
@pytest.mark.req("CR-009", "FR-AI-05")
def test_missing_opening_balance_is_never_invented(db, ai):
    s = say(
        db, ai, [{"name": "propose_account", "input": {"ref": "a1", "why": "t", "kind": "bank", "nickname": "CIMB"}}]
    )
    a1 = props(db, s)["a1"]
    out = chat.proposal_out(db, a1)
    assert out["preview"]["missing"] == ["opening_balance", "opening_date"] and not out["confirm_all"]
    assert code(lambda: chat.confirm(db, a1.id)) == "proposal_incomplete"
    chat.edit(db, a1.id, {"no_opening_balance": True})  # the owner, explicitly
    chat.confirm(db, a1.id)
    db.commit()
    assert db.get(ChatProposal, a1.id).status == "confirmed"


# ------------------------------------------------------------------ dependencies, confirm all, canonical examples
@pytest.mark.req("CR-009", "AT-01", "AT-02", "FR-CC-01")
def test_card_to_tng_and_card_repayment_via_chat(db, ai):
    s = say(
        db,
        ai,
        [
            acct("a1", "bank", "Chat Maybank", "1000.00"),
            acct("a2", "credit_card", "Chat AMEX", "0.00", credit_limit="8000.00", statement_day=25, due_day=14),
            acct("a3", "ewallet", "Chat TNG", "0.00"),
            txn("t1", "ewallet_reload", amount="200.00", from_account="a2", to_account="a3"),
            txn("t2", "card_repayment", amount="200.00", from_account="a1", to_account="a2"),
        ],
    )
    p = props(db, s)
    assert chat.proposal_out(db, p["t1"])["preview"]["blocked_by"] == ["a2", "a3"]
    assert code(lambda: chat.confirm(db, p["t1"].id)) == "depends_on_unconfirmed"
    out = chat.confirm_all(db, s.id)
    db.commit()
    assert sorted(out["confirmed"]) == ["a1", "a2", "a3"]
    assert {x["ref"] for x in out["skipped"]} == {"t1", "t2"}  # money movements: always one by one
    pv = chat.proposal_out(db, db.get(ChatProposal, p["t1"].id))["preview"]
    e = pv["effects"]
    assert pv["ready"] and e["gross_amount"] == D(200) and e["personal_expense"] == D(0)
    assert {"account": "Chat TNG", "change": D(200)} in e["accounts"]
    assert {"account": "Chat AMEX", "owed_change": D(200)} in e["liabilities"]
    before = spending(db)
    chat.confirm(db, p["t1"].id)
    chat.confirm(db, p["t2"].id)
    db.commit()
    assert spending(db) == before == D(0)  # reload and repayment are not spending
    amex = db.get(accounts.FinancialAccount, db.get(ChatProposal, p["a2"].id).created_id)
    assert accounts.account_balance(db, amex) == D(0)
    j = db.scalar(select(Journal).where(Journal.kind == "ewallet_reload"))
    assert j.source == "assistant"
    assert run_checks(db) == []


@pytest.mark.req("CR-009", "AT-05", "FR-SHARE-01")
def test_zus_shared_purchase_shows_gross_personal_and_receivable(db, ai):
    card = accounts.create_account(
        db,
        kind="credit_card",
        nickname="Card",
        opening_balance=D(0),
        opening_date=date(2026, 10, 1),
        card={"credit_limit": D(5000)},
    )
    db.commit()
    s = say(
        db,
        ai,
        [
            txn(
                "t1",
                "shared_purchase",
                amount="60.00",
                from_account=str(card.id),
                category_code="5120",
                merchant="ZUS",
                my_share="12.00",
                others=[{"name": "Ben", "amount": "48.00"}],
            )
        ],
    )
    t1 = props(db, s)["t1"]
    e = chat.proposal_out(db, t1)["preview"]["effects"]
    assert e["gross_amount"] == D(60) and e["personal_expense"] == D(12)
    assert e["receivables"] and e["receivables"][0]["change"] == D(48)
    assert {"account": "Card", "owed_change": D(60)} in e["liabilities"]
    chat.confirm(db, t1.id)
    db.commit()
    assert spending(db) == D(12) and bal(db, "1310") == D(48)


@pytest.mark.req("CR-009", "INV-12", "FR-LOAN-16")
def test_loan_repayment_is_never_split_by_the_assistant(db, ai):
    bank = accounts.create_account(
        db, kind="bank", nickname="Bank", opening_balance=D(2000), opening_date=date(2026, 10, 1)
    )
    loan = accounts.create_account(
        db,
        kind="loan",
        nickname="Car HP",
        loan_type="hire_purchase",
        opening_balance=D(30000),
        opening_date=date(2026, 10, 1),
    )
    db.commit()
    s = say(db, ai, [txn("t1", "loan_repayment", amount="700.00", from_account=str(bank.id), to_account=str(loan.id))])
    chat.confirm(db, props(db, s)["t1"].id)
    db.commit()
    assert bal(db, "9200") != D(0)  # waiting for allocation, not principal
    assert accounts.account_balance(db, loan) == D(30000)


# ------------------------------------------------------------------ idempotency, concurrency, staleness, duplicates
@pytest.mark.req("CR-009")
def test_confirm_twice_is_idempotent(db, ai):
    s = say(db, ai, [acct("a1", "bank", "Once only", "10.00")])
    a1 = props(db, s)["a1"]
    first = chat.confirm(db, a1.id).created_id
    db.commit()
    assert chat.confirm(db, a1.id).created_id == first
    db.commit()
    assert (
        db.scalar(
            select(func.count())
            .select_from(accounts.FinancialAccount)
            .where(accounts.FinancialAccount.nickname == "Once only")
        )
        == 1
    )
    assert db.scalar(select(func.count()).select_from(ChatConfirmation)) == 1


@pytest.mark.req("CR-009")
def test_concurrent_confirms_create_exactly_one_record(db, ai):
    from finsight.core.db import session_factory

    s = say(db, ai, [acct("a1", "bank", "Race", "10.00")])
    pid = props(db, s)["a1"].id
    db.close()
    results, barrier = [], threading.Barrier(4)

    def worker():
        sess = session_factory()()
        try:
            barrier.wait()
            p = chat.confirm(sess, pid)
            sess.commit()
            results.append(p.created_id)
        except Exception as e:  # noqa: BLE001
            results.append(e)
        finally:
            sess.close()

    ts = [threading.Thread(target=worker) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len({r for r in results if isinstance(r, uuid.UUID)}) == 1, results
    sess = session_factory()()
    assert (
        sess.scalar(
            select(func.count())
            .select_from(accounts.FinancialAccount)
            .where(accounts.FinancialAccount.nickname == "Race")
        )
        == 1
    )
    assert sess.scalar(select(func.count()).select_from(ChatConfirmation)) == 1
    sess.close()


@pytest.mark.req("CR-009")
def test_stale_and_conflicting_drafts_are_rejected(db, ai):
    bank = accounts.create_account(
        db, kind="bank", nickname="Old bank", opening_balance=D(100), opening_date=date(2026, 10, 1)
    )
    db.commit()
    s = say(
        db,
        ai,
        [
            txn("t1", "spend", amount="10.00", from_account=str(bank.id), description="Lunch", category_code="5110"),
            acct("a1", "bank", "Twin", "5.00"),
        ],
    )
    p = props(db, s)
    bank.archived = True
    accounts.create_account(db, kind="bank", nickname="twin", opening_balance=D(1), opening_date=date(2026, 10, 1))
    db.commit()
    assert code(lambda: chat.confirm(db, p["t1"].id)) == "proposal_stale"
    db.rollback()
    assert code(lambda: chat.confirm(db, p["a1"].id)) == "account_exists"
    db.rollback()
    p["a1"].schema_version = 0
    db.commit()
    assert code(lambda: chat.confirm(db, p["a1"].id)) == "proposal_stale"


@pytest.mark.req("CR-009")
def test_duplicate_guard_and_owner_override(db, ai):
    bank = accounts.create_account(
        db, kind="bank", nickname="Bank", opening_balance=D(100), opening_date=date(2026, 10, 1)
    )
    from finsight.transactions import service as tx

    tx.spend(
        db,
        on=date(2026, 10, 4),
        amount=D("12.00"),
        from_account_id=bank.id,
        category_code="5120",
        description="ZUS",
        merchant="ZUS",
    )
    db.commit()
    s = say(
        db,
        ai,
        [txn("t1", "spend", amount="12.00", from_account=str(bank.id), description="ZUS coffee", category_code="5120")],
    )
    t1 = props(db, s)["t1"]
    pv = chat.proposal_out(db, t1)["preview"]
    assert pv["problem"]["code"] == "possible_duplicate"
    assert code(lambda: chat.confirm(db, t1.id)) == "possible_duplicate"
    db.rollback()
    chat.edit(db, t1.id, {"allow_duplicate": True})
    chat.confirm(db, t1.id)
    db.commit()
    assert db.scalar(select(func.count()).select_from(TransactionEvent).where(TransactionEvent.kind == "spend")) == 2


@pytest.mark.req("CR-009")
def test_failed_write_saves_nothing(db, ai):
    bank = accounts.create_account(
        db, kind="bank", nickname="B1", opening_balance=D(100), opening_date=date(2026, 10, 1)
    )
    bank2 = accounts.create_account(
        db, kind="bank", nickname="B2", opening_balance=D(0), opening_date=date(2026, 10, 1)
    )
    db.commit()
    s = say(db, ai, [txn("t1", "ewallet_reload", amount="20.00", from_account=str(bank.id), to_account=str(bank2.id))])
    t1 = props(db, s)["t1"]
    jc = db.scalar(select(func.count()).select_from(Journal))
    with pytest.raises(AppError):
        chat.confirm(db, t1.id)  # a bank isn't an eWallet: the domain service refuses
    db.rollback()
    assert db.scalar(select(func.count()).select_from(Journal)) == jc
    assert db.get(ChatProposal, t1.id).status == "draft"
    assert db.scalar(select(func.count()).select_from(ChatConfirmation)) == 0


# ------------------------------------------------------------------ audit, deletion
@pytest.mark.req("CR-009", "INV-08")
def test_confirmation_audit_is_immutable_and_survives_deleting_the_conversation(db, ai):
    s = say(db, ai, [acct("a1", "bank", "Audit me", "10.00")])
    a1 = props(db, s)["a1"]
    chat.confirm(db, a1.id)
    db.commit()
    c = db.scalar(select(ChatConfirmation))
    assert c.proposal_id == a1.id and len(c.payload_sha256) == 64
    from sqlalchemy.exc import DBAPIError

    with pytest.raises(DBAPIError, match="permission denied"):  # the app role can only insert
        db.execute(text("UPDATE chat_confirmation SET kind = 'x'"))
    db.rollback()
    from tests.conftest import _owner_conn

    with _owner_conn() as c, pytest.raises(Exception, match="immutable"):  # noqa: B017 — and the trigger stops the owner role
        c.execute("DELETE FROM chat_confirmation")
    chat.delete_session(db, s.id)
    db.commit()
    assert db.scalar(select(func.count()).select_from(ChatMessage)) == 0
    assert db.scalar(select(func.count()).select_from(ChatConfirmation)) == 1
    assert run_checks(db) == []


@pytest.mark.req("CR-009")
def test_discard_and_edit_rules(db, ai):
    s = say(db, ai, [acct("a1", "bank", "Edit me", "10.00")])
    a1 = props(db, s)["a1"]
    assert code(lambda: chat.edit(db, a1.id, {"opening_balance": "1.234"})) == "proposal_invalid"
    chat.edit(db, a1.id, {"nickname": "Edited"})
    chat.discard(db, a1.id)
    assert code(lambda: chat.confirm(db, a1.id)) == "proposal_not_open"
    s2 = say(db, ai, [acct("b1", "bank", "Confirmed", "1.00")], "second")
    b1 = props(db, s2)["b1"]
    chat.confirm(db, b1.id)
    assert code(lambda: chat.discard(db, b1.id)) == "proposal_confirmed"
    assert code(lambda: chat.edit(db, b1.id, {"nickname": "x"})) == "proposal_not_open"
