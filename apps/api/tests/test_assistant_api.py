"""CR-009 assistant over HTTP: session + CSRF required, Idempotency-Key replays, end-to-end draft → confirm."""

import uuid

import pytest

from finsight.assistant import provider as providers
from tests.test_api_security import client, login, write_headers  # noqa: F401
from tests.test_imports_e2e import api  # noqa: F401

API = "/api/v1"


@pytest.fixture
def ai_api(monkeypatch, api):  # noqa: F811
    from finsight.core.config import get_settings

    monkeypatch.setenv("FINSIGHT_AI_ENABLED", "true")
    monkeypatch.setenv("FINSIGHT_ANTHROPIC_API_KEY", "test-key-not-real")
    get_settings.cache_clear()
    api.send("PATCH", "/settings", json={"ai_enabled": True})
    stub = providers.ScriptedProvider(
        {
            "set me up": [
                {
                    "name": "propose_account",
                    "input": {
                        "ref": "a1",
                        "why": "set me up",
                        "kind": "bank",
                        "nickname": "API Bank",
                        "opening_balance": "100.00",
                        "opening_date": "2026-10-01",
                    },
                }
            ]
        }
    )
    providers.set_provider_for_tests(stub)
    yield api
    providers.set_provider_for_tests(None)
    get_settings.cache_clear()


@pytest.mark.req("CR-009", "NFR-SEC")
def test_assistant_routes_need_a_session_and_csrf(client):  # noqa: F811
    assert client.get(API + "/assistant/sessions").status_code == 401
    assert login(client).status_code == 204
    assert client.post(API + "/assistant/sessions").status_code == 403  # no CSRF header


@pytest.mark.req("CR-009")
def test_draft_then_confirm_over_http_with_idempotency_key(ai_api):
    s = ai_api.post("/assistant/sessions")
    s = ai_api.post(f"/assistant/sessions/{s['id']}/messages", {"text": "set me up"})
    (p,) = s["proposals"]
    assert p["status"] == "draft" and p["preview"]["ready"] and p["confirm_all"]
    key = {"Idempotency-Key": str(uuid.uuid4())}
    first = ai_api.post(f"/assistant/proposals/{p['id']}/confirm", headers=key)
    again = ai_api.post(f"/assistant/proposals/{p['id']}/confirm", headers=key)
    assert first["status"] == again["status"] == "confirmed" and first["created_id"] == again["created_id"]
    names = [a["nickname"] for a in ai_api.get("/accounts")]
    assert names.count("API Bank") == 1
    assert ai_api.get("/assistant/sessions")[0]["title"] == "set me up"
    ai_api.send("DELETE", f"/assistant/sessions/{s['id']}", expect=204)
    assert [a["nickname"] for a in ai_api.get("/accounts")].count("API Bank") == 1  # what it created stays


@pytest.mark.req("CR-009", "NFR-AI-01")
def test_ai_off_over_http_refuses_and_manual_forms_still_work(api):  # noqa: F811
    s = api.post("/assistant/sessions")
    r = api.post(f"/assistant/sessions/{s['id']}/messages", {"text": "hello"}, expect=409)
    assert r["code"] == "ai_disabled"
    api.post(
        "/accounts", {"kind": "cash", "nickname": "Wallet", "opening_balance": "5.00", "opening_date": "2026-10-01"}
    )
