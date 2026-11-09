"""Background extraction (design §6, ADR-0005): a Postgres job table, one worker process, one job at a time.

- Claim: `FOR UPDATE SKIP LOCKED`; a running job whose lease expired (worker crashed) is claimed again.
- Lease: 90 s, renewed every 30 s by a heartbeat thread with its own connection.
- Retries: up to `max_attempts`, exponential backoff, for TRANSIENT failures only (OCR crash/timeout, AI 429/5xx).
  A statement that doesn't validate is an outcome, not an error, and is never retried.
- Cancel: `cancel_requested` is checked between stages and while OCR runs (the subprocess is killed).
- Sweep: decrypted working copies idle for 14 days are deleted (C1)."""

import logging
import threading
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from finsight.core.db import session_factory
from finsight.core.errors import AppError
from finsight.imports import extract, files, ocr
from finsight.imports.models import Document, ImportJob, Statement

log = logging.getLogger("finsight.worker")
LEASE = timedelta(seconds=90)
HEARTBEAT_S = 30


class Transient(Exception):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def claim(db: Session) -> ImportJob | None:
    job = db.scalar(
        select(ImportJob)
        .where(
            ((ImportJob.state == "queued") & (ImportJob.run_after <= text("now()")))
            | ((ImportJob.state == "running") & (ImportJob.lease_until < text("now()")))
        )
        .order_by(ImportJob.run_after, ImportJob.created_at)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if job is None:
        return None
    if job.attempts >= job.max_attempts:  # crashed on its last attempt
        job.state, job.error_code, job.finished_at = "failed", "worker_lost", _now()
        _doc_failed(db, job, "worker_lost", "Extraction stopped unexpectedly too many times.")
        db.commit()
        return None
    job.state, job.attempts, job.lease_until = "running", job.attempts + 1, _now() + LEASE
    job.started_at = job.started_at or _now()
    db.commit()
    return job


def cancel_requested(job_id) -> bool:
    db = session_factory()()
    try:
        return bool(db.scalar(select(ImportJob.cancel_requested).where(ImportJob.id == job_id)))
    finally:
        db.close()


class _Heartbeat(threading.Thread):
    def __init__(self, job_id):
        super().__init__(daemon=True)
        self.job_id, self.stop = job_id, threading.Event()

    def run(self):
        while not self.stop.wait(HEARTBEAT_S):
            db = session_factory()()
            try:
                db.execute(update(ImportJob).where(ImportJob.id == self.job_id).values(lease_until=_now() + LEASE))
                db.commit()
            finally:
                db.close()


def run_one() -> bool:
    """Claim and run one job. → False when the queue is empty."""
    db = session_factory()()
    try:
        job = claim(db)
        if job is None:
            return False
        hb = _Heartbeat(job.id)
        hb.start()
        try:
            _run(db, job)
        finally:
            hb.stop.set()
        return True
    finally:
        db.close()


def _run(db: Session, job: ImportJob) -> None:
    doc = db.get(Document, job.document_id)
    try:
        if job.cancel_requested:
            raise ocr.OcrCancelled()
        doc.status = "extracting"
        db.commit()
        if job.stage == "extract":
            process(db, doc, job)
        else:
            from finsight.imports import ai

            ai.process(db, doc, job)
        job.state, job.finished_at, job.lease_until = "succeeded", _now(), None
        db.commit()
    except ocr.OcrCancelled:
        db.rollback()
        job.state, job.finished_at, job.error_code = "cancelled", _now(), "cancelled"
        doc.status = "cancelled"
        db.commit()
    except (ocr.OcrFailed, Transient) as e:
        db.rollback()
        job.error_code, job.error_detail = "transient", str(e)[:500]
        if job.attempts < job.max_attempts:
            job.state, job.lease_until = "queued", None
            job.run_after = _now() + timedelta(seconds=10 * 2 ** (job.attempts - 1))
            doc.status = "uploaded"
        else:
            job.state, job.finished_at = "failed", _now()
            _doc_failed(
                db, job, "extraction_failed", "Extraction kept failing. You can retry or enter the rows by hand."
            )
        db.commit()
    except ocr.OcrUnavailable as e:
        db.rollback()
        job.state, job.finished_at, job.error_code, job.error_detail = "failed", _now(), "ocr_unavailable", str(e)
        _doc_failed(db, job, "ocr_unavailable", str(e))
        db.commit()
    except AppError as e:  # an expected refusal (AI refused the request, too many pages, AI turned off): owner decides
        db.rollback()
        job.state, job.finished_at, job.error_code, job.error_detail = "failed", _now(), e.code, str(e.detail)[:500]
        _doc_failed(db, job, e.code, str(e.detail))
        db.commit()
    except Exception as e:  # unexpected: record it, never leave the job running
        # type only: exception text/tracebacks can carry statement content, which never goes to routine logs
        log.error("import job %s failed: %s", job.id, type(e).__name__)
        db.rollback()
        job.state, job.finished_at, job.error_code = "failed", _now(), "internal_error"
        job.error_detail = f"{type(e).__name__}"[:200]
        _doc_failed(db, job, "internal_error", "Something went wrong while reading this document.")
        db.commit()


def _doc_failed(db: Session, job: ImportJob, code: str, detail: str) -> None:
    doc = db.get(Document, job.document_id)
    if doc:
        doc.status, doc.error_code, doc.error_detail = "failed", code, detail


def process(db: Session, doc: Document, job: ImportJob) -> None:
    """T0–T2 extraction, then staging or routing (drift / unknown → AI consent or manual)."""
    from finsight.imports import service
    from finsight.imports.ai import ai_allowed, unknown_layout_mode

    data = files.read(doc.work_key or doc.storage_key)
    res = extract.extract(doc.mime, data, cancelled=lambda: cancel_requested(job.id))
    doc.tier = res.tier
    doc.notes = {
        **(doc.notes or {}),
        "outcome": res.outcome,
        "ocr_language": res.ocr_language,
        "parse_error": res.error,
    }
    if res.parser:
        doc.parser_id, doc.parser_version = res.parser.id, res.parser.version
        doc.kind = {
            "bank": "bank_statement",
            "card": "card_statement",
            "ewallet": "ewallet_statement",
            "payslip": "payslip",
        }.get(res.parser.statement_type, "unknown")
    if res.detection:
        doc.layout_signature = res.detection.signature
    if res.payslip is not None:
        from finsight.imports import payslips

        doc.kind = "payslip"
        ps = payslips.stage(db, doc, res.payslip, res.tier)
        doc.status = "drift" if res.outcome == "drift" or _figures_failed(ps.validation) else "staged"
    elif res.statement is not None:
        st = service.stage(db, doc, res.statement, res.parser.profile, res.tier)
        # FR-IMP-04f: a known parser whose layout changed or whose result doesn't validate → drift (stop, ask)
        doc.status = "drift" if res.outcome == "drift" or _figures_failed(st.validation) else "staged"
    elif res.outcome == "drift":
        doc.status = "drift"
    elif ai_allowed(db) and unknown_layout_mode(db) == "auto":
        db.add(ImportJob(document_id=doc.id, stage="ai_extract"))
        doc.status = "uploaded"
    elif ai_allowed(db):
        doc.status = "awaiting_ai_consent"
    else:
        doc.status = "needs_manual"  # AI off → T4 (never any outbound call, AT-78)
    doc.last_activity_at = _now()
    db.flush()


OWNER_CHOICES = {"account_assigned", "income_source", "labels_mapped", "pay_period"}


def _figures_failed(validation: list[dict]) -> bool:
    """Drift = the figures don't check out. A missing choice (which account / employer) is not a layout problem."""
    return any(c["status"] == "fail" and c["check"] not in OWNER_CHOICES for c in validation)


def request_cancel(db: Session, doc: Document) -> None:
    for job in db.scalars(
        select(ImportJob).where(ImportJob.document_id == doc.id, ImportJob.state.in_(("queued", "running")))
    ):
        job.cancel_requested = True
        if job.state == "queued":
            job.state, job.finished_at = "cancelled", _now()
            doc.status = "cancelled"
    db.flush()


def retry(db: Session, doc: Document) -> ImportJob:
    from finsight.core.errors import Conflict

    if doc.status not in ("failed", "cancelled", "needs_manual", "drift"):
        raise Conflict("retry_not_allowed", "This document isn't waiting for a retry.")
    if db.scalar(select(Statement.id).where(Statement.document_id == doc.id, Statement.status == "posted")):
        raise Conflict("document_posted", "This document is already posted.")
    from finsight.imports.models import PayslipImport

    if db.scalar(select(PayslipImport.id).where(PayslipImport.document_id == doc.id, PayslipImport.status == "posted")):
        raise Conflict("document_posted", "This document is already posted.")
    for st in db.scalars(select(Statement).where(Statement.document_id == doc.id, Statement.status == "staged")):
        db.delete(st)
    for ps in db.scalars(
        select(PayslipImport).where(PayslipImport.document_id == doc.id, PayslipImport.status == "staged")
    ):
        db.delete(ps)
    job = ImportJob(document_id=doc.id, stage="extract")
    db.add(job)
    doc.status, doc.error_code, doc.error_detail = "uploaded", None, None
    db.flush()
    return job


def sweep(db: Session, now: datetime | None = None) -> int:
    """C1: delete decrypted working copies idle for WORK_IDLE_DAYS (the encrypted original stays as evidence)."""
    cutoff = (now or _now()) - timedelta(days=files.WORK_IDLE_DAYS)
    n = 0
    for doc in db.scalars(select(Document).where(Document.work_key.is_not(None), Document.last_activity_at < cutoff)):
        files.delete(doc.work_key)
        doc.work_key = None
        n += 1
    db.flush()
    return n


def worker_loop(once: bool = False, idle_s: float = 2.0) -> None:
    import finsight.models  # noqa: F401  every table registered before the first query (cf. D-10)

    last_sweep = 0.0
    while True:
        try:
            did = run_one()
        except Exception as e:  # a broken job must never stop the worker; the job keeps its lease and is retried
            log.error("worker iteration failed: %s", type(e).__name__)
            did = False
        if time.monotonic() - last_sweep > 3600:
            db = session_factory()()
            try:
                if n := sweep(db):
                    log.info("swept %d working copies", n)
                db.commit()
            finally:
                db.close()
            last_sweep = time.monotonic()
        if once and not did:
            return
        if not did:
            time.sleep(idle_s)
