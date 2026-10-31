"""Session lifecycle and cookie attributes (AT-26, AT-27, AT-128 / FR-AUTH-05)."""

import hashlib
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from finsight.core.config import Settings, get_settings
from finsight.security.models import UserSession
from finsight.security.service import SESSION_COOKIE, now
from tests.test_api_security import PW, login, write_headers


@pytest.fixture
def client(db):
    from finsight.main import create_app
    from finsight.security.service import set_password

    set_password(db, PW)
    db.commit()
    with TestClient(create_app(check_credential=False), base_url="http://localhost:3000") as c:
        yield c


def _session_id(c: TestClient) -> bytes:
    return hashlib.sha256(c.cookies.get(SESSION_COOKIE).encode()).digest()


def _age_session(db, sid: bytes, **values) -> None:
    db.execute(update(UserSession).where(UserSession.id_hash == sid).values(**values))
    db.commit()


@pytest.mark.req("AT-26", "FR-AUTH-05")
def test_idle_expiry(client, db):
    login(client)
    sid = _session_id(client)
    idle = get_settings().session_idle_min
    _age_session(db, sid, last_seen_at=now() - timedelta(minutes=idle - 1))
    assert client.get("/api/v1/accounts").status_code == 200  # activity inside the window slides it
    _age_session(db, sid, last_seen_at=now() - timedelta(minutes=idle + 1))
    r = client.get("/api/v1/accounts")
    assert r.status_code == 401 and r.json()["code"] == "unauthenticated"
    assert client.get("/api/v1/auth/session").json()["authenticated"] is False


@pytest.mark.req("AT-26", "FR-AUTH-05")
def test_absolute_expiry_even_when_active(client, db):
    login(client)
    sid = _session_id(client)
    _age_session(db, sid, absolute_expiry=now() - timedelta(seconds=1), last_seen_at=now())
    assert client.get("/api/v1/accounts").status_code == 401


@pytest.mark.req("AT-26", "FR-AUTH-05")
def test_absolute_expiry_matches_config(client, db):
    login(client)
    s = db.get(UserSession, _session_id(client))
    assert abs((s.absolute_expiry - s.created_at) - timedelta(hours=get_settings().session_absolute_hours)) < timedelta(
        seconds=5
    )


@pytest.mark.req("AT-27", "FR-AUTH-05")
def test_logout_revokes_server_side(client, db):
    login(client)
    token = client.cookies.get(SESSION_COOKIE)
    assert client.post("/api/v1/auth/logout", headers=write_headers(client)).status_code == 204
    row = db.get(UserSession, hashlib.sha256(token.encode()).digest())
    db.refresh(row)
    assert row.revoked_at is not None
    # replaying the old cookie after logout must fail: revocation is server-side, not just cookie deletion
    client.cookies.set(SESSION_COOKIE, token)
    assert client.get("/api/v1/accounts").status_code == 401


@pytest.mark.req("AT-128", "FR-AUTH-05")
def test_session_id_rotated_at_login(client):
    login(client)
    first = client.cookies.get(SESSION_COOKIE)
    login(client)
    second = client.cookies.get(SESSION_COOKIE)
    assert first and second and first != second


@pytest.mark.req("AT-128", "FR-AUTH-05")
def test_cookies_secure_by_default(db, monkeypatch):
    """Production default: Secure on both cookies; HttpOnly on the session only; SameSite=Lax."""
    from finsight.main import create_app
    from finsight.security.service import set_password

    monkeypatch.delenv("FINSIGHT_COOKIE_SECURE")
    monkeypatch.setenv("FINSIGHT_PUBLIC_BASE_URL", "https://finsight.example")
    get_settings.cache_clear()
    try:
        assert get_settings().cookie_secure is True
        set_password(db, PW)
        db.commit()
        with TestClient(create_app(check_credential=False), base_url="https://finsight.example") as c:
            t = c.get("/api/v1/auth/csrf").json()["csrf_token"]
            r = c.post(
                "/api/v1/auth/login",
                json={"password": PW},
                headers={"x-csrf-token": t, "origin": "https://finsight.example"},
            )
            assert r.status_code == 204
            cookies = {h.split("=", 1)[0]: h.lower() for h in r.headers.get_list("set-cookie")}
            sess, csrf = cookies["finsight_session"], cookies["finsight_csrf"]
            for h in (sess, csrf):
                assert "; secure" in h and "samesite=lax" in h and "path=/" in h
            assert "httponly" in sess and "httponly" not in csrf
    finally:
        get_settings.cache_clear()


@pytest.mark.req("AT-128", "FR-AUTH-05")
def test_secure_can_only_be_relaxed_for_localhost():
    base = {"database_url": "postgresql://x", "session_secret": "s" * 40, "cookie_secure": False}
    for url in ("http://localhost:3000", "http://127.0.0.1:3000"):
        assert Settings(**base, public_base_url=url).cookie_secure is False
    for url in ("https://finsight.example", "http://192.168.1.10:3000"):
        with pytest.raises(ValueError, match="only allowed with a localhost"):
            Settings(**base, public_base_url=url)
