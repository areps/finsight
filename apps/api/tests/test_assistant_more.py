"""CR-009: every proposal kind confirmed end to end through its domain service (income source, commitment, BNPL plan,
refund / other income / unknown money / reimbursement), Confirm-all exclusions, and the Claude adapter's parsing and
failure handling (fake client — no network)."""

from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from finsight.accounts import service as accounts
from finsight.assistant import provider as providers
from finsight.assistant import service as chat
from finsight.commitments.models import Commitment
from finsight.core.errors import AppError
from finsight.income.models import IncomeSource
from finsight.reports.integrity import run_checks
from tests.test_assistant import D, acct, ai, bal, code, props, say, spending, txn  # noqa: F401


@pytest.fixture
def bank(db):
    b = accounts.create_account(
        db, kind="bank", nickname="Maybank", opening_balance=D(1000), opening_date=date(2026, 10, 1)
    )
    db.commit()
    return b


@pytest.mark.req("CR-009", "FR-INC-01", "FR-COM-01")
def test_income_source_and_commitments_via_chat(db, ai, bank):  # noqa: F811
    card = accounts.create_account(
        db,
        kind="credit_card",
        nickname="AMEX",
        opening_balance=D(0),
        opening_date=date(2026, 10, 1),
        card={"credit_limit": D(5000)},
    )
    db.commit()
    s = say(
        db,
        ai,
        [
            {
                "name": "propose_income_source",
                "input": {
                    "ref": "i1",
                    "why": "t",
                    "name": "Acme",
                    "employer": "Acme Sdn Bhd",
                    "deposit_account": str(bank.id),
                    "payday_day": 25,
                    "worker_status": "local",
                },
            },
            {
                "name": "propose_commitment",
                "input": {
                    "ref": "c1",
                    "why": "t",
                    "kind": "subscription",
                    "label": "Netflix",
                    "cadence": "monthly",
                    "start_date": "2026-10-05",
                    "funding_account": str(card.id),
                    "due_day": 5,
                    "expected_amount": "55.00",
                    "category_code": "5490",
                },
            },
            {
                "name": "propose_commitment",
                "input": {
                    "ref": "c2",
                    "why": "t",
                    "kind": "recurring_bill",
                    "label": "TNB",
                    "cadence": "monthly",
                    "start_date": "2026-10-10",
                    "funding_account": str(bank.id),
                    "amount_kind": "variable",
                    "amount_min": "80.00",
                },
            },
        ],
    )
    p = props(db, s)
    assert chat.proposal_out(db, p["c2"])["preview"]["missing"] == ["amount_max"]
    chat.edit(db, p["c2"].id, {"amount_max": "160.00"})
    assert chat.confirm_all_eligible(db, p["c2"]) == "amount isn't fixed"
    out = chat.confirm_all(db, s.id)
    db.commit()
    assert sorted(out["confirmed"]) == ["c1", "i1"] and out["skipped"] == [
        {"ref": "c2", "reason": "amount isn't fixed"}
    ]
    chat.confirm(db, p["c2"].id)
    db.commit()
    assert db.scalar(select(func.count()).select_from(Commitment)) == 2
    src = db.scalar(select(IncomeSource))
    assert src.name == "Acme" and src.deposit_account_id == bank.id and src.payday_rule == {"day": 25}
    s2 = say(
        db,
        ai,
        [
            {
                "name": "propose_income_source",
                "input": {"ref": "i2", "why": "t", "name": "acme", "deposit_account": str(bank.id)},
            }
        ],
        "again",
    )
    assert code(lambda: chat.confirm(db, props(db, s2)["i2"].id)) == "income_source_exists"
    assert run_checks(db) == []


@pytest.mark.req("CR-009", "FR-BNPL-01", "AT-36")
def test_bnpl_plan_via_chat_is_one_purchase_and_never_confirm_all(db, ai):  # noqa: F811
    s = say(
        db,
        ai,
        [
            acct("a1", "bnpl", "SPayLater", "0.00"),
            {
                "name": "propose_bnpl_plan",
                "input": {
                    "ref": "b1",
                    "why": "t",
                    "bnpl_account": "a1",
                    "provider": "SPayLater",
                    "purchase_date": "2026-10-03",
                    "purchase_amount": "300.00",
                    "count": 3,
                    "first_due_date": "2026-11-03",
                    "merchant": "Shopee",
                    "category_code": "5210",
                },
            },
        ],
    )
    p = props(db, s)
    chat.confirm(db, p["a1"].id)
    db.commit()
    assert chat.confirm_all_eligible(db, p["b1"]) == "money movements are always confirmed one by one"
    e = chat.proposal_out(db, p["b1"])["preview"]["effects"]
    assert e["personal_expense"] == D(300) and {"account": "SPayLater", "owed_change": D(300)} in e["liabilities"]
    chat.confirm(db, p["b1"].id)
    db.commit()
    assert spending(db) == D(300)  # recognised once
    assert run_checks(db) == []


@pytest.mark.req("CR-009", "FR-SHARE-04", "FR-PASS-01")
def test_money_in_actions_via_chat(db, ai, bank):  # noqa: F811
    s = say(
        db,
        ai,
        [
            txn(
                "t1",
                "refund",
                amount="20.00",
                to_account=str(bank.id),
                description="Lazada refund",
                category_code="5210",
            ),
            txn("t2", "other_income", amount="3.10", to_account=str(bank.id), description="Hibah", income_code="4310"),
            txn(
                "t3",
                "money_from_unknown",
                amount="3000.00",
                to_account=str(bank.id),
                person="Father",
                description="From Father",
            ),
            txn("t4", "reimbursement_received", amount="48.00", to_account=str(bank.id), person="Nobody"),
            txn("t5", "other_income", amount="1.00", to_account=str(bank.id), description="x", income_code="4110"),
            txn("t6", "spend", amount="5.00", from_account=str(bank.id), description="x", category_code="1100"),
        ],
    )
    p = props(db, s)
    assert p["t5"].status == "invalid"  # salary isn't "other income": schema refuses
    for r in ("t1", "t2", "t3"):
        chat.confirm(db, p[r].id)
    db.commit()
    assert bal(db, "9100") != D(0)  # unknown money: suspense, not income (net worth provisional)
    assert code(lambda: chat.confirm(db, p["t4"].id)) == "person_unknown"
    db.rollback()
    assert code(lambda: chat.confirm(db, p["t6"].id)) == "category_invalid"
    db.rollback()
    e = chat.proposal_out(db, p["t2"])  # already confirmed: no preview, links to what it created
    assert e["status"] == "confirmed" and e["created_id"]
    assert run_checks(db) == []


@pytest.mark.req("CR-009", "NFR-AI-02")
def test_claude_adapter_parses_text_and_tool_calls_and_handles_failures(monkeypatch):
    import anthropic

    calls = {}

    class FakeMessages:
        def create(self, **kw):
            calls.update(kw)
            if kw["messages"][-1]["content"] == "boom":
                raise anthropic.APIConnectionError(request=SimpleNamespace(method="POST", url="x"))
            return SimpleNamespace(
                content=[
                    SimpleNamespace(type="text", text="Here you go."),
                    SimpleNamespace(type="tool_use", name="propose_account", input={"ref": "a1"}),
                ],
                usage=SimpleNamespace(input_tokens=11, output_tokens=7),
            )

    monkeypatch.setattr(anthropic, "Anthropic", lambda **kw: SimpleNamespace(messages=FakeMessages()))
    p = providers.ClaudeChatProvider("k", "claude-sonnet-5-5")
    r = p.respond("sys", [{"role": "user", "content": "hi"}], [{"name": "t"}])
    assert (
        r.text == "Here you go."
        and r.tool_calls[0].name == "propose_account"
        and (r.tokens_in, r.tokens_out) == (11, 7)
    )
    assert calls["model"] == "claude-sonnet-5-5" and calls["system"] == "sys" and calls["tools"] == [{"name": "t"}]
    with pytest.raises(AppError) as e:
        p.respond("sys", [{"role": "user", "content": "boom"}], [])
    assert e.value.code == "ai_unavailable"
