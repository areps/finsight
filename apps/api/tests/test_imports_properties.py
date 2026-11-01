"""PROP-I (Phase 2 design §9): random statements imported in two overlapping parts, then re-imported whole.

Properties, for any rows and any split/overlap:
- the ledger equals the union of the rows: nothing lost, nothing posted twice (INV-02, C3);
- Finsight's account balance at period end equals the statement's closing balance;
- re-importing the whole statement adds no posting; every row becomes duplicate evidence;
- every Phase 1 integrity invariant still holds (INV-01, F1–F4, INV-08 …)."""

import os
import uuid
from datetime import date
from decimal import Decimal

import pytest
from hypothesis import HealthCheck, event, given, settings
from hypothesis import strategies as st
from sqlalchemy import func, select

from finsight.accounts import service as accounts
from finsight.imports import jobs
from finsight.imports import service as svc
from finsight.imports.models import ImportJob, Statement, StatementLineLink
from finsight.ledger import service as ledger
from finsight.ledger.models import Posting
from finsight.reports import integrity
from tests import synthetic as s

EXAMPLES = max(20, int(os.environ.get("FINSIGHT_HYPOTHESIS_EXAMPLES", "60")) // 3)
VOCAB = [
    "GRAB FOOD KL",
    "AEON BIG",
    "SHELL SS2",
    "MYDIN USJ",
    "DUITNOW FROM ALI",
    "TRANSFER IN",
    "SALARY ACME",
    "SERVICE CHARGE",
    "TNG RELOAD",
    "PAYMENT TO CARD",
]

rows_st = st.lists(
    st.tuples(
        st.integers(1, 28),
        st.integers(1, 500_000).map(lambda c: Decimal(c) / 100),
        st.sampled_from(["debit", "credit"]),
        st.sampled_from(VOCAB),
    ),
    min_size=2,
    max_size=18,
)


def _import(db, data: bytes, name: str, fa, real: list[int], posted: dict[int, uuid.UUID]) -> Statement:
    """Import, then act like an owner who knows the truth. `real[i]` is the true transaction behind row i;
    `posted` maps true transactions to the posting that already records them."""
    doc = svc.upload(db, data=data, filename=name, account_id=fa.id)
    job = db.scalar(select(ImportJob).where(ImportJob.document_id == doc.id))
    jobs.process(db, doc, job)  # the worker's own code path, in this transaction
    stmt = db.scalar(select(Statement).where(Statement.document_id == doc.id))
    lines = svc.lines_of(db, stmt)
    assert len(lines) == len(real)
    for ln, r in zip(lines, real, strict=True):
        want = posted.get(r)
        if want is not None:
            assert ln.state == "duplicate", "an already-posted transaction was not recognised (would double post)"
        t = svc._treatment(ln)
        if ln.state == "duplicate" and t:  # certain duplicate: must be right, and point at the right entry
            assert want is not None, "a new transaction was certainly marked duplicate (would be lost)"
            assert t["params"]["posting_id"] == str(want)
            event("certain duplicate")
        elif ln.state == "duplicate":  # asked: the owner answers from the truth
            event("duplicate needs confirmation")
            if want is not None:
                svc.decide(db, ln, "attach", {"posting_id": str(want), "link_kind": "duplicate"})
            else:
                svc.decide(
                    db,
                    ln,
                    "unknown_money" if ln.direction == "credit" else "spend",
                    {},
                    override_reason="a separate identical transaction",
                )
        elif not t:
            svc.decide(db, ln, "unknown_money" if ln.direction == "credit" else "spend", {})
    stmt = svc.post_statement(db, stmt)
    for ln, r in zip(svc.lines_of(db, stmt), real, strict=True):
        posted.setdefault(r, db.get(StatementLineLink, ln.id).posting_id)
    return stmt


def _postings(db) -> int:
    return db.scalar(select(func.count()).select_from(Posting))


@settings(
    max_examples=EXAMPLES,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
@given(
    rows=rows_st,
    cut=st.floats(0, 1),
    overlap=st.integers(0, 6),
    opening=st.integers(0, 2_000_000).map(lambda c: Decimal(c) / 100),
)
@pytest.mark.req("INV-02", "FR-IMP-09", "C3", "INV-01", "INV-03", "FR-IMP-12")
def test_overlapping_imports_post_the_union_exactly_once(db, rows, cut, overlap, opening):
    db.rollback()
    try:
        rows = sorted(rows, key=lambda r: r[0])
        spec_rows = [s.Row(date(2026, 10, d), desc, amt, dirn) for d, amt, dirn, desc in rows]
        full = s.Spec(rows=spec_rows, opening=opening, period_start=date(2026, 10, 1), period_end=date(2026, 10, 28))
        bal = full.balances()
        k = max(1, min(len(spec_rows) - 1, int(cut * len(spec_rows))))
        m = min(overlap, k)
        a_rows, b_rows = spec_rows[:k], spec_rows[k - m :]
        event(f"overlap {m}")
        fa = accounts.create_account(
            db,
            kind="bank",
            nickname=f"B{uuid.uuid4().hex[:6]}",
            opening_balance=opening or None,
            opening_date=date(2026, 9, 30),
        )
        base = _postings(db)

        a = s.Spec(rows=a_rows, opening=opening, period_start=full.period_start, period_end=a_rows[-1].on)
        posted: dict[int, uuid.UUID] = {}
        st_a = _import(db, s.bank_csv(a), "a.csv", fa, list(range(k)), posted)
        assert st_a.ledger_check["status"] == "agrees", st_a.ledger_check
        b_open = bal[k - m - 1] if k - m > 0 else opening
        b = s.Spec(rows=b_rows, opening=b_open, period_start=b_rows[0].on, period_end=b_rows[-1].on)
        st_b = _import(db, s.bank_csv(b), "b.csv", fa, list(range(k - m, len(spec_rows))), posted)

        assert ledger.balance(db, fa.ledger_account_id) == full.closing
        assert st_b.ledger_check["status"] == "agrees"
        assert _postings(db) - base == 2 * len(spec_rows)  # each row posted exactly once (2 lines each)
        dup = db.scalar(
            select(func.count())
            .select_from(StatementLineLink)
            .where(StatementLineLink.statement_id == st_b.id, StatementLineLink.link_kind == "duplicate")
        )
        assert dup == m

        again = _import(db, s.bank_csv(full) + b"\n", "full-again.csv", fa, list(range(len(spec_rows))), posted)
        assert _postings(db) - base == 2 * len(spec_rows)
        kinds = db.scalars(select(StatementLineLink.link_kind).where(StatementLineLink.statement_id == again.id)).all()
        assert set(kinds) == {"duplicate"} and len(kinds) == len(spec_rows)
        assert integrity.run_checks(db) == []
    finally:
        db.rollback()


@pytest.mark.req("D-11", "FR-IMP-14")
def test_worker_process_starts_cold_and_processes_a_job(db):
    """D-11 regression: a fresh `finsight worker` process must have every table registered (it crashed before)."""
    import subprocess
    import sys
    from pathlib import Path

    fa = accounts.create_account(
        db, kind="bank", nickname="Cold", opening_balance=Decimal("4000.00"), opening_date=date(2026, 9, 30)
    )
    doc = svc.upload(db, data=s.bank_csv(s.october_bank()), filename="cold.csv", account_id=fa.id)
    db.commit()
    api_dir = Path(__file__).resolve().parents[1]
    r = subprocess.run(
        [sys.executable, "-m", "finsight.cli", "worker", "--once"],
        cwd=api_dir,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(api_dir / "src")},
        timeout=120,
        check=False,
    )
    assert r.returncode == 0, r.stderr[-2000:]
    db.expire_all()
    assert svc.get_document(db, doc.id).status == "staged", r.stderr[-2000:]
