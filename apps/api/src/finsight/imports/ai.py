"""T3 Claude fallback (design §5). Off by default.

- One gate: every outbound call goes through `_provider()`, which refuses unless the server allows AI
  (FINSIGHT_AI_ENABLED + API key) AND the owner switched it on. AI off = the client is never constructed (AT-78).
- Unknown layout: `unknown_layout_ai = ask` (default) waits for consent; `auto` may send it.
- Known layout that drifted: NEVER sent without explicit per-document approval, even on `auto` (FR-IMP-04f, AT-121).
- Claude only extracts. Its output is schema-validated, then validated exactly like a parser's, then staged for
  review. Claude never posts, matches or computes balances (FR-IMP-04c).
- Provider-swappable (FR-IMP-17): anything implementing `ExtractionProvider`."""

import base64
from datetime import UTC, datetime
from typing import Protocol

from pydantic import ValidationError
from sqlalchemy.orm import Session

from finsight.core.config import get_settings
from finsight.core.errors import Conflict, Unprocessable
from finsight.imports import files
from finsight.imports.models import Document, ImportJob
from finsight.imports.schema import ExtractedStatement, Profile
from finsight.settings.service import ai_available_on_server, get_setting

PROMPT = (
    "Extract this Malaysian bank, credit card or eWallet statement into the record_statement tool. "
    "Copy figures exactly as printed. Amounts are positive with a debit/credit direction. Use null for anything "
    "not printed; never estimate, total or infer values. Include every transaction row with its page number. "
    "Report the account number's last 4 digits only. Put printed summary totals in `printed`."
)


class ExtractionProvider(Protocol):
    name: str

    def extract_statement(self, data: bytes, mime: str) -> tuple[dict, dict]: ...  # (tool input, usage)


class ClaudeProvider:
    name = "anthropic"

    def __init__(self, api_key: str, model: str):
        import anthropic

        self.client, self.model = anthropic.Anthropic(api_key=api_key, max_retries=0, timeout=180), model

    def extract_statement(self, data: bytes, mime: str) -> tuple[dict, dict]:
        import anthropic

        block = (
            {
                "type": "document",
                "source": {"type": "base64", "media_type": "application/pdf", "data": base64.b64encode(data).decode()},
            }
            if mime == "application/pdf"
            else {
                "type": "image",
                "source": {"type": "base64", "media_type": mime, "data": base64.b64encode(data).decode()},
            }
        )
        try:
            msg = self.client.messages.create(
                model=self.model,
                max_tokens=16000,
                tools=[
                    {
                        "name": "record_statement",
                        "description": "Record the extracted statement.",
                        "input_schema": ExtractedStatement.model_json_schema(),
                    }
                ],
                tool_choice={"type": "tool", "name": "record_statement"},
                messages=[{"role": "user", "content": [block, {"type": "text", "text": PROMPT}]}],
            )
        except (anthropic.RateLimitError, anthropic.InternalServerError, anthropic.APIConnectionError) as e:
            from finsight.imports.jobs import Transient

            raise Transient(f"AI provider unavailable: {type(e).__name__}") from e
        tool = next((b for b in msg.content if b.type == "tool_use"), None)
        usage = {"in": msg.usage.input_tokens, "out": msg.usage.output_tokens}
        return (tool.input if tool else {}), usage


_test_provider: ExtractionProvider | None = None


def set_provider_for_tests(p: ExtractionProvider | None) -> None:
    global _test_provider
    _test_provider = p


def ai_allowed(db: Session) -> bool:
    return ai_available_on_server() and bool(get_setting(db, "ai_enabled"))


def unknown_layout_mode(db: Session) -> str:
    return get_setting(db, "unknown_layout_ai") or "ask"


def _provider(db: Session) -> ExtractionProvider:
    """The ONLY way to obtain a client. Refuses when AI is off."""
    if not ai_allowed(db):
        raise Conflict("ai_disabled", "AI is turned off, so nothing is sent to Claude.")
    if _test_provider is not None:
        return _test_provider
    s = get_settings()
    return ClaudeProvider(s.anthropic_api_key, s.ai_extraction_model)


def consent(db: Session, doc: Document, approve: bool) -> Document:
    if doc.status not in ("drift", "awaiting_ai_consent", "needs_manual"):
        raise Conflict("ai_consent_not_needed", "This document isn't waiting for a decision about Claude.")
    if approve and not ai_allowed(db):
        raise Conflict("ai_disabled", "AI is turned off, so nothing can be sent to Claude.")
    doc.ai_consent = "approved" if approve else "declined"
    doc.ai_consent_at = datetime.now(UTC)
    from finsight.imports.service import audit

    audit(db, "ai_consent", document_id=doc.id, decision=doc.ai_consent, pages=doc.page_count)
    if approve:
        db.add(ImportJob(document_id=doc.id, stage="ai_extract"))
        doc.status = "uploaded"
    else:
        doc.status = "needs_manual"
    db.flush()
    return doc


def _may_send(doc: Document, db: Session) -> None:
    drifted = bool(doc.parser_id) or (doc.notes or {}).get("outcome") == "drift"
    if doc.ai_consent == "approved":
        return
    if drifted:
        raise Conflict("ai_consent_required", "This layout is known; it is only sent to Claude with your approval.")
    if unknown_layout_mode(db) != "auto":
        raise Conflict("ai_consent_required", "Unknown layouts are sent to Claude only after you approve.")


def profile_for(st: ExtractedStatement) -> Profile:
    """Checks for a T3 result follow the figures Claude says are printed; at least the same bar as a parser."""
    return Profile(
        opening_closing=st.opening_balance is not None and st.closing_balance is not None,
        running_balance=bool(st.lines) and all(ln.running_balance is not None for ln in st.lines),
        debit_credit_totals=st.printed.debit_total is not None and st.printed.credit_total is not None,
        row_count=st.printed.row_count is not None,
        page_numbers=st.printed.pages_total is not None,
        components=sorted(st.printed.components),
    )


def usage_this_month(db: Session) -> dict:
    """NFR-AI-03: tokens used by T3 jobs this calendar month (server time zone), the cap, and cost if priced."""
    from decimal import Decimal

    from sqlalchemy import func, select

    from finsight.core.clock import today

    start = today().replace(day=1)
    tin, tout = db.execute(
        select(
            func.coalesce(func.sum(ImportJob.ai_tokens_in), 0), func.coalesce(func.sum(ImportJob.ai_tokens_out), 0)
        ).where(ImportJob.created_at >= start)
    ).one()
    from finsight.assistant.service import tokens_this_month

    cin, cout = tokens_this_month(db, start)  # CR-009: one monthly cap covers extraction and the assistant
    tin, tout = int(tin) + cin, int(tout) + cout
    s = get_settings()
    cost = None
    if s.ai_price_input_per_mtok and s.ai_price_output_per_mtok:
        cost = str(
            (Decimal(tin) * Decimal(s.ai_price_input_per_mtok) + Decimal(tout) * Decimal(s.ai_price_output_per_mtok))
            / Decimal(1_000_000)
        )
    cap = int(get_setting(db, "ai_monthly_token_cap") or 0)
    return {
        "tokens_in": int(tin),
        "tokens_out": int(tout),
        "tokens": int(tin) + int(tout),
        "cap": cap,
        "cost_usd": cost,
        "model": s.ai_extraction_model,
        "chat_model": s.ai_chat_model,
        "chat_tokens": cin + cout,
    }


def process(db: Session, doc: Document, job: ImportJob) -> None:
    from finsight.imports import service

    _may_send(doc, db)
    if doc.mime == "text/csv":
        raise Unprocessable("ai_not_for_csv", "CSV files are read locally only.")
    if doc.ai_result:  # NFR-AI-04: already extracted once — reuse, never re-send the document
        st = ExtractedStatement.model_validate(doc.ai_result)
        service.stage(db, doc, st, profile_for(st), "T3")
        doc.tier, doc.status = "T3", "staged"
        db.flush()
        return
    used = usage_this_month(db)
    if used["tokens"] >= used["cap"]:
        doc.status, doc.error_code = "needs_manual", "ai_cap_reached"
        doc.error_detail = (
            f"This month's AI limit ({used['cap']:,} tokens) is reached, so nothing was sent. "
            "Enter the rows by hand, or raise the limit in Settings."
        )
        db.flush()
        return
    provider = _provider(db)
    data = files.read(doc.work_key or doc.storage_key)  # decrypted pages only; the PDF password is never sent
    st = None
    for _attempt in range(2):  # invalid structured output → one retry, then manual (AT-23/24)
        raw, usage = provider.extract_statement(data, doc.mime)
        doc.ai_calls += 1
        job.ai_tokens_in = (job.ai_tokens_in or 0) + usage.get("in", 0)
        job.ai_tokens_out = (job.ai_tokens_out or 0) + usage.get("out", 0)
        try:
            st = ExtractedStatement.model_validate(raw)
            break
        except ValidationError as e:
            doc.notes = {**(doc.notes or {}), "ai_invalid_output": str(e)[:500]}
    doc.tier = "T3"
    if st is None:
        doc.status = "needs_manual"
        doc.ai_consent = "none"  # sending it again needs a fresh, explicit approval
        db.flush()
        return
    doc.ai_result = st.model_dump(mode="json")
    service.stage(db, doc, st, profile_for(st), "T3")  # reviewed like any other statement; never trusted
    doc.status = "staged"
    db.flush()
