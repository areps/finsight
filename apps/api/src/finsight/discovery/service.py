"""Deterministic commitment discovery (docs/design/commitments.md §4; FR-COM-02/04..12/14..17/26).

Pure rules over posted events and their statement rows: no AI, no postings (INV-10). Candidates never confirm
themselves (FR-COM-08); only a unique strong match to an *already confirmed* commitment may auto-link, visibly and
reversibly (FR-COM-09). Every candidate records the rule code + version that raised it and the evidence rows."""

import statistics
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.accounts.models import Counterparty, FinancialAccount
from finsight.commitments import service as commitments
from finsight.commitments.models import Commitment, CommitmentOccurrence, CommitmentPaymentLink
from finsight.core.errors import Conflict, NotFound, Unprocessable
from finsight.core.money import ZERO
from finsight.discovery.models import CommitmentCandidate, CommitmentEvidence, PatternSuppression, SpendingHabit
from finsight.ledger.models import Posting
from finsight.relationships import service as rel
from finsight.spending import merchants
from finsight.spending.models import MerchantRule
from finsight.transactions.models import EventJournalLink, EventPortion, TransactionEvent

RULES = {
    "INST_REF": 1,
    "PROVIDER_TOKEN": 1,
    "BILLER_CODE": 1,
    "KNOWN_SUB": 1,
    "RECUR": 1,
    "PRICE_CHANGE": 1,
    "COMPLETION": 1,
    "MISSED": 1,
}
HISTORY_DAYS = 460  # ~15 months
CENT = Decimal("0.01")
HABIT_CATEGORIES = {
    "5110",
    "5120",
    "5130",
    "5140",
    "5210",
    "5220",
    "5230",
    "5310",
    "5320",
    "5330",
    "5340",
    "5350",
    "5410",
    "5420",
    "5440",
}
CADENCE_BANDS = {  # (min gap, max gap, min occurrences, due window ±days)
    "weekly": (6, 8, 4, 2),
    "fortnightly": (13, 16, 3, 3),
    "monthly": (27, 35, 3, 5),
    "quarterly": (85, 97, 2, 7),
    "annual": (355, 375, 2, 10),
}
WINDOW = {c: v[3] for c, v in CADENCE_BANDS.items()}


@dataclass
class Charge:
    event: TransactionEvent
    posting_id: uuid.UUID | None
    account: FinancialAccount | None
    amount: Decimal
    on: date
    text: str
    key: str
    line_id: uuid.UUID | None = None
    loan: bool = False
    category: str | None = None


# ================================================================== reading charges
def _charges(db: Session, since: date) -> list[Charge]:
    from finsight.imports.models import StatementLine, StatementLineLink

    skip = rel.excluded_event_ids(db) | {
        e for (e,) in db.execute(select(EventJournalLink.event_id).where(EventJournalLink.role == "reversal"))
    }
    accts = {a.id: a for a in db.scalars(select(FinancialAccount))}
    rules = {r.merchant_key: r.category_code for r in db.scalars(select(MerchantRule))}
    out = []
    for ev in db.scalars(
        select(TransactionEvent)
        .where(
            TransactionEvent.kind.in_(("spend", "shared_purchase", "loan_payment")),
            TransactionEvent.effective_date >= since,
        )
        .order_by(TransactionEvent.effective_date)
    ):
        if ev.id in skip:
            continue
        cp = db.get(Counterparty, ev.merchant_counterparty_id) if ev.merchant_counterparty_id else None
        acct = accts.get(ev.payment_account_id)
        post = db.scalar(
            select(Posting)
            .where(Posting.event_id == ev.id, Posting.line_role == "cash_movement", Posting.amount < 0)
            .limit(1)
        )
        ln = None
        if post is not None:
            ln = db.scalar(
                select(StatementLine)
                .join(StatementLineLink, StatementLineLink.statement_line_id == StatementLine.id)
                .where(StatementLineLink.posting_id == post.id)
                .limit(1)
            )
        text = " ".join(
            x for x in (ev.description, cp.name if cp else "", ln.raw_text if ln and ln.raw_text else "") if x
        )
        loan = ev.kind == "loan_payment"
        key = (
            f"loan_{ev.payload.get('loan_account_id', '')[:8]}"
            if loan
            else merchants.merchant_key(f"{cp.name if cp else ''} {ev.description}".strip())
        )
        if not loan:
            known = merchants.known_for(text)
            key = known.key if known else key
        if key == "unknown":
            continue
        out.append(
            Charge(
                ev,
                post.id if post else None,
                acct,
                ev.gross_amount,
                ev.effective_date,
                text,
                key,
                ln.id if ln else None,
                loan,
                (ev.payload or {}).get("category_code") or rules.get(key),
            )
        )
    return out


# ================================================================== matching to existing commitments (FR-COM-09)
def _label_key(c: Commitment, db: Session) -> str:
    cp = db.get(Counterparty, c.provider_counterparty_id) if c.provider_counterparty_id else None
    k = merchants.merchant_key(cp.name if cp else c.label)
    return k if k != "unknown" else merchants.merchant_key(c.label)


def _amount_ok(db: Session, c: Commitment, amount: Decimal, on: date) -> bool:
    v = commitments._current_version(db, c, on)
    if v is None or v.expected_amount is None and v.amount_min is None:
        return True
    if c.amount_kind == "variable" and v.amount_min is not None and v.amount_max is not None:
        return v.amount_min * Decimal("0.7") <= amount <= v.amount_max * Decimal("1.5")
    exp = v.expected_amount
    return abs(amount - exp) <= exp * Decimal("0.01")


def _active(db: Session) -> list[Commitment]:
    return list(db.scalars(select(Commitment).where(Commitment.status == "active")))


def _same_account(c: Commitment, ch: Charge) -> bool:
    return c.funding_account_id is None or ch.account is None or c.funding_account_id == ch.account.id


def _open_occurrences(db: Session, c: Commitment, ch: Charge) -> list[CommitmentOccurrence]:
    v = commitments._current_version(db, c, ch.on)
    win = WINDOW.get(v.cadence, 5)
    linked = {o for (o,) in db.execute(select(CommitmentPaymentLink.occurrence_id))}
    occs = db.scalars(
        select(CommitmentOccurrence).where(
            CommitmentOccurrence.commitment_id == c.id,
            CommitmentOccurrence.due_date.between(ch.on - timedelta(days=win), ch.on + timedelta(days=win)),
        )
    )
    return sorted(
        (o for o in occs if o.id not in linked and o.status in ("expected", "overdue", "data_gap")),
        key=lambda o: abs((o.due_date - ch.on).days),
    )


def _already_linked(db: Session, ch: Charge) -> bool:
    return (
        ch.posting_id is not None
        and db.scalar(
            select(CommitmentPaymentLink.id).where(CommitmentPaymentLink.posting_id == ch.posting_id).limit(1)
        )
        is not None
    )


def _try_link(db: Session, c: Commitment, ch: Charge, by: str = "auto_strong") -> bool:
    occs = _open_occurrences(db, c, ch)
    if not occs or ch.posting_id is None:
        return False
    o = occs[0]
    kind = "charge" if c.settlement_path in ("via_card", "via_bnpl") else "payment"
    amt = min(ch.amount, abs(db.get(Posting, ch.posting_id).amount))
    lk = commitments.link_payment(db, o.id, posting_id=ch.posting_id, amount=amt, link_kind=kind)
    lk.linked_by = by
    db.flush()
    return True


# ================================================================== recurrence (RECUR_v1)
def recurrence(dates: list[date]) -> str | None:
    ds = sorted(dates)
    if len(ds) < 2:
        return None
    gaps = [(b - a).days for a, b in zip(ds, ds[1:], strict=False)]
    for cad, (lo, hi, need, _w) in CADENCE_BANDS.items():
        fit = sum(1 for g in gaps if lo <= g <= hi)
        if len(ds) >= need and fit / len(gaps) >= 0.8:
            if cad == "monthly":
                days = [d.day if d.day < 28 else 28 for d in ds]  # month-end drift is not instability
                if len(days) > 1 and statistics.pstdev(days) > 3:
                    continue
            return cad
    return None


def amount_profile(amounts: list[Decimal], variable_ok: bool) -> str:
    med = statistics.median(amounts)
    if all(abs(a - med) <= med * Decimal("0.01") for a in amounts):
        return "fixed"
    if variable_ok and med > 0:
        mean = sum(amounts, ZERO) / len(amounts)
        sd = Decimal(str(statistics.pstdev([float(a) for a in amounts])))
        if mean > 0 and sd / mean <= Decimal("0.5"):
            return "variable"
    return "irregular"


def _next_due(last: date, cadence: str) -> date:
    return {"weekly": last + timedelta(days=7), "fortnightly": last + timedelta(days=14)}.get(
        cadence
    ) or commitments._add_months(last, {"monthly": 1, "quarterly": 3, "annual": 12}[cadence], last.day)


# ================================================================== candidate persistence
@dataclass
class Found:
    fingerprint: str
    rule: str
    kind: str
    label: str
    provider: str | None
    key: str
    account: FinancialAccount | None
    charges: list[Charge]
    quality: str
    reason: str
    evidence_kind: str
    cadence: str | None = None
    profile: str | None = None
    missing: list[str] = field(default_factory=list)
    details: dict = field(default_factory=dict)
    ctype: str = "new"
    matched: uuid.UUID | None = None


def _suppressed(db: Session, f: Found) -> bool:
    return (
        db.scalar(
            select(PatternSuppression.id)
            .where(
                (PatternSuppression.merchant_key == f.key) & (PatternSuppression.action == "ignore_merchant")
                | (PatternSuppression.fingerprint == f.fingerprint)
            )
            .limit(1)
        )
        is not None
    )


def _store(db: Session, f: Found) -> str:
    """→ 'created' | 'updated' | 'kept' (resolved or suppressed fingerprints are never re-raised)."""
    if _suppressed(db, f):
        return "kept"
    c = db.scalar(select(CommitmentCandidate).where(CommitmentCandidate.fingerprint == f.fingerprint))
    if c is not None and c.status != "new":
        return "kept"
    amts = [ch.amount for ch in f.charges]
    ds = sorted(ch.on for ch in f.charges)
    fresh = c is None
    if fresh:
        c = CommitmentCandidate(
            fingerprint=f.fingerprint,
            candidate_type=f.ctype,
            merchant_key=f.key,
            proposed_kind=f.kind,
            proposed_label=f.label,
            evidence_quality=f.quality,
            reason=f.reason,
            rule_code=f.rule,
            rule_version=RULES[f.rule],
        )
        db.add(c)
    c.proposed_kind, c.proposed_label, c.provider_name, c.evidence_quality, c.reason = (
        f.kind,
        f.label,
        f.provider,
        f.quality,
        f.reason,
    )
    c.funding_account_id = f.account.id if f.account else None
    c.cadence, c.amount_profile = f.cadence, f.profile
    c.typical_amount = statistics.median(amts) if amts else None
    c.amount_min, c.amount_max = (min(amts), max(amts)) if amts else (None, None)
    c.first_seen, c.last_seen, c.occurrences_seen = (ds[0], ds[-1], len(f.charges)) if ds else (None, None, 0)
    c.estimated_next = _next_due(ds[-1], f.cadence) if ds and f.cadence else None
    c.missing_info, c.details, c.matched_commitment_id = f.missing, f.details, f.matched
    db.flush()
    for e in list(db.scalars(select(CommitmentEvidence).where(CommitmentEvidence.candidate_id == c.id))):
        db.delete(e)
    db.flush()
    for ch in f.charges:
        extracted = merchants.instalment_ref(ch.text)
        db.add(
            CommitmentEvidence(
                candidate_id=c.id,
                event_id=ch.event.id,
                posting_id=ch.posting_id,
                statement_line_id=ch.line_id,
                evidence_kind=f.evidence_kind,
                description=ch.event.description[:300],
                amount=ch.amount,
                evidence_date=ch.on,
                extracted={"n": extracted[0], "N": extracted[1]} if extracted and f.rule == "INST_REF" else None,
            )
        )
    db.flush()
    return "created" if fresh else "updated"


# ================================================================== the engine
def _settlement_family(ch: Charge) -> str:
    return ch.account.id.hex if ch.account else "none"


def _detect(db: Session, charges: list[Charge], handled: set) -> list[Found]:
    groups: dict[tuple, list[Charge]] = {}
    for ch in charges:
        if ch.event.id in handled:
            continue
        groups.setdefault((ch.key, ch.account.id if ch.account else None, ch.loan), []).append(ch)
    found: list[Found] = []
    for (key, _acc, loan), chs in groups.items():
        chs.sort(key=lambda c: c.on)
        known = merchants.known_for(chs[0].text) if not loan else None
        acct = chs[0].account
        amounts = [c.amount for c in chs]
        cad = recurrence([c.on for c in chs])
        if loan:
            if cad:
                name = db.get(FinancialAccount, chs[0].event.payment_account_id)
                lacct = chs[0].event.payload.get("loan_account_id")
                label = (db.get(FinancialAccount, uuid.UUID(lacct)).nickname if lacct else "Loan") + " payment"
                _ = name
                found.append(
                    Found(
                        f"loan|{key}",
                        "RECUR",
                        "bank_financing",
                        label,
                        None,
                        key,
                        acct,
                        chs,
                        "strong" if len(chs) >= 3 else "moderate",
                        f"{len(chs)} {cad} loan payments of about RM{statistics.median(amounts):.2f}.",
                        "recurring_match",
                        cad,
                        amount_profile(amounts, True),
                        ["total_principal", "remaining_instalments", "due_dates"],
                    )
                )
            continue
        # marketplaces alone are never financing or commitments (FR-COM-11)
        if known and known.role == "marketplace":
            continue
        # single-transaction detectors (first charge is enough)
        inst = [(c, merchants.instalment_ref(c.text)) for c in chs]
        inst = [(c, r) for c, r in inst if r]
        if inst:
            N = max(r[1] for _, r in inst)
            seen = sorted({r[0] for _, r in inst})
            kind = (
                known.kind
                if known and known.kind
                else (
                    "card_instalment"
                    if acct
                    and acct.kind == "credit_card"
                    and "EPP" in merchants.normalise(chs[0].text)
                    or "IPP" in merchants.normalise(chs[0].text)
                    else "bnpl_plan"
                    if known
                    else "other_scheduled"
                )
            )
            miss = ["total_principal", "remaining_instalment_dates"]
            found.append(
                Found(
                    f"inst|{key}|{N}|{_acc}",
                    "INST_REF",
                    kind,
                    (known.display if known else merchants.display_name(chs[0].text))
                    + f" instalment plan ({N} payments)",
                    known.display if known else None,
                    key,
                    acct,
                    chs,
                    "strong",
                    f"Instalment reference {seen[-1]}/{N} printed on the charge.",
                    "instalment_reference",
                    cad,
                    amount_profile(amounts, False),
                    miss,
                    {"sequence_seen": seen, "total_payments": N},
                )
            )
            continue
        if known and known.role == "provider":
            found.append(
                Found(
                    f"prov|{key}|{_acc}",
                    "PROVIDER_TOKEN",
                    known.kind or "other_scheduled",
                    f"{known.display} plan",
                    known.display,
                    key,
                    acct,
                    chs,
                    "moderate",
                    (
                        f"The charge names {known.display}, a financing provider. Number of payments and total "
                        f"amount are not printed."
                    ),
                    "provider_token",
                    cad,
                    amount_profile(amounts, False),
                    ["total_payments", "total_principal", "due_dates"],
                )
            )
            continue
        if known and known.role == "biller":
            q = "strong" if cad == "monthly" and len(chs) >= 3 else "moderate"
            prof = amount_profile(amounts, True)
            found.append(
                Found(
                    f"bill|{key}|{_acc}",
                    "BILLER_CODE",
                    "recurring_bill",
                    known.display,
                    known.display,
                    key,
                    acct,
                    chs,
                    q,
                    f"{len(chs)} charge(s) from {known.display}"
                    + (f", {cad}" if cad else "")
                    + (f", amounts vary RM{min(amounts)}–RM{max(amounts)}." if prof == "variable" else "."),
                    "biller_code",
                    cad,
                    prof,
                    [] if cad else ["cadence"],
                )
            )
            continue
        if known and known.role == "subscription":
            prof = amount_profile(amounts, False)
            q = "strong" if cad == "monthly" and len(chs) >= 3 and prof == "fixed" else "moderate"
            found.append(
                Found(
                    f"sub|{key}|{_acc}",
                    "KNOWN_SUB",
                    "subscription",
                    known.display,
                    known.display,
                    key,
                    acct,
                    chs,
                    q,
                    f"{len(chs)} charge(s) from {known.display}" + (f", {cad}" if cad else "") + ".",
                    "known_subscription_merchant",
                    cad,
                    prof,
                    [] if cad else ["cadence"],
                )
            )
            continue
        # generic recurrence
        if cad is None:
            continue
        prof = amount_profile(amounts, False)
        cat = next((c.category for c in chs if c.category), None) or merchants.category_hint(chs[0].text)
        name = merchants.display_name(chs[0].text)
        if cat in HABIT_CATEGORIES:
            found.append(
                Found(
                    f"recur|{key}|{_acc}|{cad}",
                    "RECUR",
                    "spending_habit",
                    name,
                    name,
                    key,
                    acct,
                    chs,
                    "moderate",
                    f"{len(chs)} {cad} purchases at {name}. A repeated purchase is a habit, not a contract.",
                    "recurring_match",
                    cad,
                    prof,
                    [],
                    {"category_code": cat},
                )
            )
        elif prof != "irregular":
            q = "moderate" if len(chs) >= 3 else "weak"
            found.append(
                Found(
                    f"recur|{key}|{_acc}|{cad}",
                    "RECUR",
                    "unknown",
                    name,
                    name,
                    key,
                    acct,
                    chs,
                    q,
                    (
                        f"{len(chs)} {cad} charges of about RM{statistics.median(amounts):.2f} from {name}. "
                        f"Could be a subscription or a bill — you decide."
                    ),
                    "recurring_match",
                    cad,
                    prof,
                    ["kind"],
                )
            )
    return found


def _match_existing(db: Session, charges: list[Charge]) -> tuple[set, int, list[Found]]:
    """Step 3: match each charge to existing commitments first. → handled event ids, auto-links made, price changes."""
    handled: set = set()
    linked = 0
    changes: list[Found] = []
    active = _active(db)
    keys = {c.id: _label_key(c, db) for c in active}
    for ch in charges:
        mates = [c for c in active if keys[c.id] == ch.key and _same_account(c, ch)]
        if not mates:
            continue
        handled.add(ch.event.id)
        if _already_linked(db, ch):
            continue
        fits = [c for c in mates if _amount_ok(db, c, ch.amount, ch.on) and _open_occurrences(db, c, ch)]
        if len(fits) == 1 and _try_link(db, fits[0], ch):
            linked += 1
            continue
        if len(fits) > 1:
            continue  # ambiguous: left for the owner (no duplicate candidate either)
        # same merchant, date in a due window, amount outside the range → price change (FR-COM-14)
        for c in mates:
            if not _amount_ok(db, c, ch.amount, ch.on) and _open_occurrences(db, c, ch):
                v = commitments._current_version(db, c, ch.on)
                old = v.expected_amount
                changes.append(
                    Found(
                        f"price|{c.id}|{ch.amount}",
                        "PRICE_CHANGE",
                        c.kind,
                        f"{c.label}: new price RM{ch.amount}",
                        None,
                        ch.key,
                        ch.account,
                        [ch],
                        "moderate",
                        f"{c.label} was RM{old} and was charged RM{ch.amount} on {ch.on}. Update the amount?",
                        "price_change",
                        None,
                        None,
                        [],
                        {
                            "commitment_id": str(c.id),
                            "old_amount": str(old),
                            "new_amount": str(ch.amount),
                            "effective_from": ch.on.isoformat(),
                        },
                        "price_change",
                        c.id,
                    )
                )
                break
    return handled, linked, changes


def _coverage_complete(db: Session, account_id: uuid.UUID | None, start: date, end: date) -> bool:
    """Posted statements for the account cover every day of [start, end] (FR-DATA). No account → unknown."""
    from finsight.imports.models import Statement

    if account_id is None:
        return False
    spans = sorted(
        (s.period_start, s.period_end)
        for s in db.scalars(
            select(Statement).where(
                Statement.financial_account_id == account_id,
                Statement.status == "posted",
                Statement.period_end.is_not(None),
                Statement.period_start.is_not(None),
            )
        )
    )
    cur = start
    for a, b in spans:
        if a <= cur <= b:
            cur = b + timedelta(days=1)
        if cur > end:
            return True
    return cur > end


def _monitors(db: Session, today: date) -> tuple[list[Found], dict]:
    out: list[Found] = []
    stats = {"overdue": 0, "data_gap": 0}
    for c in _active(db):
        v = commitments._current_version(db, c, today)
        win = WINDOW.get(v.cadence, 5)
        if c.total_payments:
            done = db.scalar(
                select(CommitmentOccurrence).where(
                    CommitmentOccurrence.commitment_id == c.id,
                    CommitmentOccurrence.sequence_no == c.total_payments,
                    CommitmentOccurrence.status == "paid",
                )
            )
            if done is not None:
                out.append(
                    Found(
                        f"complete|{c.id}",
                        "COMPLETION",
                        c.kind,
                        f"{c.label}: all {c.total_payments} payments made",
                        None,
                        _label_key(c, db),
                        None,
                        [],
                        "strong",
                        (
                            f"Payment {c.total_payments} of {c.total_payments} was paid on the schedule. Mark it "
                            f"completed?"
                        ),
                        "completion",
                        None,
                        None,
                        [],
                        {"commitment_id": str(c.id)},
                        "completion",
                        c.id,
                    )
                )
        for o in db.scalars(
            select(CommitmentOccurrence).where(
                CommitmentOccurrence.commitment_id == c.id,
                CommitmentOccurrence.status.in_(("expected", "overdue", "data_gap")),
                CommitmentOccurrence.due_date < today - timedelta(days=win),
            )
        ):
            complete = _coverage_complete(
                db, c.funding_account_id, o.due_date - timedelta(days=win), o.due_date + timedelta(days=win)
            )
            if not complete:
                o.status = "data_gap"  # missing data is not a cancellation (FR-COM-17)
                stats["data_gap"] += 1
                continue
            o.status = "overdue"
            stats["overdue"] += 1
            out.append(
                Found(
                    f"missed|{o.id}",
                    "MISSED",
                    c.kind,
                    f"{c.label}: no charge found for {o.due_date}",
                    None,
                    _label_key(c, db),
                    None,
                    [],
                    "moderate",
                    (
                        f"Statements fully cover {o.due_date} (± {win} days) and no matching charge was found. "
                        f"Possibly cancelled?"
                    ),
                    "missed_charge",
                    None,
                    None,
                    [],
                    {"commitment_id": str(c.id), "occurrence_id": str(o.id), "due_date": o.due_date.isoformat()},
                    "missed_charge",
                    c.id,
                )
            )
    db.flush()
    return out, stats


def run(db: Session, today: date) -> dict:
    """Run discovery now (after each statement post and on demand). Idempotent."""
    since = today - timedelta(days=HISTORY_DAYS)
    charges = _charges(db, since)
    handled, linked, price = _match_existing(db, charges)
    found = _detect(db, charges, handled) + price
    mon, stats = _monitors(db, today)
    counts = {"created": 0, "updated": 0, "kept": 0}
    live = set()
    for f in found + mon:
        live.add(f.fingerprint)
        counts[_store(db, f)] += 1
    # a pending candidate whose evidence has since been matched / reversed / reclassified is withdrawn
    for c in db.scalars(select(CommitmentCandidate).where(CommitmentCandidate.status == "new")):
        if c.fingerprint not in live:
            db.delete(c)
    db.flush()
    return {"auto_linked": linked, **counts, **stats, "rules": RULES}


# ================================================================== presentation
def candidate_out(db: Session, c: CommitmentCandidate) -> dict:
    from finsight.imports.models import Document, Statement, StatementLine

    ev = []
    for e in db.scalars(
        select(CommitmentEvidence)
        .where(CommitmentEvidence.candidate_id == c.id)
        .order_by(CommitmentEvidence.evidence_date)
    ):
        src = None
        if e.statement_line_id:
            ln = db.get(StatementLine, e.statement_line_id)
            st = db.get(Statement, ln.statement_id)
            doc = db.get(Document, st.document_id) if st.document_id else None
            src = {
                "document": doc.original_name if doc else None,
                "page": ln.page,
                "line_no": ln.line_no,
                "printed": ln.raw_text,
            }
        ev.append(
            {
                "event_id": str(e.event_id) if e.event_id else None,
                "date": e.evidence_date.isoformat(),
                "description": e.description,
                "amount": e.amount,
                "kind": e.evidence_kind,
                "extracted": e.extracted,
                "source": src,
            }
        )
    m = db.get(Commitment, c.matched_commitment_id) if c.matched_commitment_id else None
    acct = db.get(FinancialAccount, c.funding_account_id) if c.funding_account_id else None
    return {
        "id": str(c.id),
        "type": c.candidate_type,
        "status": c.status,
        "provider": c.provider_name,
        "label": c.proposed_label,
        "kind": c.proposed_kind,
        "cadence": c.cadence,
        "amount_profile": c.amount_profile,
        "typical_amount": c.typical_amount,
        "amount_min": c.amount_min,
        "amount_max": c.amount_max,
        "first_seen": c.first_seen.isoformat() if c.first_seen else None,
        "last_seen": c.last_seen.isoformat() if c.last_seen else None,
        "estimated_next": c.estimated_next.isoformat() if c.estimated_next else None,
        "occurrences_seen": c.occurrences_seen,
        "evidence_quality": c.evidence_quality,
        "reason": c.reason,
        "missing_info": c.missing_info,
        "details": c.details,
        "funding_account": acct.nickname if acct else None,
        "funding_account_id": str(acct.id) if acct else None,
        "possible_existing": {"id": str(m.id), "label": m.label} if m else None,
        "evidence": ev,
        "rule": {"code": c.rule_code, "version": c.rule_version},
    }


def list_candidates(db: Session, status: str = "new") -> list[dict]:
    q = select(CommitmentCandidate).order_by(CommitmentCandidate.created_at)
    if status != "all":
        q = q.where(CommitmentCandidate.status == status)
    return [candidate_out(db, c) for c in db.scalars(q)]


def _get(db: Session, cid: uuid.UUID) -> CommitmentCandidate:
    c = db.get(CommitmentCandidate, cid, with_for_update=True)
    if c is None:
        raise NotFound("candidate_not_found", "That suggestion doesn't exist.")
    if c.status != "new":
        raise Conflict("candidate_decided", "You've already decided this one.")
    return c


def _close(c: CommitmentCandidate, status: str, commitment_id: uuid.UUID | None = None) -> None:
    c.status, c.resolved_at, c.resolved_commitment_id = status, datetime.now(UTC), commitment_id


def _charges_of(db: Session, c: CommitmentCandidate) -> list[Charge]:
    ids = {e for (e,) in db.execute(select(CommitmentEvidence.event_id).where(CommitmentEvidence.candidate_id == c.id))}
    return [ch for ch in _charges(db, date(2000, 1, 1)) if ch.event.id in ids]


def confirm(db: Session, cid: uuid.UUID, edits: dict, today: date) -> dict:
    """The owner confirms. This creates a planning record only (INV-10); matching charges are linked, not re-posted."""
    c = _get(db, cid)
    if c.candidate_type == "price_change":
        com = commitments.get(db, uuid.UUID(c.details["commitment_id"]))
        eff = date.fromisoformat(c.details["effective_from"])
        commitments.update(
            db, com.id, effective_from=eff, changes={"expected_amount": Decimal(c.details["new_amount"])}
        )
        from finsight.commitments.models import CommitmentVersion

        v = db.scalar(
            select(CommitmentVersion).where(
                CommitmentVersion.commitment_id == com.id, CommitmentVersion.effective_from == eff
            )
        )
        if v is not None:
            v.reason = "price_change"
        for ch in _charges_of(db, c):
            if not _already_linked(db, ch):
                _try_link(db, com, ch, "user")
        _close(c, "confirmed", com.id)
        return {"commitment_id": str(com.id), "note": "New price effective from the charge date."}
    if c.candidate_type in ("completion", "missed_charge"):
        com = commitments.get(db, uuid.UUID(c.details["commitment_id"]))
        status = "completed" if c.candidate_type == "completion" else "cancelled"
        commitments.update(db, com.id, effective_from=today, changes={"status": status})
        _close(c, "confirmed", com.id)
        return {"commitment_id": str(com.id), "status": status}
    if c.proposed_kind == "spending_habit":
        return habit(db, cid)
    kind = edits.get("kind") or c.proposed_kind
    if kind == "unknown":
        raise Unprocessable("kind_required", "Choose whether this is a subscription, a bill or something else.")
    cadence = edits.get("cadence") or c.cadence
    if not cadence:
        raise Unprocessable("cadence_required", "Say how often it is charged — it isn't clear from the charges.")
    acct = (
        db.get(FinancialAccount, uuid.UUID(str(edits["funding_account_id"])))
        if edits.get("funding_account_id")
        else (db.get(FinancialAccount, c.funding_account_id) if c.funding_account_id else None)
    )
    path = {"credit_card": "via_card", "ewallet": "via_ewallet", "bnpl": "via_bnpl"}.get(
        acct.kind if acct else "", "direct_cash"
    )
    variable = (edits.get("amount_kind") or ("variable" if c.amount_profile == "variable" else "fixed")) == "variable"
    first = c.first_seen or today
    com = commitments.create(
        db,
        kind=kind,
        label=edits.get("label") or c.proposed_label,
        settlement_path=path,
        cadence=cadence,
        start_date=edits.get("start_date") or first,
        provider=edits.get("provider") or c.provider_name,
        funding_account_id=acct.id if acct else None,
        due_day=edits.get("due_day") or (first.day if cadence not in ("weekly", "fortnightly") else None),
        amount_kind="variable" if variable else "fixed",
        expected_amount=None if variable else Decimal(str(edits.get("expected_amount") or c.typical_amount)),
        amount_min=Decimal(str(edits.get("amount_min") or c.amount_min)) if variable else None,
        amount_max=Decimal(str(edits.get("amount_max") or c.amount_max)) if variable else None,
        total_payments=edits.get("total_payments") or c.details.get("total_payments"),
        category_code=edits.get("category_code"),
    )
    com.source, com.origin_candidate_id = "discovered", c.id
    n = 0
    for ch in _charges_of(db, c):
        if not _already_linked(db, ch) and _try_link(db, com, ch, "user"):
            n += 1
    _close(c, "confirmed", com.id)
    db.flush()
    return {
        "commitment_id": str(com.id),
        "linked_payments": n,
        "note": "Planning record created. Nothing was posted to your books.",
    }


def merge(db: Session, cid: uuid.UUID, commitment_id: uuid.UUID) -> dict:
    c = _get(db, cid)
    if c.candidate_type != "new":
        raise Unprocessable("merge_invalid", "Only new suggestions can be merged into a commitment.")
    com = commitments.get(db, commitment_id)
    n = 0
    for ch in _charges_of(db, c):
        if not _already_linked(db, ch) and _try_link(db, com, ch, "user"):
            n += 1
    _close(c, "merged", com.id)
    return {"commitment_id": str(com.id), "linked_payments": n}


def one_time(db: Session, cid: uuid.UUID) -> dict:
    _close(_get(db, cid), "one_time")
    return {"ok": True}


def habit(db: Session, cid: uuid.UUID) -> dict:
    c = _get(db, cid)
    if c.candidate_type != "new":
        raise Unprocessable("habit_invalid", "Only new suggestions can be a spending habit.")
    h = SpendingHabit(
        merchant_key=c.merchant_key,
        label=c.proposed_label,
        cadence=c.cadence,
        typical_amount=c.typical_amount,
        origin_candidate_id=c.id,
    )
    db.add(h)
    _close(c, "habit")
    db.flush()
    return {"habit_id": str(h.id), "note": "Recorded as a spending habit. It is never added to your commitments."}


def dismiss(db: Session, cid: uuid.UUID) -> dict:
    _close(_get(db, cid), "dismissed")
    return {"ok": True}


def ignore(db: Session, cid: uuid.UUID, scope: str) -> dict:
    c = _get(db, cid)
    if scope not in ("merchant", "pattern"):
        raise Unprocessable("scope_invalid", "Ignore the merchant or just this pattern.")
    db.add(
        PatternSuppression(
            merchant_key=c.merchant_key,
            fingerprint=c.fingerprint,
            action="ignore_merchant" if scope == "merchant" else "ignore_pattern",
        )
    )
    _close(c, "ignored")
    db.flush()
    return {"ok": True}


def habits(db: Session) -> list[dict]:
    return [
        {"id": str(h.id), "label": h.label, "cadence": h.cadence, "typical_amount": h.typical_amount}
        for h in db.scalars(select(SpendingHabit))
    ]


_ = (EventPortion,)
