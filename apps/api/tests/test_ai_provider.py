"""CR-010 (owner 2026-11-09): configurable Anthropic-compatible endpoint, model discovery and choice in Settings,
and three ways to read a statement — on this machine, AI only (page images, no OCR), or AI + full OCR cross-check.
The key never leaves the server; AI output is validated and reviewed exactly like a parser's; disagreement between
the AI and the local text is flagged, never silently accepted. Mocked network only."""

import json
from types import SimpleNamespace

import pytest

from finsight.core.errors import AppError
from finsight.imports import ai as imports_ai
from finsight.imports.models import Document, ImportJob
from tests import synthetic as s
from tests.test_api_security import client  # noqa: F401
from tests.test_imports_e2e import StubProvider, accts, ai_on, api, import_doc, work  # noqa: F401

KEY = "test-key-not-real"


def _lines(est, drop=(), extra=()):
    rows = [
        {
            "txn_date": r.on.isoformat(),
            "description": r.desc,
            "amount": str(r.amount),
            "direction": r.direction,
            "page": 1,
        }
        for i, r in enumerate(est.rows)
        if i not in drop
    ]
    return rows + list(extra)


def _result(est, **kw):
    return {
        "statement_type": "bank",
        "account_masked": "1234",
        "period_start": "2026-10-01",
        "period_end": "2026-10-31",
        "opening_balance": str(est.opening),
        "closing_balance": str(est.closing),
        "lines": _lines(est, **kw),
    }


# ------------------------------------------------------------------ configuration
@pytest.mark.req("CR-010", "NFR-AI-01")
def test_custom_endpoint_must_be_https_and_the_key_is_never_returned(api, monkeypatch, ai_on):  # noqa: F811
    from finsight.core.config import Settings, get_settings

    with pytest.raises(ValueError):
        Settings(database_url="x", session_secret="s" * 40, ai_base_url="http://relay.example")
    assert Settings(database_url="x", session_secret="s" * 40, ai_base_url="http://localhost:9").ai_base_url
    monkeypatch.setenv("FINSIGHT_AI_BASE_URL", "https://relay.example/")
    get_settings.cache_clear()
    info = api.get("/settings/ai")
    assert info["endpoint"] == "relay.example" and info["custom_endpoint"] and info["key_configured"] is True
    assert KEY not in json.dumps(info) and KEY not in json.dumps(api.get("/settings"))
    assert KEY not in json.dumps(api.get("/imports/settings"))
    # model choice: validated, overrides the server default, and is what the providers use
    api.send("PATCH", "/settings", expect=422, json={"ai_chat_model": "bad model; drop"})
    api.send("PATCH", "/settings", expect=422, json={"document_reading": "telepathy"})
    api.send("PATCH", "/settings", json={"ai_chat_model": "glm-5.3", "ai_document_model": "kimi-k3.1-pro"})
    info = api.get("/settings/ai")
    assert (info["chat_model"], info["document_model"], info["chat_model_is_default"]) == (
        "glm-5.3",
        "kimi-k3.1-pro",
        False,
    )
    assert api.get("/imports/settings")["ai_destination"] == "relay.example · kimi-k3.1-pro"


@pytest.mark.req("CR-010")
def test_discovery_and_connection_test_send_no_financial_data(api, monkeypatch, ai_on):  # noqa: F811
    import anthropic

    from finsight.core.config import get_settings

    monkeypatch.setenv("FINSIGHT_AI_BASE_URL", "https://relay.example")
    get_settings.cache_clear()
    seen: dict = {}

    class FakeModels:
        def list(self, limit):
            return SimpleNamespace(data=[SimpleNamespace(id="glm-5.3"), SimpleNamespace(id="deepseek-v4-pro")])

    class FakeMessages:
        def create(self, **kw):
            seen.update(kw)
            if kw["model"] == "nope":
                raise anthropic.NotFoundError(
                    "no", response=SimpleNamespace(status_code=404, request=None, headers={}), body=None
                )
            return SimpleNamespace(
                content=[SimpleNamespace(type="text", text="OK")],
                usage=SimpleNamespace(input_tokens=9, output_tokens=1),
            )

    def fake_client(**kw):
        seen["client"] = kw
        return SimpleNamespace(models=FakeModels(), messages=FakeMessages())

    monkeypatch.setattr(anthropic, "Anthropic", fake_client)
    out = api.get("/settings/ai/models")
    assert [m["id"] for m in out["models"]] == ["deepseek-v4-pro", "glm-5.3"] and out["endpoint"] == "relay.example"
    assert seen["client"]["base_url"] == "https://relay.example" and seen["client"]["api_key"] == KEY
    r = api.post("/settings/ai/test", {"model": "glm-5.3"})
    assert r["ok"] and r["reply"] == "OK" and r["model"] == "glm-5.3"
    assert seen["messages"] == [{"role": "user", "content": "Reply with the single word OK."}]  # fixed prompt only
    bad = api.post("/settings/ai/test", {"model": "nope"})
    assert bad["ok"] is False and "NotFoundError" in bad["error"] and KEY not in json.dumps(bad)
    # the chat provider uses the same configured endpoint and the owner's model
    from finsight.assistant import provider as providers

    providers.set_provider_for_tests(None)
    api.send("PATCH", "/settings", json={"ai_chat_model": "glm-5.3"})
    from finsight.core.db import session_factory

    with session_factory()() as db:
        p = providers.get_provider(db, "ask")
    assert isinstance(p, providers.ClaudeChatProvider) and p.model == "glm-5.3"


@pytest.mark.req("CR-010", "AT-78")
def test_without_server_ai_discovery_and_ai_reading_are_refused(api):  # noqa: F811
    assert api.get("/settings/ai")["key_configured"] is False
    api.send("GET", "/settings/ai/models", expect=409)
    api.send("POST", "/settings/ai/test", expect=409, json={})
    r = api.upload(s.render(s.october_bank()), "oct.pdf", expect=409, reading="ai")
    assert r["code"] == "ai_disabled"


# ------------------------------------------------------------------ reading with AI
@pytest.mark.req("CR-010", "FR-IMP-04c")
def test_read_with_ai_skips_ocr_and_is_validated_and_reviewed_like_a_parser(api, accts, ai_on, monkeypatch):  # noqa: F811
    est = s.october_bank()
    stub = StubProvider(_result(est))
    ai_on.set_provider_for_tests(stub)

    def no_local(*a, **k):
        raise AssertionError("AI-only reading must not run the parser or OCR")

    monkeypatch.setattr("finsight.imports.extract.parsed_doc", no_local)
    monkeypatch.setattr("finsight.imports.extract.extract", no_local)
    doc, st = import_doc(api, s.render(est), "oct.pdf", reading="ai")
    assert (doc["status"], doc["tier"], stub.calls, stub.local_text) == ("staged", "T3", 1, None)
    assert st["status"] == "staged" and st["readiness"] == "ready"  # checks passed; still waits for the owner
    # CSV is always read locally, whatever is chosen
    csv = b"Date,Description,Amount\n2026-10-02,GRAB,-25.50\n"
    d = api.upload(csv, "x.csv", reading="ai")
    from finsight.core.db import session_factory

    with session_factory()() as db:
        assert db.get(Document, d["id"]).ai_consent != "approved"
        assert {j.stage for j in db.query(ImportJob).filter_by(document_id=d["id"])} == {"extract"}


@pytest.mark.req("CR-010", "FR-IMP-04d")
def test_ai_plus_ocr_sends_full_local_text_and_flags_every_disagreement(api, accts, ai_on):  # noqa: F811
    est = s.october_bank()
    invented = {"txn_date": "2026-10-20", "description": "MADE UP", "amount": "999.99", "direction": "debit", "page": 1}
    stub = StubProvider(_result(est, drop=(4,), extra=(invented,)))  # skips AEON 143.20, invents 999.99
    ai_on.set_provider_for_tests(stub)
    doc, st = import_doc(api, s.render(est), "oct.pdf", reading="ai_ocr")
    assert stub.local_text and "AEON BIG SUBANG" in stub.local_text[0]  # the whole page, not parser blocks
    assert doc["tier"] == "T3"
    checks = {c["check"]: c for c in st["validation"]}
    assert checks["orphan_lines"]["status"] == "fail" and st["readiness"] != "ready"
    from finsight.core.db import session_factory

    with session_factory()() as db:
        d = db.get(Document, doc["id"])
        flags = d.ai_result["orphan_lines"]
        cross = d.notes["cross_check"]
    assert any("not found by OCR" in f and "999.99" in f for f in flags)
    assert any("possibly missed line" in f and "143.20" in f for f in flags)
    assert cross["rows_not_found_locally"] == 1 and cross["possibly_missed_lines"] >= 1
    # an AI result that agrees with the local text raises no flags
    full = _result(est)
    full["printed"] = {
        "debit_total": str(sum(r.amount for r in est.rows if r.direction == "debit")),
        "credit_total": str(sum(r.amount for r in est.rows if r.direction == "credit")),
    }
    good = imports_ai.cross_check(imports_ai.ExtractedStatement.model_validate(full), stub.local_text)
    assert good["flags"] == []


@pytest.mark.req("CR-010")
def test_pdf_pages_are_sent_as_images_with_local_text_and_errors_are_handled(monkeypatch, db, ai_on):  # noqa: F811
    import anthropic

    sent: dict = {}

    class FakeMessages:
        def create(self, **kw):
            sent.update(kw)
            if kw["model"] == "refuse":
                raise anthropic.BadRequestError(
                    "bad", response=SimpleNamespace(status_code=400, request=None, headers={}), body=None
                )
            return SimpleNamespace(
                content=[SimpleNamespace(type="tool_use", input={"statement_type": "bank"})],
                usage=SimpleNamespace(input_tokens=5, output_tokens=5),
            )

    monkeypatch.setattr(anthropic, "Anthropic", lambda **kw: SimpleNamespace(messages=FakeMessages()))
    pdf = s.render(s.october_bank())
    p = imports_ai.ClaudeProvider("glm-5.3")
    p.extract_statement(pdf, "application/pdf", ["PAGE ONE TEXT"])
    blocks = sent["messages"][0]["content"]
    assert not any(b["type"] == "document" for b in blocks)  # relays reject PDF blocks; pages go as images
    assert sum(b["type"] == "image" for b in blocks) == len(imports_ai.page_images(pdf, "application/pdf"))
    assert any(b["type"] == "text" and "PAGE ONE TEXT" in b["text"] for b in blocks)
    with pytest.raises(AppError) as e:
        imports_ai.ClaudeProvider("refuse").extract_statement(pdf, "application/pdf")
    assert e.value.code == "ai_request_refused"


@pytest.mark.req("CR-010", "FR-IMP-04c")
def test_the_string_null_means_unknown_and_nothing_is_filled_in():
    raw = {
        "statement_type": "bank",
        "issue_date": "null",
        "currency": "NULL",
        "lines": [],
        "printed": {"row_count": "none"},
    }
    st = imports_ai.ExtractedStatement.model_validate(imports_ai._drop_null_strings(raw))
    assert st.issue_date is None and st.currency == "MYR" and st.printed.row_count is None
    assert imports_ai._drop_null_strings({"description": "NULL HOTEL"}) == {"description": "NULL HOTEL"}
