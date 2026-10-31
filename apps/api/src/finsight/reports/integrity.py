"""`finsight check`: read-only invariant audit on the live database."""

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from finsight.ledger import service as ledger
from finsight.ledger.models import Fund, Journal, Posting


def run_checks(db: Session) -> list[str]:
    problems: list[str] = []
    for jid, s, n in db.execute(
        select(Posting.journal_id, func.sum(Posting.amount), func.count()).group_by(Posting.journal_id)
    ):
        if s != 0 or n < 2:
            problems.append(f"INV-01 journal {jid} sums to {s} with {n} lines")
    orphan = db.scalar(
        select(func.count())
        .select_from(Journal)
        .where(~select(Posting.id).where(Posting.journal_id == Journal.id).exists())
    )
    if orphan:
        problems.append(f"INV-01 {orphan} journals have no lines")
    for f in db.scalars(select(Fund)):
        cash = ledger.fund_cash(db, f.id)
        if cash < 0:
            problems.append(f"F2 fund {f.label} overdrawn ({cash})")
        if f.offset_account_id and cash != -ledger.fund_offset(db, f):
            problems.append(f"F3 fund {f.label} cash {cash} != offset {-ledger.fund_offset(db, f)}")
    trig = {r[0] for r in db.execute(text("select tgname from pg_trigger where not tgisinternal"))}
    for t in (
        "posting_journal_rules",
        "posting_rules",
        "journal_immutable",
        "posting_immutable",
        "posting_evidence_immutable",
    ):
        if t not in trig:
            problems.append(f"INV-08 trigger {t} missing")
    return problems
