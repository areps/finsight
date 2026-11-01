"""Data completeness and freshness per account (FR-DATA-01..04, FR-ONB-05).

Nothing here is shown as verified unless a posted statement reconciled AND Finsight's balance agreed with its
printed closing balance (FR-DATA-03). Missing months are reported, never filled in."""

from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from finsight.accounts.models import FinancialAccount
from finsight.imports.models import Document, Statement
from finsight.ledger.models import Journal, Posting

STATEMENT_KINDS = ("bank", "ewallet", "credit_card")
STALE_AFTER_DAYS = 35  # a monthly statement normally arrives within ~5 weeks of the last period end


def account_status(db: Session, fa: FinancialAccount, today: date) -> dict:
    posted = list(
        db.scalars(
            select(Statement)
            .where(
                Statement.financial_account_id == fa.id, Statement.status == "posted", Statement.period_end.is_not(None)
            )
            .order_by(Statement.period_start, Statement.period_end)
        )
    )
    pending = (
        db.scalar(
            select(func.count())
            .select_from(Statement)
            .where(Statement.financial_account_id == fa.id, Statement.status == "staged")
        )
        or 0
    )
    waiting_docs = (
        db.scalar(
            select(func.count())
            .select_from(Document)
            .where(
                Document.financial_account_id == fa.id,
                Document.status.in_(("uploaded", "extracting", "drift", "needs_manual", "awaiting_ai_consent")),
            )
        )
        or 0
    )
    gaps = []
    for prev, nxt in zip(posted, posted[1:], strict=False):
        if nxt.period_start and prev.period_end and nxt.period_start > prev.period_end + timedelta(days=1):
            gaps.append(
                {
                    "from": (prev.period_end + timedelta(days=1)).isoformat(),
                    "to": (nxt.period_start - timedelta(days=1)).isoformat(),
                }
            )
    last = posted[-1] if posted else None
    verified_as_of = None
    for st in reversed(posted):
        if st.reconciliation_status == "reconciled" and (st.ledger_check or {}).get("status") == "agrees":
            verified_as_of = st.period_end
            break
    unverified_after = None
    if verified_as_of:
        n = (
            db.scalar(
                select(func.count())
                .select_from(Posting)
                .join(Journal)
                .where(Posting.ledger_account_id == fa.ledger_account_id, Journal.effective_date > verified_as_of)
            )
            or 0
        )
        unverified_after = n
    if last is None:
        freshness, level = "No statement imported yet", "missing"
    else:
        age = (today - last.period_end).days
        level = "stale" if age > STALE_AFTER_DAYS else "current"
        freshness = f"Statements up to {last.period_end:%-d %b %Y}" + (f" — {age} days ago" if level == "stale" else "")
    issues = []
    if last is None:
        issues.append("Import a statement so Finsight can confirm this balance.")
    elif level == "stale":
        issues.append(f"No statement since {last.period_end:%-d %b %Y}.")
    if gaps:
        issues.append(f"{len(gaps)} missing statement period(s).")
    if last is not None and last.reconciliation_status == "exception_approved":
        issues.append("Latest statement was posted as an exception (not reconciled).")
    if pending or waiting_docs:
        issues.append(f"{pending + waiting_docs} document(s) waiting for your review.")
    return {
        "account_id": str(fa.id),
        "nickname": fa.nickname,
        "kind": fa.kind,
        "freshness": freshness,
        "level": level,  # current | stale | missing
        "latest_statement": None
        if last is None
        else {
            "id": str(last.id),
            "period_start": last.period_start.isoformat() if last.period_start else None,
            "period_end": last.period_end.isoformat(),
            "reconciliation_status": last.reconciliation_status,
            "ledger_check": (last.ledger_check or {}).get("status"),
        },
        "missing_periods": gaps,
        "verified_as_of": verified_as_of.isoformat() if verified_as_of else None,
        "entries_after_verification": unverified_after,
        "pending_review": pending + waiting_docs,
        "issues": issues,
        "fix": "/imports",
    }


def overview(db: Session, today: date) -> dict:
    accts = list(
        db.scalars(
            select(FinancialAccount)
            .where(FinancialAccount.archived.is_(False), FinancialAccount.kind.in_(STATEMENT_KINDS))
            .order_by(FinancialAccount.kind, FinancialAccount.nickname)
        )
    )
    rows = [account_status(db, fa, today) for fa in accts]
    return {
        "accounts": rows,
        "verified": sum(1 for r in rows if r["verified_as_of"]),
        "with_issues": sum(1 for r in rows if r["issues"]),
    }
