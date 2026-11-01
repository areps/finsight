"""Data completeness & freshness (FR-DATA-01..04, FR-ONB-05). Nothing is shown verified unless a posted statement
reconciled and Finsight's balance agreed with its printed closing; missing months are reported, never filled."""

from datetime import date

import pytest

from finsight.core import clock
from tests import synthetic as s
from tests.test_api_security import client  # noqa: F401
from tests.test_imports_e2e import accts, api, import_doc  # noqa: F401

D = s.D


def _post(api, st, **body):
    for ln in st["lines"]:
        if not (ln["proposal"].get("action") and not ln["proposal"].get("needs_decision")):
            api.put(
                f"/statement-lines/{ln['id']}/decision",
                {"action": "unknown_money" if ln["direction"] == "credit" else "spend", "params": {}},
            )
    return api.post(f"/statements/{st['id']}/post", body)


def data_of(api, account_id):
    return next(a for a in api.get("/data/completeness")["accounts"] if a["account_id"] == account_id)


@pytest.mark.req("FR-DATA-01", "FR-DATA-02", "FR-DATA-03", "FR-ONB-05")
def test_freshness_verified_as_of_and_missing_periods(api, accts, monkeypatch):
    monkeypatch.setattr(clock, "today", lambda: date(2026, 11, 1))
    d0 = data_of(api, accts["cimb"])
    assert (d0["level"], d0["verified_as_of"]) == ("missing", None)  # no statement → never "verified"
    assert any(
        "CIMB" in c["message"] and c["action"] == "/imports" for c in api.get("/reports/position")["completeness"]
    )

    sep = s.Spec(
        rows=[s.Row(date(2026, 9, 5), "SHELL", D(50), "debit")],
        opening=D(500),
        period_start=date(2026, 9, 1),
        period_end=date(2026, 9, 30),
    )
    _, st = import_doc(api, s.bank_csv(sep), "sep.csv", account_id=accts["cimb"])
    api.send(
        "PATCH",
        f"/statements/{st['id']}",
        json={"opening_balance": "500.00", "period_start": "2026-09-01", "period_end": "2026-09-30"},
    )  # as a printed PDF statement would say
    out = _post(api, api.get(f"/statements/{st['id']}"))
    assert out["ledger_check"]["status"] == "agrees", out["ledger_check"]
    d1 = data_of(api, accts["cimb"])
    assert d1["verified_as_of"] == "2026-09-30" and d1["level"] == "current" and d1["missing_periods"] == []

    nov = s.Spec(
        rows=[s.Row(date(2026, 11, 1), "MYDIN", D(20), "debit")],
        opening=D(450),
        period_start=date(2026, 11, 1),
        period_end=date(2026, 11, 1),
    )
    _, st2 = import_doc(api, s.bank_csv(nov), "nov.csv", account_id=accts["cimb"])
    _post(api, st2)
    d2 = data_of(api, accts["cimb"])
    assert d2["missing_periods"] == [{"from": "2026-10-01", "to": "2026-10-31"}]  # October never imported
    assert any("missing statement period" in i for i in d2["issues"])


@pytest.mark.req("FR-DATA-02", "FR-DATA-03")
def test_stale_account_and_exception_are_not_verified(api, accts, monkeypatch):
    monkeypatch.setattr(clock, "today", lambda: date(2027, 1, 15))
    bad = s.october_bank(break_running_at=5)
    _, st = import_doc(api, s.render(bad), "bad.pdf")
    _post(api, st, exception_reason="bank misprint, approved")
    d = data_of(api, accts["mb"])
    assert d["verified_as_of"] is None  # an exception is never "verified" (C2, FR-DATA-03)
    assert d["level"] == "stale" and any("No statement since 31 Oct 2026" in i for i in d["issues"])
    assert any("exception" in i for i in d["issues"])
    acct = next(a for a in api.get("/accounts") if a["id"] == accts["mb"])
    assert acct["data"]["freshness"].startswith("Statements up to 31 Oct 2026")
