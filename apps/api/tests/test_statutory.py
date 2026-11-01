"""Statutory rules (FR-STAT-01..06, FR-INC-11 warn-only, BR-SOC-03/04; AT-98..101, AT-122, AT-133..135).
Only official [O] rows are loaded; everything else is "not loaded" and the payslip value stays the truth."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from finsight.statutory import service as stat
from finsight.statutory.models import StatutoryRule
from tests import synthetic as s
from tests.test_api_security import client  # noqa: F401
from tests.test_imports_e2e import accts, api  # noqa: F401
from tests.test_imports_payslips import upload_payslip

D = Decimal


@pytest.mark.req("FR-STAT-01", "FR-STAT-02", "FR-STAT-06")
def test_lookup_is_by_date_and_unloaded_rules_say_so(db):
    assert stat.lookup(db, "socso.wage_ceiling", date(2026, 9, 30)).value["amount"] == "6000.00"
    with pytest.raises(stat.RuleNotLoaded):  # before the effective date there is no loaded rule (AT-100)
        stat.lookup(db, "socso.wage_ceiling", date(2024, 9, 30))
    with pytest.raises(stat.RuleNotLoaded) as e:  # unverified source → not loaded, never guessed (AT-101, OI-14)
        stat.lookup(db, "epf.third_schedule", date(2026, 9, 30))
    assert "OI-14" in e.value.reason
    with pytest.raises(stat.RuleNotLoaded):
        stat.lookup(db, "tax.resident.ya2026", date(2026, 9, 30))
    reg = {r["code"]: r for r in stat.register(db)}
    assert reg["eis.act800.bands"]["status"] == "not_loaded" and reg["socso.wage_ceiling"]["confidence"] == "O"
    assert all(r["source_url"].startswith("https://") and r["reviewed_on"] for r in reg.values())


@pytest.mark.req("FR-STAT-06", "OI-14")
def test_only_official_rows_can_be_loaded(db):
    db.add(
        StatutoryRule(
            code="epf.third_schedule",
            effective_from=date(2027, 1, 1),
            value={},
            status="loaded",
            confidence="S",
            source_url="https://example.invalid",
            reviewed_on=date(2026, 10, 31),
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


@pytest.mark.req("FR-STAT-03", "AT-98", "AT-99", "BR-SOC-01")
def test_cross_check_uses_bands_never_a_percentage(db):
    on, wage = date(2026, 9, 30), D("6200.00")
    f = {
        x.item: x
        for x in stat.cross_check(
            db,
            on=on,
            wage=wage,
            items={"socso": D("29.75"), "employee_epf": D("682")},
            worker_status="local",
            participation="unknown",
        )
    }
    assert f["socso"].status == "ok"  # official top band above the ceiling
    assert f["employee_epf"].status == "not_checked" and f["eis"].status == "not_checked"  # no plain-% fallback
    wrong = {
        x.item: x
        for x in stat.cross_check(
            db, on=on, wage=wage, items={"socso": D("31.00")}, worker_status="local", participation="unknown"
        )
    }
    assert wrong["socso"].status == "check_with_hr"
    below = {
        x.item: x
        for x in stat.cross_check(
            db, on=on, wage=D("4000"), items={"socso": D("20.00")}, worker_status="local", participation="unknown"
        )
    }
    assert below["socso"].status == "not_checked"  # band rows below the ceiling aren't loaded


@pytest.mark.req("AT-122", "BR-SOC-03")
def test_skbbk_mandatory_window_then_voluntary_for_locals(db):
    june = {
        x.item: x
        for x in stat.cross_check(
            db, on=date(2026, 6, 30), wage=D("6200"), items={}, worker_status="local", participation="unknown"
        )
    }
    aug = {
        x.item: x
        for x in stat.cross_check(
            db, on=date(2026, 8, 31), wage=D("6200"), items={}, worker_status="local", participation="unknown"
        )
    }
    may = {
        x.item: x
        for x in stat.cross_check(
            db, on=date(2026, 5, 31), wage=D("6200"), items={}, worker_status="local", participation="unknown"
        )
    }
    assert june["skbbk"].status == "check_with_hr"  # mandatory for everyone until 7 Jul 2026
    assert aug["skbbk"].status == "ok"  # voluntary for locals afterwards (AT-133)
    assert "skbbk" not in may  # before 1 Jun 2026 no SKBBK at all


@pytest.mark.req("AT-133", "AT-134", "AT-135", "FR-INC-20", "FR-INC-11")
def test_payslip_infers_skbbk_participation_and_warns_foreign_workers(api, accts):
    local = api.post(
        "/income-sources", {"name": "Acme Sdn Bhd", "deposit_account_id": accts["mb"], "worker_status": "local"}
    )["id"]
    with_skbbk = s.september_payslip(
        deductions=[
            ("EPF", D("682.00")),
            ("SOCSO", D("29.75")),
            ("Lindung 24 Jam", D("44.65")),
            ("EIS", D("11.90")),
            ("PCB", D("251.00")),
        ]
    )
    _, ps = upload_payslip(api, s.payslip_pdf(with_skbbk))
    checks = {c["check"]: c for c in ps["validation"]}
    assert checks["statutory_skbbk"]["status"] == "pass" and checks["statutory_socso"]["status"] == "pass"
    assert checks["statutory_employee_epf"]["status"] == "n/a" and ps["readiness"] == "ready"
    api.post(f"/payslips/{ps['id']}/post", {})
    src = next(x for x in api.get("/income-sources") if x["id"] == local)
    assert src["skbbk_participation"] == "opted_in"  # inferred from the payslip (AT-134)

    foreign = api.post(
        "/income-sources", {"name": "Other Co", "deposit_account_id": accts["mb"], "worker_status": "foreign"}
    )["id"]
    _, ps2 = upload_payslip(api, s.payslip_pdf(s.september_payslip(employer_name="OTHER CO (SYNTHETIC)")))
    checks2 = {c["check"]: c for c in ps2["validation"]}
    assert checks2["statutory_skbbk"]["status"] == "warn" and "foreign" in checks2["statutory_skbbk"]["detail"]
    assert ps2["income_source_id"] == foreign and ps2["readiness"] == "ready"  # warn-only: still postable (AT-135)
    out = api.post(f"/payslips/{ps2['id']}/post", {})
    assert out["status"] == "posted"


@pytest.mark.req("FR-STAT-07")
def test_rule_register_is_listed_for_the_owner(api):
    rows = api.get("/statutory/rules")
    assert {"loaded", "not_loaded"} <= {r["status"] for r in rows}
