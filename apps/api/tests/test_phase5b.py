"""Phase 5b (owner GO 2026-11-04): budgets, savings goals, alerts, reviews, what-if scenarios.
Budgets use the personal-spending ledger (your share only; reimbursements, card repayments, reloads, transfers and
BNPL settlements never add budget spending); goals never change net worth; alerts are not repeated for an unchanged
condition; reviews separate actual / incomplete; scenarios never persist anything."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from finsight.accounts import service as accounts
from finsight.accounts.models import Counterparty
from finsight.budgets import alerts, reviews
from finsight.budgets import service as bud
from finsight.budgets.models import AlertState
from finsight.commitments import service as commitments
from finsight.core.errors import AppError
from finsight.forecast import scenarios
from finsight.funds import service as funds
from finsight.income import service as income
from finsight.reports import service as reports
from finsight.reports.integrity import run_checks
from finsight.settings.service import patch_settings
from finsight.transactions import service as tx
from tests.test_assistant_preview import diff, fingerprint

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
    save = accounts.create_account(
        db, kind="bank", nickname="Savings", opening_balance=D(0), opening_date=date(2026, 7, 1)
    )
    tng = accounts.create_account(
        db, kind="ewallet", nickname="TNG", opening_balance=D(0), opening_date=date(2026, 7, 1)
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
    return {"bank": bank, "save": save, "tng": tng, "card": card}


# ------------------------------------------------------------------ 1. budgets use personal spending, never twice
@pytest.mark.req("FR-BUD-04", "FR-BUD-03", "FR-SHARE-04", "INV-03")
def test_budget_counts_only_your_actual_share_and_never_settlements(db, w):
    bank, card, tng, save = w["bank"], w["card"], w["tng"], w["save"]
    food = bud.set_budget(db, category_code="5100", amount=D(500))  # Food & drink incl. subcategories
    tx.shared_purchase(
        db,
        on=date(2026, 11, 3),
        total=D(60),
        paid_from_account_id=card.id,
        category_code="5120",
        my_share=D(12),
        others=[{"name": "Ben", "amount": D(48)}],
        merchant="ZUS",
    )
    ben = db.scalars(select(Counterparty).where(Counterparty.name == "Ben")).one()
    tx.reimbursement_received(db, on=date(2026, 11, 5), amount=D(48), to_account_id=bank.id, counterparty_id=ben.id)
    tx.ewallet_reload(db, on=date(2026, 11, 6), amount=D(200), ewallet_account_id=tng.id, funding_account_id=card.id)
    tx.spend(
        db, on=date(2026, 11, 7), amount=D(8), from_account_id=tng.id, category_code="5110", description="Nasi lemak"
    )
    tx.card_repayment(db, on=date(2026, 11, 14), amount=D(272), card_account_id=card.id, from_account_id=bank.id)
    tx.transfer(db, on=date(2026, 11, 15), amount=D(300), from_account_id=bank.id, to_account_id=save.id)
    tx.spend(
        db, on=date(2026, 11, 16), amount=D(100), from_account_id=card.id, category_code="5130", description="Groceries"
    )
    tx.refund(
        db, on=date(2026, 11, 17), amount=D(20), to_account_id=card.id, category_code="5130", description="Refund"
    )
    from finsight.bnpl import service as bnpl

    atome = accounts.create_account(db, kind="bnpl", nickname="Atome")
    plan = bnpl.create_plan(
        db,
        account_id=atome.id,
        provider="Atome",
        purchase_date=date(2026, 11, 10),
        purchase_amount=D(90),
        count=3,
        first_due_date=date(2026, 11, 18),
        category_code="5140",
    )
    bnpl.pay_instalment(db, bnpl.instalments(db, plan.id)[0].id, on=date(2026, 11, 18), from_account_id=card.id)
    db.commit()
    s = bud.budget_status(db, food, TODAY)
    # 12 (your share) + 8 (TNG parking-meal) + 100 − 20 (groceries net of refund) + 90 (BNPL, once at purchase)
    assert s["spent"] == D(190) and s["includes_subcategories"]
    assert {x["code"] for x in s["subcategories"]} == {"5110", "5120", "5130", "5140"}
    assert s["remaining"] == D(310) and not s["overspent"] and s["projected_label"].startswith("Estimate")
    leaf = bud.set_budget(db, category_code="5130", amount=D(50))
    assert bud.budget_status(db, leaf, TODAY)["spent"] == D(80) and bud.budget_status(db, leaf, TODAY)["overspent"]
    assert run_checks(db) == []


@pytest.mark.req("FR-BUD-01", "FR-COM-25")
def test_commitment_spending_is_shown_apart_from_discretionary(db, w):
    from finsight.commitments.models import CommitmentOccurrence
    from finsight.ledger.models import Posting

    b = bud.set_budget(db, category_code="5400", amount=D(300))
    com = commitments.create(
        db,
        kind="subscription",
        label="Netflix",
        settlement_path="via_card",
        cadence="monthly",
        start_date=date(2026, 11, 5),
        funding_account_id=w["card"].id,
        due_day=5,
        expected_amount=D(55),
    )
    ev, j = tx.spend(
        db,
        on=date(2026, 11, 5),
        amount=D(55),
        from_account_id=w["card"].id,
        category_code="5490",
        description="NETFLIX",
    )
    occ = db.scalar(select(CommitmentOccurrence).where(CommitmentOccurrence.commitment_id == com.id))
    p = db.scalar(
        select(Posting).where(Posting.journal_id == j.id, Posting.ledger_account_id == w["card"].ledger_account_id)
    )
    commitments.link_payment(db, occ.id, posting_id=p.id, amount=D(55))
    tx.spend(
        db, on=date(2026, 11, 9), amount=D(40), from_account_id=w["bank"].id, category_code="5410", description="Cinema"
    )
    db.commit()
    s = bud.budget_status(db, b, TODAY)
    assert (s["spent"], s["committed"], s["discretionary"]) == (D(95), D(55), D(40))


# ------------------------------------------------------------------ 2. calendar and salary-cycle periods
@pytest.mark.req("FR-BUD-01", "FR-PER-02")
def test_calendar_and_salary_cycle_periods(db, w):
    assert bud.period_bounds(db, "calendar", TODAY) == (date(2026, 11, 1), date(2026, 11, 30))
    assert code(lambda: bud.period_bounds(db, "salary_cycle", TODAY)) == "payday_unknown"
    income.create_source(db, name="Acme", deposit_account_id=w["bank"].id, payday_rule={"day": 25})
    db.commit()
    assert bud.period_bounds(db, "salary_cycle", TODAY) == (date(2026, 10, 25), date(2026, 11, 24))
    assert bud.period_bounds(db, "salary_cycle", date(2026, 12, 28)) == (date(2026, 12, 25), date(2027, 1, 24))
    assert code(lambda: bud.period_bounds(db, "fortnight", TODAY)) == "period_invalid"
    b = bud.set_budget(db, category_code="5110", amount=D(400), period_kind="salary_cycle")
    assert bud.budget_status(db, b, TODAY)["period"] == {"start": "2026-10-25", "end": "2026-11-24"}
    assert code(lambda: bud.set_budget(db, category_code="1100", amount=D(5))) == "category_invalid"
    assert code(lambda: bud.set_budget(db, category_code="5110", amount=D(0))) == "amount_invalid"
    bud.delete_budget(db, b.id)
    assert code(lambda: bud.delete_budget(db, b.id)) == "budget_not_found"


@pytest.mark.req("FR-BUD-02")
def test_budget_suggestions_need_three_tracked_months(db, w):
    assert bud.suggestions(db, date(2026, 8, 20))["available"] is False
    for m, amt in ((8, 300), (9, 500), (10, 400)):
        tx.spend(
            db,
            on=date(2026, m, 5),
            amount=D(amt),
            from_account_id=w["bank"].id,
            category_code="5110",
            description="Food",
        )
    db.commit()
    s = bud.suggestions(db, TODAY)
    food = next(i for i in s["items"] if i["category_code"] == "5100")
    assert s["available"] and food["suggested"] == D(400)


# ------------------------------------------------------------------ 3. savings goals: no artificial savings
@pytest.mark.req("FR-SAV-01", "FR-PASS-08", "BR-EAR-01")
def test_goals_track_set_aside_or_savings_money_without_changing_net_worth(db, w):
    nw0 = reports.position(db, TODAY)["net_worth"]["amount"]
    f, _, _ = funds.earmark_own(db, on=date(2026, 11, 2), account_id=w["bank"].id, amount=D(1200), label="Holiday")
    g = bud.create_goal(db, name="Holiday", target_amount=D(3000), target_date=date(2027, 5, 1), fund_id=f.id)
    db.commit()
    assert reports.position(db, TODAY)["net_worth"]["amount"] == nw0  # earmarking isn't income or expense
    s = bud.goal_status(db, g, TODAY)
    assert (s["current"], s["pct"], s["remaining"]) == (D(1200), D("40.0"), D(1800))
    assert s["needed_per_month"] == D(300)  # 6 months left
    tx.transfer(db, on=date(2026, 11, 10), amount=D(500), from_account_id=w["bank"].id, to_account_id=w["save"].id)
    g2 = bud.create_goal(db, name="Emergency", target_amount=D(5000), account_id=w["save"].id)
    db.commit()
    s2 = bud.goal_status(db, g2, TODAY)
    assert s2["current"] == D(500) and s2["moved_in_this_month"] == D(500)
    assert reports.position(db, TODAY)["net_worth"]["amount"] == nw0  # a transfer between own accounts isn't saving
    assert "doesn't change your net worth" in s2["note"]
    assert code(lambda: bud.create_goal(db, name="X", target_amount=D(10))) == "goal_link_required"
    assert (
        code(lambda: bud.create_goal(db, name="X", target_amount=D(10), account_id=w["card"].id)) == "account_invalid"
    )
    assert code(lambda: bud.create_goal(db, name=" ", target_amount=D(10), account_id=w["save"].id)) == "name_required"
    bud.close_goal(db, g2.id)
    assert [x["name"] for x in bud.goals(db, TODAY)] == ["Holiday"]
    assert run_checks(db) == []


# ------------------------------------------------------------------ 4. alerts: meaningful, never repeated
@pytest.mark.req("FR-ALERT-01", "FR-ALERT-02", "FR-ALERT-03")
def test_alerts_raise_once_per_condition_and_resolve(db, w):
    from finsight.cards import service as cards

    b = bud.set_budget(db, category_code="5110", amount=D(100))
    tx.spend(
        db, on=date(2026, 11, 3), amount=D(95), from_account_id=w["bank"].id, category_code="5110", description="Food"
    )
    commitments.create(
        db,
        kind="recurring_bill",
        label="TNB",
        settlement_path="direct_cash",
        cadence="monthly",
        start_date=date(2026, 11, 22),
        funding_account_id=w["bank"].id,
        due_day=22,
        expected_amount=D(120),
    )
    commitments.create(
        db,
        kind="insurance",
        label="Takaful",
        settlement_path="direct_cash",
        cadence="monthly",
        start_date=date(2026, 11, 10),
        funding_account_id=w["bank"].id,
        due_day=10,
        expected_amount=D(80),
    )
    cards.create_cycle(
        db,
        w["card"].id,
        statement_date=date(2026, 10, 25),
        due_date=date(2026, 11, 23),
        statement_balance=D(900),
        minimum_due=D(45),
    )
    db.commit()
    first = alerts.sync(db, TODAY)
    types = sorted(a["type"] for a in first)
    assert types == ["budget", "card_due", "missed", "upcoming"]  # 95% budget, card due, Takaful past due, TNB soon
    assert all(a["new"] for a in first)
    assert "check whether it was paid" in next(a for a in first if a["type"] == "missed")["message"]
    again = alerts.sync(db, TODAY)
    assert len(again) == 4 and db.scalar(select(AlertState.id).where(AlertState.status == "resolved")) is None
    budget_alert = next(a for a in again if a["type"] == "budget")
    alerts.dismiss(db, uuid.UUID(budget_alert["id"]))
    assert "budget" not in {a["type"] for a in alerts.sync(db, TODAY)}  # unchanged condition: stays dismissed
    tx.spend(
        db, on=date(2026, 11, 4), amount=D(10), from_account_id=w["bank"].id, category_code="5110", description="Food"
    )
    db.commit()
    raised = next(a for a in alerts.sync(db, TODAY) if a["type"] == "budget")  # changed (now over) → once more
    assert "over budget" in raised["message"] and raised["new"]
    alerts.mark_seen(db)
    assert not any(a["new"] for a in alerts.sync(db, TODAY))
    bud.delete_budget(db, b.id)
    db.commit()
    assert "budget" not in {a["type"] for a in alerts.sync(db, TODAY)}
    assert db.scalar(select(AlertState.status).where(AlertState.type == "budget")) == "resolved"
    patch_settings(db, {"alerts_disabled": ["upcoming", "missed"]})
    assert {a["type"] for a in alerts.sync(db, TODAY)} == {"card_due"}
    assert code(lambda: patch_settings(db, {"alerts_disabled": ["nagging"]})) == "setting_invalid"
    assert code(lambda: patch_settings(db, {"alert_budget_warn_pct": 0})) == "setting_invalid"
    assert code(lambda: patch_settings(db, {"alert_upcoming_days": 99})) == "setting_invalid"
    assert code(lambda: alerts.dismiss(db, uuid.uuid4())) == "alert_not_found"


@pytest.mark.req("FR-ALERT-01", "FR-CF-10")
def test_shortfall_and_missed_card_payment_alerts(db, w):
    from finsight.cards import service as cards

    commitments.create(
        db,
        kind="recurring_bill",
        label="Rent",
        settlement_path="direct_cash",
        cadence="monthly",
        start_date=date(2026, 12, 1),
        funding_account_id=w["bank"].id,
        due_day=1,
        expected_amount=D(4800),
    )
    cards.create_cycle(
        db,
        w["card"].id,
        statement_date=date(2026, 9, 25),
        due_date=date(2026, 10, 14),
        statement_balance=D(300),
        minimum_due=D(50),
    )
    db.commit()
    got = {a["type"]: a for a in alerts.sync(db, TODAY)}
    assert "shortfall" in got and "A projection" in got["shortfall"]["message"]
    assert "missed" in got and "isn't recorded as paid" in got["missed"]["message"]


# ------------------------------------------------------------------ 5. reviews: actual vs incomplete
@pytest.mark.req("FR-REV-01", "FR-REV-02", "FR-PER-05")
def test_reviews_label_incomplete_records_and_never_compare_them(db, w):
    tx.spend(
        db, on=date(2026, 10, 5), amount=D(300), from_account_id=w["bank"].id, category_code="5110", description="Food"
    )
    db.commit()
    r = reviews.review(db, "month", date(2026, 10, 1), TODAY)
    assert r["status"] == "incomplete" and "Bank" in r["incomplete_accounts"]
    assert r["comparison"] is None and "incomplete" in r["comparison_note"]
    assert r["actual"]["personal_spending"] == D(300) and r["actual"]["label"].startswith("Actual")
    assert reviews.review(db, "quarter", date(2026, 11, 3), TODAY)["period"] == {
        "start": "2026-10-01",
        "end": "2026-12-31",
    }
    assert reviews.review(db, "year", TODAY, TODAY)["partial_period"] is True
    assert code(lambda: reviews.review(db, "decade", TODAY, TODAY)) == "review_kind_invalid"
    assert code(lambda: reviews.review(db, "month", date(2027, 3, 1), TODAY)) == "review_future"


@pytest.mark.req("FR-REV-01", "FR-REV-02")
def test_complete_periods_are_compared(db, w):
    from finsight.accounts.models import FinancialAccount
    from finsight.imports.models import Statement

    for fa in db.scalars(select(FinancialAccount).where(FinancialAccount.kind.in_(("bank", "ewallet", "credit_card")))):
        for s, e in ((date(2026, 9, 1), date(2026, 9, 30)), (date(2026, 10, 1), date(2026, 10, 31))):
            db.add(
                Statement(
                    financial_account_id=fa.id,
                    statement_type="bank",
                    tier="T1",
                    status="posted",
                    period_start=s,
                    period_end=e,
                )
            )
    tx.spend(
        db, on=date(2026, 9, 5), amount=D(200), from_account_id=w["bank"].id, category_code="5110", description="Food"
    )
    tx.spend(
        db, on=date(2026, 10, 5), amount=D(320), from_account_id=w["bank"].id, category_code="5110", description="Food"
    )
    db.commit()
    r = reviews.review(db, "month", date(2026, 10, 1), TODAY)
    assert r["status"] == "complete" and r["comparison"]["personal_spending_change"] == D(120)
    assert any("rose by RM120" in t for t in r["suggestions"])


# ------------------------------------------------------------------ 6/7. scenarios: simulations only, explicit
@pytest.mark.req("FR-CF-13", "FR-CC-09", "FR-CF-09")
def test_scenarios_are_simulations_and_disclose_limits(db, w):
    card = w["card"]
    tx.spend(db, on=date(2026, 11, 10), amount=D(2000), from_account_id=card.id, category_code="5230", description="TV")
    sub = commitments.create(
        db,
        kind="subscription",
        label="Gym",
        settlement_path="direct_cash",
        cadence="monthly",
        start_date=date(2026, 11, 28),
        funding_account_id=w["bank"].id,
        due_day=28,
        expected_amount=D(150),
    )
    for m in (8, 9, 10):
        tx.spend(
            db,
            on=date(2026, m, 5),
            amount=D(400),
            from_account_id=w["bank"].id,
            category_code="5410",
            description="Fun",
        )
    db.commit()
    before = fingerprint()
    mo = scenarios.run(db, TODAY, "pay_minimum_only")
    assert mo["persisted"] is False and mo["label"].startswith("Simulation")
    assert mo["debt"]["card_debt_left_at_end"] > mo["debt"]["card_debt_left_if_paid_in_full"]
    assert "uncertain" in mo["debt"]["interest_note"]
    assert "excludes future salary" in mo["scenario"]["committed"]["confidence"]
    full = scenarios.run(db, TODAY, "pay_cards_in_full")
    assert full["scenario"]["committed"]["end"] <= mo["scenario"]["committed"]["end"]
    cancel = scenarios.run(db, TODAY, "cancel_commitments", {"commitment_ids": [str(sub.id)]})
    assert cancel["difference_end_committed"] == D(300)  # two Gym payments in 60 days
    extra = scenarios.run(db, TODAY, "extra_debt_payment", {"amount": "500"})
    assert extra["difference_end_committed"] == D(-500) and extra["debt"]["debt_reduced_by"] == D(500)
    cut = scenarios.run(db, TODAY, "cut_discretionary", {"pct": 20})
    assert cut["debt"]["estimated_cash_kept_60_days"] == D(160) and cut["debt"]["label"] == "Estimate"
    assert diff(before, fingerprint()) == []  # nothing was written by any scenario
    assert code(lambda: scenarios.run(db, TODAY, "win_lottery")) == "scenario_invalid"
    assert code(lambda: scenarios.run(db, TODAY, "cancel_commitments")) == "commitments_required"
    assert code(lambda: scenarios.run(db, TODAY, "extra_debt_payment", {"amount": "0"})) == "amount_invalid"
    assert code(lambda: scenarios.run(db, TODAY, "cut_discretionary", {"pct": -5})) == "pct_invalid"
    assert code(lambda: scenarios.run(db, TODAY, "cut_discretionary", {"pct": 150})) == "pct_invalid"
    assert code(lambda: scenarios.run(db, date(2026, 8, 1), "cut_discretionary")) == "history_insufficient"


@pytest.mark.req("FR-BUD-03", "FR-ALERT-03", "FR-REV-01", "FR-CF-13")
def test_phase5b_api(db, w, client):  # noqa: F811
    from tests.test_api_security import login, write_headers

    assert client.get("/api/v1/budgets").status_code == 401
    assert login(client).status_code == 204
    h = write_headers(client)
    assert (
        client.put("/api/v1/budgets", json={"category_code": "5110", "amount": "300.00"}, headers=h).status_code == 200
    )
    assert "budgets" in client.get("/api/v1/budgets").json()
    r = client.post(
        "/api/v1/goals", json={"name": "Trip", "target_amount": "1000", "account_id": str(w["save"].id)}, headers=h
    )
    assert r.status_code == 201
    assert client.post(f"/api/v1/goals/{r.json()['id']}/close", headers=h).status_code == 204
    assert isinstance(client.get("/api/v1/alerts").json(), list)
    assert client.post("/api/v1/alerts/seen", headers=h).status_code == 204
    assert client.get("/api/v1/reviews?kind=month").status_code == 200
    s = client.post("/api/v1/scenarios", json={"kind": "pay_cards_in_full"}, headers=h)
    assert s.status_code == 200 and s.json()["persisted"] is False
    bid = client.get("/api/v1/budgets").json()["budgets"][0]["id"]
    assert client.delete(f"/api/v1/budgets/{bid}", headers=h).status_code == 204


from tests.test_api_security import client  # noqa: E402,F401


@pytest.mark.req("FR-CF-13")
def test_zero_percent_cut_is_exactly_the_baseline_and_saves_nothing(db, w):
    tx.spend(
        db, on=date(2026, 11, 10), amount=D(300), from_account_id=w["card"].id, category_code="5410", description="Fun"
    )
    db.commit()
    before = fingerprint()
    for today in (TODAY, date(2026, 8, 1)):  # with and without 3 months of history: 0% needs none
        r = scenarios.run(db, today, "cut_discretionary", {"pct": 0})
        assert r["scenario"] == r["baseline"] and r["difference_end_committed"] == D(0)
        assert r["debt"]["estimated_cash_kept_60_days"] == D(0) and r["persisted"] is False
    assert diff(before, fingerprint()) == []


@pytest.mark.req("FR-SAV-01", "BR-EAR-01")
def test_goals_sharing_one_account_never_double_count(db, w):
    save = w["save"]
    tx.transfer(db, on=date(2026, 11, 2), amount=D(1000), from_account_id=w["bank"].id, to_account_id=save.id)
    db.commit()
    nw0 = reports.position(db, TODAY)["net_worth"]["amount"]
    a = bud.create_goal(db, name="Trip", target_amount=D(2000), account_id=save.id)
    b = bud.create_goal(db, name="Laptop", target_amount=D(3000), account_id=save.id)
    db.commit()
    got = {x["name"]: x for x in bud.goals(db, TODAY)}
    assert got["Trip"]["current"] + got["Laptop"]["current"] == D(1000)  # split, not 1,000 each
    assert got["Trip"]["current"] == D(500) and got["Trip"]["goals_sharing_source"] == 2
    c = bud.create_goal(db, name="Car tax", target_amount=D(300), account_id=save.id, allocated_amount=D(300))
    db.commit()
    got = {x["name"]: x for x in bud.goals(db, TODAY)}
    assert got["Car tax"]["current"] == D(300) and got["Trip"]["current"] == got["Laptop"]["current"] == D(350)
    assert sum(x["current"] for x in got.values()) == D(1000) and all(x["warning"] is None for x in got.values())
    # over-allocation: explicit warning, funding scaled to what's there, never more than the balance
    from finsight.budgets.models import SavingsGoal

    db.get(SavingsGoal, a.id).allocated_amount = D(800)
    db.get(SavingsGoal, b.id).allocated_amount = D(600)
    db.commit()
    got = {x["name"]: x for x in bud.goals(db, TODAY)}
    assert sum(x["current"] for x in got.values()) == D(1000)
    assert all("only RM1000" in x["warning"] for x in got.values())
    assert got["Trip"]["current"] == D("470.58") and got["Laptop"]["current"] == D("352.94")
    # Car tax asked RM300: pro-rata 176.470… → it takes the remaining sen so the total is exactly RM1,000.00
    assert got["Car tax"]["current"] == D("176.48")
    assert got["Trip"]["current"] + got["Laptop"]["current"] + got["Car tax"]["current"] == D("1000.00")
    assert reports.position(db, TODAY)["net_worth"]["amount"] == nw0  # goals never inflate net worth
    f, _, _ = funds.earmark_own(db, on=date(2026, 11, 3), account_id=w["bank"].id, amount=D(90), label="Gifts")
    g1 = bud.create_goal(db, name="Raya", target_amount=D(500), fund_id=f.id)
    g2 = bud.create_goal(db, name="Birthday", target_amount=D(500), fund_id=f.id)
    db.commit()
    assert bud.goal_status(db, g1, TODAY)["current"] + bud.goal_status(db, g2, TODAY)["current"] == D(90)
    assert (
        code(lambda: bud.create_goal(db, name="X", target_amount=D(5), account_id=save.id, allocated_amount=D(0)))
        == "allocation_invalid"
    )
    assert reports.position(db, TODAY)["net_worth"]["amount"] == nw0
    assert c and run_checks(db) == []


@pytest.mark.req("FR-SAV-01", "BR-EAR-01", "FR-PASS-08")
def test_account_goal_and_set_aside_goal_never_share_the_same_cash(db, w):
    """Bank RM5,000 of which RM1,000 is set aside for a holiday: a goal on the set-aside money sees RM1,000, a goal
    on the bank account sees only the free RM4,000 — together exactly RM5,000, never RM6,000."""
    bank = w["bank"]
    f, _, _ = funds.earmark_own(db, on=date(2026, 11, 2), account_id=bank.id, amount=D(1000), label="Holiday")
    nw0 = reports.position(db, TODAY)["net_worth"]["amount"]
    hol = bud.create_goal(db, name="Holiday", target_amount=D(2000), fund_id=f.id)
    emer = bud.create_goal(db, name="Emergency", target_amount=D(10000), account_id=bank.id)
    db.commit()
    h, e = bud.goal_status(db, hol, TODAY), bud.goal_status(db, emer, TODAY)
    assert h["current"] == D(1000) and e["current"] == D(4000)
    assert h["current"] + e["current"] == D(5000)  # the account's real balance, counted once
    funds.receive_unknown(db, on=date(2026, 11, 3), amount=D(300), to_account_id=bank.id, from_name=None, note=None)
    db.commit()
    assert bud.goal_status(db, emer, TODAY)["current"] == D(4000)  # unresolved money isn't goal money either
    nw = reports.position(db, TODAY)["net_worth"]
    assert nw["provisional"] and nw["range"][0] == nw0  # unresolved money: provisional, lower bound excludes it
    assert run_checks(db) == []
