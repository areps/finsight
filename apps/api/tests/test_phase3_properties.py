"""Hypothesis properties for Phase 3 relationship matching: whatever the owner confirms or rejects, in any order,
the ledger stays balanced, cash and net worth never move, the same money is never counted twice and a payback never
becomes income (INV-01/03/06/09a/09b/10/11, FR-MATCH-08/10, FR-SHARE-04)."""

import os
from datetime import date
from decimal import Decimal

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import func, select

import finsight.models  # noqa: F401  (registers every table)
from finsight.accounts import service as accounts
from finsight.commitments.models import Commitment
from finsight.core.errors import AppError
from finsight.discovery import service as discovery
from finsight.funds import service as funds
from finsight.ledger import service as ledger
from finsight.ledger.models import Journal
from finsight.relationships import service as rel
from finsight.reports import service as reports
from finsight.reports.integrity import run_checks
from finsight.spending import service as spending
from finsight.transactions import service as tx

ON = date(2026, 10, 10)
AS_OF = date(2026, 12, 31)
EXAMPLES = int(os.environ.get("FINSIGHT_HYPOTHESIS_EXAMPLES", "60"))
SETTINGS = settings(
    max_examples=EXAMPLES,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
cents = st.integers(min_value=100, max_value=200_000).map(lambda c: Decimal(c) / 100)
WORDS = ["DUITNOW TRANSFER", "TNG RELOAD", "Hardware shop", "Lunch", "PAYMENT to AMEX", "Mystery"]

pair = st.tuples(
    cents,  # amount out
    st.sampled_from(["mb", "tng", "amex"]),  # paid from
    st.sampled_from(WORDS),
    st.sampled_from(["cimb", "tng", "mb"]),  # received in
    st.integers(min_value=-1, max_value=1),  # amount skew in cents
    st.sampled_from(["unknown", "income"]),
)
decisions = st.lists(st.sampled_from(["confirm", "reject", "skip"]), min_size=1, max_size=12)


def _snapshot(db, acc):
    return {k: accounts.account_balance(db, a) for k, a in acc.items()}


@SETTINGS
@given(pairs=st.lists(pair, min_size=1, max_size=6), decs=decisions, who=st.booleans())
@pytest.mark.req(
    "FR-MATCH-08", "FR-MATCH-10", "FR-SHARE-04", "INV-01", "INV-03", "INV-06", "INV-09a", "INV-10", "INV-11"
)
def test_confirming_or_rejecting_matches_never_breaks_the_books(db, pairs, decs, who):
    db.rollback()
    try:
        acc = {
            "mb": accounts.create_account(
                db, kind="bank", nickname="Maybank", opening_balance=Decimal("100000"), opening_date=date(2026, 9, 30)
            ),
            "cimb": accounts.create_account(db, kind="bank", nickname="CIMB Save"),
            "tng": accounts.create_account(db, kind="ewallet", nickname="Touch n Go"),
            "amex": accounts.create_account(
                db,
                kind="credit_card",
                nickname="Maybank AMEX",
                opening_balance=Decimal("0"),
                opening_date=date(2026, 9, 30),
            ),
        }
        for amt, src, word, dst, skew, kind in pairs:
            if src == dst:
                continue
            tx.spend(db, on=ON, amount=amt, from_account_id=acc[src].id, category_code="5599", description=word)
            inc = max(Decimal("0.01"), amt + Decimal(skew) / 100)
            if kind == "unknown":
                funds.receive_unknown(db, on=ON, amount=inc, to_account_id=acc[dst].id, from_name=None, note="Incoming")
            else:
                tx.income_other(db, on=ON, amount=inc, to_account_id=acc[dst].id, income_code="4290", description=word)
        if who:  # a person owed money and a payback of the same size with no evidence it is theirs
            tx.shared_purchase(
                db, on=ON, total=Decimal("60"), paid_from_account_id=acc["amex"].id, category_code="5120",
                my_share=Decimal("12"), others=[{"name": "Ben", "amount": Decimal("48")}], merchant="ZUS",
            )  # fmt: skip
            funds.receive_unknown(db, on=ON, amount=Decimal("48"), to_account_id=acc["mb"].id, from_name=None, note="X")
        db.flush()
        jc0 = db.scalar(select(func.count()).select_from(Journal))
        sug = rel.suggest(db)
        # equal amounts alone never match: nothing was suggested for the unrelated 48.00 payback
        assert not any(g.rel_type == "reimbursement" for g in sug)
        nw0 = reports.position(db, AS_OF)["net_worth"]["amount"]
        cash0 = _snapshot(db, acc)
        for d in decs:
            open_ = [g for g in rel.suggest(db)]
            if not open_:
                break
            g = open_[0]
            if d == "skip":
                continue
            sp = db.begin_nested()
            try:
                if d == "confirm":
                    rel.confirm(db, g.id)
                else:
                    rel.reject(db, g.id)
                sp.commit()
            except AppError:
                sp.rollback()
            assert run_checks(db) == []  # INV-01 and the fund rules after every step
            assert _snapshot(db, acc) == cash0  # confirming moves no cash
            assert reports.position(db, AS_OF)["net_worth"]["amount"] == nw0  # INV-06
        # every confirmed pair left no spending behind; nothing is counted twice
        v = spending.month_view(db, "2026-10")
        assert v["checks"]["difference"] == Decimal("0.00")
        confirmed = rel.list_groups(db, "confirmed")
        excluded = {str(e) for e in rel.excluded_event_ids(db)}
        for c in confirmed:
            if c["type"] in ("own_transfer", "card_reload", "card_repayment"):
                assert all(i["event_id"] in excluded for i in c["items"])
        assert db.scalar(select(func.count()).select_from(Commitment)) == 0  # INV-10: matching creates no commitments
        assert db.scalar(select(func.count()).select_from(Journal)) >= jc0
        assert ledger.balance(db, ledger.account_by_code(db, "9100").id) <= Decimal("0.00")
    finally:
        db.rollback()


@SETTINGS
@given(
    amounts=st.lists(st.sampled_from([Decimal("55.00"), Decimal("62.00"), Decimal("20.00")]), min_size=1, max_size=6)
)
@pytest.mark.req("INV-10", "FR-COM-08", "FR-COM-26", "INV-01")
def test_discovery_never_posts_or_confirms(db, amounts):
    db.rollback()
    try:
        amex = accounts.create_account(
            db, kind="credit_card", nickname="Maybank AMEX", opening_balance=Decimal("0"), opening_date=date(2026, 7, 1)
        )
        d = date(2026, 8, 5)
        for a in amounts:
            tx.spend(
                db,
                on=d,
                amount=a,
                from_account_id=amex.id,
                category_code="5490",
                description="NETFLIX.COM",
                merchant="Netflix",
            )  # noqa: E501
            d = date(d.year + (d.month == 12), d.month % 12 + 1, 5)
        db.flush()
        j0 = db.scalar(select(func.count()).select_from(Journal))
        discovery.run(db, date(2027, 2, 1))
        discovery.run(db, date(2027, 2, 1))
        assert db.scalar(select(func.count()).select_from(Journal)) == j0
        assert db.scalar(select(func.count()).select_from(Commitment)) == 0  # candidates never auto-confirm
        assert run_checks(db) == []
    finally:
        db.rollback()
