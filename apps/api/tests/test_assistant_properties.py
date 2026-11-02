"""CR-009 property: whatever drafts Claude produces and whatever the owner confirms, discards or retries, the books
stay balanced, every journal comes from a confirmed draft, and nothing is created twice (INV-01/03/06)."""

import os
from datetime import date
from decimal import Decimal

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import func, select

import finsight.models  # noqa: F401
from finsight.accounts import service as accounts
from finsight.assistant import service as chat
from finsight.assistant.models import ChatConfirmation, ChatProposal
from finsight.core.errors import AppError
from finsight.ledger.models import Journal
from finsight.reports.integrity import run_checks
from tests.test_assistant import ai  # noqa: F401

EXAMPLES = int(os.environ.get("FINSIGHT_HYPOTHESIS_EXAMPLES", "60"))
cents = st.integers(min_value=1, max_value=500_000).map(lambda c: str(Decimal(c) / 100))
ACTIONS = ["spend", "ewallet_reload", "card_repayment", "transfer", "refund", "money_from_unknown"]
draft = st.tuples(
    st.sampled_from(ACTIONS),
    cents,
    st.sampled_from(["bank", "card", "tng"]),
    st.sampled_from(["bank", "card", "tng"]),
    st.integers(1, 28),
)
decision = st.sampled_from(["confirm", "confirm", "discard", "retry"])


@settings(
    max_examples=EXAMPLES,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
@given(drafts=st.lists(draft, min_size=1, max_size=6), decs=st.lists(decision, min_size=1, max_size=8))
@pytest.mark.req("CR-009", "INV-01", "INV-03", "INV-06")
def test_any_confirm_discard_sequence_keeps_the_books(db, ai, drafts, decs):  # noqa: F811
    db.rollback()
    nick = f"P{os.urandom(3).hex()}"
    acc = {
        "bank": accounts.create_account(
            db, kind="bank", nickname=nick + "b", opening_balance=Decimal(10_000), opening_date=date(2026, 9, 30)
        ),
        "card": accounts.create_account(
            db,
            kind="credit_card",
            nickname=nick + "c",
            opening_balance=Decimal(0),
            opening_date=date(2026, 9, 30),
            card={"credit_limit": Decimal(50_000)},
        ),
        "tng": accounts.create_account(
            db, kind="ewallet", nickname=nick + "t", opening_balance=Decimal(0), opening_date=date(2026, 9, 30)
        ),
    }
    db.commit()
    calls = []
    for i, (action, amt, a, b, day) in enumerate(drafts):
        calls.append(
            {
                "name": "propose_transaction",
                "input": {
                    "ref": f"t{i}",
                    "why": "p",
                    "action": action,
                    "date": f"2026-10-{day:02d}",
                    "amount": amt,
                    "from_account": str(acc[a].id),
                    "to_account": str(acc[b].id),
                    "description": "prop",
                    "category_code": "5110",
                },
            }
        )
    ai.script = {nick: calls}
    s = chat.new_session(db)
    chat.send(db, s.id, nick)
    db.commit()
    ps = list(db.scalars(select(ChatProposal).where(ChatProposal.session_id == s.id)))
    j0 = db.scalar(select(func.count()).select_from(Journal))
    for i, d in enumerate(decs):
        p = ps[i % len(ps)]
        try:
            if d == "discard":
                chat.discard(db, p.id)
            else:
                chat.confirm(db, p.id)
                if d == "retry":
                    chat.confirm(db, p.id)
            db.commit()
        except AppError:
            db.rollback()
    confirmed = db.scalar(
        select(func.count())
        .select_from(ChatProposal)
        .where(ChatProposal.session_id == s.id, ChatProposal.status == "confirmed")
    )
    assert (
        db.scalar(select(func.count()).select_from(ChatConfirmation).where(ChatConfirmation.session_id == s.id))
        == confirmed
    )
    new_journals = db.scalar(select(func.count()).select_from(Journal)) - j0
    assert (new_journals == 0) == (confirmed == 0)  # the ledger only moves through confirmed drafts
    assert db.scalar(select(func.count()).select_from(Journal).where(Journal.source == "assistant")) >= confirmed
    assert run_checks(db) == []
