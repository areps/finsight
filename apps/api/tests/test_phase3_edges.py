"""Phase 3 edge cases that protect money correctness: stale suggestions, refunds over the purchase, matching
settings validation, cash flow with reversals and transfer fees (FR-MATCH-09/10, FR-CF-02/03, INV-08)."""

import pytest

from finsight.core.errors import AppError
from finsight.relationships import service as rel
from finsight.spending import cashflow
from finsight.transactions import service as tx
from tests.test_phase3 import OCT, D, _unknown, spend, world  # noqa: F401


def _code(fn):
    with pytest.raises(AppError) as e:
        fn()
    return e.value.code


@pytest.mark.req("FR-MATCH-09", "INV-08")
def test_suggestion_goes_stale_when_a_transaction_is_reversed(db, world):  # noqa: F811
    mb, cimb = world["mb"], world["cimb"]
    out_ev, _ = spend(db, mb, 300, OCT(3), "DUITNOW TRANSFER to CIMB Save")
    _unknown(db, cimb, 300, OCT(3), note="Incoming transfer")
    db.commit()
    (g,) = rel.suggest(db)
    tx.reverse_event(db, out_ev.id, "entered by mistake", OCT(4))
    db.commit()
    assert _code(lambda: rel.confirm(db, g.id)) == "match_stale"
    assert rel.suggest(db) == []  # withdrawn once its evidence is gone


@pytest.mark.req("FR-MATCH-09")
def test_rejected_suggestion_cannot_then_be_confirmed(db, world):  # noqa: F811
    mb, cimb = world["mb"], world["cimb"]
    spend(db, mb, 120, OCT(3), "DUITNOW TRANSFER to CIMB Save")
    _unknown(db, cimb, 120, OCT(3), note="Incoming transfer")
    db.commit()
    (g,) = rel.suggest(db)
    rel.reject(db, g.id)
    assert _code(lambda: rel.confirm(db, g.id)) == "match_not_open"
    assert _code(lambda: rel.reject(db, g.id)) in ("match_not_open", "match_decided")


@pytest.mark.req("FR-MATCH-10")
def test_matching_settings_are_validated(db):
    assert _code(lambda: rel.set_config(db, {"nonsense": 1})) == "setting_unknown"
    assert _code(lambda: rel.set_config(db, {"amount_tolerance": "abc"})) == "setting_invalid"
    assert _code(lambda: rel.set_config(db, {"amount_tolerance": "75"})) == "setting_invalid"
    assert _code(lambda: rel.set_config(db, {"salary_window_days": True})) == "setting_invalid"
    assert _code(lambda: rel.set_config(db, {"salary_window_days": 500})) == "setting_invalid"
    cfg = rel.set_config(db, {"amount_tolerance": "1.5"})
    assert cfg["amount_tolerance"] in ("1.50", D("1.50"))
    rel.set_config(db, {"amount_tolerance": "0.5"})  # updating an existing setting
    assert str(rel.config(db)["amount_tolerance"]) == "0.50"


@pytest.mark.req("FR-CF-02", "FR-CF-03", "INV-08")
def test_cash_flow_handles_reversals_and_transfer_fees(db, world):  # noqa: F811
    mb, tng = world["mb"], world["tng"]
    ev, _ = spend(db, mb, 80, OCT(2), "Wrong entry", "5110")
    tx.reverse_event(db, ev.id, "typo", OCT(3))
    tx.ewallet_reload(db, on=OCT(5), amount=D(50), ewallet_account_id=tng.id, funding_account_id=mb.id, fee=D("0.50"))
    db.commit()
    cf = cashflow.cash_flow(db, OCT(1), OCT(31))
    assert cf["reconciles"] and cf["unexplained_difference"] == D(0)
    by = {r["key"]: r["amount"] for r in cf["inflows"] + cf["outflows"]}
    assert by.get("purchases", D(0)) == D(0)  # the reversed purchase nets to nothing
    assert by["bank_charges"] == D("-0.50")  # the reload fee is the only net effect of the reload
    assert cf["closing_balance"] == cf["opening_balance"] - D("0.50")
