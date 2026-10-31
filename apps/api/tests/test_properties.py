"""Hypothesis property tests: random Phase 1 event streams against the real services and PostgreSQL
(docs/qa/phase-1-test-plan.md §3).

Each example runs inside one database transaction that is rolled back at the end. Every operation runs in a
savepoint: an operation the services reject must leave no trace. After every operation the deferred
balance trigger is forced to fire (SET CONSTRAINTS ALL IMMEDIATE), and the ledger is compared with an
independent in-memory model of what the operations *should* have done.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

import pytest
from hypothesis import HealthCheck, event, given, settings
from hypothesis import strategies as st
from sqlalchemy import func, select, text

from finsight.accounts import service as accounts
from finsight.commitments import service as commitments
from finsight.core.errors import AppError
from finsight.funds import service as funds
from finsight.income import service as income
from finsight.ledger import service as ledger
from finsight.ledger.models import Journal, LedgerAccount, Posting
from finsight.loans import service as loans
from finsight.reports import service as reports
from finsight.reports.integrity import run_checks
from finsight.transactions import service as tx
from finsight.transactions.models import EventPortion, TransactionEvent

ZERO = Decimal("0.00")
ON = date(2026, 10, 15)
AS_OF = date(2026, 12, 31)
CATS = ("5110", "5120", "5340", "5590")
PEOPLE = ("Aina", "Ben", "Chong")
LIQ = ("mb", "cimb", "tng")  # model keys of liquid accounts

money = st.integers(min_value=1, max_value=300_000).map(lambda c: Decimal(c) / 100)
small = st.integers(min_value=1, max_value=20_000).map(lambda c: Decimal(c) / 100)
frac = st.sampled_from([Decimal("0.25"), Decimal("0.5"), Decimal("1")])


@dataclass
class Rev:
    """How the model expects a reversal of one event to behave."""

    blocked: Callable[[], str | None]  # expected refusal code, or None when the reversal must succeed
    undo: Callable[[], None]


@dataclass
class Model:
    bal: dict[str, Decimal] = field(default_factory=lambda: defaultdict(lambda: ZERO))  # natural sign per account
    expense: Decimal = ZERO
    receivable: dict[str, Decimal] = field(default_factory=lambda: defaultdict(lambda: ZERO))
    held: Decimal = ZERO  # 2400 liability
    unresolved: Decimal = ZERO  # 9100 credit
    awaiting: Decimal = ZERO  # 9200 debit for the loan
    epf: Decimal = ZERO
    funds: dict[uuid.UUID, dict] = field(default_factory=dict)  # id -> {kind, acct, cash}
    portions: list[dict] = field(default_factory=list)  # {ev, who, amount, settled, live} in creation order
    reversible: list[tuple[uuid.UUID, Rev]] = field(default_factory=list)
    reversed: set[uuid.UUID] = field(default_factory=set)
    salary: dict[uuid.UUID, dict] = field(default_factory=dict)  # record -> {deposit, gross, unexplained}
    periods_used: set[int] = field(default_factory=set)

    def free(self, k: str) -> Decimal:
        return self.bal[k] - sum((f["cash"] for f in self.funds.values() if f["acct"] == k), ZERO)

    def net_worth(self) -> Decimal:
        assets = sum((self.bal[k] for k in LIQ), ZERO) + sum(self.receivable.values(), ZERO) + self.epf
        liabilities = self.bal["amex"] + self.bal["loan"] + self.held
        return assets - liabilities

    def simple(self, ev_id: uuid.UUID, d: dict) -> None:
        """Record and apply a plain delta whose reversal always succeeds."""
        _add(self, d)
        self.reversible.append((ev_id, Rev(lambda: None, lambda: _add(self, d, sign=-1))))


# ---------------------------------------------------------------------------------------------- operations
ops = st.one_of(
    st.tuples(st.just("spend"), st.sampled_from((*LIQ, "amex")), small, st.sampled_from(CATS)),
    st.tuples(st.just("refund"), st.sampled_from((*LIQ, "amex")), small, st.sampled_from(CATS)),
    st.tuples(st.just("transfer"), st.sampled_from(LIQ), st.sampled_from(LIQ), money),
    st.tuples(
        st.just("reload"), st.sampled_from(("amex", "mb")), small, st.one_of(st.none(), st.just(Decimal("1.00")))
    ),
    st.tuples(st.just("card_repayment"), st.sampled_from(LIQ), money),
    st.tuples(
        st.just("shared"),
        st.sampled_from(("amex", "mb")),
        st.integers(0, 5000).map(lambda c: Decimal(c) / 100),
        st.lists(st.tuples(st.sampled_from(PEOPLE), small), min_size=1, max_size=3, unique_by=lambda x: x[0]),
    ),
    st.tuples(st.just("payback"), st.sampled_from(PEOPLE), small),
    st.tuples(st.just("unknown"), st.sampled_from(LIQ), money),
    st.tuples(
        st.just("classify"),
        st.integers(0, 5),
        st.sampled_from(("held_for_others", "owned_gift_free", "owned_gift_earmarked", "income")),
        frac,
    ),
    st.tuples(st.just("fund_spend"), st.integers(0, 5), small),
    st.tuples(st.just("earmark"), st.sampled_from(LIQ), small),
    st.tuples(st.just("release"), st.integers(0, 5)),
    st.tuples(st.just("salary"), st.integers(1, 6), st.booleans(), st.booleans()),
    st.tuples(st.just("loan_payment"), st.sampled_from(LIQ), money, st.booleans()),
    st.tuples(st.just("loan_allocate"), frac),
    st.tuples(st.just("reverse"), st.integers(0, 40)),
    st.tuples(st.just("reverse"), st.integers(0, 40)),
    st.tuples(st.just("commitment"), small),
)


recent = st.tuples(st.just("reverse_recent"), st.integers(0, 3))
lifecycles = st.one_of(
    st.tuples(  # shared purchase → payback → undo some of it
        st.tuples(
            st.just("shared"),
            st.sampled_from(("amex", "mb")),
            small,
            st.lists(st.tuples(st.sampled_from(PEOPLE), small), min_size=1, max_size=2, unique_by=lambda x: x[0]),
        ),
        st.tuples(st.just("payback"), st.sampled_from(PEOPLE), small),
        recent,
        recent,
    ),
    st.tuples(  # unknown money → classify → spend on their behalf → undo some of it
        st.tuples(st.just("unknown"), st.sampled_from(LIQ), money),
        st.tuples(
            st.just("classify"),
            st.just(-1),
            st.sampled_from(("held_for_others", "owned_gift_earmarked", "owned_gift_free", "income")),
            frac,
        ),
        st.tuples(st.just("fund_spend"), st.just(-1), small),
        st.tuples(st.just("release"), st.just(-1)),
        recent,
        recent,
        recent,
    ),
    st.tuples(  # loan payment without split → breakdown → undo
        st.tuples(st.just("loan_payment"), st.sampled_from(LIQ), money, st.just(False)),
        st.tuples(st.just("loan_allocate"), frac),
        recent,
        recent,
    ),
    st.tuples(st.tuples(st.just("salary"), st.integers(1, 3), st.booleans(), st.booleans()), recent, recent),
    st.tuples(
        st.tuples(st.just("earmark"), st.sampled_from(LIQ), small),
        st.tuples(st.just("release"), st.just(-1)),
        recent,
        recent,
    ),
    st.tuples(ops),
)


class Rejected(Exception):
    pass


def _ledger_snapshot(db):
    rows = db.execute(
        select(Posting.id, Posting.journal_id, Posting.ledger_account_id, Posting.amount, Posting.fund_id)
    ).all()
    return {r[0]: tuple(r[1:]) for r in rows}


def _code_total(db, prefix: str) -> Decimal:
    return (
        db.scalar(
            select(func.coalesce(func.sum(Posting.amount), 0))
            .join(LedgerAccount, LedgerAccount.id == Posting.ledger_account_id)
            .where(LedgerAccount.code.like(prefix + "%"))
        )
        or ZERO
    )


def _class_total(db, cls: str) -> Decimal:
    return (
        db.scalar(
            select(func.coalesce(func.sum(Posting.amount), 0))
            .join(LedgerAccount, LedgerAccount.id == Posting.ledger_account_id)
            .where(LedgerAccount.cls == cls)
        )
        or ZERO
    )


def _liquid(db, acc) -> dict[str, Decimal]:
    return {k: accounts.account_balance(db, acc[k]) for k in LIQ}


def _fund_list(m: Model, kind: str | None = None) -> list[uuid.UUID]:
    return [fid for fid, f in m.funds.items() if (kind is None or f["kind"] == kind) and f["cash"] > ZERO]


def _expect_refusal(code: str, fn) -> None:
    with pytest.raises(AppError) as e:
        fn()
    assert e.value.code == code, (e.value.code, code)
    raise Rejected


def apply(db, acc, m: Model, op: tuple) -> str | None:
    """Run one operation through the services and the model. Returns 'classification' for INV-09a checks."""
    kind = op[0]
    if kind == "spend":
        _, k, amt, cat = op
        ev, _ = tx.spend(db, on=ON, amount=amt, from_account_id=acc[k].id, category_code=cat, description="x")
        m.simple(ev.id, {"bal": {k: (amt if k == "amex" else -amt)}, "expense": amt})
    elif kind == "refund":
        _, k, amt, cat = op
        ev, _ = tx.refund(db, on=ON, amount=amt, to_account_id=acc[k].id, category_code=cat, description="x")
        m.simple(ev.id, {"bal": {k: (-amt if k == "amex" else amt)}, "expense": -amt})
    elif kind == "transfer":
        _, a, b, amt = op
        if a == b:
            _expect_refusal(
                "same_account",
                lambda: tx.transfer(db, on=ON, amount=amt, from_account_id=acc[a].id, to_account_id=acc[b].id),
            )
        ev, _ = tx.transfer(db, on=ON, amount=amt, from_account_id=acc[a].id, to_account_id=acc[b].id)
        m.simple(ev.id, {"bal": {a: -amt, b: amt}})
    elif kind == "reload":
        _, src, amt, fee = op
        ev, _ = tx.ewallet_reload(
            db, on=ON, amount=amt, ewallet_account_id=acc["tng"].id, funding_account_id=acc[src].id, fee=fee
        )
        out = amt + (fee or ZERO)
        m.simple(ev.id, {"bal": {"tng": amt, src: (out if src == "amex" else -out)}, "expense": fee or ZERO})
    elif kind == "card_repayment":
        _, src, amt = op
        ev, _ = tx.card_repayment(db, on=ON, amount=amt, card_account_id=acc["amex"].id, from_account_id=acc[src].id)
        m.simple(ev.id, {"bal": {src: -amt, "amex": -amt}})
    elif kind == "shared":
        _, k, mine, others = op
        total = mine + sum((a for _, a in others), ZERO)
        ev, _ = tx.shared_purchase(
            db,
            on=ON,
            total=total,
            paid_from_account_id=acc[k].id,
            category_code="5120",
            my_share=mine,
            merchant="ZUS Coffee",
            others=[{"name": n, "amount": a} for n, a in others],
        )
        sign = 1 if k == "amex" else -1
        m.bal[k] += sign * total
        m.expense += mine
        mine_portions = []
        for n, a in others:
            m.receivable[n] += a
            mine_portions.append({"ev": ev.id, "who": n, "amount": a, "settled": ZERO, "live": True})
        m.portions += mine_portions

        def undo(k=k, total=total, mine=mine, ps=mine_portions, sign=sign):
            m.bal[k] -= sign * total
            m.expense -= mine
            for p in ps:
                m.receivable[p["who"]] -= p["amount"]
                p["live"] = False

        blocked = lambda ps=mine_portions: "has_settlements" if any(p["settled"] > ZERO for p in ps) else None  # noqa
        m.reversible.append((ev.id, Rev(blocked, undo)))
    elif kind == "payback":
        _, who, amt = op
        cp = accounts.get_or_create_counterparty(db, who)
        pay = lambda: tx.reimbursement_received(  # noqa: E731
            db, on=ON, amount=amt, to_account_id=acc["mb"].id, counterparty_id=cp.id
        )
        if amt > m.receivable[who]:
            _expect_refusal("exceeds_outstanding", pay)
        ev, _ = pay()
        m.bal["mb"] += amt
        m.receivable[who] -= amt
        plan, left = [], amt  # FIFO over this person's live purchases, oldest first
        for p in m.portions:
            if p["who"] == who and p["live"] and p["amount"] > p["settled"] and left > ZERO:
                take = min(left, p["amount"] - p["settled"])
                p["settled"] += take
                left -= take
                plan.append((p, take))

        def undo(amt=amt, who=who, plan=plan):
            m.bal["mb"] -= amt
            m.receivable[who] += amt
            for p, take in plan:
                p["settled"] -= take

        m.reversible.append((ev.id, Rev(lambda: None, undo)))
    elif kind == "unknown":
        _, k, amt = op
        f, ev, _ = funds.receive_unknown(db, on=ON, amount=amt, to_account_id=acc[k].id, from_name="Father", note=None)
        m.bal[k] += amt
        m.unresolved += amt
        fund = m.funds[f.id] = {"kind": "unresolved", "acct": k, "cash": amt}

        def undo(k=k, amt=amt, fund=fund):
            m.bal[k] -= amt
            m.unresolved -= amt
            fund["cash"] -= amt

        m.reversible.append(
            (ev.id, Rev(lambda fund=fund, amt=amt: "fund_overdrawn" if fund["cash"] < amt else None, undo))
        )
    elif kind == "classify":
        _, i, as_, fr = op
        open_ = _fund_list(m, "unresolved")
        if not open_:
            raise Rejected
        fid = open_[-1] if i < 0 else open_[i % len(open_)]
        f = m.funds[fid]
        amt = (f["cash"] * fr).quantize(Decimal("0.01"))
        if amt == ZERO:
            raise Rejected
        ev, _, new = funds.classify(
            db, fid, on=ON, as_=as_, amount=amt, person="Father", purpose_label="x", income_code="4400"
        )
        f["cash"] -= amt
        m.unresolved -= amt
        held = amt if as_ == "held_for_others" else ZERO
        m.held += held
        nf = None
        if new is not None:
            nf = m.funds[new.id] = {"kind": new.kind, "acct": f["acct"], "cash": amt}

        def undo(f=f, nf=nf, amt=amt, held=held):
            f["cash"] += amt
            m.unresolved += amt
            m.held -= held
            if nf is not None:
                nf["cash"] -= amt

        blocked = lambda nf=nf, amt=amt: "fund_overdrawn" if nf is not None and nf["cash"] < amt else None  # noqa
        m.reversible.append((ev.id, Rev(blocked, undo)))
        return "classification"
    elif kind == "fund_spend":
        _, i, amt = op
        held = _fund_list(m, "held_for_others")
        if not held:
            raise Rejected
        fid = held[-1] if i < 0 else held[i % len(held)]
        f = m.funds[fid]
        spend = lambda: funds.spend_from_fund(  # noqa: E731
            db, fid, on=ON, amount=amt, from_account_id=acc[f["acct"]].id, description="Law firm"
        )
        if amt > f["cash"]:
            _expect_refusal("fund_overdrawn", spend)
        ev, _ = spend()
        f["cash"] -= amt
        m.bal[f["acct"]] -= amt
        m.held -= amt

        def undo(f=f, amt=amt):
            f["cash"] += amt
            m.bal[f["acct"]] += amt
            m.held += amt

        m.reversible.append((ev.id, Rev(lambda: None, undo)))
    elif kind == "earmark":
        _, k, amt = op
        mark = lambda: funds.earmark_own(db, on=ON, account_id=acc[k].id, amount=amt, label="Raya")  # noqa: E731
        if amt > m.free(k):
            _expect_refusal("fund_overdrawn", mark)
        f, ev, _ = mark()
        fund = m.funds[f.id] = {"kind": "owned_earmark", "acct": k, "cash": amt}
        m.reversible.append(
            (
                ev.id,
                Rev(
                    lambda fund=fund, amt=amt: "fund_overdrawn" if fund["cash"] < amt else None,
                    lambda fund=fund, amt=amt: fund.update(cash=fund["cash"] - amt),
                ),
            )
        )
        return "classification"
    elif kind == "release":
        own = _fund_list(m, "owned_earmark")
        if not own:
            raise Rejected
        fid = own[-1] if op[1] < 0 else own[op[1] % len(own)]
        fund = m.funds[fid]
        amt = fund["cash"]
        ev, _ = funds.release(db, fid, on=ON)
        fund["cash"] = ZERO
        m.reversible.append((ev.id, Rev(lambda: None, lambda fund=fund, amt=amt: fund.update(cash=fund["cash"] + amt))))
        return "classification"
    elif kind == "salary":
        _, month, breakdown, payslip_matches = op
        src = acc["salary_src"]
        start, end = date(2026, month, 1), date(2026, month, 28)
        gross, epf, socso, pcb = Decimal("5000.00"), Decimal("550.00"), Decimal("24.75"), Decimal("120.00")
        net = gross - epf - socso - pcb
        deposit = net if payslip_matches else net - Decimal("10.00")
        create = lambda: income.create_record(  # noqa: E731
            db,
            source_id=src.id,
            period_start=start,
            period_end=end,
            deposit={"account_id": acc["mb"].id, "date": ON, "amount": deposit},
        )
        if month in m.periods_used:
            _expect_refusal("period_duplicate", create)
        rec = create()
        ev_id = rec.deposit_event_id
        m.periods_used.add(month)
        m.bal["mb"] += deposit
        m.salary[rec.id] = {"deposit": deposit, "gross": None}
        if breakdown:
            before = _liquid(db, acc)
            income.add_breakdown(
                db,
                rec.id,
                {
                    "earnings": [{"type": "basic", "amount": gross}],
                    "employee_deductions": [
                        {"type": "employee_epf", "amount": epf},
                        {"type": "socso", "amount": socso},
                        {"type": "pcb", "amount": pcb},
                    ],
                },
            )
            assert _liquid(db, acc) == before  # INV-09a: a payslip never moves cash
            # deposit ≠ payslip net (AT-88): accepted; the difference stays on 4199 and is shown, never plugged
            assert income.record_view(db, rec)["unexplained_difference"] == deposit - net
            m.salary[rec.id].update(gross=gross, unexplained=deposit - net)
            m.epf += epf
            m.expense += socso + pcb

        def undo(rid=rec.id, month=month, deposit=deposit, b=breakdown):
            m.bal["mb"] -= deposit
            if b:
                m.epf -= epf
                m.expense -= socso + pcb
            del m.salary[rid]
            m.periods_used.discard(month)

        m.reversible.append((ev_id, Rev(lambda: None, undo)))
    elif kind == "loan_payment":
        _, k, amt, known = op
        split = None
        if known:
            principal = (amt * Decimal("0.6")).quantize(Decimal("0.01"))
            split = {a: v for a, v in {"principal": principal, "interest_profit": amt - principal}.items() if v > ZERO}
        ev, _ = loans.loan_payment(
            db, on=ON, amount=amt, loan_account_id=acc["loan"].id, from_account_id=acc[k].id, split=split
        )
        if split:
            m.simple(
                ev.id,
                {
                    "bal": {k: -amt, "loan": -split.get("principal", ZERO)},
                    "expense": split.get("interest_profit", ZERO),
                },
            )
        else:
            m.bal[k] -= amt
            m.awaiting += amt

            def undo(k=k, amt=amt):
                m.bal[k] += amt
                m.awaiting -= amt

            blocked = lambda amt=amt: "loan_payment_allocated" if m.awaiting < amt else None  # noqa: E731
            m.reversible.append((ev.id, Rev(blocked, undo)))
    elif kind == "loan_allocate":
        amt = (m.awaiting * op[1]).quantize(Decimal("0.01"))
        if amt <= ZERO:
            raise Rejected
        principal = (amt * Decimal("0.6")).quantize(Decimal("0.01"))
        split = {k: v for k, v in {"principal": principal, "interest_profit": amt - principal}.items() if v > ZERO}
        ev, _ = loans.allocate(db, on=ON, loan_account_id=acc["loan"].id, split=split)
        m.awaiting -= amt
        d = {"bal": {"loan": -split.get("principal", ZERO)}, "expense": split.get("interest_profit", ZERO)}
        _add(m, d)

        def undo(amt=amt, d=d):
            m.awaiting += amt
            _add(m, d, sign=-1)

        m.reversible.append((ev.id, Rev(lambda: None, undo)))
        return "classification"
    elif kind in ("reverse", "reverse_recent"):
        if not m.reversible:
            raise Rejected
        i = op[1] % len(m.reversible)
        ev_id, rev = m.reversible[i if kind == "reverse" else -1 - i]
        go = lambda: tx.reverse_event(db, ev_id, "wrong entry", ON)  # noqa: E731
        if ev_id in m.reversed:
            _expect_refusal("already_reversed", go)
        code = rev.blocked()
        if code:
            event(f"reverse refused: {code}")
            _expect_refusal(code, go)
        go()
        event(f"reversed {db.get(TransactionEvent, ev_id).kind}")
        m.reversed.add(ev_id)
        rev.undo()
        # INV-09c: the event's own journals now cancel exactly, per account
        jids = [
            j
            for (j,) in db.execute(
                text("select journal_id from event_journal_link where event_id = :e and role <> 'settlement'"),
                {"e": ev_id},
            )
        ]
        net = db.execute(
            select(Posting.ledger_account_id, func.sum(Posting.amount))
            .where(Posting.journal_id.in_(jids))
            .group_by(Posting.ledger_account_id)
        ).all()
        assert all(s == 0 for _, s in net), net
    elif kind == "commitment":
        n = db.scalar(select(func.count()).select_from(Posting))
        commitments.create(
            db,
            kind="subscription",
            label="Netflix",
            settlement_path="via_card",
            cadence="monthly",
            start_date=ON,
            funding_account_id=acc["amex"].id,
            due_day=1,
            expected_amount=op[1],
        )
        assert db.scalar(select(func.count()).select_from(Posting)) == n  # INV-10
    return None


def _add(m: Model, d: dict, sign: int = 1) -> None:
    for k, v in d.get("bal", {}).items():
        m.bal[k] += sign * v
    m.expense += sign * d.get("expense", ZERO)


def check(db, acc, m: Model, opening_nw: Decimal, snapshot: dict) -> dict:
    db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))  # fire the deferred balance trigger now (INV-01)
    db.execute(text("SET CONSTRAINTS ALL DEFERRED"))
    assert run_checks(db) == []  # INV-01, F2, F3, triggers present

    # INV-08: posted rows are never changed or removed
    now_ = _ledger_snapshot(db)
    for pid, row in snapshot.items():
        assert now_.get(pid) == row, f"posting {pid} changed or disappeared"

    # INV-04 / INV-06: each account equals the model (liabilities carry their natural sign)
    for k in (*LIQ, "amex", "loan"):
        assert accounts.account_balance(db, acc[k]) == m.bal[k], k
    # INV-03: expense = declared consumption only (reloads, transfers, repayments, paybacks, principal add 0)
    assert _class_total(db, "expense") == m.expense
    assert -_code_total(db, "2400") == m.held
    assert -_code_total(db, "9100") == m.unresolved
    # INV-12: principal moves only by allocated principal; 9200 = unallocated payments for that loan
    assert loans.awaiting(db, acc["loan"]) == m.awaiting
    for cp, owed in m.receivable.items():
        c = accounts.get_or_create_counterparty(db, cp)
        assert ledger.balance(db, ledger.account_by_code(db, "1310").id, counterparty_id=c.id) == owed
        assert sum((p["amount"] - p["settled"] for p in m.portions if p["who"] == cp and p["live"]), ZERO) == owed
    r = reports.reimbursements(db)
    assert r["outstanding"] == sum(m.receivable.values(), ZERO)

    p = reports.position(db, AS_OF)
    assert p["net_worth"]["amount"] == m.net_worth()
    assert p["net_worth"]["provisional"] == (m.unresolved != ZERO or m.awaiting != ZERO)
    assert p["net_worth"]["range"] == [m.net_worth() - m.unresolved, m.net_worth() + m.awaiting]
    # INV-F: spendable = free cash only
    assert p["spendable_cash"] == sum((m.free(k) for k in LIQ), ZERO)
    assert p["retirement_epf"]["amount"] == m.epf

    # INV-06: Δ net worth = income − expense − Δ suspense (9100 + 9200)
    inc = -_class_total(db, "income")
    exp = _class_total(db, "expense")
    susp = _code_total(db, "9100") + _code_total(db, "9200")
    assert p["net_worth"]["amount"] - opening_nw == inc - exp - susp

    # INV-07: salary counted once — payslip components = Σ gross; 4199 holds only net-only deposits plus any
    # unexplained deposit-vs-net difference (AT-88)
    components = -(_code_total(db, "41") - _code_total(db, "4199"))
    assert components == sum((s["gross"] for s in m.salary.values() if s["gross"] is not None), ZERO)
    unverified = -_code_total(db, "4199")
    assert unverified == sum(
        ((s["deposit"] if s["gross"] is None else s.get("unexplained", ZERO)) for s in m.salary.values()), ZERO
    )

    # INV-11: every purchase event's gross equals the sum of its portions
    for ev_id, gross in db.execute(
        select(TransactionEvent.id, TransactionEvent.gross_amount).where(
            TransactionEvent.kind.in_(("spend", "shared_purchase"))
        )
    ):
        s = db.scalar(select(func.sum(EventPortion.amount)).where(EventPortion.event_id == ev_id))
        assert s == gross
    return now_


def _run(db, stream, opening):
    db.rollback()
    try:
        mb_open, amex_open, loan_open = opening
        acc = {
            "mb": accounts.create_account(
                db, kind="bank", nickname="Maybank", opening_balance=mb_open, opening_date=date(2026, 10, 1)
            ),
            "cimb": accounts.create_account(db, kind="bank", nickname="CIMB"),
            "tng": accounts.create_account(db, kind="ewallet", nickname="TNG"),
            "amex": accounts.create_account(
                db, kind="credit_card", nickname="AMEX", opening_balance=amex_open, opening_date=date(2026, 10, 1)
            ),
            "loan": accounts.create_account(
                db,
                kind="loan",
                loan_type="housing",
                nickname="Housing",
                opening_balance=loan_open * 100,
                opening_date=date(2026, 10, 1),
            ),
        }
        acc["salary_src"] = income.create_source(db, name="Acme", employer="Acme", deposit_account_id=acc["mb"].id)
        m = Model()
        m.bal.update({"mb": mb_open, "amex": amex_open, "loan": loan_open * 100})
        opening_nw = m.net_worth()
        snap = check(db, acc, m, opening_nw, {})
        for op in stream:
            before_liquid = _liquid(db, acc)
            n_journals = db.scalar(select(func.count()).select_from(Journal))
            sp = db.begin_nested()
            try:
                kind = apply(db, acc, m, op)
                sp.commit()
            except Rejected:
                event(f"{op[0]}: refused as predicted")
                sp.rollback()
                assert db.scalar(select(func.count()).select_from(Journal)) == n_journals  # rejected = no trace
                continue
            event(f"{op[0]}: done")
            if kind == "classification":  # INV-09a: classification never moves liquid balances
                assert _liquid(db, acc) == before_liquid
            snap = check(db, acc, m, opening_nw, snap)
    finally:
        db.rollback()


EXAMPLES = int(__import__("os").environ.get("FINSIGHT_HYPOTHESIS_EXAMPLES", "60"))
SETTINGS = settings(
    max_examples=EXAMPLES,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
INVARIANTS = (
    "INV-01",
    "INV-03",
    "INV-04",
    "INV-06",
    "INV-07",
    "INV-08",
    "INV-09a",
    "INV-09c",
    "INV-10",
    "INV-11",
    "INV-12",
    "F1",
    "F2",
    "F3",
    "F4",
)
openings = st.tuples(money, money, money)


@SETTINGS
@given(stream=st.lists(ops, min_size=1, max_size=25), opening=openings)
@pytest.mark.req(*INVARIANTS)
def test_random_event_streams_keep_every_invariant(db, stream, opening):
    _run(db, stream, opening)


@SETTINGS
@given(chains=st.lists(lifecycles, min_size=1, max_size=6), opening=openings)
@pytest.mark.req(*INVARIANTS, "CR-F1", "CR-F2", "CR-F3", "CR-F5", "CR-F6")
def test_lifecycles_with_reversals_keep_every_invariant(db, chains, opening):
    """Realistic chains (share → payback → undo, unknown money → classify → spend → undo, loan payment → split →
    undo, salary → payslip → undo) so every reversal path is exercised often, interleaved across chains."""
    _run(db, [op for chain in chains for op in chain], opening)
