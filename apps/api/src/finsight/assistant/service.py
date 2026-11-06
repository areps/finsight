"""CR-009 assistant (Phase 4.5 design note). Claude drafts; the owner confirms; domain services act.

- Claude can only create `chat_proposal` drafts through tools. Nothing it returns writes financial data.
- Confirm re-validates the draft against the schema version and the *current* database (accounts still exist and
  are open, dependencies confirmed, no duplicate), then calls the same domain service the manual form uses, with
  journals tagged `source='assistant'`. One row lock per proposal makes confirm idempotent under retries and
  concurrent clicks; `chat_confirmation` (immutable, unique per proposal) is the audit evidence.
- The preview runs the real service inside a SAVEPOINT that is always rolled back, so what you see is what
  Confirm does — computed by the deterministic engine, never by Claude.
- Only the minimum context goes to Claude: account nicknames / kinds / last 4 digits / ids, category names, today.
  No balances, statements, payslips or history. Secrets typed into the chat are removed before storing or sending."""

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.accounts.models import Counterparty, FinancialAccount
from finsight.assistant import provider as providers
from finsight.assistant import schemas
from finsight.assistant.models import ChatConfirmation, ChatMessage, ChatProposal, ChatSession
from finsight.assistant.secrets import scrub
from finsight.core.clock import today
from finsight.core.errors import AppError, Conflict, NotFound, Unprocessable
from finsight.ledger import service as ledger
from finsight.ledger.models import LedgerAccount, Posting
from finsight.transactions.models import EventJournalLink, TransactionEvent

HISTORY_TURNS = 20
DUPLICATE_WINDOW_DAYS = 3
ZERO = Decimal("0.00")

SYSTEM = """You help the owner of Finsight, a personal finance app for Malaysia, set up accounts and record
manual transactions by drafting proposals with the tools. Rules — follow all of them:
- You only DRAFT. The owner confirms each draft; you never save, post or calculate balances.
- Never invent: no opening balance, date, amount, interest/profit rate, loan split, card limit or statutory figure
  the owner did not state. Leave a field out if unknown; the owner fills it in.
- Use exact amounts in MYR with at most 2 decimals, and ISO dates (resolve "yesterday" etc. against TODAY).
- Pick the economic action carefully: a card or bank paying an eWallet top-up is "ewallet_reload" (not spending);
  paying a card bill is "card_repayment"; between the owner's own accounts is "transfer"; paying a loan is
  "loan_repayment"; a bill split with others is "shared_purchase"; someone paying the owner back is
  "reimbursement_received" (never income); money from an unknown or unclear source is "money_from_unknown".
  If the action is unclear, ASK instead of drafting.
- Refer to existing accounts by their id from ACCOUNTS; to an account you are drafting in this conversation, by its
  ref (e.g. "a1"). If the owner mentions an account that doesn't exist, draft it too.
- Only the last 4 digits of any account or card number. Never repeat passwords, PINs or keys.
- You do not answer questions about balances, spending or advice (not available yet); say so briefly.
- Keep replies short and plain."""


def _now() -> datetime:
    return datetime.now(UTC)


def _audit(db: Session, kind: str, **detail) -> None:
    from finsight.imports.service import audit

    audit(db, kind, **detail)


# ================================================================== sessions & messages
def new_session(db: Session, mode: str = "setup") -> ChatSession:
    if mode not in ("setup", "ask"):
        raise Unprocessable("mode_invalid", "A conversation is for setup or for asking.")
    s = ChatSession(mode=mode)
    db.add(s)
    db.flush()
    return s


def get_session(db: Session, sid: uuid.UUID) -> ChatSession:
    s = db.get(ChatSession, sid)
    if s is None:
        raise NotFound("chat_not_found", "That conversation doesn't exist.")
    return s


def delete_session(db: Session, sid: uuid.UUID) -> None:
    """Deletes messages, drafts, the share log and analysis-only attachments (their local files too). Confirmation
    audit rows, what they created, and attachments imported into Finsight's records stay."""
    from finsight.assistant.models import ChatAttachment
    from finsight.imports import files

    for a in db.scalars(select(ChatAttachment).where(ChatAttachment.session_id == sid)):
        files.delete(a.storage_key)
    db.delete(get_session(db, sid))
    _audit(db, "assistant_session_deleted", session_id=sid)
    db.flush()


def _context(db: Session, s: ChatSession) -> str:
    from finsight.spending.service import CAT_NAMES

    accts = [
        {"id": str(a.id), "nickname": a.nickname, "kind": a.kind, "last4": a.masked_number}
        for a in db.scalars(select(FinancialAccount).where(FinancialAccount.archived.is_(False)))
    ]
    drafts = [
        {"ref": p.ref, "kind": p.kind, "status": p.status}
        for p in db.scalars(select(ChatProposal).where(ChatProposal.session_id == s.id))
    ]
    ctx = {
        "TODAY": today().isoformat(),
        "ACCOUNTS": accts,
        "CATEGORIES": [{"code": c, "name": n} for c, n in CAT_NAMES.items()],
        "INCOME_TYPES": sorted(schemas.INCOME_CODES),
        "DRAFTS_IN_THIS_CONVERSATION": drafts,
    }
    return SYSTEM + "\n\nCONTEXT (JSON):\n" + json.dumps(ctx, ensure_ascii=False)


def send(db: Session, sid: uuid.UUID, text: str) -> ChatSession:
    s = get_session(db, sid)
    text = text.strip()
    if not text:
        raise Unprocessable("message_empty", "Type a message.")
    prov = providers.get_provider(db)  # AI off / no key / cap reached → refused before anything is stored or sent
    clean, removed = scrub(text)
    owner = ChatMessage(session_id=s.id, role="owner", text=clean)
    db.add(owner)
    db.flush()
    if removed:
        db.add(
            ChatMessage(
                session_id=s.id,
                role="notice",
                text="I removed " + ", ".join(removed) + " from your message before saving or sending it. "
                "Please don't type passwords, PINs, keys or full card numbers here.",
            )
        )
    if s.title == "New conversation":
        s.title = clean[:60]
    history = [
        {"role": "user" if m.role == "owner" else "assistant", "content": m.text}
        for m in db.scalars(
            select(ChatMessage)
            .where(ChatMessage.session_id == s.id, ChatMessage.role.in_(("owner", "assistant")))
            .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
            .limit(HISTORY_TURNS)
        )
    ][::-1]
    reply = prov.respond(_context(db, s), history, schemas.tool_definitions())
    rtext, _ = scrub(reply.text or "")
    msg = ChatMessage(
        session_id=s.id,
        role="assistant",
        text=rtext or "(drafts below)",
        tokens_in=reply.tokens_in,
        tokens_out=reply.tokens_out,
        model=reply.model,
    )
    db.add(msg)
    db.flush()
    for call in reply.tool_calls:
        _ingest(db, s, msg, call)
    _audit(
        db,
        "assistant_message",
        session_id=s.id,
        drafts=len(reply.tool_calls),
        tokens=reply.tokens_in + reply.tokens_out,
    )
    db.flush()
    return s


def _scrub_values(d):
    if isinstance(d, str):
        return d if _is_uuid(d) else scrub(d)[0]  # an account reference is an id, not a secret
    if isinstance(d, dict):
        return {k: _scrub_values(v) for k, v in d.items()}
    if isinstance(d, list):
        return [_scrub_values(v) for v in d]
    return d


def _ingest(db: Session, s: ChatSession, msg: ChatMessage, call: providers.ToolCall) -> ChatProposal:
    """One tool call → one draft. Malformed output becomes an `invalid` card: shown, never confirmable."""
    raw = _scrub_values(dict(call.input or {}))
    ref = str(raw.pop("ref", "") or "")[:16] or f"d{uuid.uuid4().hex[:4]}"
    why = raw.pop("why", None)
    for f in schemas.OWNER_ONLY:
        raw.pop(f, None)  # only the owner can set these
    taken = {r for (r,) in db.execute(select(ChatProposal.ref).where(ChatProposal.session_id == s.id))}
    while ref in taken:
        ref = (ref[:12] + "-" + uuid.uuid4().hex[:3])[:16]
    p = ChatProposal(session_id=s.id, message_id=msg.id, ref=ref, why=why, schema_version=schemas.SCHEMA_VERSION)
    tool = schemas.TOOLS.get(call.name)
    if tool is None:
        p.kind, p.payload, p.status = "unknown", raw, "invalid"
        p.error = {"code": "invalid_ai_output", "detail": f"Claude used an unknown action ({call.name})."}
    else:
        p.kind = tool[0]
        try:
            model = schemas.parse(p.kind, raw)
            p.payload, p.status = model.model_dump(mode="json"), "draft"
        except ValidationError as e:
            p.payload, p.status = raw, "invalid"
            p.error = {"code": "invalid_ai_output", "detail": _vmsg(e)}
    db.add(p)
    db.flush()
    return p


def _vmsg(e: ValidationError) -> str:
    return "; ".join(f"{'.'.join(str(x) for x in err['loc']) or 'value'}: {err['msg']}" for err in e.errors()[:5])


# ================================================================== resolving references (re-checked at confirm)
def _proposal_by_ref(db: Session, sid: uuid.UUID, ref: str) -> ChatProposal | None:
    return db.scalar(select(ChatProposal).where(ChatProposal.session_id == sid, ChatProposal.ref == ref))


def _account(db: Session, p: ChatProposal, value: str | None) -> FinancialAccount:
    try:
        aid = uuid.UUID(str(value))
    except ValueError:
        dep = _proposal_by_ref(db, p.session_id, str(value))
        if dep is None:
            raise Unprocessable("account_unknown", f"“{value}” isn't one of your accounts.") from None
        if dep.status != "confirmed" or dep.created_kind != "account":
            raise Conflict("depends_on_unconfirmed", f"Confirm the account card “{dep.ref}” first.") from None
        aid = dep.created_id
    fa = db.get(FinancialAccount, aid)
    if fa is None or fa.archived:
        raise Conflict("proposal_stale", "An account this card uses no longer exists or was archived.")
    return fa


def blocked_by(db: Session, p: ChatProposal, model) -> list[str]:
    out = []
    for r in model.refs():
        try:
            uuid.UUID(str(r))
        except ValueError:
            dep = _proposal_by_ref(db, p.session_id, str(r))
            if dep is not None and dep.status != "confirmed":
                out.append(dep.ref)
    return out


# ================================================================== executing (only via domain services)
def _event_of(result) -> TransactionEvent | None:
    for x in result if isinstance(result, tuple) else (result,):
        if isinstance(x, TransactionEvent):
            return x
    return None


def _check_category(code: str | None) -> str | None:
    from finsight.ledger.chart import SPENDING_CATEGORIES

    if code is not None and code not in SPENDING_CATEGORIES:
        raise Unprocessable("category_invalid", "That isn't a spending category.")
    return code


def _duplicate_guard(db: Session, fa: FinancialAccount, m: schemas.TransactionP) -> None:
    if m.allow_duplicate:
        return
    reversed_ = select(EventJournalLink.event_id).where(EventJournalLink.role == "reversal")
    hit = db.scalar(
        select(TransactionEvent)
        .where(
            TransactionEvent.payment_account_id == fa.id,
            TransactionEvent.gross_amount == m.amount,
            TransactionEvent.effective_date.between(
                m.date - timedelta(days=DUPLICATE_WINDOW_DAYS), m.date + timedelta(days=DUPLICATE_WINDOW_DAYS)
            ),
            TransactionEvent.id.not_in(reversed_),
        )
        .limit(1)
    )
    if hit is not None:
        raise Conflict(
            "possible_duplicate",
            f"Looks like you already entered RM{m.amount} on {fa.nickname} on {hit.effective_date} "
            f"(“{hit.description}”). If this is a separate one, tick “this is a separate transaction”.",
        )


def _execute(db: Session, p: ChatProposal, m) -> tuple[str, uuid.UUID, uuid.UUID | None]:
    from finsight.accounts import service as accounts
    from finsight.funds import service as funds
    from finsight.loans import service as loans
    from finsight.transactions import service as tx

    if p.kind == "account":
        dup = db.scalar(
            select(FinancialAccount).where(
                FinancialAccount.archived.is_(False),
                FinancialAccount.kind == m.kind,
                FinancialAccount.nickname.ilike(m.nickname),
            )
        )
        if dup is not None:
            raise Conflict("account_exists", f"You already have a {m.kind.replace('_', ' ')} called “{dup.nickname}”.")
        card = None
        if m.kind == "credit_card":
            card = {k: getattr(m, k) for k in ("credit_limit", "statement_day", "due_day") if getattr(m, k) is not None}
        fa = accounts.create_account(
            db,
            kind=m.kind,
            nickname=m.nickname,
            masked_number=m.last4,
            loan_type=m.loan_type,
            is_islamic=m.is_islamic,
            opening_balance=None if m.no_opening_balance else m.opening_balance,
            opening_date=None if m.no_opening_balance else m.opening_date,
            card=card or None,
        )
        return "account", fa.id, None
    if p.kind == "income_source":
        from finsight.income import service as income
        from finsight.income.models import IncomeSource

        if db.scalar(select(IncomeSource).where(IncomeSource.name.ilike(m.name), IncomeSource.archived.is_(False))):
            raise Conflict("income_source_exists", f"You already have an income source called “{m.name}”.")
        dep = _account(db, p, m.deposit_account)
        src = income.create_source(
            db,
            name=m.name,
            employer=m.employer,
            deposit_account_id=dep.id,
            payday_rule={"day": m.payday_day} if m.payday_day else None,
            worker_status=m.worker_status,
        )
        return "income_source", src.id, None
    if p.kind == "commitment":
        from finsight.commitments import service as commitments

        fa = _account(db, p, m.funding_account)
        path = {"credit_card": "via_card", "ewallet": "via_ewallet", "bnpl": "via_bnpl"}.get(fa.kind, "direct_cash")
        com = commitments.create(
            db,
            kind=m.kind,
            label=m.label,
            settlement_path=path,
            cadence=m.cadence,
            start_date=m.start_date,
            provider=m.provider,
            funding_account_id=fa.id,
            due_day=m.due_day,
            amount_kind=m.amount_kind,
            expected_amount=m.expected_amount if m.amount_kind == "fixed" else None,
            amount_min=m.amount_min if m.amount_kind == "variable" else None,
            amount_max=m.amount_max if m.amount_kind == "variable" else None,
            category_code=_check_category(m.category_code),
        )
        return "commitment", com.id, None
    if p.kind == "bnpl_plan":
        from finsight.bnpl import service as bnpl

        fa = _account(db, p, m.bnpl_account)
        plan = bnpl.create_plan(
            db,
            account_id=fa.id,
            provider=m.provider,
            purchase_date=m.purchase_date,
            purchase_amount=m.purchase_amount,
            count=m.count,
            first_due_date=m.first_due_date,
            cadence=m.cadence,
            merchant=m.merchant,
            category_code=_check_category(m.category_code),
        )
        return "bnpl_plan", plan.id, plan.purchase_event_id
    # ---- transactions
    a = m.action
    src = _account(db, p, m.from_account) if m.from_account else None
    dst = _account(db, p, m.to_account) if m.to_account else None
    _duplicate_guard(db, src or dst, m)
    desc = m.description or a.replace("_", " ")
    match a:
        case "spend":
            r = tx.spend(
                db,
                on=m.date,
                amount=m.amount,
                from_account_id=src.id,
                category_code=_check_category(m.category_code),
                description=desc,
                merchant=m.merchant,
            )
        case "refund":
            r = tx.refund(
                db,
                on=m.date,
                amount=m.amount,
                to_account_id=dst.id,
                category_code=_check_category(m.category_code),
                description=desc,
                merchant=m.merchant,
            )
        case "transfer":
            r = tx.transfer(
                db, on=m.date, amount=m.amount, from_account_id=src.id, to_account_id=dst.id, description=m.description
            )
        case "ewallet_reload":
            r = tx.ewallet_reload(db, on=m.date, amount=m.amount, ewallet_account_id=dst.id, funding_account_id=src.id)
        case "card_repayment":
            r = tx.card_repayment(db, on=m.date, amount=m.amount, card_account_id=dst.id, from_account_id=src.id)
        case "loan_repayment":  # split never invented → payments awaiting allocation (INV-12)
            r = loans.loan_payment(
                db, on=m.date, amount=m.amount, loan_account_id=dst.id, from_account_id=src.id, split=None
            )
        case "shared_purchase":
            r = tx.shared_purchase(
                db,
                on=m.date,
                total=m.amount,
                paid_from_account_id=src.id,
                category_code=_check_category(m.category_code),
                my_share=m.my_share,
                others=[{"name": o.name, "amount": o.amount} for o in m.others],
                merchant=m.merchant,
            )
        case "reimbursement_received":
            cp = db.scalar(select(Counterparty).where(Counterparty.name.ilike(m.person)))
            if cp is None:
                raise Unprocessable("person_unknown", f"No one called “{m.person}” owes you anything in Finsight.")
            r = tx.reimbursement_received(db, on=m.date, amount=m.amount, to_account_id=dst.id, counterparty_id=cp.id)
        case "money_from_unknown":
            r = funds.receive_unknown(
                db, on=m.date, amount=m.amount, to_account_id=dst.id, from_name=m.person, note=m.description
            )
        case "other_income":
            r = tx.income_other(
                db, on=m.date, amount=m.amount, to_account_id=dst.id, income_code=m.income_code, description=desc
            )
        case _:  # pragma: no cover — the schema's Literal already refuses anything else
            raise Unprocessable("action_invalid", "Unknown action.")
    ev = _event_of(r)
    return "transaction", ev.id, ev.id


# ================================================================== preview (deterministic, always rolled back)
def _effects(db: Session, kind: str, created_id: uuid.UUID, event_id: uuid.UUID | None) -> dict:
    if event_id is not None:
        jids = [
            j for (j,) in db.execute(select(EventJournalLink.journal_id).where(EventJournalLink.event_id == event_id))
        ]
    elif kind == "account":
        fa = db.get(FinancialAccount, created_id)
        jids = [
            j
            for (j,) in db.execute(select(Posting.journal_id).where(Posting.ledger_account_id == fa.ledger_account_id))
        ]
    else:
        jids = []
    rows = db.execute(
        select(LedgerAccount, Posting)
        .join(Posting, Posting.ledger_account_id == LedgerAccount.id)
        .where(Posting.journal_id.in_(jids))
    ).all()
    by_leaf: dict[uuid.UUID, list] = {}
    for la, po in rows:
        by_leaf.setdefault(la.id, [la, ZERO])[1] += po.amount
    accounts_, liabilities, receivables, other = [], [], [], []
    spending = ZERO
    for la, amt in by_leaf.values():
        if amt == ZERO:
            continue
        fa = db.scalar(select(FinancialAccount).where(FinancialAccount.ledger_account_id == la.id))
        if la.report_group == "spending":
            spending += amt
        elif fa is not None and la.cls == "asset":
            accounts_.append({"account": fa.nickname, "change": amt})
        elif la.cls == "liability":
            liabilities.append({"account": fa.nickname if fa else la.name, "owed_change": -amt})
        elif la.code.startswith("13"):
            receivables.append({"name": la.name, "change": amt})
        else:
            other.append({"name": la.name, "change": -amt if la.cls in ("income", "liability", "equity") else amt})
    ev = db.get(TransactionEvent, event_id) if event_id else None
    return {
        "gross_amount": ev.gross_amount if ev else None,
        "personal_expense": spending,
        "accounts": accounts_,
        "liabilities": liabilities,
        "receivables": receivables,
        "other": other,
        "creates": kind,
    }


def preview(db: Session, p: ChatProposal) -> dict:
    if p.status != "draft":
        return {"ready": False}
    model = schemas.parse(p.kind, p.payload)
    missing, blocked = model.missing(), blocked_by(db, p, model)
    if missing or blocked:
        return {"ready": False, "missing": missing, "blocked_by": blocked}
    sp = db.begin_nested()
    try:
        kind, cid, ev = _execute(db, p, model)
        db.flush()
        return {"ready": True, "effects": _effects(db, kind, cid, ev), "missing": [], "blocked_by": []}
    except AppError as e:
        return {"ready": False, "missing": [], "blocked_by": [], "problem": {"code": e.code, "detail": e.detail}}
    finally:
        sp.rollback()


# ================================================================== owner actions
def _locked(db: Session, pid: uuid.UUID) -> ChatProposal:
    p = db.get(ChatProposal, pid, with_for_update=True, populate_existing=True)
    if p is None:
        raise NotFound("proposal_not_found", "That draft doesn't exist.")
    return p


def edit(db: Session, pid: uuid.UUID, changes: dict) -> ChatProposal:
    p = _locked(db, pid)
    if p.status not in ("draft", "invalid") or p.kind not in schemas.SCHEMAS:
        raise Conflict("proposal_not_open", "This card was already decided.")
    data = {**p.payload, **_scrub_values(changes)}
    try:
        model = schemas.parse(p.kind, data)
    except ValidationError as e:
        raise Unprocessable("proposal_invalid", _vmsg(e)) from None
    p.payload, p.status, p.error = model.model_dump(mode="json"), "draft", None
    _audit(db, "assistant_draft_edited", proposal_id=p.id, fields=sorted(changes))
    db.flush()
    return p


def discard(db: Session, pid: uuid.UUID) -> ChatProposal:
    p = _locked(db, pid)
    if p.status == "confirmed":
        raise Conflict("proposal_confirmed", "This card was already confirmed; correct it in the normal screens.")
    p.status = "discarded"
    _audit(db, "assistant_draft_discarded", proposal_id=p.id)
    db.flush()
    return p


def confirm(db: Session, pid: uuid.UUID) -> ChatProposal:
    """Idempotent: a second (or concurrent) confirm waits on the row lock, then returns the first result."""
    p = _locked(db, pid)
    if p.status == "confirmed":
        return p
    if p.status != "draft":
        raise Conflict("proposal_not_open", "This card can't be confirmed (it was discarded or couldn't be read).")
    if p.schema_version != schemas.SCHEMA_VERSION:
        raise Conflict("proposal_stale", "This draft was made by an older version; ask the assistant again.")
    model = schemas.parse(p.kind, p.payload)  # current schema, current rules
    if missing := model.missing():
        raise Unprocessable("proposal_incomplete", "Fill in: " + ", ".join(missing).replace("_", " ") + ".")
    if blocked := blocked_by(db, p, model):
        raise Conflict("depends_on_unconfirmed", "Confirm " + ", ".join(blocked) + " first.")
    sp = db.begin_nested()
    try:
        with ledger.posting_source("assistant"):
            kind, cid, ev = _execute(db, p, model)
        db.flush()
    except AppError:
        sp.rollback()  # nothing half-done: the request fails with the service's own reason and nothing is saved
        raise
    sp.commit()
    p.status, p.created_kind, p.created_id, p.confirmed_at, p.error = "confirmed", kind, cid, _now(), None
    snap = json.dumps(p.payload, sort_keys=True)
    db.add(
        ChatConfirmation(
            proposal_id=p.id,
            session_id=p.session_id,
            kind=p.kind,
            schema_version=p.schema_version,
            payload=p.payload,
            payload_sha256=hashlib.sha256(snap.encode()).hexdigest(),
            created_kind=kind,
            created_id=cid,
            event_id=ev,
        )
    )
    _audit(db, "assistant_confirmed", proposal_id=p.id, created_kind=kind, created_id=cid)
    db.flush()
    return p


def confirm_all_eligible(db: Session, p: ChatProposal) -> str | None:
    """Why a card is NOT eligible for "Confirm all" (None = eligible). Owner decision 2026-11-02."""
    if p.status != "draft":
        return "not a draft"
    if p.kind not in schemas.SETUP_KINDS:
        return "money movements are always confirmed one by one"
    model = schemas.parse(p.kind, p.payload)
    if model.missing():
        return "something still needs filling in"
    if any(not _is_uuid(r) for r in model.refs()):
        return "depends on another card in this conversation"
    if p.kind == "account" and (model.no_opening_balance or model.opening_balance is None):
        return "opening balance not given"
    if p.kind == "commitment" and model.amount_kind != "fixed":
        return "amount isn't fixed"
    pv = preview(db, p)
    if not pv.get("ready"):
        return (pv.get("problem") or {}).get("detail") or "needs your attention"
    return None


def _is_uuid(v) -> bool:
    try:
        uuid.UUID(str(v))
        return True
    except ValueError:
        return False


def confirm_all(db: Session, sid: uuid.UUID) -> dict:
    s = get_session(db, sid)
    done, skipped = [], []
    for p in db.scalars(select(ChatProposal).where(ChatProposal.session_id == s.id).order_by(ChatProposal.created_at)):
        if p.status != "draft":
            continue
        why = confirm_all_eligible(db, p)
        if why:
            skipped.append({"ref": p.ref, "reason": why})
            continue
        confirm(db, p.id)
        done.append(p.ref)
    return {"confirmed": done, "skipped": skipped}


# ================================================================== presentation
def proposal_out(db: Session, p: ChatProposal) -> dict:
    out = {
        "id": str(p.id),
        "ref": p.ref,
        "kind": p.kind,
        "status": p.status,
        "payload": p.payload,
        "why": p.why,
        "error": p.error,
        "created_kind": p.created_kind,
        "created_id": str(p.created_id) if p.created_id else None,
        "schema_version": p.schema_version,
    }
    if p.status == "draft":
        out["preview"] = preview(db, p)
        out["confirm_all"] = confirm_all_eligible(db, p) is None
    return out


def session_out(db: Session, s: ChatSession) -> dict:
    msgs = db.scalars(
        select(ChatMessage).where(ChatMessage.session_id == s.id).order_by(ChatMessage.created_at, ChatMessage.id)
    )
    props = db.scalars(select(ChatProposal).where(ChatProposal.session_id == s.id).order_by(ChatProposal.created_at))
    return {
        "id": str(s.id),
        "title": s.title,
        "messages": [{"id": str(m.id), "role": m.role, "text": m.text} for m in msgs],
        "proposals": [proposal_out(db, p) for p in props],
    }


def sessions(db: Session) -> list[dict]:
    return [
        {"id": str(s.id), "title": s.title, "mode": s.mode, "created_at": s.created_at.isoformat()}
        for s in db.scalars(select(ChatSession).order_by(ChatSession.created_at.desc()))
    ]


def tokens_this_month(db: Session, start) -> tuple[int, int]:
    from sqlalchemy import func

    tin, tout = db.execute(
        select(
            func.coalesce(func.sum(ChatMessage.tokens_in), 0), func.coalesce(func.sum(ChatMessage.tokens_out), 0)
        ).where(ChatMessage.created_at >= start)
    ).one()
    return int(tin), int(tout)
