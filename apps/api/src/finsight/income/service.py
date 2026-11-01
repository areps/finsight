"""Salary and income (AQ-01/02, T11–T13, T18–T20). Salary is counted once (INV-07); breakdowns never move cash."""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.accounts.service import add_reported_figure, get_account, get_or_create_counterparty, latest_reported
from finsight.core import clock
from finsight.core.errors import Conflict, NotFound, Unprocessable
from finsight.core.money import ZERO
from finsight.income.models import IncomeLine, IncomeRecord, IncomeSource, IncomeSourceStatus
from finsight.ledger import service as ledger
from finsight.settings.service import get_setting
from finsight.transactions.models import TransactionEvent
from finsight.transactions.service import link, record_event

EARNING_ACCOUNTS = {
    "basic": "4110",
    "fixed_allowance": "4120",
    "variable_allowance": "4130",
    "overtime": "4140",
    "bonus": "4150",
    "commission": "4160",
    "arrears": "4170",
    "other_earning": "4190",
}
DEDUCTION_ACCOUNTS = {
    "employee_epf": "1410",
    "socso": "5810",
    "skbbk": "5820",
    "eis": "5830",
    "pcb": "5850",
    "zakat": "5870",
    "advance_recovery": "2370",
    "loan_repayment": "9200",  # FR-LOAN-15: payroll-deducted loan repayment → liability, via 9200 until split (INV-12)
    "other_deduction": "5590",
}
EMPLOYER_LINES = {"employer_epf", "employer_socso", "employer_eis", "other_employer"}


def get_source(db: Session, source_id: uuid.UUID) -> IncomeSource:
    s = db.get(IncomeSource, source_id)
    if s is None:
        raise NotFound("income_source_not_found", "That income source doesn't exist.")
    return s


def create_source(
    db: Session,
    *,
    name: str,
    kind: str = "salary",
    employer: str | None = None,
    deposit_account_id: uuid.UUID | None = None,
    payday_rule: dict | None = None,
    worker_status: str = "unknown",
    skbbk_participation: str = "unknown",
    effective_from: date | None = None,
) -> IncomeSource:
    emp = get_or_create_counterparty(db, employer, "employer") if employer else None
    src = IncomeSource(
        name=name,
        kind=kind,
        employer_counterparty_id=emp.id if emp else None,
        deposit_account_id=deposit_account_id,
        payday_rule=payday_rule,
    )
    db.add(src)
    db.flush()
    db.add(
        IncomeSourceStatus(
            income_source_id=src.id,
            effective_from=effective_from or date(2000, 1, 1),
            worker_status=worker_status,
            skbbk_participation=skbbk_participation,
        )
    )
    db.flush()
    return src


def set_status(
    db: Session, source_id: uuid.UUID, effective_from: date, worker_status: str, skbbk_participation: str
) -> IncomeSourceStatus:
    get_source(db, source_id)
    st = db.scalar(
        select(IncomeSourceStatus).where(
            IncomeSourceStatus.income_source_id == source_id, IncomeSourceStatus.effective_from == effective_from
        )
    )
    if st is None:
        st = IncomeSourceStatus(income_source_id=source_id, effective_from=effective_from)
        db.add(st)
    st.worker_status, st.skbbk_participation = worker_status, skbbk_participation
    db.flush()
    return st


def status_on(db: Session, source_id: uuid.UUID, on: date) -> IncomeSourceStatus | None:
    return db.scalar(
        select(IncomeSourceStatus)
        .where(IncomeSourceStatus.income_source_id == source_id, IncomeSourceStatus.effective_from <= on)
        .order_by(IncomeSourceStatus.effective_from.desc())
        .limit(1)
    )


# ------------------------------------------------------------------ breakdown → journal lines
def _breakdown_lines(
    db: Session, bd: dict, cp_id: uuid.UUID | None, debit_net_to: str, net_override: Decimal | None = None
) -> tuple[list[ledger.Line], Decimal, Decimal, list[dict]]:
    earnings = bd.get("earnings") or []
    deductions = bd.get("employee_deductions") or []
    employer = bd.get("employer_contributions") or []
    if not earnings:
        raise Unprocessable("earnings_required", "Add at least one earning (e.g. basic salary).")
    gross = sum((e["amount"] for e in earnings), ZERO)
    total_ded = sum((d["amount"] for d in deductions), ZERO)
    net = gross - total_ded
    if net < ZERO:
        raise Unprocessable("net_negative", "Deductions are more than earnings.")
    stated_net = bd.get("stated_net")
    if stated_net is not None and stated_net != net:
        raise Unprocessable(
            "payslip_does_not_add_up", f"Earnings minus deductions is RM{net}, but the payslip says RM{stated_net}."
        )
    lines: list[ledger.Line] = []
    for e in earnings:
        if e["type"] not in EARNING_ACCOUNTS:
            raise Unprocessable("line_type_invalid", f"Unknown earning type {e['type']}.")
        if e["amount"] > ZERO:
            lines.append(
                ledger.Line(EARNING_ACCOUNTS[e["type"]], -e["amount"], "reclassification", counterparty_id=cp_id)
            )
    for d in deductions:
        if d["type"] not in DEDUCTION_ACCOUNTS:
            raise Unprocessable("line_type_invalid", f"Unknown deduction type {d['type']}.")
        if d["amount"] > ZERO and d["type"] == "loan_repayment":
            loan = get_account(db, d["loan_account_id"]) if d.get("loan_account_id") else None
            if loan is None or loan.kind != "loan":
                raise Unprocessable("loan_required", "Choose the loan this payslip deduction repays.")
            lines.append(ledger.Line("9200", d["amount"], "reclassification", ref_account_id=loan.id))
        elif d["amount"] > ZERO:
            lines.append(
                ledger.Line(DEDUCTION_ACCOUNTS[d["type"]], d["amount"], "reclassification", counterparty_id=cp_id)
            )
    if net > ZERO:
        lines.append(ledger.Line(debit_net_to, net, "reclassification"))
    tracking = bool(get_setting(db, "epf_tracking_enabled"))
    for c in employer:
        if c["type"] not in EMPLOYER_LINES:
            raise Unprocessable("line_type_invalid", f"Unknown employer contribution {c['type']}.")
        if c["type"] == "employer_epf" and tracking and c["amount"] > ZERO:  # BR-EPF-06, non-cash
            lines += [
                ledger.Line("1410", c["amount"], "reclassification"),
                ledger.Line("4700", -c["amount"], "reclassification"),
            ]
    rows = (
        [{"type": e["type"], "side": "earning", "amount": e["amount"]} for e in earnings]
        + [{"type": d["type"], "side": "employee_deduction", "amount": d["amount"]} for d in deductions]
        + [{"type": c["type"], "side": "employer_contribution", "amount": c["amount"]} for c in employer]
    )
    return lines, gross, net, rows


def _save_lines(db: Session, rec: IncomeRecord, rows: list[dict]) -> None:
    for r in rows:
        db.add(
            IncomeLine(
                income_record_id=rec.id, revision=rec.revision, line_type=r["type"], side=r["side"], amount=r["amount"]
            )
        )


# ------------------------------------------------------------------ create a record
def create_record(
    db: Session,
    *,
    source_id: uuid.UUID,
    period_start: date,
    period_end: date,
    deposit: dict | None = None,
    breakdown: dict | None = None,
) -> IncomeRecord:
    src = get_source(db, source_id)
    if db.scalar(
        select(IncomeRecord.id).where(
            IncomeRecord.income_source_id == src.id,
            IncomeRecord.pay_period_start == period_start,
            IncomeRecord.pay_period_end == period_end,
        )
    ):
        raise Conflict(
            "period_duplicate",
            f"{src.name} already has a record for this pay period. Open it to add or change the breakdown.",
        )
    if not deposit and not breakdown:
        raise Unprocessable("deposit_or_breakdown_required", "Enter the amount you received, the payslip, or both.")
    rec = IncomeRecord(
        income_source_id=src.id,
        pay_period_start=period_start,
        pay_period_end=period_end,
        status="net_only",
        net_amount=ZERO,
    )
    db.add(rec)
    db.flush()
    if deposit:
        _post_deposit(db, rec, src, deposit, provisional=True)
    if breakdown:
        _post_breakdown(db, rec, src, breakdown)
    db.flush()
    return rec


def _post_deposit(db: Session, rec: IncomeRecord, src: IncomeSource, deposit: dict, provisional: bool) -> None:
    fa = get_account(db, deposit["account_id"])
    if not fa.is_liquid:
        raise Unprocessable("account_invalid", "Salary arrives in a bank, cash or eWallet account.")
    amount = deposit["amount"]
    if amount <= ZERO:
        raise Unprocessable("amount_invalid", "Amount received must be more than RM0.00.")
    credit = "4199" if provisional else "1320"
    lines = [
        ledger.Line(fa.ledger_account_id, amount, "cash_movement", counterparty_id=src.employer_counterparty_id),
        ledger.Line(credit, -amount, "accrual", counterparty_id=src.employer_counterparty_id),
    ]
    ev, _ = record_event(
        db,
        kind="salary",
        on=deposit["date"],
        description=f"{src.name} — salary received",
        gross=amount,
        lines=lines,
        payment_account_id=fa.id,
        journal_kind="salary_net" if provisional else "salary_deposit",
        payload={"income_record_id": str(rec.id)},
    )
    rec.deposit_event_id = ev.id
    rec.deposit_amount = amount
    if provisional:
        rec.net_amount = amount


def _post_breakdown(db: Session, rec: IncomeRecord, src: IncomeSource, bd: dict) -> None:
    has_deposit = rec.deposit_event_id is not None
    # provisional deposit (credited 4199) → breakdown clears 4199 (T12); otherwise net goes to salary due 1320 (T13)
    provisional_deposit = False
    deposit_journal = None
    if has_deposit:
        from finsight.transactions.service import primary_journal

        deposit_journal = primary_journal(db, rec.deposit_event_id)
        provisional_deposit = deposit_journal.kind == "salary_net"
    # Effective date: an explicit date wins; a reclassification of a provisional deposit shares the deposit's date
    # (salary lands in one period, EPF/PCB visible at once); a payslip on its own is never dated in the future.
    on = bd.get("date") or (
        deposit_journal.effective_date if provisional_deposit else min(rec.pay_period_end, clock.today())
    )
    debit_net_to = "4199" if provisional_deposit else "1320"
    lines, gross, net, rows = _breakdown_lines(db, bd, src.employer_counterparty_id, debit_net_to)
    kind = "salary_breakdown"
    if rec.current_breakdown_journal_id:
        kind = "salary_breakdown_revision"
    elif not has_deposit:
        kind = "salary_payslip"
    group = uuid.uuid7()
    if rec.current_breakdown_journal_id:  # T19 revision (non-cash)
        rv = ledger.reverse_journal(
            db, rec.current_breakdown_journal_id, "payslip revised", on, correction_group_id=group
        )
        if provisional_deposit:
            link(db, rec.deposit_event_id, rv.id, "correction")
    j = ledger.post_journal(
        db, ledger.JournalDraft(on, kind, lines, memo=f"{src.name} payslip", correction_group_id=group)
    )
    payslip_ev = _payslip_event(db, rec)
    if payslip_ev is not None:  # payslip came first: revisions stay on the payslip's own event
        if kind == "salary_breakdown_revision":
            link(db, payslip_ev.id, rv.id, "correction")
        link(db, payslip_ev.id, j.id, "breakdown")
    elif provisional_deposit:  # T12: the breakdown reclassifies the provisional deposit
        link(db, rec.deposit_event_id, j.id, "breakdown")
    else:
        ev = TransactionEvent(
            kind="payslip",
            effective_date=on,
            description=f"{src.name} — payslip",
            gross_amount=gross,
            payload={"income_record_id": str(rec.id)},
        )
        db.add(ev)
        db.flush()
        link(db, ev.id, j.id, "primary")
    rec.revision += 1
    rec.current_breakdown_journal_id = j.id
    rec.gross_amount = gross
    rec.net_amount = net
    rec.status = "breakdown"
    _save_lines(db, rec, rows)


def _payslip_event(db: Session, rec: IncomeRecord) -> TransactionEvent | None:
    return db.scalar(
        select(TransactionEvent).where(
            TransactionEvent.kind == "payslip", TransactionEvent.payload["income_record_id"].astext == str(rec.id)
        )
    )


def _record_for(db: Session, ev: TransactionEvent) -> IncomeRecord | None:
    rid = (ev.payload or {}).get("income_record_id")
    return db.get(IncomeRecord, uuid.UUID(rid)) if rid else None


def before_reversal(db: Session, ev: TransactionEvent) -> tuple[str, ...] | None:
    """Which of a salary/payslip event's journals a reversal covers; refuses reversals that would leave the
    pay record inconsistent."""
    from finsight.transactions.service import is_event_reversed, primary_journal

    rec = _record_for(db, ev)
    if rec is None:
        return None
    if ev.kind == "payslip" and rec.deposit_event_id and not is_event_reversed(db, rec.deposit_event_id):
        raise Conflict("deposit_linked", "A bank deposit is linked to this payslip. Reverse the deposit first.")
    if ev.kind == "salary" and primary_journal(db, ev.id).kind == "salary_deposit":
        return ("primary",)  # payslip came first: undo only the deposit, keep the payslip
    return None  # provisional deposit: undo the deposit and every breakdown that reclassified it


def after_reversal(db: Session, ev: TransactionEvent) -> None:
    """Keep the pay record in step: a reversed deposit is unlinked; a fully reversed record is removed so the
    period can be entered again (the journals and event keep the history)."""
    from finsight.transactions.service import is_event_reversed

    rec = _record_for(db, ev)
    if rec is None:
        return
    if rec.deposit_event_id == ev.id:
        rec.deposit_event_id = None
        rec.deposit_amount = None
    payslip_ev = _payslip_event(db, rec)
    payslip_live = payslip_ev is not None and not is_event_reversed(db, payslip_ev.id)
    if rec.deposit_event_id is None and not payslip_live:
        for line in db.scalars(select(IncomeLine).where(IncomeLine.income_record_id == rec.id)):
            db.delete(line)
        db.delete(rec)
    db.flush()


def add_breakdown(db: Session, record_id: uuid.UUID, bd: dict) -> IncomeRecord:
    rec = db.get(IncomeRecord, record_id)
    if rec is None:
        raise NotFound("income_record_not_found", "That income record doesn't exist.")
    _post_breakdown(db, rec, get_source(db, rec.income_source_id), bd)
    return rec


def link_deposit(db: Session, record_id: uuid.UUID, deposit: dict) -> IncomeRecord:
    """Payslip came first (T13): the deposit clears 'salary due'."""
    rec = db.get(IncomeRecord, record_id)
    if rec is None:
        raise NotFound("income_record_not_found", "That income record doesn't exist.")
    if rec.deposit_event_id:
        raise Conflict("deposit_already_linked", "This pay period already has a deposit.")
    _post_deposit(db, rec, get_source(db, rec.income_source_id), deposit, provisional=False)
    return rec


def confirm_zakat_rebate(db: Session, record_id: uuid.UUID, eligible: bool) -> IncomeRecord:
    """FR-INC-08: the owner confirms whether payroll zakat counts for the tax rebate (BR-TAX-06). Never inferred."""
    rec = db.get(IncomeRecord, record_id)
    if rec is None:
        raise NotFound("income_record_not_found", "That income record doesn't exist.")
    lines = db.scalars(
        select(IncomeLine).where(
            IncomeLine.income_record_id == rec.id, IncomeLine.line_type == "zakat", IncomeLine.revision == rec.revision
        )
    ).all()
    if not lines:
        raise Unprocessable("no_zakat", "This pay record has no zakat deduction.")
    for ln in lines:
        ln.rebate_eligible = eligible
    db.flush()
    return rec


def record_view(db: Session, rec: IncomeRecord) -> dict:
    lines = db.scalars(
        select(IncomeLine).where(IncomeLine.income_record_id == rec.id, IncomeLine.revision == rec.revision)
    )
    ded = [line for line in lines]
    unexplained = None
    if rec.deposit_amount is not None and rec.status != "net_only":
        unexplained = rec.deposit_amount - rec.net_amount
    return {
        "id": str(rec.id),
        "income_source_id": str(rec.income_source_id),
        "pay_period_start": rec.pay_period_start.isoformat(),
        "pay_period_end": rec.pay_period_end.isoformat(),
        "status": rec.status,
        "net_amount": rec.net_amount,
        "gross_amount": rec.gross_amount,
        "deposit_amount": rec.deposit_amount,
        "revision": rec.revision,
        "unexplained_difference": unexplained,
        "lines": [
            {
                "type": x.line_type,
                "side": x.side,
                "amount": x.amount,
                **({"rebate_eligible": x.rebate_eligible} if x.line_type == "zakat" else {}),
            }
            for x in ded
        ],
    }


# ------------------------------------------------------------------ EPF reconciliation (T20)
EPF_EXPLANATIONS = {
    "employer_contributions": ("1410", "4700"),
    "dividend": ("1410", "4330"),
    "pre_finsight_opening": ("1410", "3100"),
    "transfer_in": ("1410", "3100"),
    "other_adjustment": ("1410", "3200"),
}


def epf_status(db: Session) -> dict:
    epf = ledger.account_by_code(db, "1410")
    bal = ledger.balance(db, epf.id)
    off = latest_reported(db, None, "official_balance", subject="epf")
    gap = (off.amount - ledger.balance(db, epf.id, off.as_of)) if off else None
    return {
        "ledger_balance": bal,
        "tracking_enabled": bool(get_setting(db, "epf_tracking_enabled")),
        "last_official": {"amount": off.amount, "as_of": off.as_of.isoformat()} if off else None,
        "unreconciled_difference": gap,
        "verified": gap == ZERO if gap is not None else False,
        "verified_as_of": off.as_of.isoformat() if off and gap == ZERO else None,
    }


def epf_reconcile(db: Session, *, official_balance: Decimal, as_of: date, explained: list[dict]) -> dict:
    """Compare, never add. Only evidenced/confirmed items are posted; the rest stays a memo difference."""
    epf = ledger.account_by_code(db, "1410")
    add_reported_figure(
        db, kind="official_balance", amount=official_balance, as_of=as_of, account_id=None, subject="epf"
    )
    for item in explained:
        ev_ok = item.get("evidence") and (
            item["evidence"].get("user_confirmed") is True
            or item["evidence"].get("statement_reference")
            or item["evidence"].get("document_id")
        )
        if not ev_ok:
            raise Unprocessable(
                "evidence_required", f"'{item['kind']}' needs a statement reference or your confirmation."
            )
        amt = item["amount"]
        kind = item["kind"]
        if kind in ("withdrawal", "transfer_out"):
            if kind == "withdrawal":
                to = get_account(db, item["to_account_id"])
                lines = [ledger.Line(to.ledger_account_id, amt, "cash_movement"), ledger.Line(epf.id, -amt, "accrual")]
                jkind = "epf_withdrawal"
            else:
                lines = [ledger.Line("3100", amt, "reclassification"), ledger.Line(epf.id, -amt, "reclassification")]
                jkind = "epf_reconciliation"
        elif kind in EPF_EXPLANATIONS:
            dr, cr = EPF_EXPLANATIONS[kind]
            lines = [ledger.Line(dr, amt, "reclassification"), ledger.Line(cr, -amt, "reclassification")]
            jkind = "epf_reconciliation"
        else:
            raise Unprocessable("explanation_invalid", f"Unknown explanation {kind}.")
        record_event(
            db,
            kind="epf_reconciliation",
            on=item.get("date") or as_of,
            description=f"EPF: {kind.replace('_', ' ')}",
            gross=amt,
            lines=lines,
            journal_kind=jkind,
            payload={"evidence": item["evidence"], "reason": item.get("reason")},
        )
    return epf_status(db)
