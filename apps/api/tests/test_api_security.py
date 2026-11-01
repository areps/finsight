import uuid

import pytest
from fastapi.testclient import TestClient

ORIGIN = "http://localhost:3000"
PW = "correct horse battery"


@pytest.fixture
def client(db):
    from finsight.main import create_app
    from finsight.security.service import set_password

    set_password(db, PW)
    db.commit()
    app = create_app(check_credential=False)
    with TestClient(app, base_url="http://localhost:3000") as c:
        yield c


def csrf(c: TestClient) -> str:
    return c.get("/api/v1/auth/csrf").json()["csrf_token"]


def login(c: TestClient, pw: str = PW):
    t = csrf(c)
    return c.post("/api/v1/auth/login", json={"password": pw}, headers={"x-csrf-token": t, "origin": ORIGIN})


def write_headers(c: TestClient) -> dict:
    return {"x-csrf-token": c.cookies.get("finsight_csrf"), "origin": ORIGIN}


@pytest.mark.req("AT-79", "FR-AUTH-01")
def test_everything_requires_session(client):
    for path in (
        "/api/v1/accounts",
        "/api/v1/reports/position",
        "/api/v1/transactions",
        "/api/v1/funds",
        "/api/v1/cards",
        "/api/v1/commitments",
        "/api/v1/ledger/accounts",
        "/api/v1/settings",
    ):
        r = client.get(path)
        assert r.status_code == 401, path
        assert r.json()["code"] == "unauthenticated"
        assert r.headers["cache-control"] == "no-store"
    assert client.get("/api/v1/health").json()["status"] == "ok"


@pytest.mark.req("AT-128", "FR-AUTH-05")
def test_login_sets_hardened_cookie(client):
    r = login(client)
    assert r.status_code == 204
    sc = r.headers.get_list("set-cookie")
    sess = next(h for h in sc if h.startswith("finsight_session="))
    assert "HttpOnly" in sess and "SameSite=lax" in sess.replace("Lax", "lax")
    assert client.get("/api/v1/accounts").status_code == 200


@pytest.mark.req("AT-125", "FR-AUTH-11")
def test_csrf_required_for_writes(client):
    login(client)
    body = {"kind": "bank", "nickname": "Maybank"}
    assert client.post("/api/v1/accounts", json=body).status_code == 403
    assert (
        client.post("/api/v1/accounts", json=body, headers={"origin": ORIGIN, "x-csrf-token": "bogus"}).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/accounts",
            json=body,
            headers={"origin": "https://evil.example", "x-csrf-token": client.cookies.get("finsight_csrf")},
        ).status_code
        == 403
    )
    r = client.post("/api/v1/accounts", json=body, headers=write_headers(client))
    assert r.status_code == 201, r.text


@pytest.mark.req("AT-126", "FR-AUTH-06")
def test_lockout_after_failures(client):
    for _ in range(5):
        assert login(client, "wrong password!!").status_code == 401
    r = login(client, "wrong password!!")
    assert r.status_code == 429 and r.json()["code"] == "locked_out" and r.json()["retry_after"] > 0
    assert login(client).status_code == 429  # even the right password during lockout


@pytest.mark.req("AT-80", "FR-AUTH-04")
def test_set_password_kills_sessions(client, db):
    from finsight.security.service import set_password

    login(client)
    assert client.get("/api/v1/accounts").status_code == 200
    set_password(db, "a brand new password")
    db.commit()
    assert client.get("/api/v1/accounts").status_code == 401
    assert login(client, "a brand new password").status_code == 204


@pytest.mark.req("AT-81")
def test_app_refuses_to_start_without_password():
    from finsight.main import create_app

    app = create_app(check_credential=True)
    with pytest.raises(RuntimeError, match="set-password"):
        with TestClient(app):
            pass


@pytest.mark.req("P1-08", "ADR-0002")
def test_money_is_string_and_floats_rejected(client):
    login(client)
    h = write_headers(client)
    r = client.post(
        "/api/v1/accounts", json={"kind": "bank", "nickname": "Maybank", "opening_balance": 12.5}, headers=h
    )
    assert r.status_code == 422 and r.json()["code"] == "validation_failed"
    r = client.post(
        "/api/v1/accounts",
        json={"kind": "bank", "nickname": "Maybank", "opening_balance": "12.50", "opening_date": "2026-10-01"},
        headers=h,
    )
    assert r.status_code == 201 and r.json()["balance"] == "12.50"


@pytest.mark.req("P1-07", "P1-01", "AT-01")
def test_transaction_flow_idempotency_and_duplicate_salary(client):
    login(client)
    h = write_headers(client)
    mb = client.post(
        "/api/v1/accounts",
        json={"kind": "bank", "nickname": "Maybank", "opening_balance": "2000.00", "opening_date": "2026-10-01"},
        headers=h,
    ).json()
    tng = client.post("/api/v1/accounts", json={"kind": "ewallet", "nickname": "TNG"}, headers=h).json()
    amex = client.post("/api/v1/accounts", json={"kind": "credit_card", "nickname": "AMEX"}, headers=h).json()
    key = str(uuid.uuid4())
    body = {
        "kind": "ewallet_reload",
        "date": "2026-10-03",
        "amount": "200.00",
        "to_account_id": tng["id"],
        "from_account_id": amex["id"],
    }
    r1 = client.post("/api/v1/transactions", json=body, headers={**h, "idempotency-key": key})
    r2 = client.post("/api/v1/transactions", json=body, headers={**h, "idempotency-key": key})
    assert r1.status_code == r2.status_code == 201 and r1.json()["id"] == r2.json()["id"]
    assert r1.json()["effects"]["your_spending"] == "0.00"
    client.post(
        "/api/v1/transactions",
        json={
            "kind": "spend",
            "date": "2026-10-04",
            "amount": "8.00",
            "from_account_id": tng["id"],
            "category_code": "5340",
            "description": "Parking",
        },
        headers=h,
    )
    period = client.get("/api/v1/reports/period?period=calendar&anchor=2026-10").json()
    assert period["personal_spending_total"] == "8.00"
    src = client.post("/api/v1/income-sources", json={"name": "Acme", "deposit_account_id": mb["id"]}, headers=h).json()
    rec = {
        "income_source_id": src["id"],
        "pay_period_start": "2026-10-01",
        "pay_period_end": "2026-10-31",
        "deposit": {"account_id": mb["id"], "date": "2026-10-25", "amount": "4295.35"},
    }
    assert client.post("/api/v1/income-records", json=rec, headers=h).status_code == 201
    dup = client.post("/api/v1/income-records", json=rec, headers=h)
    assert dup.status_code == 409 and dup.json()["code"] == "period_duplicate"
    pos = client.get("/api/v1/reports/position").json()
    assert pos["cash_and_bank"] == "6487.35" and pos["card_outstanding"] == "200.00"


@pytest.mark.req("AT-106", "AT-105")
def test_salary_cycle_needs_payday(client):
    login(client)
    h = write_headers(client)
    r = client.get("/api/v1/reports/period?period=salary_cycle&anchor=2026-10")
    assert r.status_code == 409 and r.json()["code"] == "payday_not_configured"
    client.post("/api/v1/income-sources", json={"name": "Acme", "payday_day": 25}, headers=h)
    r = client.get("/api/v1/reports/period?period=salary_cycle&anchor=2026-10").json()
    assert r["period"] == {"start": "2026-10-25", "end": "2026-11-24"}


@pytest.mark.req("AT-126", "FR-AUTH-06")
def test_lockout_counts_failures_per_real_ip(db):
    """Regression: inet values come back as IPv4Address objects; per-IP counting must still work."""
    from finsight.core.errors import AppError
    from finsight.security.service import login, set_password

    set_password(db, PW)
    db.commit()
    for _ in range(5):
        with pytest.raises(AppError):
            login(db, "wrong password!!", "192.168.1.20", "ua")
    with pytest.raises(AppError) as e:
        login(db, PW, "192.168.1.20", "ua")
    assert e.value.code == "locked_out"
    assert login(db, PW, "192.168.1.21", "ua")  # another device is not locked out


@pytest.mark.req("D-15", "NFR-REL")
def test_transaction_commits_before_the_response_is_sent(client):
    """D-15: a write's commit must be finished when the client receives the response, so an immediate
    re-fetch never sees stale or half-committed data. Every route's DB session uses scope='function'."""
    from fastapi.routing import APIRoute

    from finsight.core.db import get_db

    def db_deps(dep):
        for d in dep.dependencies:
            if d.call is get_db:
                yield d
            yield from db_deps(d)

    def routes(container):
        for r in container.routes:
            if isinstance(r, APIRoute):
                yield r
            elif hasattr(r, "original_router"):  # FastAPI ≥0.15x includes routers lazily
                yield from routes(r.original_router)

    seen = 0
    for route in routes(client.app):
        for d in db_deps(route.dependant):
            seen += 1
            assert d.scope == "function", f"{route.path}: get_db must be scope='function'"
    assert seen > 50
