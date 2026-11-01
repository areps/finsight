"""Relationship matching (FR-MATCH-01..11, FR-SHARE, FR-PASS-03, FR-INC-16, FR-PER-03).

Deterministic candidate engine over existing events, funds and staged statement rows. A suggestion is metadata
until the owner confirms it. Confirming never writes journals itself: it calls the domain services (funds.classify
for paybacks, imports.decide for statement rows) or posts a *non-cash reclassification* through ledger.service —
statement-reconciled cash is never reversed or edited (INV-09a/09b).

Equal amounts alone never create a match (FR-MATCH-08 / AT-09): every pair needs at least one corroborating
signal besides amount, date and account ownership."""

import hashlib
import re
import statistics
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from finsight.accounts.models import Counterparty, FinancialAccount
from finsight.core.clock import today
from finsight.core.errors import Conflict, NotFound, Unprocessable
from finsight.core.money import ZERO
from finsight.funds import service as funds
from finsight.ledger import service as ledger
from finsight.ledger.models import Fund, LedgerAccount, Posting
from finsight.relationships.models import MatchGroup, MatchItem
from finsight.settings.models import AppSetting
from finsight.spending import merchants
from finsight.transactions import service as tx
from finsight.transactions.models import EventJournalLink, EventPortion, TransactionEvent

RULE_VERSION = 1
CONFIG_DEFAULTS = {
    "transfer_window_days": 3,  # the two legs of one movement are posted within this many days
    "reimbursement_window_days": 120,  # a payback may arrive up to this long after the purchase
    "refund_window_days": 120,
    "salary_window_days": 10,  # deposit after the wage period end (BR-PAY timing)
    "amount_tolerance": "0.00",  # RM difference still treated as the same amount (e.g. a transfer fee)
}
NON_SPEND_TYPES = ("own_transfer", "card_reload", "card_repayment")
TRANSFER_KW = re.compile(
    r"\b(DUITNOW|TRANSFER|TRF|IBG|IBFT|RELOAD|TOP\s*UP|TNG|TOUCH\s*N\s*GO|REPAYMENT|PAYMENT\s+TO|BAYARAN)\b"
)
SALARY_KW = re.compile(r"\b(SALARY|GAJI|PAYROLL)\b")


# ================================================================== configuration (FR-MATCH-07)
def config(db: Session) -> dict:
    out = dict(CONFIG_DEFAULTS)
    for k in CONFIG_DEFAULTS:
        row = db.get(AppSetting, f"match.{k}")
        if row is not None and row.value is not None:
            out[k] = row.value
    return out


def set_config(db: Session, changes: dict) -> dict:
    for k, v in changes.items():
        if k not in CONFIG_DEFAULTS:
            raise Unprocessable("setting_unknown", f"Unknown matching setting {k}.")
        if k == "amount_tolerance":
            try:
                t = Decimal(str(v))
            except ArithmeticError:
                raise Unprocessable("setting_invalid", "Tolerance is an amount in RM.") from None
            if t < ZERO or t > Decimal("50"):
                raise Unprocessable("setting_invalid", "Tolerance must be between RM0 and RM50.")
            v = f"{t:.2f}"
        elif isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 400:
            raise Unprocessable("setting_invalid", f"{k} is a number of days (0–400).")
        row = db.get(AppSetting, f"match.{k}")
        if row is None:
            db.add(AppSetting(key=f"match.{k}", value=v))
        else:
            row.value = v
    db.flush()
    return config(db)


# ================================================================== reading confirmed relationships (FR-MATCH-10)
def groups_for_event(db: Session, event_id: uuid.UUID) -> list[MatchGroup]:
    ids = select(MatchItem.group_id).where(MatchItem.event_id == event_id)
    return list(db.scalars(select(MatchGroup).where(MatchGroup.id.in_(ids)).order_by(MatchGroup.created_at)))


def excluded_event_ids(db: Session) -> set:
    """Events inside a confirmed movement between the owner's own accounts, a card reload or a card repayment:
    they are never spending (and never a refund) in any report."""
    rows = db.execute(
        select(MatchItem.event_id)
        .join(MatchGroup, MatchGroup.id == MatchItem.group_id)
        .where(
            MatchGroup.status == "confirmed", MatchGroup.rel_type.in_(NON_SPEND_TYPES), MatchItem.event_id.is_not(None)
        )
    )
    return {e for (e,) in rows}


def _confirmed_event_ids(db: Session) -> set:
    rows = db.execute(
        select(MatchItem.event_id)
        .join(MatchGroup, MatchGroup.id == MatchItem.group_id)
        .where(MatchGroup.status == "confirmed", MatchItem.event_id.is_not(None))
    )
    return {e for (e,) in rows}


# ================================================================== legs
@dataclass
class Leg:
    event: TransactionEvent | None
    account: FinancialAccount | None
    amount: Decimal
    on: date
    text: str
    fund: Fund | None = None
    kind: str = "event"
    label: str = ""


def _reversed(db: Session) -> set:
    return {e for (e,) in db.execute(select(EventJournalLink.event_id).where(EventJournalLink.role == "reversal"))}


def _live(db: Session, kinds: tuple[str, ...], skip: set):
    for ev in db.scalars(
        select(TransactionEvent).where(TransactionEvent.kind.in_(kinds)).order_by(TransactionEvent.effective_date)
    ):
        if ev.id not in skip:
            yield ev


def _merchant_name(db: Session, ev: TransactionEvent) -> str:
    cp = db.get(Counterparty, ev.merchant_counterparty_id) if ev.merchant_counterparty_id else None
    return cp.name if cp else ""


def _text(db: Session, ev: TransactionEvent) -> str:
    return f"{ev.description} {_merchant_name(db, ev)}".strip()


def _out_legs(db: Session, skip: set) -> list[Leg]:
    legs = []
    accts = {a.id: a for a in db.scalars(select(FinancialAccount))}
    for ev in _live(db, ("spend",), skip):
        ps = list(db.scalars(select(EventPortion).where(EventPortion.event_id == ev.id)))
        if not ps or any(p.portion != "personal" for p in ps) or ev.payment_account_id is None:
            continue
        legs.append(
            Leg(
                ev,
                accts.get(ev.payment_account_id),
                ev.gross_amount,
                ev.effective_date,
                _text(db, ev),
                label=_text(db, ev),
            )
        )
    return legs


def _in_legs(db: Session, skip: set) -> list[Leg]:
    legs: list[Leg] = []
    accts = {a.id: a for a in db.scalars(select(FinancialAccount))}
    for ev in _live(db, ("income_other", "refund"), skip):
        legs.append(
            Leg(
                ev,
                accts.get(ev.payment_account_id),
                ev.gross_amount,
                ev.effective_date,
                _text(db, ev),
                label=_text(db, ev),
            )
        )
    for ev in _live(db, ("money_received_unknown",), skip):
        f = db.get(Fund, uuid.UUID(ev.payload["fund_id"])) if ev.payload.get("fund_id") else None
        if f is None or f.kind != "unresolved" or f.status != "open":
            continue
        cash = ledger.fund_cash(db, f.id)
        if cash <= ZERO:
            continue
        legs.append(
            Leg(
                ev,
                accts.get(ev.payment_account_id),
                cash,
                ev.effective_date,
                _text(db, ev),
                fund=f,
                kind="fund",
                label=_text(db, ev),
            )
        )
    return legs


def _named(text: str, name: str | None) -> bool:
    return bool(name) and len(name) >= 3 and re.search(rf"\b{re.escape(name.upper())}\b", merchants.normalise(text))  # type: ignore[return-value]


def _kind(a: FinancialAccount | None) -> str:
    return a.kind if a else ""


# ================================================================== persistence of suggestions
@dataclass
class Draft:
    rel_type: str
    reason: str
    treatment: str
    total_out: Decimal
    total_in: Decimal
    evidence: list[dict]
    items: list[dict]
    confidence: str = "medium"
    confirmable: bool = True
    rule_code: str = ""
    first_date: date | None = None
    extra: dict = field(default_factory=dict)


def _fp(d: Draft) -> str:
    key = (
        d.rel_type
        + "|"
        + "|".join(
            sorted(
                f"{i['side']}:{i.get('event_id') or ''}:{i.get('fund_id') or ''}:{i.get('portion_id') or ''}"
                f":{i.get('statement_line_id') or ''}:{i['amount']}"
                for i in d.items
            )
        )
    )
    return hashlib.sha256(key.encode()).hexdigest()


def _item(side: str, leg_label: str, amount: Decimal, on: date | None, **ids) -> dict:
    return {
        "side": side,
        "label": leg_label[:120],
        "amount": amount,
        "item_date": on,
        **{k: v for k, v in ids.items() if v},
    }


def _save(db: Session, drafts: list[Draft]) -> list[MatchGroup]:
    live: set = set()
    out = []
    for d in drafts:
        fp = _fp(d)
        live.add(fp)
        g = db.scalar(select(MatchGroup).where(MatchGroup.fingerprint == fp))
        if g is not None:
            out.append(g)  # confirmed / rejected stay as they are; a pending one is refreshed below
            if g.status == "suggested":
                g.reason, g.treatment, g.evidence, g.confidence = d.reason, d.treatment, d.evidence, d.confidence
            continue
        g = MatchGroup(
            rel_type=d.rel_type,
            status="suggested",
            fingerprint=fp,
            total_out=d.total_out,
            total_in=d.total_in,
            difference=d.total_in - d.total_out,
            reason=d.reason,
            treatment=d.treatment,
            evidence=d.evidence,
            confidence=d.confidence,
            confirmable=d.confirmable,
            rule_code=d.rule_code,
            rule_version=RULE_VERSION,
            first_date=d.first_date,
        )
        db.add(g)
        db.flush()
        for it in d.items:
            db.add(MatchItem(group_id=g.id, **it))
        db.flush()
        out.append(g)
    # a pending suggestion whose evidence is gone (reversed, already used, re-classified) is withdrawn
    for g in db.scalars(select(MatchGroup).where(MatchGroup.status == "suggested")):
        if g.fingerprint not in live:
            db.delete(g)
    db.flush()
    return out


# ================================================================== detectors
def _evidence_amount(out: Leg, inn: Leg, tol: Decimal) -> list[dict]:
    diff = abs(out.amount - inn.amount)
    return [
        {
            "signal": "amount",
            "detail": f"RM{out.amount} out, RM{inn.amount} in" + (f" (difference RM{diff})" if diff else ""),
            "counts": False,
        }
    ]


def _transfer_drafts(db: Session, cfg: dict, skip: set) -> list[Draft]:
    tol, win = Decimal(cfg["amount_tolerance"]), int(cfg["transfer_window_days"])
    outs, ins = _out_legs(db, skip), _in_legs(db, skip)
    prior = {
        (e[0] or {}).get("pair")
        for (e,) in db.execute(
            select(MatchGroup.evidence).where(
                MatchGroup.status == "confirmed", MatchGroup.rel_type.in_(NON_SPEND_TYPES)
            )
        )
        if e
    }
    drafts = []
    for inn in ins:
        cands = []
        for out in outs:
            if out.event.id == inn.event.id or out.account is None or inn.account is None:
                continue
            if out.account.id == inn.account.id or abs(out.amount - inn.amount) > tol:
                continue
            if abs((out.on - inn.on).days) > win:
                continue
            ik, ok = _kind(inn.account), _kind(out.account)
            if inn.event.kind == "refund":
                if ik != "credit_card" or ok not in ("bank", "cash", "ewallet"):
                    continue
                rel = "card_repayment"
            elif ik == "ewallet" and ok == "credit_card":
                rel = "card_reload"
            elif ik in ("bank", "cash", "ewallet") and ok in ("bank", "cash", "ewallet", "credit_card"):
                rel = "own_transfer"
            else:
                continue
            ev = _evidence_amount(out, inn, tol)
            ev.append(
                {
                    "signal": "dates",
                    "detail": f"posted {abs((out.on - inn.on).days)} day(s) apart (window {win})",
                    "counts": False,
                }
            )
            ev.append(
                {
                    "signal": "ownership",
                    "detail": f"{out.account.nickname} and {inn.account.nickname} are both yours",
                    "counts": False,
                }
            )
            strong = False
            if _named(out.text, inn.account.nickname) or _named(inn.text, out.account.nickname):
                ev.append(
                    {"signal": "account_named", "detail": "a description names the other account", "counts": True}
                )
                strong = True
            if TRANSFER_KW.search(merchants.normalise(out.text)) or TRANSFER_KW.search(merchants.normalise(inn.text)):
                ev.append(
                    {
                        "signal": "transfer_wording",
                        "detail": "the description reads like a transfer, reload or payment",
                        "counts": True,
                    }
                )
                strong = True
            pair = "|".join(sorted((str(out.account.id), str(inn.account.id))))
            if pair in prior:
                ev.append(
                    {
                        "signal": "prior_confirmation",
                        "detail": "you confirmed a link between these two accounts before",
                        "counts": True,
                    }
                )
                strong = True
            if not strong:
                continue  # equal amount + nearby date alone is never enough (AT-09)
            ev[0]["pair"] = pair
            cands.append((out, inn, rel, ev))
        for out, inn, rel, ev in cands:
            many = len([c for c in cands if c[1] is inn]) > 1
            words = {
                "own_transfer": "Moved between your own accounts",
                "card_reload": "Card top-up of an eWallet",
                "card_repayment": "Card bill payment",
            }[rel]
            reason = (
                f"{words}: RM{out.amount} left {out.account.nickname} and RM{inn.amount} arrived in "
                f"{inn.account.nickname}."
            )
            drafts.append(
                Draft(
                    rel_type=rel,
                    reason=reason + (" Several outgoing payments could match — check which." if many else ""),
                    treatment="Not spending. Confirming removes the spending and the matching income/refund "
                    "(a non-cash correction); the money in your accounts is unchanged.",
                    total_out=out.amount,
                    total_in=inn.amount,
                    evidence=ev,
                    items=[
                        _item("out", out.label, out.amount, out.on, event_id=out.event.id),
                        _item(
                            "in",
                            inn.label,
                            inn.amount,
                            inn.on,
                            event_id=inn.event.id,
                            fund_id=inn.fund.id if inn.fund else None,
                        ),
                    ],
                    confidence="low" if many else "high",
                    rule_code=f"REL_{rel.upper()}",
                    first_date=min(out.on, inn.on),
                )
            )
    return drafts


def _outstanding_by_person(db: Session, skip: set) -> dict:
    out: dict = {}
    for p, ev in db.execute(
        select(EventPortion, TransactionEvent)
        .join(TransactionEvent)
        .where(EventPortion.portion == "reimbursable")
        .order_by(TransactionEvent.effective_date, EventPortion.id)
    ):
        if ev.id in skip:
            continue
        left = tx.portion_outstanding(db, p)
        if left > ZERO:
            out.setdefault(p.counterparty_id, []).append((p, ev, left))
    return out


def _reimbursement_drafts(db: Session, cfg: dict, skip: set) -> list[Draft]:
    win = int(cfg["reimbursement_window_days"])
    people = _outstanding_by_person(db, skip)
    if not people:
        return []
    names = {cid: db.get(Counterparty, cid).name for cid in people}
    drafts = []
    for inn in _in_legs(db, skip):
        if inn.fund is None:
            continue
        for cid, rows in people.items():
            name = names[cid]
            why = []
            if inn.fund.counterparty_id == cid:
                why.append(("same_person", f"the money was recorded as coming from {name}"))
            elif _named(inn.text, name) or _named(inn.text, name.split()[0]):
                why.append(("person_named", f"the description names {name}"))
            if not why:
                continue  # an amount that happens to fit is not evidence (FR-MATCH-08)
            left, items, tot = inn.amount, [], ZERO
            for p, ev, owed in rows:
                if not (0 <= (inn.on - ev.effective_date).days <= win):
                    continue
                take = min(left, owed)
                if take <= ZERO:
                    break
                items.append(
                    _item(
                        "out",
                        f"{name}'s share of {ev.description}",
                        take,
                        ev.effective_date,
                        event_id=ev.id,
                        portion_id=p.id,
                    )
                )
                tot += take
                left -= take
            if not items:
                continue
            evd = [{"signal": s, "detail": d, "counts": True} for s, d in why]
            evd.append(
                {
                    "signal": "amount",
                    "detail": f"RM{inn.amount} received; RM{tot} of it covers open shares",
                    "counts": False,
                }
            )
            drafts.append(
                Draft(
                    rel_type="reimbursement",
                    reason=f"Payback from {name}: RM{tot} of RM{inn.amount} settles {len(items)} open share(s)."
                    + (f" RM{left} is more than they owed and stays unresolved." if left > ZERO else ""),
                    treatment="Payback, not income. Reduces what they owe you; your card bill is unchanged "
                    "(the cash is not auto-reserved).",
                    total_out=tot,
                    total_in=inn.amount,
                    evidence=evd,
                    items=[
                        *items,
                        _item("in", inn.label, inn.amount, inn.on, event_id=inn.event.id, fund_id=inn.fund.id),
                    ],
                    confidence="high" if left == ZERO else "medium",
                    rule_code="REL_REIMBURSEMENT",
                    first_date=min(i["item_date"] for i in items),
                )
            )
    return drafts


def _refund_drafts(db: Session, cfg: dict, skip: set) -> list[Draft]:
    win = int(cfg["refund_window_days"])
    drafts = []
    purchases = _out_legs(db, skip)
    for ref in _live(db, ("refund",), skip):
        rkey = merchants.merchant_key(_text(db, ref))
        if rkey == "unknown":
            continue
        for pur in purchases:
            if pur.event.id == ref.id or merchants.merchant_key(pur.text) != rkey:
                continue
            if ref.gross_amount > pur.amount or not (0 <= (ref.effective_date - pur.on).days <= win):
                continue
            ev = [
                {"signal": "same_merchant", "detail": f"both are {merchants.display_name(pur.text)}", "counts": True},
                {
                    "signal": "amount",
                    "detail": f"refund RM{ref.gross_amount} of RM{pur.amount} purchase",
                    "counts": False,
                },
            ]
            drafts.append(
                Draft(
                    rel_type="refund",
                    reason=(
                        f"Refund of RM{ref.gross_amount} from {merchants.display_name(pur.text)} for the "
                        f"RM{pur.amount} purchase on {pur.on}."
                    ),
                    treatment="The refund reduces spending in the purchase's category. It is not income.",
                    total_out=pur.amount,
                    total_in=ref.gross_amount,
                    evidence=ev,
                    items=[
                        _item("out", pur.label, pur.amount, pur.on, event_id=pur.event.id),
                        _item("in", _text(db, ref), ref.gross_amount, ref.effective_date, event_id=ref.id),
                    ],
                    confidence="high",
                    rule_code="REL_REFUND",
                    first_date=pur.on,
                )
            )
    return drafts


def _pass_through_drafts(db: Session, skip: set) -> list[Draft]:
    """FR-PASS-03: money in ≠ money out. The remainder is not income; it stays unresolved until the owner decides."""
    drafts = []
    for f in db.scalars(select(Fund).where(Fund.kind == "unresolved", Fund.status == "open")):
        spent = funds.unattached_outflows(db, f)
        if not spent:
            continue
        ev = db.scalar(
            select(TransactionEvent).where(
                TransactionEvent.kind == "money_received_unknown",
                TransactionEvent.payload["fund_id"].astext == str(f.id),
            )
        )
        if ev is None or ev.id in skip:
            continue
        out_total = sum((p.amount for p in spent), ZERO)
        remaining = ledger.fund_cash(db, f.id)
        items = [_item("in", f.label, ev.gross_amount, ev.effective_date, event_id=ev.id, fund_id=f.id)]
        for p in spent:
            items.append(_item("out", "Paid from this money", p.amount, None, event_id=p.event_id))
        drafts.append(
            Draft(
                rel_type="pass_through",
                reason=(
                    f"RM{ev.gross_amount} arrived and RM{out_total} has gone out of it; RM{remaining} is "
                    f"still unresolved."
                ),
                treatment="Looks like pass-through money. Not income. Decide in Money set aside: held for someone, "
                "your own gift, or return it.",
                total_out=out_total,
                total_in=ev.gross_amount,
                evidence=[
                    {
                        "signal": "spent_from_unresolved",
                        "detail": f"{len(spent)} payment(s) made from it",
                        "counts": True,
                    }
                ],
                items=items,
                confirmable=False,
                rule_code="REL_PASS_THROUGH",
                first_date=ev.effective_date,
            )
        )
    return drafts


def _salary_drafts(db: Session, cfg: dict) -> list[Draft]:
    from finsight.imports.models import Statement, StatementLine
    from finsight.income.models import IncomeRecord, IncomeSource

    win = int(cfg["salary_window_days"])
    drafts = []
    lines = db.execute(
        select(StatementLine, Statement)
        .join(Statement, Statement.id == StatementLine.statement_id)
        .where(Statement.status == "staged", StatementLine.state == "staged", StatementLine.direction == "credit")
    ).all()
    for ln, st in lines:
        for rec, src in db.execute(
            select(IncomeRecord, IncomeSource)
            .join(IncomeSource, IncomeSource.id == IncomeRecord.income_source_id)
            .where(
                IncomeRecord.deposit_event_id.is_(None),
                IncomeRecord.net_amount == ln.amount,
                IncomeSource.deposit_account_id == st.financial_account_id,
            )
        ):
            lag = (ln.txn_date - rec.pay_period_end).days
            if not (-3 <= lag <= win):
                continue
            up = merchants.normalise(ln.description)
            ev = [
                {"signal": "amount", "detail": f"RM{ln.amount} equals the net pay on the payslip", "counts": False},
                {
                    "signal": "dates",
                    "detail": f"{lag} day(s) after the wage period ends (window {win})",
                    "counts": False,
                },
                {"signal": "deposit_account", "detail": f"paid into the account set for {src.name}", "counts": False},
            ]
            ok = False
            if _named(ln.description, src.name) or any(
                len(w) >= 4 and w in up for w in merchants.normalise(src.name).split()
            ):
                ev.append({"signal": "employer_named", "detail": f"the row names {src.name}", "counts": True})
                ok = True
            if SALARY_KW.search(up):
                ev.append(
                    {"signal": "salary_wording", "detail": "the row says salary / gaji / payroll", "counts": True}
                )
                ok = True
            if not ok:
                continue
            drafts.append(
                Draft(
                    rel_type="salary_deposit",
                    reason=(
                        f"Bank deposit of RM{ln.amount} on {ln.txn_date} is the net pay for "
                        f"{rec.pay_period_start} – {rec.pay_period_end} ({src.name})."
                    ),
                    treatment=(
                        "Salary counted once: the payslip gives gross and deductions, the deposit gives the cash."
                    ),
                    total_out=rec.net_amount,
                    total_in=ln.amount,
                    evidence=ev,
                    items=[
                        _item("out", f"{src.name} payslip net pay", rec.net_amount, rec.pay_period_end),
                        _item("in", ln.description, ln.amount, ln.txn_date, statement_line_id=ln.id),
                    ],
                    confidence="high",
                    rule_code="REL_SALARY_DEPOSIT",
                    first_date=ln.txn_date,
                    extra={"record_id": str(rec.id)},
                )
            )
    return drafts


def suggest(db: Session) -> list[MatchGroup]:
    """Recompute suggestions (safe to run any time; rejected and confirmed ones are never re-raised)."""
    cfg = config(db)
    skip = _reversed(db) | _confirmed_event_ids(db)
    rejected_fp = {fp for (fp,) in db.execute(select(MatchGroup.fingerprint).where(MatchGroup.status == "rejected"))}
    drafts = (
        _transfer_drafts(db, cfg, skip)
        + _reimbursement_drafts(db, cfg, skip)
        + _refund_drafts(db, cfg, skip)
        + _pass_through_drafts(db, skip)
        + _salary_drafts(db, cfg)
    )
    drafts = [d for d in drafts if _fp(d) not in rejected_fp]
    for d in drafts:
        if d.extra.get("record_id"):
            d.evidence.append({"signal": "record", "record_id": d.extra["record_id"], "counts": False})
    groups = _save(db, drafts)
    return [g for g in groups if g.status == "suggested"]


# ================================================================== presentation
def group_out(db: Session, g: MatchGroup) -> dict:
    items = list(
        db.scalars(
            select(MatchItem).where(MatchItem.group_id == g.id).order_by(MatchItem.side.desc(), MatchItem.item_date)
        )
    )
    return {
        "id": str(g.id),
        "type": g.rel_type,
        "status": g.status,
        "reason": g.reason,
        "treatment": g.treatment,
        "confidence": g.confidence,
        "confirmable": g.confirmable,
        "total_out": g.total_out,
        "total_in": g.total_in,
        "unmatched_difference": g.difference,
        "evidence": [e for e in g.evidence if e.get("signal") not in ("record",)],
        "items": [
            {
                "side": i.side,
                "label": i.label,
                "amount": i.amount,
                "date": i.item_date.isoformat() if i.item_date else None,
                "event_id": str(i.event_id) if i.event_id else None,
                "statement_line_id": str(i.statement_line_id) if i.statement_line_id else None,
            }
            for i in items
        ],
        "rule": {"code": g.rule_code, "version": g.rule_version},
        "resolution": g.resolution,
    }


def list_groups(db: Session, status: str | None = "suggested") -> list[dict]:
    q = select(MatchGroup).order_by(MatchGroup.first_date.desc().nulls_last(), MatchGroup.created_at)
    if status:
        q = q.where(MatchGroup.status == status)
    return [group_out(db, g) for g in db.scalars(q)]


def get_group(db: Session, gid: uuid.UUID) -> MatchGroup:
    g = db.get(MatchGroup, gid, with_for_update=True)
    if g is None:
        raise NotFound("match_not_found", "That suggestion doesn't exist.")
    return g


# ================================================================== reviewing
def reject(db: Session, gid: uuid.UUID) -> MatchGroup:
    g = get_group(db, gid)
    if g.status != "suggested":
        raise Conflict("match_not_open", "This suggestion has already been decided.")
    g.status, g.resolved_at = "rejected", datetime.now(UTC)
    db.flush()
    return g


def _expense_by_code(db: Session, event_id: uuid.UUID) -> dict[str, Decimal]:
    rows = db.execute(
        select(LedgerAccount.code, func.sum(Posting.amount))
        .join(Posting, Posting.ledger_account_id == LedgerAccount.id)
        .where(Posting.event_id == event_id, LedgerAccount.report_group == "spending")
        .group_by(LedgerAccount.code)
    )
    return {c: Decimal(v) for c, v in rows if Decimal(v) != ZERO}


def _income_codes(db: Session, event_id: uuid.UUID) -> dict[str, Decimal]:
    rows = db.execute(
        select(LedgerAccount.code, func.sum(Posting.amount))
        .join(Posting, Posting.ledger_account_id == LedgerAccount.id)
        .where(Posting.event_id == event_id, LedgerAccount.cls == "income")
        .group_by(LedgerAccount.code)
    )
    return {c: Decimal(v) for c, v in rows if Decimal(v) != ZERO}


def _event_for_group(db: Session, g: MatchGroup, on: date, amount: Decimal, lines: list[ledger.Line], note: str):
    ev = TransactionEvent(
        kind="match_reclass",
        effective_date=on,
        description=f"Link confirmed: {g.reason}"[:300],
        gross_amount=amount,
        payload={"group_id": str(g.id)},
    )
    db.add(ev)
    db.flush()
    j = ledger.post_journal(db, ledger.JournalDraft(on, "reclassification", lines, memo=note), event_id=ev.id)
    tx.link(db, ev.id, j.id, "primary")
    return ev, j


def _check_still_valid(db: Session, g: MatchGroup, items: list[MatchItem]) -> None:
    gone = _reversed(db) | (_confirmed_event_ids(db) - {i.event_id for i in items})
    for i in items:
        if i.event_id and i.event_id in gone:
            raise Conflict(
                "match_stale", "One of these transactions has changed since the suggestion was made. Refresh."
            )


def confirm(db: Session, gid: uuid.UUID, *, on: date | None = None) -> dict:
    g = get_group(db, gid)
    if g.status != "suggested":
        raise Conflict("match_not_open", "This suggestion has already been decided.")
    if not g.confirmable:
        raise Unprocessable("match_not_confirmable", "Decide this one in Money set aside; it can't be confirmed here.")
    items = list(db.scalars(select(MatchItem).where(MatchItem.group_id == g.id)))
    _check_still_valid(db, g, items)
    outs, ins = [i for i in items if i.side == "out"], [i for i in items if i.side == "in"]
    when = on or max([i.item_date for i in items if i.item_date] or [today()])
    res: dict
    if g.rel_type in NON_SPEND_TYPES:
        res = _confirm_neutralise(db, g, outs[0], ins[0], when)
    elif g.rel_type == "reimbursement":
        res = _confirm_reimbursement(db, g, outs, ins[0], when)
    elif g.rel_type == "refund":
        res = _confirm_refund(db, g, outs[0], ins[0], when)
    elif g.rel_type == "salary_deposit":
        res = _confirm_salary(db, g, ins[0])
    else:
        raise Unprocessable("match_not_confirmable", "This kind of suggestion can't be confirmed here.")
    g.status, g.resolved_at, g.resolution = "confirmed", datetime.now(UTC), res
    db.flush()
    return group_out(db, g)


def _confirm_neutralise(db: Session, g: MatchGroup, out: MatchItem, inn: MatchItem, when: date) -> dict:
    """Own-account movement: the spending (outflow) and the matching income / refund / unresolved receipt cancel.
    Only P&L and fund labels move (a non-cash reclassification): the cash lines are never touched."""
    ev_out = tx.get_event(db, out.event_id)
    ev_in = tx.get_event(db, inn.event_id)
    amount = ev_out.gross_amount
    out_codes = _expense_by_code(db, ev_out.id)
    if sum(out_codes.values(), ZERO) != amount:
        raise Conflict("match_stale", "The spending was changed since the suggestion was made. Refresh.")
    lines: list[ledger.Line] = [ledger.Line(c, -a, "reclassification") for c, a in out_codes.items()]
    fund = None
    if inn.fund_id:  # unresolved receipt: relabel the cash as ordinary free cash and clear the suspense
        fund = funds.get_fund(db, inn.fund_id)
        if fund.kind != "unresolved" or fund.status != "open" or ledger.fund_cash(db, fund.id) < amount:
            raise Conflict("match_stale", "That money has already been dealt with. Refresh.")
        lines.append(ledger.Line("9100", amount, "reclassification", fund_id=fund.id))
        funds._retag(lines, db, fund.id, amount, None)
    elif ev_in.kind == "refund":
        in_codes = _expense_by_code(db, ev_in.id)
        if in_codes == {c: -a for c, a in out_codes.items()}:
            return {"journal_id": None, "note": "Already cancels out in the ledger; nothing needed posting."}
        lines += [ledger.Line(c, -a, "reclassification") for c, a in in_codes.items()]
    else:
        inc = _income_codes(db, ev_in.id)
        if sum(inc.values(), ZERO) != -amount:
            raise Conflict("match_stale", "The income was changed since the suggestion was made. Refresh.")
        lines += [ledger.Line(c, -a, "reclassification") for c, a in inc.items()]
    ev, j = _event_for_group(db, g, when, amount, lines, f"Link confirmed ({g.rel_type})")
    if fund is not None:
        funds.refresh_fund_statuses(db, {fund.id})
    return {"journal_id": str(j.id), "event_id": str(ev.id), "note": "Non-cash reclassification; cash untouched."}


def _confirm_reimbursement(db: Session, g: MatchGroup, outs: list[MatchItem], inn: MatchItem, when: date) -> dict:
    fund = funds.get_fund(db, inn.fund_id)
    portions = [db.get(EventPortion, o.portion_id) for o in outs]
    cid = portions[0].counterparty_id
    total = sum((o.amount for o in outs), ZERO)
    for p, o in zip(portions, outs, strict=True):
        if p.counterparty_id != cid or o.amount > tx.portion_outstanding(db, p):
            raise Conflict("match_stale", "What they owe has changed since the suggestion was made. Refresh.")
    name = db.get(Counterparty, cid).name
    ev, j, _ = funds.classify(db, fund.id, on=when, as_="reimbursement", amount=total, person=name)
    receivable = db.scalar(
        select(Posting)
        .join(LedgerAccount, LedgerAccount.id == Posting.ledger_account_id)
        .where(Posting.journal_id == j.id, LedgerAccount.code == "1310", Posting.amount < 0)
    )
    from finsight.transactions.models import ReimbursementSettlement

    for p, o in zip(portions, outs, strict=True):
        db.add(ReimbursementSettlement(portion_id=p.id, posting_id=receivable.id, amount=o.amount))
        tx.link(db, p.event_id, j.id, "settlement")
    db.flush()
    return {
        "journal_id": str(j.id),
        "event_id": str(ev.id),
        "settled": str(total),
        "note": "Payback recorded; not income.",
    }


def _confirm_refund(db: Session, g: MatchGroup, pur: MatchItem, ref: MatchItem, when: date) -> dict:
    """The refund is applied to the original purchase's category (a non-cash relabel if they differ)."""
    prev = ZERO
    for (gid,) in db.execute(
        select(MatchGroup.id)
        .join(MatchItem, MatchItem.group_id == MatchGroup.id)
        .where(
            MatchGroup.status == "confirmed",
            MatchGroup.rel_type == "refund",
            MatchItem.event_id == pur.event_id,
            MatchItem.side == "out",
        )
    ):
        prev += (
            db.scalar(
                select(func.coalesce(func.sum(MatchItem.amount), 0)).where(
                    MatchItem.group_id == gid, MatchItem.side == "in"
                )
            )
            or ZERO
        )
    if prev + ref.amount > pur.amount:
        raise Conflict("refund_exceeds_purchase", "Refunds linked to this purchase would exceed what was paid.")
    p_codes = _expense_by_code(db, pur.event_id)
    r_codes = _expense_by_code(db, ref.event_id)
    if len(p_codes) != 1 or len(r_codes) != 1:
        return {"journal_id": None, "note": "Linked. Categories left as recorded."}
    pc, rc = next(iter(p_codes)), next(iter(r_codes))
    if pc == rc:
        return {"journal_id": None, "note": "Linked; the refund already reduces the purchase's category."}
    amount = ref.amount
    lines = [ledger.Line(rc, amount, "reclassification"), ledger.Line(pc, -amount, "reclassification")]
    ev, j = _event_for_group(db, g, when, amount, lines, "Refund applied to the original purchase's category")
    return {"journal_id": str(j.id), "event_id": str(ev.id), "note": f"Refund moved from {rc} to {pc} (non-cash)."}


def _confirm_salary(db: Session, g: MatchGroup, line_item: MatchItem) -> dict:
    """The row's treatment is set through the normal import review; salary posts when the statement is posted."""
    from finsight.imports import service as imports
    from finsight.imports.models import StatementLine

    rec_id = next(e["record_id"] for e in g.evidence if e.get("signal") == "record")
    ln = db.get(StatementLine, line_item.statement_line_id)
    imports.decide(db, ln, "salary", {"record_id": rec_id})
    return {"statement_line_id": str(ln.id), "note": "Row set to link with the payslip; posts with the statement."}


# ================================================================== unmatched money review (FR-MATCH-11)
def unmatched(db: Session) -> dict:
    from finsight.imports.models import Statement, StatementLine
    from finsight.reports import service as reports

    skip = _reversed(db) | _confirmed_event_ids(db)
    unresolved = []
    for f in db.scalars(select(Fund).where(Fund.kind == "unresolved", Fund.status == "open")):
        cash = ledger.fund_cash(db, f.id)
        if cash > ZERO:
            unresolved.append({"fund_id": str(f.id), "label": f.label, "remaining": cash})
    uncategorised = []
    for ev in _live(db, ("spend",), skip):
        if (ev.payload or {}).get("category_code") == "5599" or not (ev.payload or {}).get("category_code"):
            uncategorised.append(
                {
                    "event_id": str(ev.id),
                    "date": ev.effective_date.isoformat(),
                    "description": ev.description,
                    "amount": ev.gross_amount,
                }
            )
    staged = [
        {
            "statement_line_id": str(ln.id),
            "statement_id": str(st.id),
            "date": ln.txn_date.isoformat(),
            "description": ln.description,
            "amount": ln.amount,
            "why": (ln.proposal or {}).get("why"),
        }
        for ln, st in db.execute(
            select(StatementLine, Statement)
            .join(Statement, Statement.id == StatementLine.statement_id)
            .where(Statement.status == "staged", StatementLine.state == "staged", StatementLine.decision.is_(None))
            .order_by(StatementLine.txn_date)
        )
        if (ln.proposal or {}).get("needs_decision")
    ][:100]
    return {
        "suggestions": list_groups(db, "suggested"),
        "unresolved_money": unresolved,
        "owed_to_me": reports.people_owing(db),
        "uncategorised_spending": uncategorised[:100],
        "statement_rows_needing_decision": staged,
    }


# ================================================================== payday detection (FR-PER-03)
def payday_suggestion(db: Session) -> dict:
    """Detect → suggest only. Never applied automatically and never invented from fewer than three paydays."""
    from finsight.income.models import IncomeSource

    src = db.scalar(
        select(IncomeSource).where(IncomeSource.kind == "salary", IncomeSource.archived.is_(False)).limit(1)
    )
    if src is not None and src.payday_rule:
        return {"suggestion": None, "reason": "Your payday is already set.", "payday_day": src.payday_rule.get("day")}
    skip = _reversed(db)
    days = [ev.effective_date for ev in _live(db, ("salary",), skip)]
    months = {(d.year, d.month) for d in days}
    if len(months) < 3:
        return {
            "suggestion": None,
            "reason": f"Need salary deposits in at least 3 different months (found {len(months)}).",
            "payday_day": None,
        }
    dom = [d.day for d in days]
    month_end = [d.day >= 28 for d in days]
    if all(month_end):
        day, spread = 31, 0
    else:
        day = int(statistics.median(dom))
        spread = max(abs(x - day) for x in dom)
    if spread > 3:
        return {
            "suggestion": None,
            "reason": "Salary arrives on different days each month; set your payday yourself.",
            "payday_day": None,
        }
    return {
        "suggestion": {"payday_day": day, "income_source_id": str(src.id) if src else None},
        "reason": f"Salary arrived on about day {day if day != 31 else 'month-end'} in {len(months)} months.",
        "payday_day": None,
        "applies_via": "PATCH /income-sources/{id} with payday_day (you confirm).",
    }
