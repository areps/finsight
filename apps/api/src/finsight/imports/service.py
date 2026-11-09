"""Statement import service: upload → (worker) extract → stage → review → post (Phase 2 design §1–§4).

Rules this module keeps:
- Nothing posts without the owner's acceptance (FR-IMP-12). Accepting calls the domain services; `imports` never
  writes journals itself, and every journal it causes records source='import'.
- A statement line either CREATES one posting or ATTACHES to an existing one as evidence (C3/C5); the database
  allows one creating line per posting, and one link per (statement, posting).
- Reconciliation status is explicit and never collapsed into "reconciled" (C2).
- The decrypted working copy is temporary and deleted once it is no longer needed (C1)."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from finsight.accounts.models import FinancialAccount
from finsight.accounts.service import get_account
from finsight.core.errors import AppError, Conflict, NotFound, Unprocessable
from finsight.imports import files, pdf, proposals
from finsight.imports import validation as v
from finsight.imports.models import (
    DescriptionRule,
    Document,
    ImportJob,
    Statement,
    StatementLine,
    StatementLineLink,
)
from finsight.imports.schema import ExtractedLine, ExtractedStatement, Printed, Profile
from finsight.ledger import service as ledger
from finsight.ledger.models import Journal, Posting
from finsight.security.models import AuditEvent
from finsight.transactions.models import EventJournalLink

ACCOUNT_TYPE = {"credit_card": "card", "ewallet": "ewallet"}


def _now() -> datetime:
    return datetime.now(UTC)


def audit(db: Session, kind: str, **detail) -> None:
    db.add(
        AuditEvent(
            kind=kind, detail={k: str(x) if isinstance(x, (uuid.UUID, Decimal, date)) else x for k, x in detail.items()}
        )
    )


# ================================================================== upload (API process, C1)
def upload(
    db: Session,
    *,
    data: bytes,
    filename: str,
    password: str | None = None,
    remember_password: bool = False,
    account_id: uuid.UUID | None = None,
    reading: str | None = None,
) -> Document:
    files.check_size(data)
    mime = files.sniff(data)
    from finsight.imports import ai
    from finsight.settings.models import READING_MODES
    from finsight.settings.service import get_setting

    reading = reading or get_setting(db, "document_reading") or "local"
    if reading not in READING_MODES:
        raise Unprocessable("reading_invalid", "Read it 'local', 'ai' or 'ai_ocr'.")
    if mime == "text/csv":
        reading = "local"  # CSV is always read on this machine
    if reading != "local" and not ai.ai_allowed(db):
        raise Conflict("ai_disabled", "Reading with AI needs AI switched on in Settings. Nothing was uploaded.")
    digest = files.sha256(data)
    if (dup := db.scalar(select(Document).where(Document.sha256 == digest))) is not None:
        raise Conflict("duplicate_document", "This exact file was already uploaded.", document_id=str(dup.id))
    fa = get_account(db, account_id) if account_id else None
    encrypted, work, pages = False, None, None
    if mime == "application/pdf":
        from finsight.imports import passwords

        encrypted = pdf.is_encrypted(data)
        pw = password
        if encrypted and not pw and fa and fa.institution_id:
            pw = passwords.load(db, fa.institution_id)
        work_bytes, pages = pdf.decrypt(data, pw)  # on this server; wrong password → 422, never a job
        if encrypted and password and remember_password:
            if not (fa and fa.institution_id):
                raise Unprocessable("password_remember_needs_bank", "Choose the bank account to remember it for.")
            passwords.save(db, fa.institution_id, password)
    elif mime.startswith("image/"):
        _check_image(data)
    storage_key = files.store_original(data)
    if mime == "application/pdf":
        work = files.store_work(work_bytes)
    doc = Document(
        original_name=filename[:200] or "upload",
        mime=mime,
        size_bytes=len(data),
        sha256=digest,
        storage_key=storage_key,
        work_key=work,
        encrypted=encrypted,
        page_count=pages,
        financial_account_id=fa.id if fa else None,
        institution_id=fa.institution_id if fa else None,
        status="uploaded",
    )
    if reading != "local":  # CR-010: the owner chose AI for this document at upload — that is its explicit consent
        doc.ai_consent, doc.ai_consent_at, doc.notes = "approved", datetime.now(UTC), {"reading": reading}
    db.add(doc)
    db.flush()
    db.add(ImportJob(document_id=doc.id, stage="extract" if reading == "local" else "ai_extract"))
    if reading != "local":
        audit(db, "ai_consent", document_id=doc.id, decision="approved_at_upload", reading=reading, pages=pages)
    db.flush()
    return doc


def _check_image(data: bytes) -> None:
    import io

    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(data)) as im:
            w, h = im.size
    except (UnidentifiedImageError, OSError) as e:
        raise Unprocessable("image_unreadable", "This image can't be opened.") from e
    if w * h > files.MAX_IMAGE_PIXELS:
        raise Unprocessable("image_too_large", "Images up to 40 megapixels are accepted.")


def unlock(db: Session, doc: Document, password: str | None) -> Document:
    """Re-create the temporary working copy after it was swept (needs the password again)."""
    if doc.mime != "application/pdf":
        raise Unprocessable("not_pdf", "Only PDFs have a working copy.")
    if doc.work_key is None:
        work_bytes, _ = pdf.decrypt(files.read(doc.storage_key), password)
        doc.work_key = files.store_work(work_bytes)
    doc.last_activity_at = _now()
    db.flush()
    return doc


def get_document(db: Session, doc_id: uuid.UUID) -> Document:
    doc = db.get(Document, doc_id)
    if doc is None:
        raise NotFound("document_not_found", "That document doesn't exist.")
    return doc


def drop_work_copy(doc: Document) -> None:
    files.delete(doc.work_key)
    doc.work_key = None


def delete_document(db: Session, doc: Document) -> None:
    from finsight.imports.models import PayslipImport

    if db.scalar(select(Statement.id).where(Statement.document_id == doc.id, Statement.status == "posted")) or (
        db.scalar(select(PayslipImport.id).where(PayslipImport.document_id == doc.id, PayslipImport.status == "posted"))
    ):
        raise Conflict("document_posted", "Transactions from this document are in your ledger; it can't be deleted.")
    for st in db.scalars(select(Statement).where(Statement.document_id == doc.id)):
        db.delete(st)
    for ps in db.scalars(select(PayslipImport).where(PayslipImport.document_id == doc.id)):
        db.delete(ps)
    db.flush()
    drop_work_copy(doc)
    files.delete(doc.storage_key)
    db.delete(doc)
    db.flush()


def page_png(db: Session, doc: Document, page_no: int) -> bytes:
    doc.last_activity_at = _now()
    if doc.mime == "application/pdf":
        if doc.work_key is None:
            raise Conflict("document_locked", "Enter the PDF password again to view its pages.")
        return pdf.render_png(files.read(doc.work_key), page_no)
    if doc.mime.startswith("image/") and page_no == 1:
        import io

        from PIL import Image

        out = io.BytesIO()
        with Image.open(io.BytesIO(files.read(doc.storage_key))) as im:
            im.convert("RGB").save(out, format="PNG")
        return out.getvalue()
    raise NotFound("page_not_found", "That page doesn't exist.")


# ================================================================== staging
def _account_for(db: Session, doc: Document, est: ExtractedStatement) -> FinancialAccount | None:
    if doc.financial_account_id:
        return db.get(FinancialAccount, doc.financial_account_id)
    if not est.account_masked:
        return None
    want = {"card": ("credit_card",), "ewallet": ("ewallet",), "bank": ("bank",)}[est.statement_type]
    found = db.scalars(
        select(FinancialAccount).where(
            FinancialAccount.masked_number == est.account_masked,
            FinancialAccount.kind.in_(want),
            FinancialAccount.archived.is_(False),
        )
    ).all()
    return found[0] if len(found) == 1 else None


def stage(db: Session, doc: Document, est: ExtractedStatement, profile: Profile, tier: str) -> Statement:
    fa = _account_for(db, doc, est)
    st = Statement(
        document_id=doc.id,
        financial_account_id=fa.id if fa else None,
        statement_type=ACCOUNT_TYPE.get(fa.kind, "bank") if fa else est.statement_type,
        period_start=est.period_start,
        period_end=est.period_end,
        issue_date=est.issue_date,
        due_date=est.due_date,
        opening_balance=est.opening_balance,
        closing_balance=est.closing_balance,
        account_masked=est.account_masked,
        printed={
            **est.printed.model_dump(mode="json"),
            # completeness inputs kept with the statement so edits can be re-validated
            "_transaction_pages": est.transaction_pages,
            "_pages_parsed": est.pages_parsed,
            "_orphans": est.orphan_lines,
        },
        profile=profile.model_dump(mode="json"),
        tier=tier,
        extracted_header={
            k: (str(v) if v is not None else None)
            for k, v in est.model_dump(include=set(HEADER_FIELDS) - {"financial_account_id"}).items()
        },
    )
    db.add(st)
    db.flush()
    for i, ln in enumerate(est.lines, 1):
        db.add(_line_from(st, i, ln, tier))
    db.flush()
    refresh(db, st)
    return st


def _line_from(st: Statement, n: int, ln: ExtractedLine, tier: str) -> StatementLine:
    return StatementLine(
        statement_id=st.id,
        line_no=n,
        page=ln.page,
        bbox=ln.bbox,
        raw_text=ln.raw_text,
        txn_date=ln.txn_date,
        posting_date=ln.posting_date,
        description=ln.description,
        amount=ln.amount,
        direction=ln.direction,
        running_balance=ln.running_balance,
        line_type=ln.line_type,
        original_currency=ln.original_currency,
        original_amount=ln.original_amount,
        card=ln.card,
        extracted=ln.model_dump(mode="json"),
        tier=tier,
        fingerprint="-",
    )


def lines_of(db: Session, st: Statement, include_removed: bool = False) -> list[StatementLine]:
    q = select(StatementLine).where(StatementLine.statement_id == st.id).order_by(StatementLine.line_no)
    if not include_removed:
        q = q.where(StatementLine.state != "removed")
    return list(db.scalars(q))


def as_extracted(db: Session, st: Statement) -> ExtractedStatement:
    """The statement as it stands now (after any owner edits), in the common schema, for re-validation."""
    lines = lines_of(db, st)
    return ExtractedStatement(
        statement_type=st.statement_type,
        account_masked=st.account_masked,
        period_start=st.period_start,
        period_end=st.period_end,
        issue_date=st.issue_date,
        due_date=st.due_date,
        opening_balance=st.opening_balance,
        closing_balance=st.closing_balance,
        printed=Printed(**{k: x for k, x in st.printed.items() if not k.startswith("_")}),
        lines=[
            ExtractedLine(
                page=ln.page,
                txn_date=ln.txn_date,
                posting_date=ln.posting_date,
                description=ln.description,
                amount=ln.amount,
                direction=ln.direction,
                running_balance=ln.running_balance,
                line_type=ln.line_type,
                card=ln.card,
            )
            for ln in lines
        ],
        transaction_pages=(st.printed.get("_transaction_pages") or []),
        pages_parsed=(st.printed.get("_pages_parsed") or []),
        orphan_lines=(st.printed.get("_orphans") or []),
    )


def _previous_closing(db: Session, st: Statement) -> Decimal | None:
    if not st.financial_account_id or not st.period_start:
        return None
    prev = db.scalar(
        select(Statement)
        .where(
            Statement.financial_account_id == st.financial_account_id,
            Statement.id != st.id,
            Statement.status != "rejected",
            Statement.period_end < st.period_start,
        )
        .order_by(Statement.period_end.desc())
        .limit(1)
    )
    return prev.closing_balance if prev else None


def refresh(db: Session, st: Statement) -> Statement:
    """Re-run validation, fingerprints, duplicate detection and proposals (after staging or any edit)."""
    fa = db.get(FinancialAccount, st.financial_account_id) if st.financial_account_id else None
    est = as_extracted(db, st)
    checks = v.validate(
        est,
        Profile(**st.profile),
        previous_closing=_previous_closing(db, st),
        account_masked=fa.masked_number if fa else None,
    )
    if fa is None:
        checks.append(v.Check("account_assigned", "fail", "Choose which account this statement belongs to."))
    st.validation = v.report(checks)
    st.readiness = v.readiness(checks)
    if st.status == "staged":
        st.reconciliation_status = "reconciled" if st.readiness == "ready" else "unresolved"
        st.exception_difference = v.difference(est)
    lines = lines_of(db, st)
    proposals.assign_fingerprints(st, lines)
    db.flush()
    alignment = proposals.align_duplicates(db, st, lines) if fa else None
    for ln in lines:
        if st.status == "staged" and ln.state in ("staged", "duplicate"):
            ln.proposal = proposals.propose(db, st, ln, fa, alignment)
    st.probable_redownload_of = None
    if fa and st.period_start and st.period_end:
        st.probable_redownload_of = db.scalar(
            select(Statement.id).where(
                Statement.financial_account_id == fa.id,
                Statement.id != st.id,
                Statement.status != "rejected",
                Statement.period_start == st.period_start,
                Statement.period_end == st.period_end,
                Statement.closing_balance == st.closing_balance,
            )
        )
    db.flush()
    return st


def get_statement(db: Session, st_id: uuid.UUID) -> Statement:
    st = db.get(Statement, st_id, with_for_update=True)
    if st is None:
        raise NotFound("statement_not_found", "That statement doesn't exist.")
    return st


def _staged(st: Statement) -> None:
    if st.status != "staged":
        raise Conflict("statement_not_staged", "This statement was already posted or rejected.")


# ================================================================== T4 edits (every edit audited)
HEADER_FIELDS = (
    "financial_account_id",
    "period_start",
    "period_end",
    "opening_balance",
    "closing_balance",
    "issue_date",
    "due_date",
)


def edit_header(db: Session, st: Statement, changes: dict) -> Statement:
    _staged(st)
    for k, val in changes.items():
        if k not in HEADER_FIELDS:
            raise Unprocessable("field_invalid", f"{k} can't be edited.")
        if k == "financial_account_id" and val is not None:
            fa = get_account(db, val)
            st.statement_type = ACCOUNT_TYPE.get(fa.kind, "bank")
            doc = db.get(Document, st.document_id) if st.document_id else None
            if doc:
                doc.financial_account_id = fa.id
        audit(db, "statement_header_edit", statement_id=st.id, field=k, old=getattr(st, k), new=val)
        setattr(st, k, val)
    st.owner_header_check = None
    st.owner_verified_at = None
    db.flush()
    return refresh(db, st)


LINE_FIELDS = (
    "txn_date",
    "posting_date",
    "description",
    "amount",
    "direction",
    "running_balance",
    "line_type",
    "card",
)


def edit_line(db: Session, ln: StatementLine, changes: dict) -> StatementLine:
    st = get_statement(db, ln.statement_id)
    _staged(st)
    if ln.state == "posted":
        raise Conflict("line_posted", "This row is already in your ledger.")
    for k, val in changes.items():
        if k not in LINE_FIELDS:
            raise Unprocessable("field_invalid", f"{k} can't be edited.")
        if k == "card" and val is not None and val not in {x.card for x in lines_of(db, st) if x.card}:
            raise Unprocessable("card_invalid", "Choose one of the cards printed on this statement.")
        audit(db, "statement_line_edit", line_id=ln.id, field=k, old=getattr(ln, k), new=val)
        setattr(ln, k, val)
    ln.edited = True
    ln.decision = None
    ln.owner_check = None  # the owner re-checks a row after changing it
    st.owner_verified_at = None
    db.flush()
    refresh(db, st)
    return ln


def add_line(db: Session, st: Statement, data: dict) -> StatementLine:
    _staged(st)
    n = (db.scalar(select(func.max(StatementLine.line_no)).where(StatementLine.statement_id == st.id)) or 0) + 1
    el = ExtractedLine(**{k: data[k] for k in data if k in LINE_FIELDS or k == "page"})
    ln = _line_from(st, n, el, "T4")
    ln.extracted = None  # entered by the owner, not extracted
    ln.edited = True
    db.add(ln)
    st.owner_verified_at = None
    db.flush()
    audit(db, "statement_line_added", statement_id=st.id, line_no=n)
    refresh(db, st)
    return ln


def remove_line(db: Session, ln: StatementLine, reason: str) -> None:
    st = get_statement(db, ln.statement_id)
    _staged(st)
    if not reason or len(reason.strip()) < 3:
        raise Unprocessable("reason_required", "Say why this row should not be imported.")
    ln.state, ln.removed_reason = "removed", reason
    st.owner_verified_at = None
    audit(db, "statement_line_removed", line_id=ln.id, reason=reason)
    db.flush()
    refresh(db, st)


ACTIONS = {
    "attach",
    "replace",
    "spend",
    "refund",
    "charge",
    "charge_reversal",
    "income_other",
    "unknown_money",
    "transfer",
    "ewallet_reload",
    "card_repayment",
    "loan_repayment",
    "bnpl_instalment",
    "reimbursement",
    "salary",
}


def decide(db: Session, ln: StatementLine, action: str, params: dict, override_reason: str | None = None) -> None:
    st = get_statement(db, ln.statement_id)
    _staged(st)
    if ln.state not in ("staged", "duplicate"):
        raise Conflict("line_not_open", "This row can't be changed.")
    if action not in ACTIONS:
        raise Unprocessable("action_invalid", "Choose what this row is.")
    if ln.state == "duplicate" and not (action == "attach" and params.get("link_kind") == "duplicate"):
        if not override_reason or len(override_reason.strip()) < 3:
            raise Unprocessable(
                "duplicate_override_reason",
                "This row looks already imported. Give a reason to record it as a separate transaction.",
            )
        audit(db, "duplicate_override", line_id=ln.id, reason=override_reason)
    ln.decision = {"action": action, "params": params, "override_reason": override_reason}
    db.flush()


# ================================================================== posting
def post_statement(
    db: Session, st: Statement, *, confirm_unanchored: bool = False, exception_reason: str | None = None
) -> Statement:
    _staged(st)
    refresh(db, st)
    if st.financial_account_id is None:
        raise Unprocessable("statement_account_missing", "Choose which account this statement belongs to.")
    fa = db.get(FinancialAccount, st.financial_account_id)
    if st.readiness == "ready":
        status = "reconciled"
    elif st.readiness == "unanchored":
        if not confirm_unanchored:
            raise Conflict(
                "unanchored_needs_confirmation",
                "This statement has no balances to check against. Confirm the rows are right.",
            )
        status = "unanchored_confirmed"
    else:
        if not exception_reason or len(exception_reason.strip()) < 5:
            raise Conflict(
                "statement_not_reconciled",
                "This statement doesn't reconcile. Fix the rows, or approve it as an exception with a reason.",
                failing=[c["check"] for c in st.validation if c["status"] == "fail"],
            )
        status = "exception_approved"
    lines = lines_of(db, st)
    pending = [ln.line_no for ln in lines if not _treatment(ln)]
    if pending:
        raise Conflict("lines_need_decision", f"{len(pending)} row(s) need your decision first.", lines=pending)
    with ledger.posting_source("import"):
        for ln in lines:
            _post_line(db, st, fa, ln)
    st.status = "posted"
    st.reconciliation_status = status
    st.posted_at = _now()
    if status == "exception_approved":
        st.exception_reason = exception_reason.strip()
        st.exception_approved_at = st.posted_at
        audit(
            db,
            "statement_exception_approved",
            statement_id=st.id,
            reason=st.exception_reason,
            difference=st.exception_difference,
            failing=[c["check"] for c in st.validation if c["status"] == "fail"],
        )
    st.ledger_check = ledger_check(db, st, fa)
    if fa.kind == "credit_card":
        st.ledger_check["card_cycle"] = _card_cycle(db, st, fa, lines)
    doc = db.get(Document, st.document_id) if st.document_id else None
    if doc:
        doc.status = "posted"
        drop_work_copy(doc)  # C1: no longer needed
    db.flush()
    _discover_after_post(db)
    return st


def _discover_after_post(db: Session) -> None:
    """FR-COM-26: commitment discovery runs after every statement post. It only writes planning records
    (INV-10) and must never block posting, so it runs in a savepoint."""
    from finsight.core.clock import today
    from finsight.discovery import service as discovery

    sp = db.begin_nested()
    try:
        discovery.run(db, today())
    except Exception:  # noqa: BLE001
        sp.rollback()
        return
    sp.commit()


def _card_cycle(db: Session, st: Statement, fa: FinancialAccount, lines: list[StatementLine]) -> str:
    """Card statement → card cycle figures (CR-001/AT-136), only from a statement whose figures were checked."""
    from finsight.cards import service as cards

    minimum = st.printed.get("minimum_payment")
    if st.reconciliation_status not in ("reconciled", "unanchored_confirmed"):
        return "not recorded: statement not reconciled"
    if not (st.issue_date and st.due_date and st.closing_balance is not None and minimum is not None):
        return "not recorded: statement date, due date, balance or minimum not printed"
    comps: dict[str, Decimal] = {}
    for ln in lines:
        key = cards.LINE_TYPE_COMPONENT.get(ln.line_type)
        if ln.line_type == "adjustment":
            key = "adjustments_debit" if ln.direction == "debit" else "adjustments_credit"
        if key:
            comps[key] = comps.get(key, Decimal("0.00")) + ln.amount
    from finsight.core.errors import AppError

    sp = db.begin_nested()
    try:
        cards.record_statement(
            db,
            fa.id,
            statement_date=st.issue_date,
            due_date=st.due_date,
            statement_balance=st.closing_balance,
            minimum_due=Decimal(str(minimum)),
            previous_balance=st.opening_balance,
            components=comps,
            document_id=st.document_id,
        )
    except AppError as e:  # the bank's figures don't fit a card cycle: keep the rows, say why, never force it
        sp.rollback()
        return f"not recorded: {e.detail}"
    sp.commit()
    return "recorded"


def _treatment(ln: StatementLine) -> dict | None:
    if ln.decision:
        return ln.decision
    p = ln.proposal or {}
    if p.get("action") and not p.get("needs_decision"):
        return p
    return None


def _post_line(db: Session, st: Statement, fa: FinancialAccount, ln: StatementLine) -> None:
    from finsight.imports.actions import execute

    t = _treatment(ln)
    action, params = t["action"], dict(t.get("params") or {})
    if action == "replace":
        _replace(db, st, fa, ln, params, t.get("override_reason"))
    elif action == "attach":
        posting_id = uuid.UUID(params["posting_id"])
        _check_attach(db, st, fa, ln, posting_id)
        kind = params.get("link_kind") if params.get("link_kind") in ("matched", "duplicate") else "matched"
        _link(db, st, ln, posting_id, kind, t.get("override_reason"))
        ln.event_id = db.get(Posting, posting_id).event_id
    else:
        ev = execute(db, action, params, fa, ln)
        p = _leg(db, ev.id, fa.ledger_account_id, proposals.signed(ln))
        _link(db, st, ln, p.id, "created", t.get("override_reason"))
        ln.event_id = ev.id
        if ln.decision and not ln.decision.get("override_reason"):
            _remember(db, fa, ln, {"action": action, "params": params})
    ln.state = "posted"


def _replace(db: Session, st: Statement, fa: FinancialAccount, ln: StatementLine, params: dict, reason) -> None:
    """The owner's manual entry was wrong (e.g. RM12.50 typed, statement says RM12.80): reverse the manual entry
    (INV-09c — allowed, it was never statement-reconciled) and post the statement row, in one correction group."""
    from finsight.imports.actions import execute
    from finsight.transactions.service import reverse_event

    try:
        old = db.get(Posting, uuid.UUID(params["posting_id"]))
    except KeyError, ValueError:
        old = None
    if old is None or old.ledger_account_id != fa.ledger_account_id or old.event_id is None:
        raise Unprocessable("replace_invalid", f"Row {ln.line_no}: choose the entry on this account to replace.")
    if ledger.evidence_status(db, old.id) == "statement_reconciled":
        raise Conflict(
            "replace_reconciled", f"Row {ln.line_no}: that entry is backed by a statement; correct it there."
        )
    then = params.get("then") or {}
    if then.get("action") in (None, "attach", "replace") or then["action"] not in ACTIONS:
        raise Unprocessable("replace_invalid", f"Row {ln.line_no}: say what the corrected entry is.")
    group = uuid.uuid7()
    reverse_event(db, old.event_id, f"Replaced by statement row {ln.line_no}", ln.txn_date, correction_group_id=group)
    ev = execute(db, then["action"], then.get("params") or {}, fa, ln)
    p = _leg(db, ev.id, fa.ledger_account_id, proposals.signed(ln))
    _link(db, st, ln, p.id, "created", reason)
    ln.event_id = ev.id
    audit(db, "manual_entry_replaced", line_id=ln.id, old_posting_id=old.id, correction_group_id=group)


def _check_attach(db: Session, st: Statement, fa: FinancialAccount, ln: StatementLine, posting_id: uuid.UUID) -> None:
    p = db.get(Posting, posting_id)
    if p is None or p.ledger_account_id != fa.ledger_account_id:
        raise Unprocessable("attach_wrong_account", f"Row {ln.line_no}: that entry isn't on this account.")
    if p.amount != proposals.signed(ln):
        raise Unprocessable(
            "attach_amount_mismatch", f"Row {ln.line_no}: amounts differ. Use 'replace' to correct the existing entry."
        )
    j = db.get(Journal, p.journal_id)
    if j.reverses_journal_id or ledger.is_reversed(db, j.id):
        raise Unprocessable("attach_reversed", f"Row {ln.line_no}: that entry was reversed.")
    other = db.scalars(select(StatementLineLink).where(StatementLineLink.posting_id == p.id)).all()
    for lk in other:
        if lk.statement_id == st.id:
            raise Conflict("attach_used", f"Row {ln.line_no}: another row of this statement already uses that entry.")
        if not proposals.same_transaction(ln, db.get(StatementLine, lk.statement_line_id)):
            raise Conflict(
                "attach_other_transaction",
                f"Row {ln.line_no}: that entry is already evidence for a different statement row.",
            )


def _link(db: Session, st: Statement, ln: StatementLine, posting_id: uuid.UUID, kind: str, reason: str | None) -> None:
    db.add(
        StatementLineLink(
            statement_line_id=ln.id, posting_id=posting_id, statement_id=st.id, link_kind=kind, override_reason=reason
        )
    )
    ledger.add_evidence(db, posting_id, "statement_reconciled", statement_line_id=ln.id)
    db.flush()


def _leg(db: Session, event_id: uuid.UUID, leaf_id: uuid.UUID, amount: Decimal) -> Posting:
    """The posting the new event made on this statement's account (C5: one row ↔ one leg)."""
    jids = select(EventJournalLink.journal_id).where(EventJournalLink.event_id == event_id)
    p = db.scalar(
        select(Posting)
        .where(
            Posting.journal_id.in_(jids),
            Posting.ledger_account_id == leaf_id,
            Posting.amount == amount,
            Posting.line_role == "cash_movement",
        )
        .order_by(Posting.id.desc())
        .limit(1)
    )
    if p is None:
        raise Unprocessable("posting_leg_missing", "The entry didn't touch this statement's account as expected.")
    return p


def _remember(db: Session, fa: FinancialAccount, ln: StatementLine, treatment: dict) -> None:
    """FR-IMP-13: the owner's decision becomes a proposal (never automatic) for the same description next time.
    Only stable, description-level treatments are remembered, never matches or one-off links."""
    if treatment["action"] == "spend":  # Phase 3 (FR-TXN-04): owner-confirmed merchant → category
        cat = (treatment.get("params") or {}).get("category_code")
        if cat and cat != "5599":
            from finsight.spending.service import remember as remember_merchant

            try:
                remember_merchant(db, (treatment["params"].get("merchant") or ln.description), cat)
            except AppError:
                pass
    if treatment["action"] not in ("spend", "charge", "income_other", "refund"):
        return
    key = proposals.normalise(ln.description)
    rule = db.scalar(
        select(DescriptionRule).where(
            DescriptionRule.financial_account_id == fa.id,
            DescriptionRule.direction == ln.direction,
            DescriptionRule.normalised_description == key,
        )
    )
    if rule:
        rule.treatment = treatment
    else:
        db.add(
            DescriptionRule(
                financial_account_id=fa.id, direction=ln.direction, normalised_description=key, treatment=treatment
            )
        )


def ledger_check(db: Session, st: Statement, fa: FinancialAccount) -> dict:
    """After posting: Finsight's balance for the account at period end vs the printed closing. Shown, never plugged."""
    if st.period_end is None or st.closing_balance is None:
        return {"status": "n/a", "detail": "No printed closing balance to compare with."}
    bal = ledger.balance(db, fa.ledger_account_id, as_of=st.period_end)
    mine = -bal if fa.kind in ("credit_card", "bnpl", "loan") else bal
    diff = st.closing_balance - mine
    return {
        "status": "agrees" if diff == 0 else "differs",
        "finsight_balance": str(mine),
        "statement_closing": str(st.closing_balance),
        "difference": str(diff),
        "detail": "Finsight agrees with the statement."
        if diff == 0
        else "Finsight's balance differs from the statement — usually entries outside the statement (e.g. manual "
        "entries not on it, or a missing earlier statement). Nothing was adjusted.",
    }


def reject_statement(db: Session, st: Statement, reason: str) -> Statement:
    _staged(st)
    st.status = "rejected"
    audit(db, "statement_rejected", statement_id=st.id, reason=reason)
    doc = db.get(Document, st.document_id) if st.document_id else None
    if doc:
        doc.status = "rejected"
        drop_work_copy(doc)  # C1
    db.flush()
    return st


# ================================================================== controlled correction (INV-09b, AT-154)
def correct_line(db: Session, ln: StatementLine, action: str, params: dict, reason: str) -> StatementLine:
    """Repair an imported row after posting, in one audited step:
    - row ATTACHED to an existing entry (matched/duplicate) → unmatch, then apply the new decision (rematch or new);
    - row that CREATED its entry → reverse that entry and post the corrected replacement in one correction group.
    A plain reversal of statement-reconciled cash stays refused everywhere else."""
    from finsight.imports.actions import execute
    from finsight.transactions.service import reverse_event

    if not reason or len(reason.strip()) < 5:
        raise Unprocessable("reason_required", "Say what was wrong with this row.")
    if action not in ACTIONS:
        raise Unprocessable("action_invalid", "Choose what this row really is.")
    st = get_statement(db, ln.statement_id)
    if st.status != "posted" or ln.state != "posted":
        raise Conflict("line_not_posted", "Only posted rows are corrected this way; edit staged rows directly.")
    lk = db.get(StatementLineLink, ln.id)
    fa = db.get(FinancialAccount, st.financial_account_id)
    old_posting = db.get(Posting, lk.posting_id)
    group = uuid.uuid7()
    if lk.link_kind == "created":
        ev_id = old_posting.event_id
        jids = select(EventJournalLink.journal_id).where(EventJournalLink.event_id == ev_id)
        others = db.scalars(
            select(StatementLineLink).where(
                StatementLineLink.posting_id.in_(select(Posting.id).where(Posting.journal_id.in_(jids))),
                StatementLineLink.statement_id != st.id,
            )
        ).all()
        if others:
            raise Conflict(
                "evidenced_elsewhere",
                "Another statement also points at this transaction. Correct the "
                "row there first (unmatch it), then correct this one.",
            )
        db.delete(lk)
        db.flush()
        reverse_event(
            db, ev_id, f"Statement correction: {reason}", ln.txn_date, correction_group_id=group, allow_reconciled=True
        )
    else:
        db.delete(lk)
        db.flush()
        _restore_evidence(db, old_posting.id, reason)
    with ledger.posting_source("import"):
        ln.decision = {"action": action, "params": params, "override_reason": None}
        if action == "attach":
            pid = uuid.UUID(params["posting_id"])
            _check_attach(db, st, fa, ln, pid)
            _link(
                db, st, ln, pid, params.get("link_kind") if params.get("link_kind") == "duplicate" else "matched", None
            )
            ln.event_id = db.get(Posting, pid).event_id
        else:
            ev = execute(db, action, params, fa, ln)
            p = _leg(db, ev.id, fa.ledger_account_id, proposals.signed(ln))
            _link(db, st, ln, p.id, "created", None)
            ln.event_id = ev.id
    audit(
        db,
        "statement_line_corrected",
        line_id=ln.id,
        old_posting_id=old_posting.id,
        old_link=lk.link_kind,
        new_action=action,
        reason=reason,
        correction_group_id=group,
    )
    st.ledger_check = ledger_check(db, st, fa)
    db.flush()
    return ln


def _restore_evidence(db: Session, posting_id: uuid.UUID, reason: str) -> None:
    """After unmatching: still evidenced by another statement → stays reconciled; otherwise back to unverified."""
    still = db.scalar(select(StatementLineLink.statement_line_id).where(StatementLineLink.posting_id == posting_id))
    ledger.add_evidence(
        db,
        posting_id,
        "statement_reconciled" if still else "unverified_manual",
        statement_line_id=still,
        reason=f"unmatched: {reason}",
    )
