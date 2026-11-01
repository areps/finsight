"""Payslip import end to end (FR-INC-03..10; AT-82/83/84/85/97/111/112/120/129). Synthetic payslips only.
Figures are not statutory-checked (FR-STAT rows unverified, OI-14): the payslip's own values are the truth."""

import uuid
from datetime import date

import pytest
from sqlalchemy import select

from finsight.imports.models import PayslipImport
from finsight.ledger.models import Journal, Posting
from finsight.reports import integrity
from tests import synthetic as s
from tests.test_api_security import client  # noqa: F401
from tests.test_imports_e2e import accts, api, balance, code_bal, import_doc, work  # noqa: F401

D = s.D


def upload_payslip(api, data: bytes, name="payslip.pdf"):
    doc = api.upload(data, name)
    work()
    doc = api.get(f"/documents/{doc['id']}")
    return doc, (api.get(f"/payslips/{doc['payslip_id']}") if doc["payslip_id"] else None)


@pytest.fixture
def acme(api, accts):
    return api.post("/income-sources", {"name": "Acme Sdn Bhd", "deposit_account_id": accts["mb"]})["id"]


@pytest.mark.req("AT-82", "AT-85", "AT-111", "AT-112", "FR-INC-03", "FR-INC-07", "FR-INC-10", "INV-09a")
def test_payslip_pdf_posts_breakdown_with_ai_off(api, accts, acme, db):
    p = s.september_payslip()
    doc, ps = upload_payslip(api, s.payslip_pdf(p))
    assert (doc["kind"], doc["status"], doc["tier"], doc["ai_calls"]) == ("payslip", "staged", "T1", 0)
    assert ps["income_source_id"] == acme and ps["readiness"] == "ready"
    assert {c["check"]: c["status"] for c in ps["validation"]}["net"] == "pass"
    mb_before = balance(db, accts["mb"])
    out = api.post(f"/payslips/{ps['id']}/post", {})
    assert out["status"] == "posted" and out["income_record_id"]
    db.expire_all()
    assert code_bal(db, "4110") == D(-5900) and code_bal(db, "4120") == D(-300)  # gross once
    assert code_bal(db, "1410") == D(682)  # employee EPF → retirement asset, never an expense (AT-111)
    assert code_bal(db, "5850") == D(251)  # PCB → tax expense (AT-112)
    assert code_bal(db, "4700") == D(0)  # employer EPF not posted while tracking is off, never cash (AT-85)
    assert code_bal(db, "1320") == p.net  # salary due until the deposit arrives
    assert balance(db, accts["mb"]) == mb_before  # a payslip moves no cash
    j = db.scalar(select(Journal).where(Journal.kind == "salary_payslip"))
    assert j.source == "import"
    assert integrity.run_checks(db) == []


@pytest.mark.req("AT-83", "FR-INC-03")
def test_photographed_payslip_goes_through_local_ocr(api, accts, acme):
    p = s.september_payslip()
    _, text = upload_payslip(api, s.payslip_pdf(p), "a.pdf")
    doc, photo = upload_payslip(api, s.image(s.payslip_pdf(p), "JPEG"), "a.jpg")
    assert doc["tier"] == "T2" and photo["readiness"] == "ready"
    key = lambda x: [(i["side"], i["type"], i["amount"]) for i in x["items"]]  # noqa: E731
    assert key(photo) == key(text)


@pytest.mark.req("AT-84", "FR-INC-10", "FR-IMP-10")
def test_payslip_that_does_not_add_up_cannot_be_posted(api, accts, acme):
    doc, ps = upload_payslip(api, s.payslip_pdf(s.september_payslip(net_override=D("5300.00"))))
    assert doc["status"] == "drift" and ps["readiness"] == "failed"
    r = api.post(f"/payslips/{ps['id']}/post", {}, expect=409)
    assert r["code"] == "payslip_not_valid" and "net" in r["failing"]


@pytest.mark.req("AT-120", "AT-129", "INV-07", "INV-09a", "INV-09b")
def test_payslip_after_an_imported_salary_deposit_is_a_non_cash_reclassification(api, accts, acme, db):
    p = s.september_payslip()
    bank = s.Spec(
        rows=[s.Row(date(2026, 9, 28), "SALARY ACME SDN BHD", p.net, "credit")],
        opening=D(4000),
        period_start=date(2026, 9, 26),
        period_end=date(2026, 9, 30),
    )
    _, st = import_doc(api, s.bank_csv(bank), "sep.csv", account_id=accts["mb"])
    sal = st["lines"][0]
    api.put(
        f"/statement-lines/{sal['id']}/decision",
        {
            "action": "salary",
            "params": {"income_source_id": acme, "period_start": "2026-09-01", "period_end": "2026-09-30"},
        },
    )
    posted = api.post(f"/statements/{st['id']}/post", {})
    db.expire_all()
    mb_before, cash_postings = balance(db, accts["mb"]), _cash_postings(db, accts)
    assert code_bal(db, "4199") == -p.net  # provisional salary
    _, ps = upload_payslip(api, s.payslip_pdf(p))
    api.post(f"/payslips/{ps['id']}/post", {})
    db.expire_all()
    assert balance(db, accts["mb"]) == mb_before  # bank untouched
    assert _cash_postings(db, accts) == cash_postings  # correction journal has zero cash lines (AT-129)
    assert code_bal(db, "4199") == D(0) and code_bal(db, "4110") == D(-5900)  # salary counted once (INV-07)
    assert code_bal(db, "1320") == D(0)
    # the statement still reconciles, unchanged
    assert api.get(f"/statements/{st['id']}")["ledger_check"] == posted["ledger_check"]
    assert integrity.run_checks(db) == []


def _cash_postings(db, accts) -> int:
    from finsight.accounts.models import FinancialAccount

    leaf = db.get(FinancialAccount, uuid.UUID(accts["mb"])).ledger_account_id
    return len(db.scalars(select(Posting.id).where(Posting.ledger_account_id == leaf)).all())


@pytest.mark.req("AT-97", "FR-INC-10")
def test_year_to_date_must_follow_on_from_the_previous_payslip(api, accts, acme):
    _, sep = upload_payslip(api, s.payslip_pdf(s.september_payslip()), "sep.pdf")
    api.post(f"/payslips/{sep['id']}/post", {})
    oct_ok = s.september_payslip(
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 31),
        pay_date=date(2026, 10, 28),
        ytd={"gross": D("62000.00"), "employee_epf": D("6820.00"), "pcb": D("2510.00")},
    )
    _, good = upload_payslip(api, s.payslip_pdf(oct_ok), "oct.pdf")
    assert {c["check"]: c["status"] for c in good["validation"]}["ytd_continuity"] == "pass"
    api.post(f"/payslips/{good['id']}/reject", {"reason": "testing the wrong one next"})
    oct_bad = s.september_payslip(
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 31),
        pay_date=date(2026, 10, 28),
        ytd={"gross": D("61000.00")},
    )
    _, bad = upload_payslip(api, s.payslip_pdf(oct_bad), "oct-bad.pdf")
    checks = {c["check"]: c for c in bad["validation"]}
    assert checks["ytd_continuity"]["status"] == "fail" and "gross" in checks["ytd_continuity"]["detail"]
    assert bad["readiness"] == "failed"


@pytest.mark.req("FR-IMP-06", "FR-INC-04", "FR-IMP-13")
def test_unknown_payslip_line_waits_for_the_owner(api, accts, acme, db):
    p = s.september_payslip(earnings=[("Basic Salary", D("5900.00")), ("Special Thing", D("300.00"))])
    _, ps = upload_payslip(api, s.payslip_pdf(p))
    odd = next(i for i in ps["items"] if i["label"] == "Special Thing")
    assert odd["type"] is None and ps["readiness"] == "failed"
    out = api.send("PATCH", f"/payslip-items/{odd['id']}", json={"type": "variable_allowance"})
    assert out["readiness"] == "ready"
    assert next(i for i in out["items"] if i["id"] == odd["id"])["edited"]
    assert api.send("PATCH", f"/payslip-items/{odd['id']}", json={"type": "pcb"}, expect=422)["code"] == (
        "line_type_invalid"
    )


@pytest.mark.req("FR-INC-03")
def test_payslip_for_an_unknown_employer_needs_the_source_chosen(api, accts, acme, db):
    _, ps = upload_payslip(api, s.payslip_pdf(s.september_payslip(employer_name="OTHER CO (SYNTHETIC)")))
    assert ps["income_source_id"] is None and ps["readiness"] == "failed"
    out = api.send("PATCH", f"/payslips/{ps['id']}", json={"income_source_id": acme})
    assert out["readiness"] == "ready"
    assert db.scalar(select(PayslipImport.status).where(PayslipImport.id == uuid.UUID(ps["id"]))) == "staged"


@pytest.mark.req("FR-INC-08", "AT-93", "BR-TAX-06")
def test_payroll_zakat_is_zakat_and_rebate_flag_is_owner_confirmed(api, accts, acme, db):
    p = s.september_payslip(
        deductions=[
            ("EPF", D("682.00")),
            ("SOCSO", D("29.75")),
            ("EIS", D("11.90")),
            ("PCB", D("151.00")),
            ("Zakat", D("100.00")),
        ]
    )
    _, ps = upload_payslip(api, s.payslip_pdf(p))
    out = api.post(f"/payslips/{ps['id']}/post", {})
    db.expire_all()
    assert code_bal(db, "5870") == D(100)  # zakat, not a generic deduction (AT-93)
    rec = next(r for r in api.get("/income-records") if r["id"] == out["income_record_id"])
    zak = next(ln for ln in rec["lines"] if ln["type"] == "zakat")
    assert zak["rebate_eligible"] is None  # never assumed
    rec = api.post(f"/income-records/{rec['id']}/zakat", {"rebate_eligible": True})
    assert next(ln for ln in rec["lines"] if ln["type"] == "zakat")["rebate_eligible"] is True
