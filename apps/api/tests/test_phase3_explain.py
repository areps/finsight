"""Phase 3: explainability text for every kind of transaction (FR-TXN-05, FR-SPEND-08), merchant-rule management
(FR-TXN-04) and input validation on the spending endpoints. Plain-language reasons only — no causation claims."""

import pytest

from finsight.core.errors import AppError
from finsight.funds import service as funds
from finsight.spending import service as spending
from finsight.transactions import service as tx
from tests.test_phase3 import OCT, D, spend, world  # noqa: F401

CAUSAL = ("because you", "caused", "you felt", "stress", "emotional")


def _explain(db, ev):
    out = spending.explain(db, ev)
    text = " ".join(out["reasons"]).lower()
    assert out["reasons"] and not any(w in text for w in CAUSAL)  # FR-SPEND-08
    return text


@pytest.mark.req("FR-TXN-05", "FR-SPEND-08")
def test_every_kind_of_transaction_is_explained_without_causal_claims(db, world):  # noqa: F811
    mb, cimb, tng, amex = world["mb"], world["cimb"], world["tng"], world["amex"]
    ev, _ = spend(db, amex, 40, OCT(2), "SYNTH BOOKSHOP KL", cat="5599")
    t = _explain(db, ev)
    assert "spending" in t and "card" in t
    spending.remember(db, "SYNTH BOOKSHOP", "5110")
    ev2, _ = spend(db, mb, 30, OCT(3), "SYNTH BOOKSHOP PJ", cat="5110")
    assert "you confirmed" in _explain(db, ev2) or "category" in _explain(db, ev2)
    r, _ = tx.ewallet_reload(db, on=OCT(4), amount=D(50), ewallet_account_id=tng.id, funding_account_id=mb.id)
    assert "not spending" in _explain(db, r)
    c, _ = tx.card_repayment(db, on=OCT(5), amount=D(40), card_account_id=amex.id, from_account_id=mb.id)
    assert "card bill" in _explain(db, c)
    t2, _ = tx.transfer(db, on=OCT(6), amount=D(10), from_account_id=mb.id, to_account_id=cimb.id)
    assert "own accounts" in _explain(db, t2)
    rf, _ = tx.refund(db, on=OCT(7), amount=D(5), to_account_id=mb.id, category_code="5110", description="REFUND")
    assert "not income" in _explain(db, rf)
    ch, _ = tx.charge(db, on=OCT(8), amount=D(1), account_id=mb.id, account_code="5990", description="FEE")
    assert "financing cost" in _explain(db, ch)
    inc, _ = tx.income_other(db, on=OCT(9), amount=D(2), to_account_id=mb.id, income_code="4310", description="HIBAH")
    assert "recorded as" in _explain(db, inc)
    _, unknown_ev, _ = funds.receive_unknown(
        db, on=OCT(10), amount=D(100), to_account_id=mb.id, from_name=None, note=None
    )
    assert "unresolved" in _explain(db, unknown_ev)


@pytest.mark.req("FR-TXN-04")
def test_merchant_rules_confirm_change_list_forget_and_validate(db, world):  # noqa: F811
    r = spending.remember(db, "SYNTH GYM BANGSAR", "5410")
    assert spending.remember(db, "SYNTH GYM BANGSAR", "5410").confirmations == 2
    changed = spending.remember(db, "SYNTH GYM BANGSAR", "5420")
    assert changed.category_code == "5420" and changed.confirmations == 1
    assert [x["merchant_key"] for x in spending.rules(db)] == [r.merchant_key]
    with pytest.raises(AppError):
        spending.remember(db, "SYNTH GYM", "1100")  # not a spending category
    with pytest.raises(AppError):
        spending.remember(db, "1234 5678", "5410")  # no merchant in the text
    spending.forget(db, r.id)
    spending.forget(db, r.id)  # forgetting twice is harmless
    assert spending.rules(db) == []
    hint = spending.classify(db, "SOMETHING UNHEARD OF")
    assert hint["category_code"] is None


@pytest.mark.req("FR-SPEND-07", "FR-SPEND-03")
def test_month_input_and_nature_labels(db):
    with pytest.raises(AppError):
        spending.month_bounds("2026/10")
    assert spending.previous_month("2026-01") == "2025-12"
    assert spending.nature_of("5599") == "unclassified"
    assert spending.nature_of("5130") == "essential"
    assert spending.nature_of("5130", "exceptional") == "exceptional"
    assert spending.nature_of("5410") == "discretionary"
