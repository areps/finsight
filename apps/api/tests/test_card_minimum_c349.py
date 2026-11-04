"""Owner decision C-34-9 (2026-11-04) — card minimum payment:
printed statement minimum always wins; otherwise an explicitly labelled Estimate from the ISSUER's effective-dated
rule when loaded, else BNM's baseline (said so); billed instalments never counted twice; arrears added; over-limit
and minimum floors only from the issuer rule (never invented); the breakdown and the rule used are kept."""

import uuid
from datetime import date

import pytest

from finsight.accounts import service as accounts
from finsight.accounts.models import Institution
from finsight.cards import minimum
from finsight.cards import service as cards
from finsight.instalments import service as plans
from finsight.statutory.models import StatutoryRule
from tests.test_phase4 import TODAY, D, epp, w  # noqa: F401


def _issuer_card(db, balance="2600.00", limit="20000.00"):
    inst = Institution(code=f"T{uuid.uuid4().hex[:6].upper()}", name="Synthetic Bank", kind="bank")
    db.add(inst)
    db.flush()
    card = accounts.create_account(
        db,
        kind="credit_card",
        nickname=f"Card {inst.code}",
        institution_id=inst.id,
        opening_balance=D(balance),
        opening_date=date(2026, 10, 1),
        card={"credit_limit": D(limit), "statement_day": 25, "due_day": 14},
    )
    db.commit()
    return inst, card


def _issuer_rule(db, inst, **value):
    db.add(
        StatutoryRule(
            code=f"card.min_repayment.{inst.code}",
            effective_from=date(2026, 1, 1),
            effective_to=None,
            value={"pct_of_outstanding": "5.00", **value},
            status="loaded",
            confidence="O",
            source_url="https://example.invalid/synthetic-issuer-terms",
            reviewed_on=date(2026, 11, 4),
            note="synthetic issuer rule for tests",
        )
    )
    db.commit()


@pytest.mark.req("FR-CC-10", "FR-CC-11", "BR-CC-05", "C-34-9")
def test_without_an_issuer_rule_the_bnm_baseline_is_used_and_said_so(db, w):  # noqa: F811
    e = minimum.estimate_minimum(db, w["card"], TODAY, date(2026, 11, 25))
    assert e["label"] == "Estimate" and e["basis"] == "bnm_baseline" and e["rule"]["code"] == "card.min_repayment"
    assert "aren't loaded" in e["issuer_note"]
    assert e["components"]["issuer_floor"] is None and e["components"]["over_limit_included"] is False


@pytest.mark.req("FR-CC-10", "FR-CC-11", "C-34-9")
def test_issuer_rule_with_floor_and_over_limit(db):
    inst, card = _issuer_card(db, balance="600.00", limit="500.00")  # RM100 over the limit
    _issuer_rule(db, inst, floor="50.00", adds_over_limit=True)
    e = minimum.estimate_minimum(db, card, TODAY, date(2026, 11, 25))
    c = e["components"]
    assert e["basis"] == "issuer" and e["rule"]["code"] == f"card.min_repayment.{inst.code}"
    assert c["over_limit_amount"] == D(100) and c["over_limit_included"] is True
    assert c["base_for_percentage"] == D(500)  # the over-limit part is paid in full, so not also in the 5% base
    assert c["percentage_amount"] == D(25) and e["amount"] == D(125)  # 25 + 100; above the RM50 floor
    small_inst, small = _issuer_card(db, balance="300.00", limit="5000.00")
    _issuer_rule(db, small_inst, floor="50.00")
    e = minimum.estimate_minimum(db, small, TODAY, date(2026, 11, 25))
    assert e["components"]["percentage_amount"] == D(15) and e["components"]["floor_applied"] is True
    assert e["amount"] == D(50)  # issuer floor
    tiny_inst, tiny = _issuer_card(db, balance="30.00", limit="5000.00")
    _issuer_rule(db, tiny_inst, floor="50.00")
    assert minimum.estimate_minimum(db, tiny, TODAY)["amount"] == D(30)  # never more than you owe


@pytest.mark.req("FR-CC-10", "C-34-9")
def test_over_limit_is_never_added_without_an_issuer_rule(db):
    _, card = _issuer_card(db, balance="600.00", limit="500.00")
    e = minimum.estimate_minimum(db, card, TODAY, date(2026, 11, 25))
    assert e["components"]["over_limit_amount"] == D(100) and e["components"]["over_limit_included"] is False
    assert e["amount"] == D(30)  # 5% x 600 only; the over-limit amount is shown, not invented into the figure


@pytest.mark.req("FR-CC-10", "C-34-9", "BR-CC-08")
def test_arrears_are_added_once_and_taken_out_of_the_base(db, w):  # noqa: F811
    card = w["card"]
    cards.create_cycle(
        db,
        card.id,
        statement_date=date(2026, 9, 25),
        due_date=date(2026, 10, 14),
        statement_balance=D(2600),
        minimum_due=D(130),
    )
    db.commit()
    e = minimum.estimate_minimum(db, card, TODAY, date(2026, 11, 25))  # due date passed, nothing paid
    c = e["components"]
    assert c["arrears"] == D(130) and c["arrears_from_statement"] == "2026-09-25"
    assert c["base_for_percentage"] == D(2470) and c["percentage_amount"] == D("123.50")
    assert e["amount"] == D("253.50")  # 5% x (2600 − 130) + 130


@pytest.mark.req("FR-CC-14", "BR-CC-09", "C-34-9")
def test_billed_instalment_is_never_in_both_the_base_and_the_instalments(db, w):  # noqa: F811
    card = w["card"]
    p = epp(db, w, first=date(2026, 10, 20))  # RM2,400 / 12 = RM200
    cyc = cards.create_cycle(
        db,
        card.id,
        statement_date=date(2026, 10, 25),
        due_date=date(2026, 11, 14),
        statement_balance=D(2800),
        minimum_due=D(330),
    )
    plans.bill_due(db, card.id, cyc)
    db.commit()
    e = minimum.estimate_minimum(db, card, TODAY, date(2026, 11, 25))
    c = e["components"]
    # outstanding 5000 = 2600 retail + 2400 plan; instalment 1 billed (in the balance), 2,200 still unbilled
    assert c["unbilled_plan_principal_excluded"] == D(2200)
    assert [i["instalment_no"] for i in e["instalments_included"]] == [2]  # instalment 1 is not added again
    assert c["epp_btp_instalments"] == D(200)
    # instalment 2 is excluded from the base (it is part of the unbilled principal) and added once
    assert c["base_for_percentage"] == D(2800) and e["amount"] == D(140) + D(200)
    assert len({(i["plan_id"], i["instalment_no"]) for i in e["instalments_included"]}) == len(
        e["instalments_included"]
    )
    assert str(p.id) in {i["plan_id"] for i in e["instalments_included"]}


@pytest.mark.req("FR-CC-10", "FR-CC-13", "BR-CC-08", "C-34-9")
def test_printed_minimum_wins_and_the_estimate_keeps_its_source(db, w):  # noqa: F811
    card = w["card"]
    row = minimum.snapshot_estimate(db, card, TODAY)
    db.commit()
    assert row.components["basis"] == "bnm_baseline" and row.components["rule_code"] == "card.min_repayment"
    assert "percentage_amount" in row.components
    est = row.estimated_minimum
    cyc = cards.create_cycle(
        db,
        card.id,
        statement_date=row.statement_date,
        due_date=date(2026, 12, 14),
        statement_balance=D(2600),
        minimum_due=D(150),
    )  # the printed figure differs
    minimum.on_statement(db, cyc)
    db.commit()
    pf = minimum.payable_fields(db, card, TODAY)
    assert pf["actual_payable"]["minimum_due"] == D(150)  # printed figure is what's payable
    assert pf["last_variance"]["estimated"] == est and pf["last_variance"]["actual"] == D(150)
    assert pf["estimated_minimum"]["statement_date"] != row.statement_date.isoformat()  # only for the NEXT one
