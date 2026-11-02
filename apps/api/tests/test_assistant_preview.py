"""CR-009 acceptance (owner, 2026-11-02): financial previews are completely non-persistent.

A preview runs the real domain service inside a SAVEPOINT that is always rolled back (assistant/service.py
`preview`). These tests fingerprint EVERY table (row contents, not just counts) plus every sequence before and after
previews — repeated, failing part-way, raising unexpectedly, concurrent across sessions, and via HTTP GET (which
commits its transaction) — and require the fingerprint to be identical. No journal, reversal journal, event,
audit row, settlement, balance, fund, commitment, job or sequence value may change."""

import threading
from datetime import date

import pytest
from sqlalchemy import func, select

from finsight.accounts import service as accounts
from finsight.assistant import service as chat
from finsight.assistant.models import ChatProposal
from finsight.core.errors import Unprocessable
from finsight.ledger.models import Journal
from tests.conftest import _owner_conn
from tests.test_api_security import client  # noqa: F401
from tests.test_assistant import D, acct, ai, props, say, txn  # noqa: F401


def fingerprint() -> dict[str, str]:
    """md5 of every public table's full contents + every sequence's state (owner connection: sees everything)."""
    out = {}
    with _owner_conn() as c:
        for (t,) in c.execute("select tablename from pg_tables where schemaname = 'public' order by 1").fetchall():
            out[t] = c.execute(
                f"select count(*) || ':' || md5(coalesce(string_agg(x::text, '|' order by x::text), '')) from {t} x"  # noqa: S608
            ).fetchone()[0]
        for (s,) in c.execute("select sequencename from pg_sequences where schemaname = 'public'").fetchall():
            out["seq:" + s] = str(c.execute(f"select last_value, is_called from {s}").fetchone())  # noqa: S608
    return out


def diff(a: dict, b: dict) -> list[str]:
    return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))


@pytest.fixture
def drafts(db, ai):  # noqa: F811
    """One ready draft of every financial kind, against confirmed accounts (so each preview really posts)."""
    bank = accounts.create_account(
        db, kind="bank", nickname="Bank", opening_balance=D(5000), opening_date=date(2026, 10, 1)
    )
    card = accounts.create_account(
        db,
        kind="credit_card",
        nickname="Card",
        opening_balance=D(0),
        opening_date=date(2026, 10, 1),
        card={"credit_limit": D(9000)},
    )
    tng = accounts.create_account(
        db, kind="ewallet", nickname="TNG", opening_balance=D(0), opening_date=date(2026, 10, 1)
    )
    loan = accounts.create_account(
        db,
        kind="loan",
        nickname="HP",
        loan_type="hire_purchase",
        opening_balance=D(20000),
        opening_date=date(2026, 10, 1),
    )
    bnpl = accounts.create_account(
        db, kind="bnpl", nickname="Atome", opening_balance=D(0), opening_date=date(2026, 10, 1)
    )
    db.commit()
    B, C, T, L, P = (str(x.id) for x in (bank, card, tng, loan, bnpl))
    s = say(
        db,
        ai,
        [
            acct("a1", "bank", "Preview-only bank", "750.00"),
            acct("a2", "credit_card", "Preview-only card", "0.00", credit_limit="3000.00"),
            txn("t1", "ewallet_reload", amount="200.00", from_account=C, to_account=T),
            txn("t2", "card_repayment", amount="200.00", from_account=B, to_account=C),
            txn(
                "t3",
                "shared_purchase",
                amount="60.00",
                from_account=C,
                category_code="5120",
                my_share="12.00",
                others=[{"name": "Ben", "amount": "48.00"}],
            ),
            txn("t4", "loan_repayment", amount="700.00", from_account=B, to_account=L),
            txn("t5", "money_from_unknown", amount="3000.00", to_account=B, person="Father"),
            txn("t6", "spend", amount="8.00", from_account=T, description="Parking", category_code="5320"),
            txn("t7", "other_income", amount="3.10", to_account=B, description="Hibah", income_code="4310"),
            {
                "name": "propose_bnpl_plan",
                "input": {
                    "ref": "b1",
                    "why": "t",
                    "bnpl_account": P,
                    "provider": "Atome",
                    "purchase_date": "2026-10-03",
                    "purchase_amount": "300.00",
                    "count": 3,
                    "first_due_date": "2026-11-03",
                    "category_code": "5210",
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
                    "funding_account": C,
                    "expected_amount": "55.00",
                },
            },
            {"name": "propose_income_source", "input": {"ref": "i1", "why": "t", "name": "Acme", "deposit_account": B}},
        ],
    )
    return s


@pytest.mark.req("CR-009", "INV-08")
def test_repeated_previews_change_nothing_and_post_no_journals_or_reversals(db, drafts):
    ps = props(db, drafts)
    before = fingerprint()
    for _ in range(3):
        for p in ps.values():
            pv = chat.preview(db, p)
            assert pv["ready"], (p.ref, pv)  # each one really ran its domain service…
        db.commit()  # …and the surrounding transaction commits, as a GET request does
    assert diff(before, fingerprint()) == []
    assert db.scalar(select(func.count()).select_from(Journal).where(Journal.kind == "reversal")) == 0
    assert db.scalar(select(func.count()).select_from(Journal).where(Journal.source == "assistant")) == 0
    assert all(db.get(ChatProposal, p.id).status == "draft" for p in ps.values())


@pytest.mark.req("CR-009")
def test_previews_that_fail_part_way_leave_no_trace(db, drafts, monkeypatch):
    ps = props(db, drafts)
    before = fingerprint()
    real = chat._effects

    def fail_after_writes(*a, **k):  # the service has already written and flushed by the time this runs
        raise Unprocessable("forced", "forced failure after the writes")

    monkeypatch.setattr(chat, "_effects", fail_after_writes)
    for p in ps.values():
        assert chat.preview(db, p)["problem"]["code"] == "forced"
    db.commit()
    assert diff(before, fingerprint()) == []

    def crash(*a, **k):  # not an AppError: the rollback in `finally` still runs before it propagates
        raise RuntimeError("boom")

    monkeypatch.setattr(chat, "_effects", crash)
    with pytest.raises(RuntimeError):
        chat.preview(db, ps["t1"])
    db.commit()
    assert diff(before, fingerprint()) == []
    monkeypatch.setattr(chat, "_effects", real)


@pytest.mark.req("CR-009")
def test_concurrent_previews_across_sessions_change_nothing(db, drafts):
    from finsight.core.db import session_factory

    ids = [p.id for p in props(db, drafts).values()]
    db.commit()
    db.close()
    before = fingerprint()
    errors, barrier = [], threading.Barrier(4)

    def worker():
        s = session_factory()()
        try:
            barrier.wait()
            for _ in range(2):
                for pid in ids:
                    chat.preview(s, s.get(ChatProposal, pid))
                s.commit()
        except Exception as e:  # noqa: BLE001
            errors.append(e)
        finally:
            s.close()

    ts = [threading.Thread(target=worker) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert errors == []
    assert diff(before, fingerprint()) == []


@pytest.mark.req("CR-009")
def test_http_get_previews_change_nothing_then_confirm_matches_preview(db, drafts, client):  # noqa: F811
    from tests.test_api_security import login

    c = client
    assert login(c).status_code == 204
    db.commit()
    before = fingerprint()
    for _ in range(3):
        r = c.get(f"/api/v1/assistant/sessions/{drafts.id}")
        assert r.status_code == 200
    out = r.json()
    after = fingerprint()
    # only the sign-in/session bookkeeping may differ; no financial or assistant table changes
    changed = [t for t in diff(before, after) if t not in {"session", "login_attempt", "seq:login_attempt_id_seq"}]
    assert changed == []
    # the preview the owner saw is exactly what Confirm does (computed by the same code, now kept)
    t3 = next(p for p in out["proposals"] if p["ref"] == "t3")["preview"]["effects"]
    from finsight.ledger import service as ledger

    rec_before = ledger.balance(db, ledger.account_by_code(db, "1310").id)
    chat.confirm(db, props(db, drafts)["t3"].id)
    db.commit()
    assert ledger.balance(db, ledger.account_by_code(db, "1310").id) - rec_before == D(t3["receivables"][0]["change"])
    assert D(t3["personal_expense"]) == D(12) and D(t3["gross_amount"]) == D(60)
