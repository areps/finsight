"""Phase 5a — everyday decisions (docs/design/phase-5/README.md; owner G1 2026-11-04).
Every future figure is a projection; salary only from ≥3 months of matched net-pay deposits; committed view never
includes income or estimated spending; spendable excludes held / earmarked / unresolved money and unused credit;
card purchases, card-funded bills, BNPL via card and EPP instalments are paid inside the card bill once."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from finsight.accounts import service as accounts
from finsight.commitments import service as commitments
from finsight.core.errors import AppError
from finsight.forecast import service as fc
from finsight.funds import service as funds
from finsight.income import service as income
from finsight.instalments import service as plans
from finsight.reports.integrity import run_checks
from finsight.settings.service import patch_settings
from finsight.transactions import service as tx
from tests.test_api_security import client  # noqa: F401

D = lambda x: Decimal(str(x)).quantize(Decimal("0.01"))  # noqa: E731
TODAY = date(2026, 11, 20)


def code(fn):
    with pytest.raises(AppError) as e:
        fn()
    return e.value.code


@pytest.fixture
def w(db):
    bank = accounts.create_account(
        db, kind="bank", nickname="Bank", opening_balance=D(5000), opening_date=date(2026, 7, 1)
    )
    card = accounts.create_account(
        db,
        kind="credit_card",
        nickname="Card",
        opening_balance=D(0),
        opening_date=date(2026, 7, 1),
        card={"credit_limit": D(8000), "statement_day": 25, "due_day": 14},
    )
    db.commit()
    return {"bank": bank, "card": card}


def salary(db, w, months=3, amount="4000.00", payday=25):
    src = income.create_source(
        db,
        name="Acme",
        employer="Acme",
        deposit_account_id=w["bank"].id,
        payday_rule={"day": payday},
        worker_status="local",
    )
    for k, (y, m) in enumerate([(2026, 10), (2026, 9), (2026, 8)][:months]):
        income.create_record(
            db,
            source_id=src.id,
            period_start=date(y, m, 1),
            period_end=date(y, m, 28),
            deposit={
                "account_id": w["bank"].id,
                "date": date(y, m, 25),
                "amount": D(amount) + (D(100) if k == 1 else D(0)),
            },
        )
    db.commit()
    return src


# ------------------------------------------------------------------ salary: projected, never invented
@pytest.mark.req("FR-INC-17", "FR-CF-14", "FR-CF-09")
def test_no_salary_projected_without_three_months_of_matched_deposits(db, w):
    salary(db, w, months=2)
    f = fc.forecast(db, TODAY)
    assert f["salary"]["available"] is False and "found 2" in f["salary"]["sources"][0]["reason"]
    assert not any(x["group"] == "salary" for x in f["flows"])
    assert "salary not included" in f["with_estimates"]["includes"]
    assert fc.until_payday(db, TODAY)["next_payday"] is None


@pytest.mark.req("FR-INC-17", "FR-CF-14", "FR-CF-08", "FR-CF-09")
def test_projected_salary_is_median_net_across_months_and_never_in_committed_view(db, w):
    salary(db, w)  # 4000, 4100, 4000 → median 4000
    f = fc.forecast(db, TODAY)
    s = f["salary"]["sources"][0]
    assert s["amount"] == D(4000) and s["label"] == "Projected income"
    assert s["paydays"] == ["2026-11-25", "2026-12-25"]  # crosses a calendar month within 60 days
    pays = [x for x in f["flows"] if x["group"] == "salary"]
    assert [p["basis"] for p in pays] == ["Projected income"] * 2
    day = {p["date"]: p for p in f["series"]}
    assert day["2026-11-25"]["committed"] == day["2026-11-24"]["committed"]  # committed view: no income
    assert day["2026-11-25"]["with_estimates"] - day["2026-11-24"]["with_estimates"] == D(4000)
    assert f["label"] == "Projection"


# ------------------------------------------------------------------ spendable = genuinely available money
@pytest.mark.req("FR-CF-10", "FR-PASS-08", "AT-03")
def test_opening_excludes_unresolved_held_money_and_unused_credit(db, w):
    funds.receive_unknown(
        db, on=date(2026, 11, 2), amount=D(3000), to_account_id=w["bank"].id, from_name="Father", note=None
    )
    db.commit()
    f = fc.forecast(db, TODAY)
    assert f["opening_spendable"] == D(5000)  # the RM3,000 of unresolved ownership is not yours to spend
    assert "Unused credit limits are not cash" in f["opening_note"]


# ------------------------------------------------------------------ buffer
@pytest.mark.req("FR-CF-10")
def test_buffer_defaults_to_rm500_is_configurable_and_rm0_allowed(db, w):
    assert fc.buffer_amount(db) == D(500)
    patch_settings(db, {"forecast_buffer": "0"})
    assert fc.buffer_amount(db) == D(0)
    patch_settings(db, {"forecast_buffer": "1200.50"})
    assert fc.buffer_amount(db) == D("1200.50")
    assert code(lambda: patch_settings(db, {"forecast_buffer": "-1"})) == "setting_invalid"
    assert code(lambda: patch_settings(db, {"forecast_buffer": "abc"})) == "setting_invalid"
    assert code(lambda: patch_settings(db, {"forecast_buffer": "1.234"})) == "setting_invalid"


# ------------------------------------------------------------------ commitments & cards: cash timing, counted once
@pytest.mark.req("FR-CF-07", "FR-CF-11", "FR-COM-25", "FR-CC-14", "FR-BNPL-06")
def test_card_purchases_bills_and_instalments_paid_once_in_the_card_bill(db, w):
    card, bank = w["card"], w["bank"]
    tx.spend(
        db, on=date(2026, 11, 18), amount=D(300), from_account_id=card.id, category_code="5110", description="Dinner"
    )
    plans.create_plan(
        db,
        kind="epp",
        card_id=card.id,
        label="Phone",
        principal=D(2400),
        tenure=12,
        conversion_date=date(2026, 11, 10),
        first_billing_date=date(2026, 11, 25),
        merchant="Store",
        record_purchase={"category_code": "5230", "description": "Phone"},
    )
    commitments.create(
        db,
        kind="subscription",
        label="Netflix",
        settlement_path="via_card",
        cadence="monthly",
        start_date=date(2026, 12, 5),
        funding_account_id=card.id,
        due_day=5,
        expected_amount=D(55),
    )
    commitments.create(
        db,
        kind="recurring_bill",
        label="TNB",
        settlement_path="direct_cash",
        cadence="monthly",
        start_date=date(2026, 11, 28),
        funding_account_id=bank.id,
        due_day=28,
        expected_amount=D(120),
    )
    db.commit()
    f = fc.forecast(db, TODAY)
    bills = {x["date"]: x for x in f["flows"] if x["group"] == "card"}
    # statement 25 Nov → due 14 Dec: dinner 300 + EPP instalment 1 (200); the RM2,200 unbilled principal is NOT due
    assert bills["2026-12-14"]["amount"] == D(-500)
    # statement 25 Dec → due 14 Jan: EPP instalment 2 (200) + Netflix on 5 Dec (55) — inside the card bill, once
    assert bills["2027-01-14"]["amount"] == D(-255)
    assert not any(x["label"] == "Netflix" for x in f["flows"])  # never a separate cash line
    tnb = [x for x in f["flows"] if x["label"] == "TNB"]
    assert [x["date"] for x in tnb] == ["2026-11-28", "2026-12-28"] and all(x["basis"] == "Confirmed" for x in tnb)
    # every committed outflow is in the committed series exactly once
    committed_out = sum(
        (x["amount"] for x in f["flows"] if x["basis"] in ("Confirmed", "Estimate") and x["group"] != "essentials"),
        D(0),
    )
    assert f["committed"]["end"] == f["opening_spendable"] + committed_out
    m = fc.forecast(db, TODAY, card_payments="minimum")
    mins = [x for x in m["flows"] if x["group"] == "card"]
    assert len(mins) == 1 and mins[0]["basis"] == "Estimate" and -mins[0]["amount"] < D(500)
    assert run_checks(db) == []


@pytest.mark.req("FR-CF-11", "FR-BNPL-06", "AT-36")
def test_bnpl_paid_by_card_appears_only_in_the_card_bill(db, w):
    from finsight.bnpl import service as bnpl

    atome = accounts.create_account(db, kind="bnpl", nickname="Atome")
    plan = bnpl.create_plan(
        db,
        account_id=atome.id,
        provider="Atome",
        purchase_date=date(2026, 11, 15),
        purchase_amount=D(300),
        count=3,
        first_due_date=date(2026, 12, 15),
    )
    from finsight.commitments.models import Commitment

    com = db.get(Commitment, plan.commitment_id)
    com.settlement_path, com.funding_account_id = "via_card", w["card"].id
    db.commit()
    f = fc.forecast(db, TODAY)
    assert not any(x["group"] == "bnpl" for x in f["flows"])  # charged to the card: not a separate cash outflow
    jan = next(x for x in f["flows"] if x["group"] == "card" and x["date"] == "2027-01-14")
    assert jan["amount"] == D(-100)  # Dec 15 instalment lands in the Dec 25 statement, paid 14 Jan


# ------------------------------------------------------------------ until payday, shortfall
@pytest.mark.req("FR-CF-10", "FR-CF-08")
def test_until_payday_safe_to_spend_and_shortfall(db, w):
    salary(db, w)
    commitments.create(
        db,
        kind="recurring_bill",
        label="Rent",
        settlement_path="direct_cash",
        cadence="monthly",
        start_date=date(2026, 11, 22),
        funding_account_id=w["bank"].id,
        due_day=22,
        expected_amount=D(4400),
    )
    db.commit()
    u = fc.until_payday(db, TODAY)
    # salary deposits (3 × ~4,000) raised the bank: spendable = 5,000 + 12,100
    assert u["next_payday"] == "2026-11-25" and u["days_left"] == 5
    assert u["committed_before_payday"] == D(4400) and u["buffer"] == D(500)
    assert u["available_until_payday"] == u["spendable_now"] - D(4400) - D(500)
    assert u["safe_per_day"] == (u["available_until_payday"] / 5).quantize(D("0.01"), rounding="ROUND_DOWN")
    assert u["shortfall"] is None and u["label"] == "Projection"
    patch_settings(db, {"forecast_buffer": "13000"})
    u = fc.until_payday(db, TODAY)
    assert u["safe_per_day"] == D(0) and u["shortfall"]["date"] <= "2026-11-22"


# ------------------------------------------------------------------ essentials estimate
@pytest.mark.req("FR-CF-07", "FR-CF-09")
def test_essentials_unavailable_without_three_complete_tracked_months(db, w):
    tx.spend(
        db,
        on=date(2026, 10, 5),
        amount=D(400),
        from_account_id=w["bank"].id,
        category_code="5130",
        description="Groceries",
    )
    db.commit()
    e = fc.essentials(db, TODAY)
    assert e["available"] is False and "no spending recorded" in e["reason"]
    assert "essentials estimate unavailable" in fc.forecast(db, TODAY)["with_estimates"]["includes"]


@pytest.mark.req("FR-CF-07", "FR-CF-09", "FR-COM-25")
def test_essentials_median_excludes_commitments_transfers_and_is_estimate_only(db, w):
    bank = w["bank"]
    for m, amt in ((8, 900), (9, 1100), (10, 1000)):
        tx.spend(
            db,
            on=date(2026, m, 6),
            amount=D(amt),
            from_account_id=bank.id,
            category_code="5130",
            description="Groceries",
        )
        tx.spend(
            db, on=date(2026, m, 9), amount=D(50), from_account_id=bank.id, category_code="5410", description="Cinema"
        )
    com = commitments.create(
        db,
        kind="recurring_bill",
        label="TNB",
        settlement_path="direct_cash",
        cadence="monthly",
        start_date=date(2026, 8, 20),
        funding_account_id=bank.id,
        due_day=20,
        expected_amount=D(150),
    )
    ev, j = tx.spend(
        db, on=date(2026, 9, 20), amount=D(150), from_account_id=bank.id, category_code="5480", description="TNB bill"
    )
    from sqlalchemy import select

    from finsight.commitments.models import CommitmentOccurrence
    from finsight.ledger.models import Posting

    occ = db.scalar(
        select(CommitmentOccurrence).where(
            CommitmentOccurrence.commitment_id == com.id, CommitmentOccurrence.due_date == date(2026, 9, 20)
        )
    )
    p = db.scalar(
        select(Posting).where(Posting.journal_id == j.id, Posting.ledger_account_id == bank.ledger_account_id)
    )
    commitments.link_payment(db, occ.id, posting_id=p.id, amount=D(150))
    save = accounts.create_account(
        db, kind="bank", nickname="Save", opening_balance=D(0), opening_date=date(2026, 7, 1)
    )
    tx.transfer(db, on=date(2026, 9, 10), amount=D(700), from_account_id=bank.id, to_account_id=save.id)  # not spending
    db.commit()
    e = fc.essentials(db, TODAY)
    assert e["available"] and e["monthly"] == D(1000)  # median of 900/1100/1000; cinema and the TNB commitment excluded
    f = fc.forecast(db, TODAY)
    assert f["essentials_daily_total"] < 0 and not any(
        x["group"] == "essentials" for x in f["flows"] if x["basis"] == "Confirmed"
    )
    day = {p["date"]: p for p in f["series"]}
    assert day["2026-11-21"]["committed"] == day["2026-11-20"]["committed"]  # committed view: no estimated spending
    assert day["2026-11-21"]["with_estimates"] < day["2026-11-20"]["with_estimates"]


# ------------------------------------------------------------------ can I afford this?
@pytest.mark.req("FR-CF-12")
def test_afford_by_cash_card_bnpl_and_epp_shows_every_effect(db, w):
    card = w["card"]
    cash = fc.afford(db, TODAY, amount=D(1000), method="cash")
    assert cash["effects"]["liquid_cash_now"] == D(-1000) and cash["verdict"] == "fits"
    assert cash["forecast_after"]["committed_lowest"]["balance"] == D(4000) and cash["label"] == "Projection"
    c = fc.afford(db, TODAY, amount=D(1000), method="card", account_id=card.id)
    assert c["effects"]["liquid_cash_now"] == D(0)
    assert c["effects"]["available_credit"] == {"before": D(8000), "after": D(7000), "over_limit": False}
    assert c["effects"]["liabilities"] == [{"account": "Card", "change": D(1000)}]
    assert c["forecast_after"]["committed_lowest"]["date"] == "2026-12-14"  # cash leaves at the bill's due date
    b = fc.afford(db, TODAY, amount=D(300), method="bnpl", instalments=3, first_due=date(2026, 12, 1))
    assert [r["amount"] for r in b["effects"]["upcoming_repayments"]] == [D(100)] * 3
    assert b["forecast_after"]["committed_lowest"]["balance"] == D(4800)  # 2 of 3 instalments inside 60 days
    e = fc.afford(db, TODAY, amount=D(1200), method="epp", account_id=card.id, instalments=6)
    assert [r["amount"] for r in e["effects"]["upcoming_repayments"]] == [D(200)] * 6
    assert "No interest or fee assumed" in e["effects"]["interest_note"]
    big = fc.afford(db, TODAY, amount=D(9000), method="card", account_id=card.id)
    assert big["effects"]["available_credit"]["over_limit"] is True and big["verdict"] == "does_not_fit"
    tight = fc.afford(db, TODAY, amount=D(4700), method="cash")
    assert tight["verdict"] == "tight"
    assert code(lambda: fc.afford(db, TODAY, amount=D(1), method="card")) == "card_required"
    assert code(lambda: fc.afford(db, TODAY, amount=D(0), method="cash")) == "amount_invalid"
    assert code(lambda: fc.afford(db, TODAY, amount=D(5), method="epp", account_id=card.id)) == "instalments_required"
    assert code(lambda: fc.afford(db, TODAY, amount=D(5), method="gold")) == "method_invalid"


# ------------------------------------------------------------------ debt service, minimum-only, health, salary
@pytest.mark.req("FR-CF-11", "FR-CC-09", "FR-HEALTH-01", "FR-HEALTH-02", "FR-SAV-03", "FR-INC-18")
def test_debt_service_minimum_only_health_and_salary_dashboard(db, w):
    salary(db, w)
    tx.spend(
        db, on=date(2026, 11, 10), amount=D(2000), from_account_id=w["card"].id, category_code="5110", description="x"
    )
    from finsight.cards import service as cards

    cards.create_cycle(
        db,
        w["card"].id,
        statement_date=date(2026, 10, 25),
        due_date=date(2026, 11, 14),
        statement_balance=D(0),
        minimum_due=D(0),
    )
    db.commit()
    ds = fc.debt_service(db, date(2026, 11, 26))
    assert ds["total"] == D(2000) and ds["pct_of_projected_net_salary"] == D("50.0")
    mo = fc.minimum_only(db, w["card"], TODAY)
    assert mo["label"] == "Illustration" and mo["months_to_clear"] > 12 and mo["total_interest"] > 0
    empty = accounts.create_account(db, kind="credit_card", nickname="Empty")
    assert fc.minimum_only(db, empty, TODAY)["available"] is False
    h = fc.snapshot_health(db, TODAY)
    assert h["metrics"]["spendable_after_buffer"] == h["metrics"]["liquid_net_position"] + D(2000) - D(500)
    assert h["data_complete"] is False and "Bank" in h["incomplete_accounts"]  # no statements imported
    assert "never counted as emergency money" in h["note"]
    fc.snapshot_health(db, TODAY + timedelta(days=1))
    assert len(fc.snapshot_health(db, date(2026, 12, 2))["history"]) == 2  # one per month
    sd = fc.salary_dashboard(db)
    assert len(sd) == 3 and sd[0]["deposit_received"] and sd[0]["gross"] is None  # net only: no breakdown
    src = income.create_source(db, name="Side", deposit_account_id=w["bank"].id)
    income.create_record(
        db,
        source_id=src.id,
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 31),
        breakdown={
            "earnings": [{"type": "basic", "amount": D(5000)}],
            "employee_deductions": [{"type": "employee_epf", "amount": D(550)}],
            "employer_contributions": [{"type": "employer_epf", "amount": D(650)}],
        },
    )
    db.commit()
    row = next(r for r in fc.salary_dashboard(db) if r["source"] == "Side")
    assert (row["gross"], row["employee_deductions"], row["employer_contributions"]) == (D(5000), D(550), D(650))
    assert row["effective_deduction_pct"] == D("11.0") and row["net"] == D(4450)


@pytest.mark.req("FR-CF-08")
def test_forecast_input_validation_and_api(db, w, client):  # noqa: F811
    assert code(lambda: fc.forecast(db, TODAY, 0)) == "horizon_invalid"
    assert code(lambda: fc.forecast(db, TODAY, card_payments="half")) == "card_payments_invalid"
    from tests.test_api_security import login, write_headers

    assert client.get("/api/v1/forecast").status_code == 401
    assert login(client).status_code == 204
    for path in (
        "/forecast",
        "/forecast/until-payday",
        "/forecast/debt-service",
        "/health-metrics",
        "/income/salary-dashboard",
        f"/forecast/minimum-only/{w['card'].id}",
    ):
        assert client.get("/api/v1" + path).status_code == 200, path
    r = client.post(
        "/api/v1/forecast/afford", json={"amount": "50.00", "method": "cash"}, headers=write_headers(client)
    )
    assert r.status_code == 200 and r.json()["verdict"] in ("fits", "tight", "does_not_fit")
    assert uuid.UUID(str(w["card"].id))
