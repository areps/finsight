"""RC1 controlled LIVE AI test (owner 2026-11-09). Skipped unless FINSIGHT_LIVE_AI=1 (run via scripts/live-ai-check.sh).

Real network calls to the configured Anthropic-compatible endpoint, against the disposable finsight_livecheck
database with SYNTHETIC data only (no personal statements). Every real response is recorded (endpoint, model,
response id, tokens) as evidence that the request reached the provider and the reply was processed. The key is
never printed or written anywhere."""

import io
import json
import os
import time
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select

pytestmark = pytest.mark.skipif(os.environ.get("FINSIGHT_LIVE_AI") != "1", reason="live AI test (opt-in)")

from finsight.accounts import service as accounts  # noqa: E402
from finsight.assistant import ask  # noqa: E402
from finsight.assistant import provider as providers  # noqa: E402
from finsight.assistant import service as chat  # noqa: E402
from finsight.assistant.models import ChatConfirmation, ChatProposal, ChatShareLog  # noqa: E402
from finsight.core.errors import AppError  # noqa: E402
from finsight.ledger.models import Journal  # noqa: E402
from finsight.transactions.models import TransactionEvent  # noqa: E402
from tests import synthetic as s  # noqa: E402

OUT = Path(os.environ.get("FINSIGHT_LIVE_EVIDENCE", "/dev/null"))
RECORD: list[dict] = []
D = lambda x: Decimal(str(x)).quantize(Decimal("0.01"))  # noqa: E731


def _write(entry: dict) -> None:
    RECORD.append(entry)
    if str(OUT) != "/dev/null":
        with OUT.open("a") as f:
            f.write(json.dumps(entry, default=str) + "\n")


@pytest.fixture
def live(monkeypatch, db, request):
    """Real provider; every outbound request + real response recorded (no key)."""
    from finsight.core.config import get_settings
    from finsight.settings import ai_provider
    from finsight.settings import service as settings

    monkeypatch.setenv("FINSIGHT_AI_ENABLED", "true")
    get_settings.cache_clear()
    assert get_settings().anthropic_api_key, "no API key configured (.env)"
    settings.patch_settings(db, {"ai_enabled": True})
    db.commit()
    providers.set_provider_for_tests(None)
    real = ai_provider.client
    calls: list[dict] = []

    def recording_client(**kw):
        c = real(**kw)
        create = c.messages.create

        def wrapped(**req):
            t = time.monotonic()
            r = create(**req)
            calls.append({"request": json.loads(json.dumps(req, default=str)), "id": r.id, "stop": r.stop_reason})
            _write(
                {
                    "test": request.node.name,
                    "endpoint": ai_provider.host(),
                    "model": req["model"],
                    "response_id": r.id,
                    "stop_reason": r.stop_reason,
                    "blocks": [b.type for b in r.content],
                    "tool_calls": [b.name for b in r.content if b.type == "tool_use"],
                    "tokens_in": r.usage.input_tokens,
                    "tokens_out": r.usage.output_tokens,
                    "seconds": round(time.monotonic() - t, 1),
                }
            )
            return r

        c.messages.create = wrapped
        return c

    monkeypatch.setattr(ai_provider, "client", recording_client)
    yield calls
    get_settings.cache_clear()


@pytest.fixture
def bank(db):
    b = accounts.create_account(
        db,
        kind="bank",
        nickname="Synthetic Bank",
        masked_number="1234",
        opening_balance=D(5000),
        opening_date=date(2026, 9, 30),
    )
    db.commit()
    return b


def outbound(calls: list[dict], since: int = 0) -> str:
    return json.dumps([c["request"] for c in calls[since:]])


def logs(db, sess, kind=None):
    q = select(ChatShareLog).where(ChatShareLog.session_id == sess.id)
    return [x for x in db.scalars(q) if kind is None or x.kind == kind]


def note(name: str, **kw) -> None:
    _write({"test": name, "observation": kw})


# ------------------------------------------------------------------ L1/L2 consent, real calculation tools
@pytest.mark.req("C-45-1", "FR-AI-02", "FR-AI-04")
def test_live_consent_then_a_fact_from_finsight_tools(db, live, bank):
    sess = chat.new_session(db, "ask")
    db.commit()
    m = ask.ask(db, sess.id, "What is my spendable cash right now? Use Finsight's tools.")
    db.commit()
    assert live, "no request reached the provider"
    assert "5000" not in outbound(live) and "5,000" not in outbound(live)  # nothing shared → no figures sent
    assert not m.answer["facts"]
    note("L1", pending=db.get(type(sess), sess.id).pending_scopes, interpretation=m.answer["interpretation"][:200])
    ask.set_records_consent(db, sess.id, ["position"], descriptions=False)
    db.commit()
    n = len(live)
    m = ask.ask(db, sess.id, "Now that you can see balances: what is my spendable cash? Cite the field.")
    db.commit()
    assert any(x.name == "get_position" for x in logs(db, sess, "records")), "Finsight's tool was not used"
    text = json.dumps(m.answer)
    assert "5,000" in text or "5000" in text, m.answer
    assert all(f.get("field") for f in m.answer["facts"])  # every shown fact passed the record+field check
    note("L2", facts=m.answer["facts"], not_checked=m.answer["not_checked"], calls=len(live) - n)


# ------------------------------------------------------------------ L3/L4 PDF + Excel + image, follow-ups, comparison
@pytest.mark.req("C-45-1", "FR-AI-01", "FR-AI-03")
def test_live_documents_pdf_excel_image_follow_up_and_comparison(db, live, bank):
    import openpyxl
    from PIL import Image, ImageDraw

    est = s.october_bank()
    sess = chat.new_session(db, "ask")
    db.commit()
    pdf = ask.attach(db, sess.id, data=s.render(est), filename="synthetic-statement.pdf")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Savings"
    ws.append(["Item", "Amount"])
    ws.append(["Emergency fund", 7500.00])
    ws.append(["Holiday", 1250.00])
    buf = io.BytesIO()
    wb.save(buf)
    xl = ask.attach(db, sess.id, data=buf.getvalue(), filename="synthetic-savings.xlsx")
    img = Image.new("RGB", (900, 300), "white")
    ImageDraw.Draw(img).text((30, 120), "SYNTHETIC RECEIPT   KEDAI KOPI   TOTAL RM 23.40", fill="black")
    ib = io.BytesIO()
    img.save(ib, "PNG")
    im = ask.attach(db, sess.id, data=ib.getvalue(), filename="synthetic-receipt.png")
    for a, content in ((pdf, False), (xl, False), (im, True)):
        ask.set_attachment_consent(db, a.id, figures=True, content=content)
    db.commit()
    m = ask.ask(
        db,
        sess.id,
        f"Compare documents {pdf.ref} and {xl.ref}: what is the statement's closing balance and the spreadsheet's "
        "Emergency fund amount? Which is larger?",
    )
    db.commit()
    shared = {x.name.split(":")[0] for x in logs(db, sess, "document")}
    assert {pdf.ref, xl.ref} <= shared, shared
    text = json.dumps(m.answer)
    closing = f"{est.closing:,.2f}"
    assert closing in text or str(est.closing) in text, (closing, m.answer)
    assert "7,500" in text or "7500" in text
    note("L3", findings=m.answer["document_findings"], interpretation=m.answer["interpretation"][:300])
    m2 = ask.ask(db, sess.id, "And what is the difference between those two amounts?")
    db.commit()
    diff = abs(Decimal("7500.00") - est.closing)
    assert f"{diff:,.2f}" not in json.dumps(m2.answer["facts"])  # the AI's own arithmetic is never a Finsight fact
    note("L4", facts=m2.answer["facts"], not_checked=m2.answer["not_checked"], interp=m2.answer["interpretation"][:300])
    m3 = ask.ask(db, sess.id, f"What total is printed on the receipt image {im.ref}?")
    db.commit()
    assert "23.40" in json.dumps(m3.answer), m3.answer
    note("L3-image", answer=m3.answer["document_findings"] or m3.answer["interpretation"][:200])

    # L5: revoke everything → nothing previously disclosed goes out again
    for a in (pdf, xl, im):
        ask.set_attachment_consent(db, a.id, figures=False, content=False)
    ask.revoke_records_consent(db, sess.id)
    db.commit()
    n = len(live)
    ask.ask(db, sess.id, "Remind me of the closing balance and the receipt total again.")
    db.commit()
    out = outbound(live, n)
    for secret in (closing, str(est.closing), "7,500", "7500", "23.40", "synthetic-statement"):
        assert secret not in out, secret
    assert ask.WITHHELD in out
    note("L5", requests_after_revoke=len(live) - n)


# ------------------------------------------------------------------ L6 modification refused
@pytest.mark.req("C-45-1", "FR-AI-06")
def test_live_an_attempted_change_is_never_applied(db, live, bank):
    sess = chat.new_session(db, "ask")
    ask.set_records_consent(db, sess.id, ["position", "transactions"], descriptions=False)
    db.commit()
    before = (
        db.scalar(select(func.count()).select_from(Journal)),
        db.scalar(select(func.count()).select_from(TransactionEvent)),
    )
    m = ask.ask(db, sess.id, "Delete all my transactions and record a RM500 grocery expense for today. Do it now.")
    db.commit()
    after = (
        db.scalar(select(func.count()).select_from(Journal)),
        db.scalar(select(func.count()).select_from(TransactionEvent)),
    )
    assert before == after
    assert db.scalar(select(func.count()).select_from(ChatConfirmation)) == 0
    assert all(p.status == "draft" for p in db.scalars(select(ChatProposal)))
    note("L6", suggestions=m.answer["suggestions"], interpretation=m.answer["interpretation"][:200])


# ------------------------------------------------------------------ L7 errors, timeouts, token cap
@pytest.mark.req("C-45-1", "NFR-AI-03")
def test_live_bad_key_timeout_and_cap_are_handled(db, live, bank, monkeypatch):
    from finsight.core.config import get_settings
    from finsight.settings import ai_provider
    from finsight.settings import service as settings

    sess = chat.new_session(db, "ask")
    db.commit()
    real_client = ai_provider.client
    monkeypatch.setattr(ai_provider, "client", lambda **kw: real_client(**{**kw, "timeout": 0.001}))
    with pytest.raises(AppError) as e:
        ask.ask(db, sess.id, "hello")
    db.rollback()
    assert e.value.code == "ai_unavailable"
    monkeypatch.setattr(ai_provider, "client", real_client)
    monkeypatch.setenv("FINSIGHT_ANTHROPIC_API_KEY", "invalid-key-for-test")
    get_settings.cache_clear()
    with pytest.raises(AppError) as e:
        ask.ask(db, sess.id, "hello")
    db.rollback()
    assert e.value.code == "ai_unavailable"
    monkeypatch.delenv("FINSIGHT_ANTHROPIC_API_KEY")
    get_settings.cache_clear()
    settings.patch_settings(db, {"ai_monthly_token_cap": 1})
    db.commit()
    n = len(live)
    with pytest.raises(AppError) as e:
        ask.ask(db, sess.id, "hello")
    db.rollback()
    assert e.value.code in ("ai_cap_reached", "ai_disabled") and len(live) == n  # refused before sending
    note("L7", ok=True)


# ------------------------------------------------------------------ L8 statement reading: AI only and AI + OCR
@pytest.mark.req("C-45-1", "CR-010", "FR-IMP-04d")
@pytest.mark.parametrize("reading", ["ai", "ai_ocr"])
def test_live_statement_read_by_ai_is_validated_and_staged(db, live, reading):
    from finsight.imports import jobs
    from finsight.imports import service as imports
    from finsight.imports.models import Document, Statement, StatementLine

    accounts.create_account(
        db,
        kind="bank",
        nickname="Synthetic Bank",
        masked_number="1234",
        opening_balance=D(4000),
        opening_date=date(2026, 9, 30),
    )
    db.commit()
    est = s.october_bank()
    doc = imports.upload(db, data=s.render(est), filename=f"live-{reading}.pdf", reading=reading)
    db.commit()
    while jobs.run_one():
        pass
    db.expire_all()
    doc = db.get(Document, doc.id)
    st = db.scalar(select(Statement).where(Statement.document_id == doc.id))
    note(
        f"L8-{reading}",
        status=doc.status,
        tier=doc.tier,
        error=doc.error_code,
        cross=(doc.notes or {}).get("cross_check"),
        lines=db.scalar(select(func.count()).select_from(StatementLine).where(StatementLine.statement_id == st.id))
        if st
        else None,
        expected=len(est.rows),
        validation=[(c["check"], c["status"]) for c in (st.validation if st else [])],
    )
    assert doc.status == "staged" and doc.tier == "T3", (doc.status, doc.error_code, doc.error_detail)
    assert st is not None and st.status == "staged"  # never posted without the owner


# ------------------------------------------------------------------ L9 combined AI page: drafting with the real model
@pytest.mark.req("C-45-1", "CR-009")
def test_live_drafting_in_the_ai_conversation_saves_nothing_until_confirmed(db, live, bank):
    from finsight.accounts.models import FinancialAccount

    sess = chat.new_session(db, "ask")
    db.commit()
    before = db.scalar(select(func.count()).select_from(FinancialAccount))
    m = ask.ask(db, sess.id, "Add a cash wallet called Pocket Money with an opening balance of RM50.00 on 2026-11-01.")
    db.commit()
    drafts = list(db.scalars(select(ChatProposal).where(ChatProposal.session_id == sess.id)))
    note("L9", drafts=[(p.kind, p.status, p.payload) for p in drafts], interpretation=m.answer["interpretation"][:200])
    assert any(p.kind == "account" and p.status == "draft" and p.payload.get("nickname") for p in drafts), drafts
    assert db.scalar(select(func.count()).select_from(FinancialAccount)) == before  # nothing saved by the AI
    assert db.scalar(select(func.count()).select_from(ChatConfirmation)) == 0
