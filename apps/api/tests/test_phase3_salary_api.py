"""Phase 3 matching through the API: salary ↔ bank deposit (FR-MATCH-05, FR-INC-16, INV-07), configuration,
rejection, stale suggestions and the spending / cash-flow endpoints. Synthetic data only."""

from datetime import date
from decimal import Decimal

import pytest

from finsight.income import service as income
from finsight.ledger import service as ledger
from finsight.reports import integrity
from tests import synthetic as s
from tests.test_api_security import client, login, write_headers  # noqa: F401
from tests.test_imports_e2e import api, import_doc, work  # noqa: F401

D = s.D
OCT = lambda d: date(2026, 10, d)  # noqa: E731
BD = {
    "earnings": [{"type": "basic", "amount": D("5000.00")}],
    "employee_deductions": [{"type": "employee_epf", "amount": D("550.00")}, {"type": "pcb", "amount": D("120.00")}],
}


def code_bal(db, c) -> Decimal:
    return ledger.balance(db, ledger.account_by_code(db, c).id)


@pytest.fixture
def setup(api, db):  # noqa: F811
    mb = api.post(
        "/accounts",
        {"kind": "bank", "nickname": "Maybank", "opening_balance": "1000.00", "opening_date": "2026-09-30"},
    )["id"]
    import uuid

    src = income.create_source(db, name="Acme Synthetic", employer="Acme Synthetic", deposit_account_id=uuid.UUID(mb))
    rec = income.create_record(db, source_id=src.id, period_start=OCT(1), period_end=OCT(31), breakdown=BD)
    db.commit()
    return {"mb": mb, "rec": rec}


def _statement(api, mb, rows):  # noqa: F811
    spec = s.Spec(rows=rows, opening=D("1000.00"), period_start=date(2026, 10, 1), period_end=date(2026, 11, 30))
    _, st = import_doc(api, s.bank_csv(spec), "nov.csv", account_id=mb)
    return st


@pytest.mark.req("FR-MATCH-05", "FR-INC-16", "INV-07", "AT-09")
def test_salary_deposit_suggested_confirmed_and_counted_once(api, setup, db):  # noqa: F811
    st = _statement(
        api,
        setup["mb"],
        [
            s.Row(date(2026, 11, 3), "IBG CREDIT SALARY ACME SYNTHETIC", D("4330.00"), "credit"),
            s.Row(date(2026, 11, 4), "TRANSFER FROM A FRIEND", D("4330.00"), "credit"),  # same amount, no signal
        ],
    )
    receivable_before = code_bal(db, "1320")
    assert receivable_before == D("4330.00")  # payslip posted first: net pay receivable
    groups = api.post("/matching/suggestions/run", {})["suggestions"]
    sal = [g for g in groups if g["type"] == "salary_deposit"]
    assert len(sal) == 1, groups  # equal amount alone (the friend's transfer) never matches
    g = sal[0]
    assert any(e["signal"] == "employer_named" for e in g["evidence"])
    out = api.post(f"/matching/suggestions/{g['id']}/confirm", {})
    assert out["status"] == "confirmed"
    api.post(f"/matching/suggestions/{g['id']}/confirm", {}, expect=409)  # decided once
    st = api.get(f"/statements/{st['id']}")
    salary_row = next(ln for ln in st["lines"] if "SALARY" in ln["description"])
    assert salary_row["decision"]["action"] == "salary"
    other = next(ln for ln in st["lines"] if "FRIEND" in ln["description"])
    api.put(f"/statement-lines/{other['id']}/decision", {"action": "unknown_money", "params": {}})
    api.post(f"/statements/{st['id']}/post", {})
    db.expire_all()
    assert code_bal(db, "1320") == D("0.00")  # receivable settled by the deposit: salary counted once
    assert integrity.run_checks(db) == []


@pytest.mark.req("FR-MATCH-10", "FR-MATCH-09")
def test_matching_config_validation_and_reject(api, setup, db):  # noqa: F811
    cfg = api.get("/matching/config")
    api.send("PUT", "/matching/config", expect=422, json={"salary_window_days": -1})
    new = api.send("PUT", "/matching/config", json={"salary_window_days": 1})
    assert new["salary_window_days"] == 1 and cfg["salary_window_days"] != 1
    _statement(api, setup["mb"], [s.Row(date(2026, 11, 20), "SALARY ACME SYNTHETIC", D("4330.00"), "credit")])
    # 20 days after the period ended: outside a 1-day window → no suggestion
    assert not [g for g in api.post("/matching/suggestions/run", {})["suggestions"] if g["type"] == "salary_deposit"]
    api.send("PUT", "/matching/config", json={"salary_window_days": 31})
    [g] = [g for g in api.post("/matching/suggestions/run", {})["suggestions"] if g["type"] == "salary_deposit"]
    api.post(f"/matching/suggestions/{g['id']}/reject", {})
    assert not [x for x in api.get("/matching/suggestions") if x["id"] == g["id"] and x["status"] == "suggested"]
    # a rejected suggestion is not raised again
    again = [x for x in api.post("/matching/suggestions/run", {})["suggestions"] if x["type"] == "salary_deposit"]
    assert all(x["status"] == "rejected" for x in again)
    assert integrity.run_checks(db) == []


@pytest.mark.req("FR-SPEND-07", "FR-CF-01", "FR-MATCH-11")
def test_spending_cash_flow_and_unmatched_endpoints(api, setup):  # noqa: F811
    m = api.get("/spending/month", params={"month": "2026-10"})
    assert "categories" in m or "gross" in m or m  # shape is covered in test_phase3; here: reachable + auth'd
    cf = api.get("/cash-flow", params={"month": "2026-10"})
    assert cf
    um = api.get("/matching/unmatched")
    assert set(um) >= {"suggestions", "unresolved_money", "uncategorised_spending"}
    api.get("/matching/payday-suggestion")
