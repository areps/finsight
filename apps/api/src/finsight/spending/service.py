"""Spending categorisation, explanation and the monthly spending views (FR-TXN-04/05, FR-SPEND-01..10, FR-SAV-02).

Read-only over the ledger: categories come from postings, gross merchant spending from events + portions (INV-11).
Nothing here posts a journal; recategorising goes through `transactions.service.recategorise`."""

import calendar
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from finsight.accounts.models import Counterparty, FinancialAccount
from finsight.core.errors import Unprocessable
from finsight.core.money import ZERO
from finsight.ledger.chart import CHART, SPENDING_CATEGORIES
from finsight.ledger.models import Journal, LedgerAccount, Posting
from finsight.spending import merchants
from finsight.spending.models import MerchantRule
from finsight.transactions.models import EventJournalLink, EventPortion, TransactionEvent

PURCHASE_EVENTS = ("spend", "shared_purchase", "fund_spend")
MOVED_EVENTS = ("transfer", "ewallet_reload", "fund_movement")
CAT_NAMES = {c: name for c, name, _, _, leaf, _, grp in CHART if leaf and grp == "spending"}

# Default grouping (FR-SPEND-03). "Expensive ≠ unnecessary": this is a starting point the owner overrides per
# transaction with a tag (essential / discretionary / exceptional); uncategorised spending stays "unclassified".
ESSENTIAL = {"5130", "5310", "5320", "5330", "5340", "5350", "5450", "5460", "5470", "5480", "5520"}
UNCLASSIFIED = {"5599"}
TAGS = ("essential", "discretionary", "exceptional")


def nature_of(code: str, tag: str | None = None) -> str:
    if tag in TAGS:
        return tag
    if code in UNCLASSIFIED:
        return "unclassified"
    return "essential" if code in ESSENTIAL else "discretionary"


# ================================================================== merchant rules (FR-TXN-04)
def _check_category(code: str) -> str:
    if code not in SPENDING_CATEGORIES:
        raise Unprocessable("category_invalid", "Choose a spending category.")
    return code


def remember(db: Session, text: str, category_code: str) -> MerchantRule:
    """The owner confirmed this merchant is this category: remember it (replaces an earlier rule)."""
    _check_category(category_code)
    key = merchants.merchant_key(text)
    if key == "unknown":
        raise Unprocessable("merchant_unrecognised", "Couldn't tell which merchant this is.")
    rule = db.scalar(select(MerchantRule).where(MerchantRule.merchant_key == key))
    if rule is None:
        rule = MerchantRule(merchant_key=key, display_name=merchants.display_name(text), category_code=category_code)
        db.add(rule)
    else:
        if rule.category_code == category_code:
            rule.confirmations += 1
        else:
            rule.category_code, rule.confirmations = category_code, 1
        rule.updated_at = func.now()
    db.flush()
    return rule


def forget(db: Session, rule_id) -> None:
    rule = db.get(MerchantRule, rule_id)
    if rule is not None:
        db.delete(rule)
        db.flush()


def rules(db: Session) -> list[dict]:
    return [
        {
            "id": str(r.id),
            "merchant_key": r.merchant_key,
            "display_name": r.display_name,
            "category_code": r.category_code,
            "category": CAT_NAMES.get(r.category_code),
            "confirmations": r.confirmations,
        }
        for r in db.scalars(select(MerchantRule).order_by(MerchantRule.display_name))
    ]


def classify(db: Session, description: str, merchant: str | None = None) -> dict:
    """Category proposal for a spending row (FR-TXN-04/05). Only the owner's confirmed rules are applied;
    a built-in hint is shown as a suggestion, never applied."""
    key = merchants.merchant_key(merchant or description)
    if key == "unknown" and merchant:
        key = merchants.merchant_key(description)
    rule = db.scalar(select(MerchantRule).where(MerchantRule.merchant_key == key))
    if rule:
        return {
            "merchant_key": key,
            "category_code": rule.category_code,
            "source": "your_merchant_rule",
            "why": f"You confirmed {rule.display_name} as {CAT_NAMES.get(rule.category_code, rule.category_code)}"
            f" ({rule.confirmations} time{'s' if rule.confirmations != 1 else ''}).",
        }
    hint = merchants.category_hint(merchant or description) or merchants.category_hint(description)
    return {
        "merchant_key": key,
        "category_code": None,
        "suggested_category_code": hint,
        "source": "none",
        "why": (
            f"No rule for this merchant yet. It looks like {CAT_NAMES[hint]} — confirm to remember it."
            if hint
            else "No rule for this merchant yet."
        ),
    }


def learn_from_event(db: Session, ev: TransactionEvent, category_code: str) -> MerchantRule | None:
    """Remember the owner's choice for the merchant of a posted spend (called when they confirm a category)."""
    name = None
    if ev.merchant_counterparty_id:
        cp = db.get(Counterparty, ev.merchant_counterparty_id)
        name = cp.name if cp else None
    try:
        return remember(db, name or ev.description, category_code)
    except Unprocessable:
        return None


# ================================================================== explanation (FR-TXN-05)
def explain(db: Session, ev: TransactionEvent) -> dict:
    from finsight.relationships import service as rel

    reasons: list[str] = []
    k = ev.kind
    acct = db.get(FinancialAccount, ev.payment_account_id) if ev.payment_account_id else None
    where = acct.nickname if acct else "your account"
    cat = (ev.payload or {}).get("category_code")
    if k in ("spend", "shared_purchase", "fund_spend"):
        reasons.append(f"Spending: money left {where} to pay a merchant, so it is counted as spending once.")
        if cat:
            c = classify(db, ev.description)
            how = c["why"] if c["source"] == "your_merchant_rule" else "You chose this category."
            reasons.append(f"Category {CAT_NAMES.get(cat, cat)}. {how}")
        if k == "shared_purchase":
            reasons.append("Part of the total is other people's share; only your share is your spending.")
        if acct and acct.kind == "credit_card":
            reasons.append("Paid by card: the cost is recorded now; cash only leaves when you pay the card bill.")
    elif k == "ewallet_reload":
        reasons.append("Not spending: topping up an eWallet moves your money between your own accounts.")
    elif k == "card_repayment":
        reasons.append("Not spending: paying a card bill settles what you already spent on the card.")
    elif k == "transfer":
        reasons.append("Not spending: a transfer between your own accounts.")
    elif k == "reimbursement_received":
        reasons.append("Not income: someone paid you back for a share you had covered.")
    elif k == "refund":
        reasons.append("A refund reduces your spending in its category; it is not income.")
    elif k in ("charge", "charge_reversal"):
        reasons.append("A bank or card charge: a financing cost, kept apart from everyday spending.")
    elif k in ("salary", "payslip"):
        reasons.append("Salary is counted once, from the payslip and the matching bank deposit together.")
    elif k == "money_received_unknown":
        reasons.append("Money received from an unknown source stays unresolved — not income — until you decide.")
    else:
        reasons.append(f"Recorded as “{k.replace('_', ' ')}”.")
    for g in rel.groups_for_event(db, ev.id):
        if g.status == "confirmed":
            reasons.append(f"Confirmed link: {g.reason}")
    return {"event_id": str(ev.id), "kind": k, "reasons": reasons}


# ================================================================== monthly spending (FR-SPEND-07/09/10)
def _reversed_events(db: Session) -> set:
    return {e for (e,) in db.execute(select(EventJournalLink.event_id).where(EventJournalLink.role == "reversal"))}


def month_bounds(month: str) -> tuple[date, date]:
    try:
        y, m = (int(x) for x in month.split("-"))
        return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])
    except ValueError, TypeError:
        raise Unprocessable("month_invalid", "Use YYYY-MM.") from None


def previous_month(month: str) -> str:
    y, m = (int(x) for x in month.split("-"))
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


def _postings_by_category(db: Session, start: date, end: date) -> dict[tuple[str, str | None], Decimal]:
    rows = db.execute(
        select(LedgerAccount.code, Posting.category_tag, func.sum(Posting.amount))
        .join(Posting, Posting.ledger_account_id == LedgerAccount.id)
        .join(Journal, Journal.id == Posting.journal_id)
        .where(LedgerAccount.report_group == "spending", Journal.effective_date.between(start, end))
        .group_by(LedgerAccount.code, Posting.category_tag)
    )
    return {(c, t): Decimal(v) for c, t, v in rows if Decimal(v) != ZERO}


def _events_view(db: Session, start: date, end: date) -> dict:
    from finsight.relationships import service as rel

    skip = _reversed_events(db) | rel.excluded_event_ids(db)
    names: dict = {}

    def merchant_of(ev: TransactionEvent) -> str:
        if ev.merchant_counterparty_id:
            if ev.merchant_counterparty_id not in names:
                names[ev.merchant_counterparty_id] = db.get(Counterparty, ev.merchant_counterparty_id).name
            return names[ev.merchant_counterparty_id]
        return merchants.display_name(ev.description)

    kinds = {a.id: a.kind for a in db.scalars(select(FinancialAccount))}
    gross = others = on_behalf = pending = refunds = personal_pre = card_gross = ZERO
    reimbursable = ZERO
    by_merchant: dict[str, dict] = {}
    by_instrument: dict[str, Decimal] = {}
    for ev in db.scalars(
        select(TransactionEvent).where(
            TransactionEvent.kind.in_((*PURCHASE_EVENTS, "refund")),
            TransactionEvent.effective_date.between(start, end),
        )
    ):
        if ev.id in skip:
            continue
        m = by_merchant.setdefault(merchant_of(ev), {"gross": ZERO, "personal": ZERO})
        if ev.kind == "refund":
            refunds += ev.gross_amount
            m["personal"] -= ev.gross_amount
            continue
        gross += ev.gross_amount
        m["gross"] += ev.gross_amount
        pk = kinds.get(ev.payment_account_id)
        if pk in ("credit_card", "bnpl"):
            card_gross += ev.gross_amount
        if ev.payment_account_id:
            nick = db.get(FinancialAccount, ev.payment_account_id).nickname
            by_instrument[nick] = by_instrument.get(nick, ZERO) + ev.gross_amount
        portions = list(db.scalars(select(EventPortion).where(EventPortion.event_id == ev.id)))
        if not portions:
            pending += ev.gross_amount  # unresolved-fund spending: nature decided at classification
            continue
        for p in portions:
            if p.portion == "reimbursable":
                reimbursable += p.amount
                others += p.amount
            elif p.portion == "on_behalf":
                on_behalf += p.amount
            else:  # personal, gift_funded: my spending
                personal_pre += p.amount
                m["personal"] += p.amount
    return {
        "gross": gross,
        "reimbursable": reimbursable,
        "on_behalf": on_behalf,
        "pending": pending,
        "personal_before_refunds": personal_pre,
        "refunds": refunds,
        "card_gross": card_gross,
        "by_merchant": by_merchant,
        "by_instrument": by_instrument,
    }


def _moved_not_spent(db: Session, start: date, end: date) -> dict:
    skip = _reversed_events(db)
    items = []
    total = ZERO
    for ev in db.scalars(
        select(TransactionEvent)
        .where(TransactionEvent.kind.in_(MOVED_EVENTS), TransactionEvent.effective_date.between(start, end))
        .order_by(TransactionEvent.effective_date)
    ):
        if ev.id in skip:
            continue
        total += ev.gross_amount
        items.append(
            {
                "event_id": str(ev.id),
                "date": ev.effective_date.isoformat(),
                "kind": ev.kind,
                "description": ev.description,
                "amount": ev.gross_amount,
            }
        )
    return {
        "total": total,
        "items": items[:50],
        "note": "Moved between your own accounts or set aside. Never counted as spending (FR-SAV-02).",
    }


def month_view(db: Session, month: str, *, today: date | None = None) -> dict:
    start, end = month_bounds(month)
    partial = today is not None and start <= today < end
    if partial:
        end = today
    ev = _events_view(db, start, end)
    cats = _postings_by_category(db, start, end)
    by_code: dict[str, Decimal] = {}
    by_nature: dict[str, Decimal] = {n: ZERO for n in (*TAGS, "unclassified")}
    for (code, tag), amt in cats.items():
        by_code[code] = by_code.get(code, ZERO) + amt
        by_nature[nature_of(code, tag)] += amt
    net_postings = sum(by_code.values(), ZERO)
    net_events = ev["personal_before_refunds"] - ev["refunds"]
    merchants_list = sorted(
        ({"name": k, "gross": v["gross"], "personal": v["personal"]} for k, v in ev["by_merchant"].items()),
        key=lambda x: (-x["gross"], x["name"]),
    )
    return {
        "month": month,
        "period": {"start": start.isoformat(), "end": end.isoformat(), "partial_month": partial},
        "gross": {
            "total": ev["gross"],
            "card_funded": ev["card_gross"],
            "card_funded_share_pct": (ev["card_gross"] * 100 / ev["gross"]).quantize(Decimal("0.1"))
            if ev["gross"]
            else None,
            "by_instrument": [{"name": k, "amount": v} for k, v in sorted(ev["by_instrument"].items())],
        },
        "bridge": {
            "gross_merchant_spending": ev["gross"],
            "less_other_peoples_share": ev["reimbursable"],
            "less_paid_on_behalf": ev["on_behalf"],
            "less_awaiting_classification": ev["pending"],
            "personal_before_refunds": ev["personal_before_refunds"],
            "less_refunds": ev["refunds"],
            "net_personal": net_events,
        },
        "net_personal": {
            "total": net_postings,
            "by_category": sorted(
                (
                    {"code": c, "name": CAT_NAMES.get(c, c), "amount": v, "nature": nature_of(c)}
                    for c, v in by_code.items()
                    if v != ZERO
                ),
                key=lambda x: (-x["amount"], x["code"]),
            ),
            "by_nature": by_nature,
            "nature_note": "Default grouping; tag a transaction essential / discretionary / exceptional to override. "
            "Expensive does not mean unnecessary.",
        },
        "top_merchants": merchants_list[:10],
        "top_categories": sorted(
            ({"code": c, "name": CAT_NAMES.get(c, c), "amount": v} for c, v in by_code.items() if v > ZERO),
            key=lambda x: -x["amount"],
        )[:5],
        "reimbursements": {
            "reimbursable": ev["reimbursable"],
            "note": "Other people's share of purchases you paid for. Outstanding paybacks are on 'Someone owes me'.",
        },
        "moved_not_spent": _moved_not_spent(db, start, end),
        "checks": {
            "net_personal_from_ledger": net_postings,
            "net_personal_from_events": net_events,
            "difference": net_postings - net_events,
            "note": "Both views should agree; any difference is shown, never plugged.",
        },
    }


def compare(db: Session, month: str, *, today: date | None = None) -> dict:
    """Month-vs-month (FR-SPEND-07). A month still in progress is compared with the same days of the previous
    month, never with a full month (no misleading partial months)."""
    prev = previous_month(month)
    cur = month_view(db, month, today=today)
    ps, pe = month_bounds(prev)
    partial = cur["period"]["partial_month"]
    if partial:
        days = (date.fromisoformat(cur["period"]["end"]) - date.fromisoformat(cur["period"]["start"])).days
        pe = min(pe, ps + timedelta(days=days))
    pv = month_view(db, prev, today=pe if partial else None)
    if partial:
        pv["period"]["partial_month"] = True
    pc = {c["code"]: c["amount"] for c in pv["net_personal"]["by_category"]}
    cc = {c["code"]: c["amount"] for c in cur["net_personal"]["by_category"]}
    rows = []
    for code in sorted(set(pc) | set(cc)):
        a, b = cc.get(code, ZERO), pc.get(code, ZERO)
        rows.append(
            {
                "code": code,
                "name": CAT_NAMES.get(code, code),
                "current": a,
                "previous": b,
                "change": a - b,
                "change_pct": ((a - b) * 100 / b).quantize(Decimal("0.1")) if b else None,
            }
        )
    rows.sort(key=lambda r: -abs(r["change"]))
    elapsed = (date.fromisoformat(cur["period"]["end"]) - date.fromisoformat(cur["period"]["start"])).days + 1
    return {
        "current": cur,
        "previous": pv,
        "categories": rows,
        "total_change": cur["net_personal"]["total"] - pv["net_personal"]["total"],
        "like_for_like_note": (
            f"Month in progress: compared with the same first {elapsed} days of the previous month."
            if partial
            else None
        ),
        "interpretation_note": "This shows what changed, not why. Finsight does not infer causes, motives or feelings "
        "from spending patterns.",
    }
