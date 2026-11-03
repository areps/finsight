"""W-P2-07: the owner's real employer payslip layout (two-column, "MTD / YTD" block), via a synthetic replica.
Gross once; employee EPF → retirement asset; PCB (printed under Tax, inside Total Deduction) → tax expense;
employer contributions recorded as such, never cash; AI off; YTD captured for continuity."""

import pytest

from finsight.reports import integrity
from tests import synthetic as s
from tests.test_api_security import client, login, write_headers  # noqa: F401
from tests.test_imports_e2e import accts, api, balance, code_bal, work  # noqa: F401
from tests.test_imports_payslips import upload_payslip

D = s.D


@pytest.mark.req("FR-INC-03", "FR-INC-07", "FR-INC-10", "AT-82", "AT-85", "AT-111", "AT-112", "W-P2-07")
def test_mtdytd_payslip_posts_once_with_ai_off(api, accts, db):  # noqa: F811
    api.post("/income-sources", {"name": "SynthCo", "employer": "SYNTHCO SDN BHD", "deposit_account_id": accts["mb"]})
    p = s.april_mtdytd_payslip()
    doc, ps = upload_payslip(api, s.mtdytd_payslip_pdf(p))
    assert (doc["kind"], doc["tier"], doc["ai_calls"]) == ("payslip", "T1", 0)
    assert ps["readiness"] == "ready", ps["validation"]
    checks = {c["check"]: c["status"] for c in ps["validation"]}
    assert checks["gross"] == checks["total_deductions"] == checks["net"] == "pass"
    mb_before = balance(db, accts["mb"])
    out = api.post(f"/payslips/{ps['id']}/post", {})
    assert out["status"] == "posted"
    db.expire_all()
    assert code_bal(db, "4110") == D("-4200.00")  # gross once
    assert code_bal(db, "1410") == D("462.00")  # employee EPF → retirement asset, never an expense
    assert code_bal(db, "5850") == D("35.00")  # PCB from the Tax block → tax expense
    assert code_bal(db, "4700") == D(0)  # employer EPF: not cash, not income while tracking is off
    assert code_bal(db, "1320") == p.net  # net salary due until the bank deposit arrives
    assert balance(db, accts["mb"]) == mb_before  # a payslip moves no cash
    assert integrity.run_checks(db) == []


@pytest.mark.req("FR-INC-10", "AT-84")
def test_mtdytd_payslip_that_does_not_add_up_is_not_ready(api, accts):  # noqa: F811
    p = s.april_mtdytd_payslip(net_override=D("3999.99"))
    _, ps = upload_payslip(api, s.mtdytd_payslip_pdf(p))
    assert ps["readiness"] != "ready"
    api.post(f"/payslips/{ps['id']}/post", {}, expect=409)
