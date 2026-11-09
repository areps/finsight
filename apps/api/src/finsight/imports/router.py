"""HTTP routes: documents, statements and review (Phase 2). Every route needs a session; writes need CSRF.
Documents are served only through these authenticated `no-store` endpoints with opaque IDs (AT-127)."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, Header, Query, UploadFile
from fastapi.responses import Response
from pydantic import Field
from sqlalchemy import select

from finsight.core.errors import NotFound, Unprocessable
from finsight.core.http import DB, In, idempotent
from finsight.core.money import Money
from finsight.imports import ai, files, jobs, passwords, verification
from finsight.imports import service as svc
from finsight.imports.models import Document, ImportJob, Statement, StatementLine, StatementLineLink
from finsight.security.deps import protected
from finsight.settings import ai_provider
from finsight.settings.service import get_setting

router = APIRouter(dependencies=protected)


def job_out(j: ImportJob) -> dict:
    return {
        "id": str(j.id),
        "stage": j.stage,
        "state": j.state,
        "attempts": j.attempts,
        "error_code": j.error_code,
        "created_at": j.created_at.isoformat() if j.created_at else None,
    }


def doc_out(db, d: Document) -> dict:
    from finsight.imports.models import PayslipImport

    st = db.scalar(select(Statement).where(Statement.document_id == d.id).order_by(Statement.created_at.desc()))
    ps = db.scalar(
        select(PayslipImport).where(PayslipImport.document_id == d.id).order_by(PayslipImport.created_at.desc())
    )
    jl = db.scalars(select(ImportJob).where(ImportJob.document_id == d.id).order_by(ImportJob.created_at)).all()
    return {
        "id": str(d.id),
        "name": d.original_name,
        "kind": d.kind,
        "mime": d.mime,
        "size_bytes": d.size_bytes,
        "pages": d.page_count,
        "encrypted": d.encrypted,
        "working_copy": d.work_key is not None,
        "status": d.status,
        "tier": d.tier,
        "parser_id": d.parser_id,
        "account_id": str(d.financial_account_id) if d.financial_account_id else None,
        "ai_consent": d.ai_consent,
        "ai_calls": d.ai_calls,
        "error_code": d.error_code,
        "error_detail": d.error_detail,
        "notes": {k: x for k, x in (d.notes or {}).items() if k in ("outcome", "ocr_language", "parse_error")},
        "uploaded_at": d.uploaded_at.isoformat() if d.uploaded_at else None,
        "statement_id": str(st.id) if st else None,
        "payslip_id": str(ps.id) if ps else None,
        "jobs": [job_out(j) for j in jl],
        # page image pixels per bbox point: PDFs render at 1.5×; photos are shown as-is (OCR'd at 300 dpi)
        "bbox_scale": 1.5 if d.mime == "application/pdf" else 300 / 72,
    }


@router.post("/documents", status_code=201)
async def upload(
    db: DB,
    file: Annotated[UploadFile, File()],
    password: Annotated[str | None, Form()] = None,
    remember_password: Annotated[bool, Form()] = False,
    account_id: Annotated[uuid.UUID | None, Form()] = None,
    reading: Annotated[str | None, Form()] = None,
):
    data = await file.read(files.MAX_BYTES + 1)
    d = svc.upload(
        db,
        data=data,
        filename=file.filename or "upload",
        password=password or None,
        remember_password=remember_password,
        account_id=account_id,
        reading=reading,
    )
    return doc_out(db, d)


@router.get("/documents")
def list_documents(db: DB, limit: int = Query(50, le=200)):
    return [doc_out(db, d) for d in db.scalars(select(Document).order_by(Document.uploaded_at.desc()).limit(limit))]


@router.get("/documents/{doc_id}")
def get_document(doc_id: uuid.UUID, db: DB):
    return doc_out(db, svc.get_document(db, doc_id))


@router.delete("/documents/{doc_id}")
def delete_document(doc_id: uuid.UUID, db: DB):
    svc.delete_document(db, svc.get_document(db, doc_id))
    return {"ok": True}


@router.get("/documents/{doc_id}/pages/{page}")
def page_image(doc_id: uuid.UUID, page: int, db: DB):
    png = svc.page_png(db, svc.get_document(db, doc_id), page)
    return Response(
        png, media_type="image/png", headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    )


class UnlockIn(In):
    password: str = Field(min_length=1, max_length=256)


@router.post("/documents/{doc_id}/unlock")
def unlock(doc_id: uuid.UUID, body: UnlockIn, db: DB):
    return doc_out(db, svc.unlock(db, svc.get_document(db, doc_id), body.password))


@router.post("/documents/{doc_id}/cancel")
def cancel(doc_id: uuid.UUID, db: DB):
    d = svc.get_document(db, doc_id)
    jobs.request_cancel(db, d)
    return doc_out(db, d)


@router.post("/documents/{doc_id}/retry")
def retry(doc_id: uuid.UUID, db: DB):
    d = svc.get_document(db, doc_id)
    jobs.retry(db, d)
    return doc_out(db, d)


class ConsentIn(In):
    approve: bool


@router.post("/documents/{doc_id}/ai-consent")
def ai_consent(doc_id: uuid.UUID, body: ConsentIn, db: DB):
    return doc_out(db, ai.consent(db, svc.get_document(db, doc_id), body.approve))


class ManualIn(In):
    account_id: uuid.UUID
    period_start: dt.date | None = None
    period_end: dt.date | None = None
    opening_balance: Money | None = None
    closing_balance: Money | None = None


@router.post("/documents/{doc_id}/manual-statement", status_code=201)
def manual_statement(doc_id: uuid.UUID, body: ManualIn, db: DB):
    """T4: enter the rows by hand for a document nobody could read (or the owner chose not to send to Claude)."""
    from finsight.imports.schema import ExtractedStatement, Profile

    d = svc.get_document(db, doc_id)
    if d.status not in ("needs_manual", "drift", "failed", "awaiting_ai_consent", "cancelled"):
        raise Unprocessable("manual_not_needed", "This document already has extracted rows to review.")
    d.financial_account_id = body.account_id
    est = ExtractedStatement(
        statement_type="bank",
        period_start=body.period_start,
        period_end=body.period_end,
        opening_balance=body.opening_balance,
        closing_balance=body.closing_balance,
    )
    prof = Profile(opening_closing=body.opening_balance is not None and body.closing_balance is not None)
    st = svc.stage(db, d, est, prof, "T4")
    d.status, d.tier = "staged", "T4"
    db.flush()
    return statement_out(db, st)


# ------------------------------------------------------------------ statements & review
def line_out(db, ln: StatementLine) -> dict:
    lk = db.get(StatementLineLink, ln.id)
    return {
        "id": str(ln.id),
        "line_no": ln.line_no,
        "page": ln.page,
        "bbox": ln.bbox,
        "raw_text": ln.raw_text,
        "txn_date": ln.txn_date.isoformat(),
        "posting_date": ln.posting_date.isoformat() if ln.posting_date else None,
        "description": ln.description,
        "amount": ln.amount,
        "direction": ln.direction,
        "running_balance": ln.running_balance,
        "line_type": ln.line_type,
        "original_currency": ln.original_currency,
        "original_amount": ln.original_amount,
        "card": ln.card,
        "owner_check": ln.owner_check,
        "changed_fields": verification.changed_fields(ln),
        # FR-FX-01/02: rate derived from the statement's own figures (settled MYR ÷ original), never a market rate
        "fx_rate_derived": str((ln.amount / ln.original_amount).quantize(Decimal("0.0001")))
        if ln.original_amount
        else None,
        "tier": ln.tier,
        "state": ln.state,
        "edited": ln.edited,
        "extracted": ln.extracted,
        "proposal": ln.proposal,
        "decision": ln.decision,
        "removed_reason": ln.removed_reason,
        "event_id": str(ln.event_id) if ln.event_id else None,
        "link": {"posting_id": str(lk.posting_id), "kind": lk.link_kind} if lk else None,
    }


def statement_out(db, st: Statement) -> dict:
    lines = svc.lines_of(db, st, include_removed=True)
    open_ = [ln for ln in lines if ln.state in ("staged", "duplicate")]
    return {
        "id": str(st.id),
        "document_id": str(st.document_id) if st.document_id else None,
        "account_id": str(st.financial_account_id) if st.financial_account_id else None,
        "statement_type": st.statement_type,
        "period_start": st.period_start.isoformat() if st.period_start else None,
        "period_end": st.period_end.isoformat() if st.period_end else None,
        "issue_date": st.issue_date.isoformat() if st.issue_date else None,
        "due_date": st.due_date.isoformat() if st.due_date else None,
        "opening_balance": st.opening_balance,
        "closing_balance": st.closing_balance,
        "account_masked": st.account_masked,
        "printed": {k: x for k, x in st.printed.items() if not k.startswith("_")},
        "tier": st.tier,
        "status": st.status,
        "readiness": st.readiness,
        "reconciliation_status": st.reconciliation_status,
        "exception": {
            "reason": st.exception_reason,
            "difference": st.exception_difference,
            "approved_at": st.exception_approved_at.isoformat() if st.exception_approved_at else None,
        }
        if st.reconciliation_status == "exception_approved"
        else None,
        "difference": st.exception_difference,
        "validation": st.validation,
        "ledger_check": st.ledger_check,
        "probable_redownload_of": str(st.probable_redownload_of) if st.probable_redownload_of else None,
        "counts": {
            "rows": sum(ln.state != "removed" for ln in lines),
            "duplicates": sum(ln.state == "duplicate" for ln in lines),
            "need_decision": sum(1 for ln in open_ if not svc._treatment(ln)),
            "posted": sum(ln.state == "posted" for ln in lines),
        },
        "owner_validation": verification.progress(db, st),
        "owner_header_check": st.owner_header_check,
        "cards": _cards(lines),
        "lines": [line_out(db, ln) for ln in lines],
    }


def _cards(lines: list[StatementLine]) -> list[dict]:
    """G2 condition 3: one combined card liability, but each card's own rows and totals stay visible."""
    out: dict[str, dict] = {}
    for ln in lines:
        if ln.card is None or ln.state == "removed":
            continue
        c = out.setdefault(ln.card, {"card": ln.card, "rows": 0, "debits": Decimal("0.00"), "credits": Decimal("0.00")})
        c["rows"] += 1
        c["debits" if ln.direction == "debit" else "credits"] += ln.amount
    return list(out.values())


@router.get("/statements")
def list_statements(db: DB, account_id: uuid.UUID | None = None):
    q = select(Statement).order_by(Statement.period_end.desc().nulls_last(), Statement.created_at.desc())
    if account_id:
        q = q.where(Statement.financial_account_id == account_id)
    return [{k: x for k, x in statement_out(db, st).items() if k != "lines"} for st in db.scalars(q)]


@router.get("/statements/{st_id}")
def get_statement(st_id: uuid.UUID, db: DB):
    return statement_out(db, svc.get_statement(db, st_id))


class HeaderPatch(In):
    financial_account_id: uuid.UUID | None = None
    period_start: dt.date | None = None
    period_end: dt.date | None = None
    opening_balance: Money | None = None
    closing_balance: Money | None = None
    issue_date: dt.date | None = None
    due_date: dt.date | None = None


@router.patch("/statements/{st_id}")
def patch_statement(st_id: uuid.UUID, body: HeaderPatch, db: DB):
    st = svc.edit_header(db, svc.get_statement(db, st_id), body.model_dump(exclude_unset=True))
    return statement_out(db, st)


class LineIn(In):
    txn_date: dt.date
    posting_date: dt.date | None = None
    description: str = Field(min_length=1, max_length=500)
    amount: Money = Field(gt=Decimal("0"))
    direction: Literal["debit", "credit"]
    running_balance: Money | None = None
    line_type: str = "other"
    page: int | None = None


@router.post("/statements/{st_id}/lines", status_code=201)
def add_line(st_id: uuid.UUID, body: LineIn, db: DB):
    st = svc.get_statement(db, st_id)
    svc.add_line(db, st, body.model_dump())
    return statement_out(db, st)


def _line(db, line_id: uuid.UUID) -> StatementLine:
    ln = db.get(StatementLine, line_id)
    if ln is None:
        raise NotFound("line_not_found", "That statement row doesn't exist.")
    return ln


class LinePatch(In):
    txn_date: dt.date | None = None
    posting_date: dt.date | None = None
    description: str | None = Field(None, min_length=1, max_length=500)
    amount: Money | None = Field(None, gt=Decimal("0"))
    direction: Literal["debit", "credit"] | None = None
    running_balance: Money | None = None
    line_type: str | None = None
    card: str | None = Field(None, max_length=40)


@router.patch("/statement-lines/{line_id}")
def patch_line(line_id: uuid.UUID, body: LinePatch, db: DB):
    ln = svc.edit_line(db, _line(db, line_id), body.model_dump(exclude_unset=True))
    return statement_out(db, svc.get_statement(db, ln.statement_id))


class RemoveIn(In):
    reason: str = Field(min_length=3)


@router.post("/statement-lines/{line_id}/remove")
def remove_line(line_id: uuid.UUID, body: RemoveIn, db: DB):
    ln = _line(db, line_id)
    svc.remove_line(db, ln, body.reason)
    return statement_out(db, svc.get_statement(db, ln.statement_id))


class DecisionIn(In):
    action: str
    params: dict = Field(default_factory=dict)
    override_reason: str | None = None


@router.put("/statement-lines/{line_id}/decision")
def decide(line_id: uuid.UUID, body: DecisionIn, db: DB):
    ln = _line(db, line_id)
    svc.decide(db, ln, body.action, body.params, body.override_reason)
    return line_out(db, ln)


class CorrectIn(In):
    action: str
    params: dict = Field(default_factory=dict)
    reason: str = Field(min_length=5)


@router.post("/statement-lines/{line_id}/correct")
def correct(line_id: uuid.UUID, body: CorrectIn, db: DB):
    ln = svc.correct_line(db, _line(db, line_id), body.action, body.params, body.reason)
    return statement_out(db, svc.get_statement(db, ln.statement_id))


class PostIn(In):
    confirm_unanchored: bool = False
    exception_reason: str | None = None


# ------------------------------------------------------------------ owner validation (G2 condition 2)
class CheckIn(In):
    result: Literal["ok", "wrong"] | None
    fields: list[str] = Field(default_factory=list)
    note: str | None = Field(None, max_length=500)


@router.put("/statement-lines/{line_id}/check")
def check_line(line_id: uuid.UUID, body: CheckIn, db: DB):
    ln = verification.check_line(db, _line(db, line_id), body.result, body.fields, body.note)
    return statement_out(db, svc.get_statement(db, ln.statement_id))


class CheckRowsIn(In):
    page: int | None = None


@router.post("/statements/{st_id}/check-rows")
def check_rows(st_id: uuid.UUID, body: CheckRowsIn, db: DB):
    st = svc.get_statement(db, st_id)
    verification.check_rows(db, st, body.page)
    return statement_out(db, st)


@router.put("/statements/{st_id}/header-check")
def check_header(st_id: uuid.UUID, body: CheckIn, db: DB):
    st = verification.check_header(db, svc.get_statement(db, st_id), body.result, body.fields, body.note)
    return statement_out(db, st)


@router.post("/statements/{st_id}/owner-verify")
def owner_verify(st_id: uuid.UUID, db: DB):
    st = verification.verify(db, svc.get_statement(db, st_id))
    return statement_out(db, st)


@router.get("/imports/accuracy")
def accuracy(db: DB):
    return verification.accuracy_report(db)


@router.post("/statements/{st_id}/post")
def post_statement(st_id: uuid.UUID, body: PostIn, db: DB, idempotency_key: Annotated[str | None, Header()] = None):
    def run():
        st = svc.post_statement(
            db,
            svc.get_statement(db, st_id),
            confirm_unanchored=body.confirm_unanchored,
            exception_reason=body.exception_reason,
        )
        return statement_out(db, st)

    return idempotent(db, idempotency_key, {"post": str(st_id), **body.model_dump()}, run)


class RejectIn(In):
    reason: str = Field(min_length=3)


@router.post("/statements/{st_id}/reject")
def reject(st_id: uuid.UUID, body: RejectIn, db: DB):
    return statement_out(db, svc.reject_statement(db, svc.get_statement(db, st_id), body.reason))


@router.get("/imports/settings")
def import_settings(db: DB):
    return {
        "ai_allowed": ai.ai_allowed(db),
        "unknown_layout_ai": ai.unknown_layout_mode(db),
        "ai_usage": ai.usage_this_month(db),
        "remember_password_available": passwords.available(),
        "max_mb": files.MAX_BYTES // (1024 * 1024),
        "max_pages": files.MAX_PAGES,
        "document_reading": get_setting(db, "document_reading"),  # CR-010 default reading mode
        "ai_destination": ai_provider.destination(db, "document"),
        "ai_max_pages": ai.AI_MAX_PAGES,
    }


# ------------------------------------------------------------------ payslips (FR-INC-03..10)
def payslip_out(db, ps) -> dict:
    from finsight.imports import payslips

    return {
        "id": str(ps.id),
        "document_id": str(ps.document_id),
        "income_source_id": str(ps.income_source_id) if ps.income_source_id else None,
        "employer": ps.employer,
        "period_start": ps.period_start.isoformat() if ps.period_start else None,
        "period_end": ps.period_end.isoformat() if ps.period_end else None,
        "pay_date": ps.pay_date.isoformat() if ps.pay_date else None,
        "stated_gross": ps.stated_gross,
        "stated_total_deductions": ps.stated_total_deductions,
        "stated_net": ps.stated_net,
        "ytd": ps.ytd,
        "validation": ps.validation,
        "readiness": ps.readiness,
        "status": ps.status,
        "tier": ps.tier,
        "income_record_id": str(ps.income_record_id) if ps.income_record_id else None,
        "items": [
            {
                "id": str(i.id),
                "line_no": i.line_no,
                "side": i.side,
                "label": i.label,
                "type": i.type,
                "amount": i.amount,
                "page": i.page,
                "bbox": i.bbox,
                "raw_text": i.raw_text,
                "edited": i.edited,
                "extracted": i.extracted,
            }
            for i in payslips.items_of(db, ps)
        ],
    }


@router.get("/payslips/{ps_id}")
def get_payslip(ps_id: uuid.UUID, db: DB):
    from finsight.imports import payslips

    return payslip_out(db, payslips.get(db, ps_id))


class PayslipPatch(In):
    income_source_id: uuid.UUID | None = None
    period_start: dt.date | None = None
    period_end: dt.date | None = None
    pay_date: dt.date | None = None
    stated_gross: Money | None = None
    stated_total_deductions: Money | None = None
    stated_net: Money | None = None


@router.patch("/payslips/{ps_id}")
def patch_payslip(ps_id: uuid.UUID, body: PayslipPatch, db: DB):
    from finsight.imports import payslips

    return payslip_out(db, payslips.edit_header(db, payslips.get(db, ps_id), body.model_dump(exclude_unset=True)))


class ItemPatch(In):
    type: str | None = None
    amount: Money | None = Field(None, ge=Decimal("0"))


@router.patch("/payslip-items/{item_id}")
def patch_item(item_id: uuid.UUID, body: ItemPatch, db: DB):
    from finsight.imports import payslips
    from finsight.imports.models import PayslipImportItem

    it = db.get(PayslipImportItem, item_id)
    if it is None:
        raise NotFound("item_not_found", "That payslip line doesn't exist.")
    return payslip_out(db, payslips.edit_item(db, it, body.model_dump(exclude_unset=True)))


@router.post("/payslips/{ps_id}/post")
def post_payslip(ps_id: uuid.UUID, db: DB, idempotency_key: Annotated[str | None, Header()] = None):
    from finsight.imports import payslips

    return idempotent(
        db,
        idempotency_key,
        {"post_payslip": str(ps_id)},
        lambda: payslip_out(db, payslips.post(db, payslips.get(db, ps_id))),
    )


@router.post("/payslips/{ps_id}/reject")
def reject_payslip(ps_id: uuid.UUID, body: RejectIn, db: DB):
    from finsight.imports import payslips

    return payslip_out(db, payslips.reject(db, payslips.get(db, ps_id), body.reason))


@router.get("/data/completeness")
def data_completeness(db: DB):
    """FR-DATA-01..04: per account latest statement, missing periods, verified-as-of, pending review."""
    from finsight.core.clock import today
    from finsight.imports.completeness import overview

    return overview(db, today())
