"""Phase 3: spending views, cash flow, relationship matching, commitment discovery (docs/design/phase-3)."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

import finsight.models  # noqa: F401  (registers every table)
from finsight.accounts import service as accounts
from finsight.accounts.models import Counterparty
from finsight.commitments import service as commitments
from finsight.commitments.models import CommitmentOccurrence, CommitmentPaymentLink
from finsight.core.errors import AppError
from finsight.discovery import service as discovery
from finsight.discovery.models import CommitmentCandidate
from finsight.funds import service as funds
from finsight.ledger import service as ledger
from finsight.ledger.models import Journal, Posting
from finsight.relationships import service as rel
from finsight.reports import service as reports
from finsight.spending import cashflow, merchants
from finsight.spending import service as spending
from finsight.transactions import service as tx

D = lambda x: Decimal(str(x)).quantize(Decimal("0.01"))  # noqa: E731
OCT = lambda dd: date(2026, 10, dd)  # noqa: E731
NOW = date(2026, 11, 20)


@pytest.fixture
def world(db):
    mb = accounts.create_account(
        db, kind="bank", nickname="Maybank Savings", opening_balance=D(5000), opening_date=date(2026, 9, 30)
    )
    cimb = accounts.create_account(
        db, kind="bank", nickname="CIMB Save", opening_balance=D(0), opening_date=date(2026, 9, 30)
    )
    tng = accounts.create_account(db, kind="ewallet", nickname="Touch n Go")
    amex = accounts.create_account(
        db,
        kind="credit_card",
        nickname="Maybank AMEX",
        opening_balance=D(0),
        opening_date=date(2026, 9, 30),
        card={"credit_limit": D(10000), "statement_day": 25, "due_day": 14},
    )
    db.commit()
    return {"mb": mb, "cimb": cimb, "tng": tng, "amex": amex}


def spend(db, acct, amt, on, desc, cat="5599", merchant=None):
    return tx.spend(
        db, on=on, amount=D(amt), from_account_id=acct.id, category_code=cat, description=desc, merchant=merchant
    )


# ------------------------------------------------------------------ merchants & rules
@pytest.mark.req("FR-SPEND-05", "FR-COM-06")
def test_merchant_normalisation():
    assert merchants.merchant_key("NETFLIX.COM 866-579 SG") == "netflix"
    assert merchants.merchant_key("ZUS COFFEE KLCC") == "zus_coffee"
    assert merchants.merchant_key("ZUS COFFEE PAVILION 8821") == "zus_coffee"
    assert merchants.merchant_key("SHOPEE SPAYLATER 1/3") == "spaylater"  # provider token beats marketplace
    assert merchants.instalment_ref("ATOME INSTALMENT 1/3") == (1, 3)
    assert merchants.instalment_ref("EPP 03/12 ELECTRONICS") == (3, 12)
    assert merchants.instalment_ref("PURCHASE 12/10") is None  # a date alone is not a plan


@pytest.mark.req("FR-TXN-04", "FR-TXN-05", "FR-SPEND-01")
def test_merchant_rule_remembered_and_explained(db, world):
    ev, _ = spend(db, world["mb"], 12, OCT(3), "ZUS COFFEE KLCC", merchant="ZUS Coffee")
    assert spending.classify(db, "ZUS COFFEE PAVILION")["category_code"] is None
    tx.recategorise(db, ev.id, "5120", OCT(3))
    spending.learn_from_event(db, ev, "5120")
    c = spending.classify(db, "ZUS COFFEE PAVILION 99")
    assert c["category_code"] == "5120" and "You confirmed" in c["why"]
    ex = spending.explain(db, ev)
    assert any("Coffee" in r for r in ex["reasons"])


@pytest.mark.req("FR-TXN-04", "FR-IMP-13")
def test_import_proposal_uses_merchant_rule(db, world):
    from finsight.imports import proposals
    from finsight.imports.models import Statement, StatementLine

    spending.remember(db, "ZUS COFFEE", "5120")
    st = Statement(financial_account_id=world["mb"].id, statement_type="bank", tier="T1")
    ln = StatementLine(
        txn_date=OCT(5),
        description="ZUS COFFEE SS15 4411",
        amount=D(9),
        direction="debit",
        line_type="other",
        fingerprint="x",
        tier="T1",
    )
    p = proposals.propose(db, st, ln, world["mb"])
    assert p["params"]["category_code"] == "5120" and p["source"] == "merchant_rule"
    ln2 = StatementLine(
        txn_date=OCT(5),
        description="UNKNOWN SHOP 12",
        amount=D(9),
        direction="debit",
        line_type="other",
        fingerprint="y",
        tier="T1",
    )
    assert proposals.propose(db, st, ln2, world["mb"])["params"]["category_code"] == "5599"


# ------------------------------------------------------------------ spending views
@pytest.mark.req("FR-SPEND-04", "FR-SPEND-09", "FR-SPEND-10", "FR-SHARE-02", "INV-11", "FR-SAV-02")
def test_month_view_gross_vs_personal_and_transfers(db, world):
    amex, mb, cimb, tng = world["amex"], world["mb"], world["cimb"], world["tng"]
    tx.shared_purchase(
        db,
        on=OCT(8),
        total=D(60),
        paid_from_account_id=amex.id,
        category_code="5120",
        my_share=D(12),
        others=[{"name": "Ben", "amount": D(48)}],
        merchant="ZUS Coffee",
    )
    spend(db, mb, 200, OCT(9), "Groceries", "5130", "Tesco")
    tx.transfer(db, on=OCT(10), amount=D(1000), from_account_id=mb.id, to_account_id=cimb.id, description="to savings")
    tx.ewallet_reload(db, on=OCT(11), amount=D(200), ewallet_account_id=tng.id, funding_account_id=amex.id)
    spend(db, tng, 8, OCT(12), "Parking", "5340")
    db.commit()
    v = spending.month_view(db, "2026-10")
    assert v["gross"]["total"] == D(268)
    assert v["net_personal"]["total"] == D(220)  # 12 + 200 + 8
    assert v["bridge"]["less_other_peoples_share"] == D(48)
    assert v["bridge"]["net_personal"] == D(220)
    assert v["checks"]["difference"] == D(0)
    assert v["gross"]["card_funded"] == D(60) and v["gross"]["card_funded_share_pct"] == Decimal("22.4")
    assert v["moved_not_spent"]["total"] == D(1200)  # transfer + reload never spending
    nat = v["net_personal"]["by_nature"]
    assert nat["essential"] == D(208) and nat["discretionary"] == D(12)
    assert v["top_merchants"][0]["name"] in ("Tesco", "ZUS Coffee")


@pytest.mark.req("FR-SPEND-07", "FR-SPEND-08")
def test_month_compare_and_partial_month(db, world):
    mb = world["mb"]
    spend(db, mb, 100, date(2026, 9, 5), "A", "5130", "Tesco")
    spend(db, mb, 50, date(2026, 9, 28), "B", "5130", "Tesco")
    spend(db, mb, 80, OCT(4), "A", "5130", "Tesco")
    db.commit()
    c = spending.compare(db, "2026-10")
    assert c["total_change"] == D(-70)
    assert "not why" in c["interpretation_note"]
    p = spending.compare(db, "2026-10", today=OCT(10))  # in progress: same first 10 days of September
    assert p["previous"]["net_personal"]["total"] == D(100) and p["like_for_like_note"]


@pytest.mark.req("FR-SPEND-04")
def test_refund_reduces_net_not_gross(db, world):
    mb = world["mb"]
    spend(db, mb, 100, OCT(2), "Lazada order", "5210", "Lazada")
    tx.refund(
        db,
        on=OCT(9),
        amount=D(30),
        to_account_id=mb.id,
        category_code="5210",
        description="Lazada refund",
        merchant="Lazada",
    )
    db.commit()
    v = spending.month_view(db, "2026-10")
    assert v["gross"]["total"] == D(100) and v["net_personal"]["total"] == D(70)
    assert v["bridge"]["less_refunds"] == D(30) and v["checks"]["difference"] == D(0)


# ------------------------------------------------------------------ cash flow
@pytest.mark.req("FR-CF-01", "FR-CF-02", "FR-CF-03", "FR-CF-05", "FR-CF-06", "AT-157")
def test_cash_flow_reconciles_and_transfers_cancel(db, world):
    mb, cimb, tng, amex = world["mb"], world["cimb"], world["tng"], world["amex"]
    tx.transfer(db, on=OCT(2), amount=D(300), from_account_id=mb.id, to_account_id=cimb.id)
    tx.transfer(db, on=OCT(3), amount=D(100), from_account_id=mb.id, to_account_id=tng.id)
    spend(db, tng, 40, OCT(4), "Lunch", "5110")
    spend(db, amex, 500, OCT(5), "Phone", "5230", "Shopee")
    tx.card_repayment(db, on=OCT(20), amount=D(500), card_account_id=amex.id, from_account_id=mb.id)
    tx.shared_purchase(
        db,
        on=OCT(6),
        total=D(60),
        paid_from_account_id=amex.id,
        category_code="5120",
        my_share=D(12),
        others=[{"name": "Ben", "amount": D(48)}],
        merchant="ZUS",
    )
    ben = db.scalars(select(Counterparty).where(Counterparty.name == "Ben")).one()
    tx.reimbursement_received(db, on=OCT(15), amount=D(48), to_account_id=mb.id, counterparty_id=ben.id)
    db.commit()
    cf = cashflow.cash_flow(db, OCT(1), OCT(31))
    assert cf["reconciles"] and cf["unexplained_difference"] == D(0)
    assert cf["opening_balance"] == D(5000)
    by = {r["key"]: r["amount"] for r in cf["inflows"] + cf["outflows"]}
    assert by["purchases"] == D(-40)  # the eWallet purchase only; reload and transfers cancelled
    assert by["card_payments"] == D(-500)
    assert by["reimbursements"] == D(48)
    assert cf["separate"]["reimbursements_received"] == D(48)
    assert cf["internal_transfers_cancelled"] == 2
    assert cf["closing_balance"] == D(5000) - 40 - 500 + 48
    pe = cashflow.personal_economic(db, OCT(1), OCT(31))
    assert pe["personally_funded_spending"] == D(40 + 500 + 12)
    assert pe["unreimbursed_advances"] == D(0)
    assert pe["change_in_unfunded_card_spending"] == D(560 - 500)
    assert "not bank cash flow" in pe["note"]


# ------------------------------------------------------------------ relationship matching
def _unknown(db, acct, amt, on, name=None, note=None):
    f, ev, j = funds.receive_unknown(db, on=on, amount=D(amt), to_account_id=acct.id, from_name=name, note=note)
    return f, ev


@pytest.mark.req("FR-MATCH-08", "AT-09")
def test_equal_amounts_alone_never_match(db, world):
    spend(db, world["mb"], 200, OCT(3), "Hardware shop")
    _unknown(db, world["tng"], 200, OCT(3), note="Money received")
    db.commit()
    assert rel.suggest(db) == []


@pytest.mark.req("FR-MATCH-01", "FR-MATCH-05", "FR-MATCH-06", "FR-MATCH-09", "FR-MATCH-10", "FR-TXN-05", "INV-09")
def test_own_transfer_confirm_posts_only_non_cash_reclass(db, world):
    mb, cimb = world["mb"], world["cimb"]
    out_ev, _ = spend(db, mb, 300, OCT(3), "DUITNOW TRANSFER to CIMB Save")
    f, in_ev = _unknown(db, cimb, 300, OCT(3), note="Incoming transfer")
    db.commit()
    sug = rel.suggest(db)
    assert len(sug) == 1
    g = rel.group_out(db, sug[0])
    assert g["type"] == "own_transfer" and g["unmatched_difference"] == D(0) and len(g["items"]) == 2
    assert g["reason"] and g["treatment"] and any(e["counts"] for e in g["evidence"])
    cash_before = (accounts.account_balance(db, mb), accounts.account_balance(db, cimb))
    rel.confirm(db, sug[0].id)
    db.commit()
    assert (accounts.account_balance(db, mb), accounts.account_balance(db, cimb)) == cash_before
    v = spending.month_view(db, "2026-10")
    assert v["gross"]["total"] == D(0) and v["net_personal"]["total"] == D(0)
    assert reports.position(db, OCT(31))["net_worth"]["amount"] == D(5000)
    assert ledger.fund_cash(db, f.id) == D(0)
    ex = spending.explain(db, out_ev)
    assert any("Confirmed link" in r for r in ex["reasons"])
    assert rel.suggest(db) == []  # confirmed pairs are not re-suggested
    # a second confirm is refused
    with pytest.raises(AppError):
        rel.confirm(db, sug[0].id)


@pytest.mark.req("FR-MATCH-05", "FR-CC-01", "FR-MATCH-10")
def test_card_to_ewallet_reload_matched_expense_zero(db, world):
    amex, tng = world["amex"], world["tng"]
    spend(db, amex, 200, OCT(4), "TNG EWALLET RELOAD")
    _unknown(db, tng, 200, OCT(4), note="Reload")
    db.commit()
    (g,) = rel.suggest(db)
    assert g.rel_type == "card_reload"
    rel.confirm(db, g.id)
    db.commit()
    assert accounts.account_balance(db, tng) == D(200) and accounts.account_balance(db, amex) == D(200)
    assert reports.period_report(db, OCT(1), OCT(31))["personal_spending_total"] == D(0)
    assert reports.period_report(db, OCT(1), OCT(31))["gross_merchant_spending"]["total"] == D(0)


@pytest.mark.req("FR-MATCH-09", "FR-MATCH-08")
def test_reject_is_remembered(db, world):
    spend(db, world["mb"], 300, OCT(3), "DUITNOW TRANSFER to CIMB Save")
    _unknown(db, world["cimb"], 300, OCT(3), note="Incoming")
    db.commit()
    (g,) = rel.suggest(db)
    rel.reject(db, g.id)
    db.commit()
    assert rel.suggest(db) == []
    assert rel.list_groups(db, "rejected")


@pytest.mark.req("FR-SHARE-02", "FR-SHARE-03", "FR-SHARE-04", "FR-SHARE-05", "FR-MATCH-04", "FR-PASS-03")
def test_reimbursement_partial_and_one_receipt_many_shares(db, world):
    amex, mb = world["amex"], world["mb"]
    tx.shared_purchase(
        db,
        on=OCT(8),
        total=D(60),
        paid_from_account_id=amex.id,
        category_code="5120",
        my_share=D(12),
        others=[{"name": "Ben", "amount": D(48)}],
        merchant="ZUS",
    )
    tx.shared_purchase(
        db,
        on=OCT(12),
        total=D(40),
        paid_from_account_id=amex.id,
        category_code="5120",
        my_share=D(10),
        others=[{"name": "Ben", "amount": D(30)}],
        merchant="ZUS",
    )
    _unknown(db, mb, 50, OCT(20), name="Ben", note="Ben payback")
    _unknown(db, mb, 50, OCT(20), note="Mystery RM50")  # same amount, no evidence → never matched
    db.commit()
    sug = rel.suggest(db)
    assert len(sug) == 1 and sug[0].rel_type == "reimbursement"
    g = rel.group_out(db, sug[0])
    assert g["total_in"] == D(50) and g["total_out"] == D(50) and len(g["items"]) == 3
    rel.confirm(db, sug[0].id)
    db.commit()
    r = reports.reimbursements(db)
    assert r["reimbursable"] == D(78) and r["reimbursed"] == D(50) and r["outstanding"] == D(28)
    assert reports.period_report(db, OCT(1), OCT(31))["income"]["other_income"] == D(0)  # payback is never income
    assert ledger.balance(db, ledger.account_by_code(db, "1310").id) == D(28)


@pytest.mark.req("FR-MATCH-05", "FR-MATCH-08")
def test_refund_links_to_purchase_and_applies_category(db, world):
    mb = world["mb"]
    spend(db, mb, 100, OCT(2), "LAZADA order", "5210", "Lazada")
    tx.refund(
        db,
        on=OCT(9),
        amount=D(30),
        to_account_id=mb.id,
        category_code="5599",
        description="Lazada refund",
        merchant="Lazada",
    )
    spend(db, mb, 30, OCT(1), "Other shop", "5210", "Hardware")
    db.commit()
    (g,) = rel.suggest(db)
    assert g.rel_type == "refund"
    rel.confirm(db, g.id)
    db.commit()
    v = spending.month_view(db, "2026-10")
    cats = {c["code"]: c["amount"] for c in v["net_personal"]["by_category"]}
    assert cats == {"5210": D(100)}  # 100 + 30 - 30; the refund went to the purchase's category


@pytest.mark.req("FR-PASS-03", "FR-PASS-04", "FR-MATCH-11")
def test_pass_through_detected_and_unmatched_review(db, world):
    mb = world["mb"]
    f, _ = _unknown(db, mb, 3000, OCT(5), name="Father", note="From Father")
    funds.spend_from_fund(db, f.id, on=OCT(6), amount=D(2800), from_account_id=mb.id, description="Law firm")
    db.commit()
    sug = rel.suggest(db)
    pt = [g for g in sug if g.rel_type == "pass_through"]
    assert len(pt) == 1
    assert pt[0].total_in == D(3000) and pt[0].total_out == D(2800) and not pt[0].confirmable
    with pytest.raises(AppError):
        rel.confirm(db, pt[0].id)
    u = rel.unmatched(db)
    assert u["unresolved_money"][0]["remaining"] == D(200)  # not income, stays unresolved
    assert reports.period_report(db, OCT(1), OCT(31))["income"]["other_income"] == D(0)


@pytest.mark.req("FR-MATCH-07")
def test_configurable_windows_and_tolerance(db, world):
    spend(db, world["mb"], 300, OCT(3), "DUITNOW TRANSFER to CIMB Save")
    _unknown(db, world["cimb"], 299, OCT(9), note="Incoming")
    db.commit()
    assert rel.suggest(db) == []
    rel.set_config(db, {"transfer_window_days": 7, "amount_tolerance": "1.00"})
    db.commit()
    (g,) = rel.suggest(db)
    assert rel.group_out(db, g)["unmatched_difference"] == D(-1)
    with pytest.raises(AppError):
        rel.set_config(db, {"transfer_window_days": -1})


@pytest.mark.req("FR-PER-03", "FR-INC-17")
def test_payday_detect_then_suggest_only(db, world):
    from finsight.income import service as income

    mb = world["mb"]
    src = income.create_source(db, name="Acme", deposit_account_id=mb.id)
    db.commit()
    assert rel.payday_suggestion(db)["suggestion"] is None
    for m in (7, 8, 9, 10):
        tx_date = date(2026, m, 25)
        income.create_record(
            db,
            source_id=src.id,
            period_start=date(2026, m, 1),
            period_end=date(2026, m, 28),
            deposit={"account_id": mb.id, "date": tx_date, "amount": D(3000)},
        )
    db.commit()
    s = rel.payday_suggestion(db)
    assert s["suggestion"]["payday_day"] == 25
    from finsight.income.models import IncomeSource

    assert db.get(IncomeSource, src.id).payday_rule is None  # never applied by itself


# ------------------------------------------------------------------ commitment discovery
def _charges(db, acct, desc, amounts, start, step_days=30, cat="5490", merchant=None):
    d = start
    for a in amounts:
        spend(db, acct, a, d, desc, cat, merchant)
        d += timedelta(days=step_days)


def _cands(db):
    return list(db.scalars(select(CommitmentCandidate).where(CommitmentCandidate.status == "new")))


@pytest.mark.req("AT-137", "FR-COM-06", "FR-COM-08", "FR-COM-26", "INV-10")
def test_three_subscription_charges_one_candidate_no_postings(db, world):
    _charges(db, world["amex"], "NETFLIX.COM 866-579 SG", [55, 55, 55], date(2026, 8, 5), 31, merchant="Netflix")
    db.commit()
    jc = db.scalar(select(func.count()).select_from(Journal))
    r = discovery.run(db, NOW)
    r2 = discovery.run(db, NOW)  # idempotent
    db.commit()
    (c,) = _cands(db)
    assert c.proposed_kind == "subscription" and c.evidence_quality == "strong" and c.cadence == "monthly"
    assert c.occurrences_seen == 3 and c.rule_code == "KNOWN_SUB" and c.rule_version == 1
    assert r["created"] == 1 and r2["created"] == 0
    assert db.scalar(select(func.count()).select_from(Journal)) == jc  # discovery posts nothing
    assert discovery.candidate_out(db, c)["evidence"][0]["amount"] == D(55)


@pytest.mark.req("AT-138", "FR-COM-06")
def test_variable_bill_range(db, world):
    _charges(db, world["mb"], "MAXIS BILL PAYMENT", [88, 132, 101], date(2026, 8, 3), 31, "5480")
    db.commit()
    discovery.run(db, NOW)
    (c,) = _cands(db)
    assert c.proposed_kind == "recurring_bill" and c.amount_profile == "variable"
    assert (c.amount_min, c.amount_max) == (D(88), D(132))


@pytest.mark.req("AT-139", "FR-COM-05", "FR-COM-10")
def test_weekly_coffee_is_a_habit_not_a_commitment(db, world):
    _charges(db, world["mb"], "ZUS COFFEE KLCC", [12, 12, 12, 12, 12], date(2026, 10, 5), 7, "5120")
    db.commit()
    discovery.run(db, NOW)
    (c,) = _cands(db)
    assert c.proposed_kind == "spending_habit" and c.cadence == "weekly"
    out = discovery.habit(db, c.id)
    assert out["habit_id"] and not commitments.summary(db, NOW)["items"]


@pytest.mark.req("AT-140", "FR-COM-07")
def test_instalment_reference_creates_candidate_with_missing_info(db, world):
    spend(db, world["amex"], 100, OCT(10), "ATOME INSTALMENT 1/3", "5210")
    db.commit()
    discovery.run(db, NOW)
    (c,) = _cands(db)
    assert c.proposed_kind == "bnpl_plan" and c.rule_code == "INST_REF" and c.evidence_quality == "strong"
    assert c.details["total_payments"] == 3
    assert "total_principal" in c.missing_info and c.cadence is None  # not invented
    with pytest.raises(AppError):  # cadence unknown → owner must say
        discovery.confirm(db, c.id, {}, NOW)
    out = discovery.confirm(db, c.id, {"cadence": "monthly", "funding_account_id": world["amex"].id}, NOW)
    com = commitments.get(db, uuid.UUID(out["commitment_id"]))
    assert com.total_payments == 3 and com.source == "discovered" and com.original_principal is None
    assert out["linked_payments"] == 1


@pytest.mark.req("AT-141", "FR-COM-11", "AT-161", "AT-162")
def test_marketplace_no_financing_but_tokens_are_candidates(db, world):
    _charges(db, world["mb"], "SHOPEE MALAYSIA", [30, 30, 30], date(2026, 8, 1), 30, "5210")
    spend(db, world["mb"], 50, OCT(3), "TIKTOK PAYLATER", "5210")
    spend(db, world["mb"], 70, OCT(4), "SHOPEE SPAYLATER", "5210")
    db.commit()
    discovery.run(db, NOW)
    keys = {c.merchant_key: c.proposed_kind for c in _cands(db)}
    assert keys == {"tiktok_paylater": "bnpl_plan", "spaylater": "bnpl_plan"}  # nothing for plain Shopee


@pytest.mark.req("FR-COM-12")
def test_card_repayment_and_loan_payment_not_mixed(db, world):
    from finsight.loans import service as loans

    hl = accounts.create_account(
        db,
        kind="loan",
        loan_type="housing",
        nickname="Housing loan",
        opening_balance=D(100000),
        opening_date=date(2026, 6, 30),
    )
    amex, mb = world["amex"], world["mb"]
    for m in (8, 9, 10):
        tx.spend(
            db, on=date(2026, m, 1), amount=D(1300), from_account_id=amex.id, category_code="5210", description="Stuff"
        )
        tx.card_repayment(db, on=date(2026, m, 5), amount=D(1300), card_account_id=amex.id, from_account_id=mb.id)
        loans.loan_payment(
            db, on=date(2026, m, 6), amount=D(1300), loan_account_id=hl.id, from_account_id=mb.id, split=None
        )
    db.commit()
    discovery.run(db, NOW)
    kinds = [(c.proposed_kind, c.merchant_key) for c in _cands(db) if c.proposed_kind != "spending_habit"]
    assert len(kinds) == 1 and kinds[0][0] == "bank_financing" and kinds[0][1].startswith("loan_")


@pytest.mark.req("AT-142", "FR-COM-09")
def test_existing_commitment_is_linked_not_duplicated(db, world):
    amex = world["amex"]
    commitments.create(
        db,
        kind="subscription",
        label="Netflix",
        settlement_path="via_card",
        cadence="monthly",
        start_date=date(2026, 9, 5),
        provider="Netflix",
        funding_account_id=amex.id,
        due_day=5,
        expected_amount=D(55),
    )
    spend(db, amex, 55, date(2026, 10, 5), "NETFLIX.COM", "5490", "Netflix")
    db.commit()
    r = discovery.run(db, NOW)
    db.commit()
    assert r["auto_linked"] == 1 and _cands(db) == []
    lk = db.scalars(select(CommitmentPaymentLink)).one()
    assert lk.linked_by == "auto_strong" and lk.link_kind == "charge"
    assert (
        db.scalar(select(CommitmentOccurrence.status).where(CommitmentOccurrence.due_date == date(2026, 10, 5)))
        == "paid"
    )


@pytest.mark.req("AT-143", "FR-COM-14")
def test_price_change_proposes_new_version(db, world):
    amex = world["amex"]
    com = commitments.create(
        db,
        kind="subscription",
        label="Netflix",
        settlement_path="via_card",
        cadence="monthly",
        start_date=date(2026, 9, 5),
        provider="Netflix",
        funding_account_id=amex.id,
        due_day=5,
        expected_amount=D(55),
    )
    spend(db, amex, 62, date(2026, 10, 5), "NETFLIX.COM", "5490", "Netflix")
    db.commit()
    discovery.run(db, NOW)
    (c,) = _cands(db)
    assert c.candidate_type == "price_change" and c.matched_commitment_id == com.id
    assert commitments._current_version(db, com, date(2026, 10, 6)).expected_amount == D(55)  # not changed yet
    discovery.confirm(db, c.id, {}, NOW)
    db.commit()
    v = commitments._current_version(db, com, date(2026, 10, 6))
    assert v.expected_amount == D(62) and v.reason == "price_change"


@pytest.mark.req("AT-144", "FR-COM-17")
def test_missing_statement_is_data_gap_not_cancellation(db, world):
    amex = world["amex"]
    com = commitments.create(
        db,
        kind="subscription",
        label="Spotify",
        settlement_path="via_card",
        cadence="monthly",
        start_date=date(2026, 8, 10),
        provider="Spotify",
        funding_account_id=amex.id,
        due_day=10,
        expected_amount=D(20),
    )
    db.commit()
    discovery.run(db, NOW)
    db.commit()
    st = {
        o.status
        for o in db.scalars(select(CommitmentOccurrence).where(CommitmentOccurrence.due_date < date(2026, 11, 1)))
    }
    assert st == {"data_gap"} and commitments.get(db, com.id).status == "active"
    assert not [c for c in _cands(db) if c.candidate_type == "missed_charge"]


@pytest.mark.req("FR-COM-17", "FR-COM-16")
def test_missed_charge_only_with_complete_coverage_and_completion(db, world):
    from finsight.imports.models import Statement

    amex = world["amex"]
    for s, e in ((date(2026, 8, 1), date(2026, 9, 30)), (date(2026, 10, 1), date(2026, 11, 15))):
        db.add(
            Statement(
                financial_account_id=amex.id,
                statement_type="card",
                tier="T1",
                period_start=s,
                period_end=e,
                status="posted",
                reconciliation_status="reconciled",
            )
        )
    com = commitments.create(
        db,
        kind="subscription",
        label="Spotify",
        settlement_path="via_card",
        cadence="monthly",
        start_date=date(2026, 9, 10),
        provider="Spotify",
        funding_account_id=amex.id,
        due_day=10,
        expected_amount=D(20),
    )
    db.commit()
    discovery.run(db, NOW)
    kinds = {c.candidate_type for c in _cands(db)}
    assert "missed_charge" in kinds
    mc = next(c for c in _cands(db) if c.candidate_type == "missed_charge")
    assert commitments.get(db, com.id).status == "active"  # never auto-cancelled
    discovery.dismiss(db, mc.id)
    # instalment completion
    atome = commitments.create(
        db,
        kind="bnpl_plan",
        label="Atome plan",
        settlement_path="via_card",
        cadence="monthly",
        start_date=date(2026, 9, 1),
        funding_account_id=amex.id,
        due_day=1,
        expected_amount=D(100),
        total_payments=2,
    )
    occs = list(
        db.scalars(
            select(CommitmentOccurrence)
            .where(CommitmentOccurrence.commitment_id == atome.id)
            .order_by(CommitmentOccurrence.due_date)
        )
    )
    for o, d in zip(occs, (date(2026, 9, 1), date(2026, 10, 1)), strict=False):
        ev, _ = spend(db, amex, 100, d, "ATOME payment", "5210")
        post = db.scalar(select(Posting).where(Posting.event_id == ev.id, Posting.amount < 0))
        commitments.link_payment(db, o.id, posting_id=post.id, amount=D(100), link_kind="charge")
    db.commit()
    discovery.run(db, NOW)
    done = [c for c in _cands(db) if c.candidate_type == "completion"]
    assert len(done) == 1
    discovery.confirm(db, done[0].id, {}, NOW)
    assert commitments.get(db, atome.id).status == "completed"


@pytest.mark.req("FR-COM-10", "FR-COM-08")
def test_dismiss_and_ignore_are_not_reraised(db, world):
    _charges(db, world["amex"], "CANVA* PRO", [45, 45, 45], date(2026, 8, 5), 31, merchant="Canva")
    _charges(db, world["mb"], "MYSTERYCO ONLINE", [30, 30, 30], date(2026, 8, 7), 30, "5599")
    db.commit()
    discovery.run(db, NOW)
    cs = {c.merchant_key: c for c in _cands(db)}
    assert set(cs) == {"canva", "mysteryco"}
    assert cs["mysteryco"].proposed_kind == "unknown"
    discovery.dismiss(db, cs["canva"].id)
    discovery.ignore(db, cs["mysteryco"].id, "merchant")
    db.commit()
    discovery.run(db, NOW)
    assert _cands(db) == []  # candidates never auto-confirm and decided ones are never raised again
    assert commitments.summary(db, NOW)["items"] == []


@pytest.mark.req("AT-147", "FR-COM-21", "FR-COM-22", "AT-159")
def test_via_card_commitment_no_second_expense_or_cash_out(db, world):
    amex = world["amex"]
    com = commitments.create(
        db,
        kind="subscription",
        label="Netflix",
        settlement_path="via_card",
        cadence="annual",
        start_date=date(2026, 10, 5),
        provider="Netflix",
        funding_account_id=amex.id,
        due_day=5,
        expected_amount=D(660),
    )
    ev, _ = spend(db, amex, 660, date(2026, 10, 5), "NETFLIX.COM", "5490", "Netflix")
    db.commit()
    discovery.run(db, NOW)
    cf = cashflow.cash_flow(db, OCT(1), OCT(31))
    assert cf["net_cash_flow"] == D(0)  # card spending is not cash until the card bill is paid
    assert spending.month_view(db, "2026-10")["net_personal"]["total"] == D(660)
    v = commitments.view(db, commitments.get(db, com.id), NOW)
    assert v["monthly_equivalent"] == D(55)  # annual → monthly equivalent for planning
