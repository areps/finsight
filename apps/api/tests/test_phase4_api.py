"""Phase 4 HTTP routes end to end (auth, CSRF, validation) through the real app."""

from datetime import timedelta

from finsight.core.clock import today

import pytest

from tests.test_api_security import ORIGIN, client, login, write_headers  # noqa: F401

API = "/api/v1"


def post(c, path, body, ok=True):
    r = c.post(API + path, json=body, headers=write_headers(c))
    assert (r.status_code < 300) == ok, r.text
    return r.json()


def put(c, path, body):
    r = c.put(API + path, json=body, headers=write_headers(c))
    assert r.status_code < 300, r.text
    return r.json()


@pytest.mark.req(
    "FR-CC-07", "FR-CC-10", "FR-CC-11", "FR-INST-01", "FR-LOAN-13", "FR-BNPL-05", "FR-REC-07", "FR-SHARE-07"
)
def test_phase4_routes_end_to_end(client):  # noqa: F811
    assert client.get(API + "/instalments").status_code == 401  # every new route is behind the password gate
    assert client.get(API + "/debt-calendar").status_code == 401
    assert login(client).status_code in (200, 204)
    t = today()
    bank = post(
        client,
        "/accounts",
        {
            "kind": "bank",
            "nickname": "Bank",
            "opening_balance": "10000.00",
            "opening_date": str(t - timedelta(days=60)),
        },
    )
    card = post(
        client,
        "/accounts",
        {
            "kind": "credit_card",
            "nickname": "Visa",
            "opening_balance": "2600.00",
            "opening_date": str(t - timedelta(days=60)),
            "card": {"credit_limit": "20000.00", "statement_day": 25, "due_day": 14},
        },
    )
    bnpl_acct = post(client, "/accounts", {"kind": "bnpl", "nickname": "Atome"})
    loan = post(
        client, "/accounts", {"kind": "loan", "loan_type": "housing", "nickname": "Islamic HL", "is_islamic": True}
    )
    prop = post(client, "/accounts", {"kind": "property", "nickname": "Condo"})

    # instalment plans
    plan = post(
        client,
        "/instalments",
        {
            "kind": "epp",
            "card_id": card["id"],
            "label": "Laptop",
            "principal": "2400.00",
            "tenure": 12,
            "conversion_date": str(t - timedelta(days=30)),
            "first_billing_date": str(t - timedelta(days=20)),
            "record_purchase": {"category_code": "5230"},
        },
    )
    assert plan["monthly_instalment"] == "200.00"
    assert client.get(f"{API}/instalments/{plan['id']}").json()["tenure"] == 12
    assert len(client.get(API + "/instalments").json()) == 1
    post(
        client,
        "/instalments",
        {
            "kind": "epp",
            "card_id": card["id"],
            "label": "x",
            "principal": "-1.00",
            "tenure": 3,
            "conversion_date": str(t),
            "first_billing_date": str(t),
        },
        ok=False,
    )

    # card minimum / float / rules
    pay = client.get(f"{API}/cards/{card['id']}/payable").json()
    assert pay["estimated_minimum"]["label"] == "Estimate" and pay["estimated_minimum"]["amount"] == "330.00"
    assert client.get(f"{API}/cards/{bank['id']}/payable").status_code == 422
    post(client, f"/cards/{card['id']}/minimum-estimate", {})
    post(client, f"/cards/{bank['id']}/minimum-estimate", {}, ok=False)
    rules = client.get(API + "/cards/rules").json()
    assert rules and all(r["confidence"] == "O" for r in rules)
    chk = post(client, "/cards/late-charge-check", {"charge": "60.00", "outstanding": "5000.00"})
    assert chk["ok"] is False
    assert client.get(API + "/cards/overview").json()["total_limit"] == "20000.00"
    cyc = post(
        client,
        f"/cards/{card['id']}/cycles",
        {
            "statement_date": str(t - timedelta(days=5)),
            "due_date": str(t + timedelta(days=9)),
            "statement_balance": "1000.00",
            "minimum_due": "250.00",
        },
    )
    billed = post(client, f"/cards/{card['id']}/cycles/{cyc['id']}/bill-instalments", {})
    assert billed["billed"] == [] and billed["inside_statement"][0]["amount"] == "200.00"
    post(client, f"/cards/{card['id']}/cycles/{bank['id']}/bill-instalments", {}, ok=False)
    res = post(client, "/cards/reserves", {"card_id": card["id"], "amount": "1000.00", "from_account_id": bank["id"]})
    assert res["float"]["cash_reserved_for_cards"] == "1000.00"
    rid = client.get(API + "/cards/reserves").json()[0]["id"]
    assert (
        client.post(f"{API}/cards/reserves/{rid}/release", headers=write_headers(client)).json()[
            "cash_reserved_for_cards"
        ]
        == "0.00"
    )
    assert client.get(API + "/cards/credit-float").json()["unfunded_exposure"] == "5000.00"
    r = client.patch(API + "/settings", json={"reimbursement_reserve_for_card": True}, headers=write_headers(client))
    assert r.json()["reimbursement_reserve_for_card"] is True

    # loans: terms, disbursement, schedule, Islamic figures, valuation
    d = put(
        client,
        f"/loans/{loan['id']}/terms",
        {
            "contract_type": "bba",
            "lender": "Bank",
            "approved_amount": "300000.00",
            "secured_by_account_id": prop["id"],
            "tenure_months": 12,
            "rate_pct": "4.00",
            "first_due_date": str(t + timedelta(days=20)),
            "original_principal": "120000.00",
        },
    )
    assert d["islamic"]["contract_type"] == "bba"
    post(
        client,
        f"/loans/{loan['id']}/disbursements",
        {"date": str(t), "principal": "120000.00", "to_account_id": prop["id"]},
    )
    d = (
        post(client, f"/loans/{loan['id']}/schedule/build", {})
        if False
        else client.post(f"{API}/loans/{loan['id']}/schedule/build", headers=write_headers(client)).json()
    )
    assert d["schedule"]["rows"] == 12 and d["disbursement"]["undisbursed"] == "180000.00"
    put(
        client,
        f"/loans/{loan['id']}/schedule",
        [{"due_date": str(t + timedelta(days=20)), "principal": "10000.00", "interest": "400.00"}],
    )
    post(client, f"/loans/{loan['id']}/ibra", {"kind": "settlement", "amount": "1500.00", "as_of": str(t)})
    post(client, f"/accounts/{prop['id']}/valuations", {"value": "300000.00", "as_of": str(t)})
    post(
        client,
        f"/accounts/{loan['id']}/reported-figures",
        {"kind": "contractual_obligation", "amount": "150000.00", "as_of": str(t)},
    )
    det = client.get(f"{API}/loans/{loan['id']}/detail").json()
    assert det["equity"]["equity"] == "180000.00" and det["islamic"]["unearned_profit"] == "30000.00"
    dash = client.get(API + "/loans/dashboard").json()
    assert dash["principal"] == "120000.00"
    asb = post(client, "/accounts", {"kind": "investment", "nickname": "ASB", "opening_balance": "1000.00"})
    post(client, f"/accounts/{asb['id']}/distributions", {"date": str(t), "amount": "50.00"})
    assert client.get(f"{API}/loans").status_code == 200  # Phase 1 routes still work

    # BNPL: purchase, card-paid instalment, late fee
    b = post(
        client,
        "/bnpl",
        {
            "account_id": bnpl_acct["id"],
            "provider": "Atome",
            "purchase_date": str(t),
            "purchase_amount": "300.00",
            "count": 3,
            "first_due_date": str(t + timedelta(days=14)),
            "cadence": "fortnightly",
            "merchant": "Shop",
            "category_code": "5210",
        },
    )
    iid = b["instalments"][0]["id"]
    b = post(client, f"/bnpl/instalments/{iid}/pay", {"from_account_id": card["id"]})
    assert b["paid_via_card"] == "100.00" and client.get(f"{API}/bnpl/{b['id']}").json()["remaining"] == "200.00"
    b = post(client, f"/bnpl/{b['id']}/late-fee", {"amount": "5.00"})
    assert client.get(API + "/bnpl").json()["plans"]

    cal = client.get(API + "/debt-calendar?days=90").json()
    assert cal["items"] and "cash" in cal and cal["inside_card_payable"]
    assert client.get(API + "/debt-calendar?days=1").status_code == 422
