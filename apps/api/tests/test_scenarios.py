"""Executable specification S1–S8 (docs/design/phase-1/verification/worked_examples.py) run against the real
services and PostgreSQL. Expected numbers are identical to the approved design."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from finsight.accounts import service as accounts
from finsight.cards import service as cards
from finsight.commitments import service as commitments
from finsight.core.errors import AppError
from finsight.funds import service as funds
from finsight.income import service as income
from finsight.ledger import service as ledger
from finsight.ledger.models import Posting
from finsight.loans import service as loans
from finsight.reports import service as reports
from finsight.settings.service import patch_settings
from finsight.transactions import service as tx

D = lambda x: Decimal(str(x)).quantize(Decimal("0.01"))  # noqa: E731
OCT = lambda dd: date(2026, 10, dd)  # noqa: E731


def bal(db, fa):
    return accounts.account_balance(db, fa)


def code_bal(db, code, **kw):
    return ledger.balance(db, ledger.account_by_code(db, code).id, **kw)


@pytest.fixture
def s1(db):
    """Accounts + opening balances J1–J3."""
    mb = accounts.create_account(
        db, kind="bank", nickname="Maybank Savings", opening_balance=D(2000), opening_date=OCT(1)
    )
    tng = accounts.create_account(db, kind="ewallet", nickname="Touch 'n Go")
    amex = accounts.create_account(
        db,
        kind="credit_card",
        nickname="Maybank AMEX",
        opening_balance=D(1000),
        opening_date=OCT(1),
        card={"credit_limit": D(10000), "statement_day": 25, "due_day": 14},
    )
    hl = accounts.create_account(
        db, kind="loan", loan_type="housing", nickname="Housing loan", opening_balance=D(265000), opening_date=OCT(1)
    )
    db.commit()
    return {"mb": mb, "tng": tng, "amex": amex, "hl": hl}


@pytest.mark.req("AT-01", "AT-02", "AT-05", "AT-07", "AT-03", "AT-129", "AT-130", "INV-06", "INV-07")
def test_s1_baseline(db, s1):
    mb, tng, amex, hl = s1["mb"], s1["tng"], s1["amex"], s1["hl"]
    opening_nw = reports.position(db, OCT(31))["net_worth"]["amount"]
    assert opening_nw == D(-264000)
    tx.ewallet_reload(db, on=OCT(3), amount=D(200), ewallet_account_id=tng.id, funding_account_id=amex.id)
    tx.spend(db, on=OCT(4), amount=D(8), from_account_id=tng.id, category_code="5340", description="Parking")
    ev6, _ = tx.shared_purchase(
        db,
        on=OCT(8),
        total=D(60),
        paid_from_account_id=amex.id,
        category_code="5120",
        my_share=D(12),
        merchant="ZUS Coffee",
        others=[
            {"name": "Aina", "amount": D(12)},
            {"name": "Ben", "amount": D(18)},
            {"name": "Chong", "amount": D(18)},
        ],
    )
    ben = accounts.get_or_create_counterparty(db, "Ben")
    tx.reimbursement_received(db, on=OCT(9), amount=D(18), to_account_id=mb.id, counterparty_id=ben.id)
    f, _, _ = funds.receive_unknown(
        db, on=OCT(12), amount=D(3000), to_account_id=mb.id, from_name="Father", note="From Father"
    )
    db.commit()
    mid = reports.position(db, OCT(12))
    assert mid["net_worth"]["provisional"] and mid["net_worth"]["unresolved_amount"] == D(3000)
    mb_before = bal(db, mb)
    funds.classify(db, f.id, on=OCT(13), as_="held_for_others", person="Father", purpose_label="Legal fees")
    db.commit()
    assert bal(db, mb) == mb_before  # INV-09a
    held = next(x for x in funds.list_funds(db) if x["kind"] == "held_for_others")
    funds.spend_from_fund(db, held["id"], on=OCT(15), amount=D(2800), from_account_id=mb.id, description="Law firm")
    src = income.create_source(db, name="Acme salary", employer="Acme Sdn Bhd", deposit_account_id=mb.id)
    rec = income.create_record(
        db,
        source_id=src.id,
        period_start=OCT(1),
        period_end=OCT(31),
        deposit={"account_id": mb.id, "date": OCT(25), "amount": D("4295.35")},
    )
    tx.card_repayment(db, on=OCT(26), amount=D(1000), card_account_id=amex.id, from_account_id=mb.id)
    loans.loan_payment(
        db,
        on=OCT(27),
        amount=D(1300),
        loan_account_id=hl.id,
        from_account_id=mb.id,
        split={"principal": D(820), "interest_profit": D(480)},
    )
    db.commit()
    mb_before = bal(db, mb)
    income.add_breakdown(
        db,
        rec.id,
        {
            "earnings": [{"type": "basic", "amount": D(4500)}, {"type": "fixed_allowance", "amount": D(500)}],
            "employee_deductions": [
                {"type": "employee_epf", "amount": D(550)},
                {"type": "socso", "amount": D("24.75")},
                {"type": "eis", "amount": D("9.90")},
                {"type": "pcb", "amount": D(120)},
            ],
            "date": OCT(28),
        },
    )
    db.commit()
    assert bal(db, mb) == mb_before  # AT-129: 0 cash lines

    p = reports.position(db, OCT(31))
    assert p["cash_and_bank"] == D("4405.35")
    assert p["spendable_cash"] == D("4205.35")
    assert p["net_worth"]["amount"] == D("-259654.65") and not p["net_worth"]["provisional"]
    assert bal(db, mb) == D("4213.35") and bal(db, tng) == D(192)
    assert bal(db, amex) == D(260) and bal(db, hl) == D(264180)
    assert p["holding_for_others"] == D(200) and p["someone_owes_me"] == D(30)
    assert p["retirement_epf"]["amount"] == D(550)
    r = reports.period_report(db, OCT(1), OCT(31))
    assert r["personal_spending_total"] == D(20)  # AT-01/05: reload & repayment = 0
    assert r["gross_merchant_spending"]["total"] == D(2868)  # 8 parking + 60 ZUS + 2800 law firm (on behalf)
    assert r["income"]["gross_known"] == D(5000) and r["income"]["net_unverified"] == D(0)
    assert r["reimbursements"] == {"reimbursable": D(48), "reimbursed": D(18), "outstanding": D(30)}
    # INV-06: Δ NW = income − expense − Δ suspense
    nw = p["net_worth"]["amount"]
    assert nw - opening_nw == D(5000) - (D(20) + D("154.65") + D(480))
    assert (
        tx.portion_outstanding(
            db,
            next(
                x
                for x in db.scalars(
                    select(tx.EventPortion).where(
                        tx.EventPortion.event_id == ev6.id, tx.EventPortion.portion == "personal"
                    )
                )
            ),
        )
        >= 0
    )


@pytest.mark.req("AT-152", "FR-PASS-09", "FR-PASS-11")
def test_s2_partial_classification(db):
    mb = accounts.create_account(db, kind="bank", nickname="Maybank", opening_balance=D(1000), opening_date=OCT(1))
    f, _, _ = funds.receive_unknown(db, on=OCT(2), amount=D(3000), to_account_id=mb.id, from_name="Father", note=None)
    db.commit()
    nw = reports.position(db, OCT(31))["net_worth"]
    assert nw["range"] == [D(1000), D(4000)]
    funds.classify(db, f.id, on=OCT(3), as_="held_for_others", amount=D(2500), person="Father")
    db.commit()
    p = reports.position(db, OCT(31))
    assert p["cash_and_bank"] == D(4000) and p["spendable_cash"] == D(1000)
    assert p["net_worth"]["amount"] == D(1500) and p["net_worth"]["range"] == [D(1000), D(1500)]
    funds.classify(db, f.id, on=OCT(4), as_="owned_gift_free")
    db.commit()
    p = reports.position(db, OCT(31))
    assert not p["net_worth"]["provisional"] and p["net_worth"]["amount"] == D(1500)
    assert p["spendable_cash"] == D(1500) and bal(db, mb) == D(4000)


@pytest.mark.parametrize("variant", ["held", "gift"])
@pytest.mark.req("AT-166", "FR-PASS-10")
def test_s2x_spend_before_classifying(db, variant):
    mb = accounts.create_account(db, kind="bank", nickname="Maybank", opening_balance=D(1000), opening_date=OCT(1))
    f, _, _ = funds.receive_unknown(db, on=OCT(2), amount=D(3000), to_account_id=mb.id, from_name="Father", note=None)
    funds.spend_from_fund(db, f.id, on=OCT(3), amount=D(2800), from_account_id=mb.id, description="Law firm")
    db.commit()
    assert reports.position(db, OCT(31))["net_worth"]["range"] == [D(1000), D(1200)]
    out = funds.unattached_outflows(db, f)[0]
    if variant == "held":
        funds.classify(
            db,
            f.id,
            on=OCT(4),
            as_="held_for_others",
            person="Father",
            outflows=[{"posting_id": str(out.id), "as": "on_behalf"}],
        )
        db.commit()
        p = reports.position(db, OCT(31))
        assert reports.period_report(db, OCT(1), OCT(31))["personal_spending_total"] == D(0)
        assert p["net_worth"]["amount"] == D(1000) and p["holding_for_others"] == D(200)
    else:
        funds.classify(
            db,
            f.id,
            on=OCT(4),
            as_="owned_gift_earmarked",
            person="Father",
            purpose_label="Legal fees",
            outflows=[{"posting_id": str(out.id), "as": "my_expense", "category_code": "5480"}],
        )
        db.commit()
        p = reports.position(db, OCT(31))
        assert reports.period_report(db, OCT(1), OCT(31))["personal_spending_total"] == D(2800)
        assert p["net_worth"]["amount"] == D(1200) and p["spendable_cash"] == D(1000)
        assert p["set_aside"]["owned_earmarks"] == D(200)
    assert code_bal(db, "9100") == D(0) and bal(db, mb) == D(1200)


@pytest.mark.req("AT-149", "AT-150", "INV-12", "FR-LOAN-16", "FR-LOAN-17")
def test_s3_loan_split_unknown(db):
    mb = accounts.create_account(db, kind="bank", nickname="Maybank", opening_balance=D(5000), opening_date=OCT(1))
    hl = accounts.create_account(
        db,
        kind="loan",
        loan_type="housing",
        nickname="Housing loan",
        is_islamic=True,
        opening_balance=D(265000),
        opening_date=OCT(1),
    )
    loans.loan_payment(db, on=OCT(5), amount=D(1300), loan_account_id=hl.id, from_account_id=mb.id)
    db.commit()
    v = loans.loan_view(db, hl)
    assert v["verified_principal"] == D(265000) and v["awaiting_allocation"] == D(1300)
    assert v["remaining_balance_range"] == [D(263700), D(265000)] and v["provisional"]
    p = reports.position(db, OCT(31))
    assert p["total_assets"] == p["cash_and_bank"] == D(3700)  # 9200 is not an asset
    assert p["net_worth"]["range"] == [D(-261300), D(-260000)]
    cash = bal(db, mb)
    loans.allocate(db, on=OCT(20), loan_account_id=hl.id, split={"principal": D(820), "interest_profit": D(480)})
    db.commit()
    assert bal(db, mb) == cash and loans.loan_view(db, hl)["verified_principal"] == D(264180)
    assert not loans.loan_view(db, hl)["provisional"]
    loans.accrue(db, on=OCT(30), loan_account_id=hl.id, amount=D(475))
    loans.loan_payment(db, on=OCT(31), amount=D(1300), loan_account_id=hl.id, from_account_id=mb.id)
    loans.allocate(db, on=OCT(31), loan_account_id=hl.id, split={"accrued": D(475), "principal": D(825)})
    db.commit()
    v = loans.loan_view(db, hl)
    assert v["verified_principal"] == D(263355) and v["accrued_due"] == D(0) and v["awaiting_allocation"] == D(0)
    with pytest.raises(AppError):
        loans.allocate(db, on=OCT(31), loan_account_id=hl.id, split={"principal": D(1)})


@pytest.mark.req("AT-153", "AT-168", "AT-111", "AT-112", "FR-INC-21", "FR-INC-22")
def test_s4_payslips_advance_epf(db):
    mb = accounts.create_account(db, kind="bank", nickname="Maybank", opening_balance=D(1000), opening_date=OCT(1))
    src = income.create_source(db, name="Acme salary", employer="Acme", deposit_account_id=mb.id)
    # employer advance outstanding RM600 (opening)
    tx.record_event(
        db,
        kind="opening_balance",
        on=OCT(1),
        description="Employer advance",
        gross=D(600),
        lines=[ledger.Line("3100", D(600), "opening"), ledger.Line("2370", D(-600), "opening")],
    )
    for _i, (start, end, adv) in enumerate(
        [
            (date(2026, 10, 1), date(2026, 10, 31), D(0)),
            (date(2026, 11, 1), date(2026, 11, 30), D(200)),
            (date(2026, 12, 1), date(2026, 12, 31), D(200)),
        ]
    ):
        net = D("4295.35") - adv
        bd = {
            "earnings": [{"type": "basic", "amount": D(4500)}, {"type": "fixed_allowance", "amount": D(500)}],
            "employee_deductions": [
                {"type": "employee_epf", "amount": D(550)},
                {"type": "socso", "amount": D("24.75")},
                {"type": "eis", "amount": D("9.90")},
                {"type": "pcb", "amount": D(120)},
            ]
            + ([{"type": "advance_recovery", "amount": adv}] if adv else []),
            "employer_contributions": [{"type": "employer_epf", "amount": D(650)}],
            "stated_net": net,
        }
        income.create_record(
            db,
            source_id=src.id,
            period_start=start,
            period_end=end,
            deposit={"account_id": mb.id, "date": end, "amount": net},
            breakdown=bd,
        )
    db.commit()
    assert -code_bal(db, "2370") == D(200)
    r = reports.period_report(db, date(2026, 10, 1), date(2026, 12, 31))
    assert r["income"]["gross_known"] == D(15000) and r["personal_spending_total"] == D(0)
    assert code_bal(db, "1410") == D(1650) and code_bal(db, "5850") == D(360)  # PCB expense, not an asset
    assert code_bal(db, "1330") == D(0)
    # S4b: no evidence → nothing posted
    with pytest.raises(AppError) as e:
        income.epf_reconcile(
            db,
            official_balance=D(30000),
            as_of=date(2026, 12, 31),
            explained=[{"kind": "pre_finsight_opening", "amount": D(26400), "evidence": None}],
        )
    assert e.value.code == "evidence_required"
    db.rollback()
    st = income.epf_reconcile(db, official_balance=D(30000), as_of=date(2026, 12, 31), explained=[])
    db.commit()
    assert not st["verified"] and st["unreconciled_difference"] == D(28350) and code_bal(db, "1410") == D(1650)
    patch_settings(db, {"epf_tracking_enabled": True})
    st = income.epf_reconcile(
        db,
        official_balance=D(30000),
        as_of=date(2026, 12, 31),
        explained=[
            {"kind": "employer_contributions", "amount": D(1950), "evidence": {"statement_reference": "EPF stmt 2026"}},
            {"kind": "pre_finsight_opening", "amount": D(26400), "evidence": {"user_confirmed": True}},
        ],
    )
    db.commit()
    assert st["verified"] and code_bal(db, "1410") == D(30000)
    assert reports.period_report(db, date(2026, 10, 1), date(2026, 12, 31))["income"]["gross_known"] == D(15000)
    assert bal(db, mb) - D(1000) == D("12486.05")


@pytest.mark.req("AT-154", "INV-09b", "INV-09c")
def test_s5_corrections(db):
    mb = accounts.create_account(db, kind="bank", nickname="Maybank", opening_balance=D(1000), opening_date=OCT(1))
    ev, _ = tx.spend(db, on=OCT(2), amount=D(50), from_account_id=mb.id, category_code="5590", description="Typo")
    tx.reverse_event(db, ev.id, "entered by mistake", OCT(2))
    db.commit()
    assert bal(db, mb) == D(1000)
    with pytest.raises(AppError) as e:
        tx.reverse_event(db, ev.id, "again", OCT(2))
    assert e.value.code == "already_reversed"
    db.rollback()
    ev2, j2 = tx.spend(db, on=OCT(3), amount=D(70), from_account_id=mb.id, category_code="5590", description="Shop")
    ledger.set_evidence(db, j2.id, "statement_reconciled", "matched to statement")
    db.commit()
    with pytest.raises(AppError) as e:
        tx.reverse_event(db, ev2.id, "attempt", OCT(3))
    assert e.value.code == "reconciled_cash"
    db.rollback()
    tx.recategorise(db, ev2.id, "5210", OCT(3))
    db.commit()
    assert bal(db, mb) == D(930) and code_bal(db, "5210") == D(70) and code_bal(db, "5590") == D(0)
    # controlled correction (Phase 2 workflow primitive): reversal + replacement in one group
    import uuid

    g = uuid.uuid7()
    ledger.reverse_journal(
        db, j2.id, "parser misread 7.00 as 70.00", OCT(3), allow_reconciled_reversal=True, correction_group_id=g
    )
    tx.spend(db, on=OCT(3), amount=D(7), from_account_id=mb.id, category_code="5210", description="Shop (fixed)")
    db.commit()
    assert bal(db, mb) == D(993)


@pytest.mark.req("AT-151", "FR-SPEND-10", "FR-SHARE-08", "INV-11")
def test_s7_partial_reimbursements(db):
    mb = accounts.create_account(db, kind="bank", nickname="Maybank")
    amex = accounts.create_account(db, kind="credit_card", nickname="AMEX")
    ev, _ = tx.shared_purchase(
        db,
        on=OCT(8),
        total=D(60),
        paid_from_account_id=amex.id,
        category_code="5120",
        my_share=D(12),
        merchant="ZUS Coffee",
        others=[
            {"name": "Aina", "amount": D(12)},
            {"name": "Ben", "amount": D(18)},
            {"name": "Chong", "amount": D(18)},
        ],
    )
    for name, amt in (("Ben", D(18)), ("Chong", D(10))):
        tx.reimbursement_received(
            db,
            on=OCT(9),
            amount=amt,
            to_account_id=mb.id,
            counterparty_id=accounts.get_or_create_counterparty(db, name).id,
        )
    db.commit()
    owed = {p["name"]: p["outstanding"] for p in reports.people_owing(db)}
    assert owed == {"Aina": D(12), "Ben": D(0), "Chong": D(8)}
    r = reports.period_report(db, OCT(1), OCT(31))
    assert r["gross_merchant_spending"]["total"] == D(60) and r["personal_spending_total"] == D(12)
    assert r["reimbursements"]["outstanding"] == D(20)
    with pytest.raises(AppError) as e:
        tx.reimbursement_received(
            db,
            on=OCT(10),
            amount=D(9),
            to_account_id=mb.id,
            counterparty_id=accounts.get_or_create_counterparty(db, "Chong").id,
        )
    assert e.value.code == "exceeds_outstanding"


@pytest.mark.req("AT-165", "FR-CC-16", "P1-09")
def test_s8_card_allocation(db):
    mb = accounts.create_account(db, kind="bank", nickname="Maybank", opening_balance=D(5000), opening_date=OCT(1))
    amex = accounts.create_account(
        db, kind="credit_card", nickname="AMEX", opening_balance=D(2060), opening_date=date(2026, 9, 1)
    )
    sep = cards.create_cycle(
        db, amex.id, statement_date=date(2026, 9, 25), due_date=OCT(15), statement_balance=D(800), minimum_due=D(40)
    )
    octc = cards.create_cycle(
        db, amex.id, statement_date=OCT(25), due_date=date(2026, 11, 14), statement_balance=D(1260), minimum_due=D(63)
    )
    tx.card_repayment(db, on=OCT(26), amount=D(1000), card_account_id=amex.id, from_account_id=mb.id)
    db.commit()
    s_sep, s_oct = cards.cycle_status(db, sep, OCT(31)), cards.cycle_status(db, octc, OCT(31))
    assert s_sep["payments_allocated"] == D(800) and s_oct["payments_allocated"] == D(200)
    assert s_oct["remaining_due"] == D(1060) and s_oct["remaining_minimum_due"] == D(0)
    tx.card_repayment(db, on=OCT(28), amount=D(1300), card_account_id=amex.id, from_account_id=mb.id)
    db.commit()
    v = cards.card_view(db, amex, OCT(31))
    assert v["unallocated_credit"] == D(240)
    assert cards.cycle_status(db, octc, OCT(31))["remaining_due"] == D(0)
    cards.add_planned(db, octc.id, amount=D(100), planned_date=date(2026, 11, 10), from_account_id=mb.id)
    db.commit()
    n = db.scalar(select(func.count()).select_from(Posting))
    assert cards.cycle_status(db, octc, OCT(31))["planned_total"] == D(100)
    assert db.scalar(select(func.count()).select_from(Posting)) == n  # plans are not ledger


@pytest.mark.req("AT-169", "AT-145", "AT-146", "INV-10")
def test_commitments_never_post(db):
    mb = accounts.create_account(db, kind="bank", nickname="Maybank", opening_balance=D(500), opening_date=OCT(1))
    amex = accounts.create_account(db, kind="credit_card", nickname="AMEX")
    db.commit()
    n0 = db.scalar(select(func.count()).select_from(Posting))
    c = commitments.create(
        db,
        kind="subscription",
        label="Netflix",
        provider="Netflix",
        settlement_path="via_card",
        funding_account_id=amex.id,
        cadence="monthly",
        due_day=1,
        start_date=date(2026, 11, 1),
        expected_amount=D(55),
    )
    commitments.update(db, c.id, effective_from=date(2027, 1, 1), changes={"expected_amount": D(62)})
    db.commit()
    assert db.scalar(select(func.count()).select_from(Posting)) == n0  # INV-10
    occ = commitments.occurrences(db, c.id)
    assert occ[0]["expected_amount"] == D(55) and occ[2]["expected_amount"] == D(62)
    ev, j = tx.spend(
        db, on=date(2026, 11, 1), amount=D(55), from_account_id=amex.id, category_code="5490", description="Netflix"
    )
    p = db.scalar(select(Posting).where(Posting.journal_id == j.id, Posting.amount < 0))
    commitments.link_payment(db, occ[0]["id"], posting_id=p.id, amount=D(30), link_kind="charge")
    assert commitments.occurrences(db, c.id)[0]["status"] == "partially_paid"
    commitments.link_payment(db, occ[0]["id"], posting_id=p.id, amount=D(25), link_kind="charge")
    assert commitments.occurrences(db, c.id)[0]["status"] == "paid"
    with pytest.raises(AppError):
        commitments.link_payment(db, occ[1]["id"], posting_id=p.id, amount=D(1))
    up = commitments.upcoming(db, date(2026, 11, 15), 30)
    assert up and up[0]["how_paid"].startswith("charged to card")
    with pytest.raises(AppError):
        commitments.create(
            db,
            kind="subscription",
            label="X",
            settlement_path="direct_cash",
            funding_account_id=amex.id,
            cadence="monthly",
            start_date=OCT(1),
            expected_amount=D(1),
        )
    assert mb


@pytest.mark.req("INV-01", "INV-08", "P1-03", "P1-04", "F1")
def test_db_enforces_ledger_rules(db):
    import psycopg

    from tests.conftest import _owner_conn

    mb = accounts.create_account(db, kind="bank", nickname="Maybank", opening_balance=D(100), opening_date=OCT(1))
    db.commit()
    pid = db.scalar(select(Posting.id).limit(1))
    with _owner_conn() as c:
        for sql in (f"UPDATE posting SET amount = 1 WHERE id = '{pid}'", f"DELETE FROM posting WHERE id = '{pid}'"):
            with pytest.raises(psycopg.errors.Error):
                c.execute(sql)
        # unbalanced journal inserted below the service layer fails at commit
        with pytest.raises(psycopg.errors.Error):
            with c.transaction():
                jid = c.execute(
                    "insert into journal (id, effective_date, kind, source) values "
                    "(gen_random_uuid(), now(), 'spend', 'manual') returning id"
                ).fetchone()[0]
                c.execute(
                    "insert into posting (id, journal_id, ledger_account_id, amount, currency, line_role) "
                    "select gen_random_uuid(), %s, id, 5, 'MYR', 'accrual' from ledger_account "
                    "where code = '5590'",
                    (jid,),
                )
    # app role has no UPDATE on posting
    from sqlalchemy import text

    with pytest.raises(Exception):  # noqa: B017
        db.execute(text("UPDATE posting SET memo = 'x'"))
    db.rollback()
    with pytest.raises(AppError) as e:
        ledger.post_journal(
            db,
            ledger.JournalDraft(
                OCT(2), "spend", [ledger.Line("5590", D(5), "accrual"), ledger.Line(mb.ledger_account_id, D(-4))]
            ),
        )
    assert e.value.code == "journal_unbalanced"


@pytest.mark.req("AT-152", "AT-166", "INV-06", "UAT-10")
def test_uat_dataset_reconciles_to_s1(db, s1):
    """The automated UAT uses S1 with a different Father's-money branch (S2/AT-152 partial classification,
    RM2,000 paid to the law firm instead of RM2,800). Same engine, different fixture: net worth −259,154.65 in UAT
    vs −259,654.65 in S1. The RM500 is exactly the part of Father's money classified as a free gift (owned)."""
    mb, tng, amex, hl = s1["mb"], s1["tng"], s1["amex"], s1["hl"]
    tx.ewallet_reload(db, on=OCT(3), amount=D(200), ewallet_account_id=tng.id, funding_account_id=amex.id)
    tx.spend(db, on=OCT(4), amount=D(8), from_account_id=tng.id, category_code="5340", description="Parking")
    tx.shared_purchase(
        db,
        on=OCT(8),
        total=D(60),
        paid_from_account_id=amex.id,
        category_code="5120",
        my_share=D(12),
        merchant="ZUS Coffee",
        others=[{"name": n, "amount": D(a)} for n, a in (("Aina", 12), ("Ben", 18), ("Chong", 18))],
    )
    ben = accounts.get_or_create_counterparty(db, "Ben")
    tx.reimbursement_received(db, on=OCT(9), amount=D(18), to_account_id=mb.id, counterparty_id=ben.id)
    f, _, _ = funds.receive_unknown(db, on=OCT(12), amount=D(3000), to_account_id=mb.id, from_name="Father", note=None)
    _, _, held = funds.classify(
        db, f.id, on=OCT(13), as_="held_for_others", amount=D(2500), person="Father", purpose_label="Legal fees"
    )
    funds.spend_from_fund(db, held.id, on=OCT(15), amount=D(2000), from_account_id=mb.id, description="Law firm")
    funds.classify(db, f.id, on=OCT(16), as_="owned_gift_free")  # remaining RM500
    src = income.create_source(db, name="Acme salary", employer="Acme Sdn Bhd", deposit_account_id=mb.id)
    rec = income.create_record(
        db,
        source_id=src.id,
        period_start=OCT(1),
        period_end=OCT(31),
        deposit={"account_id": mb.id, "date": OCT(25), "amount": D("4295.35")},
    )
    tx.card_repayment(db, on=OCT(26), amount=D(1000), card_account_id=amex.id, from_account_id=mb.id)
    loans.loan_payment(db, on=OCT(27), amount=D(1300), loan_account_id=hl.id, from_account_id=mb.id)  # split later
    loans.allocate(db, on=OCT(27), loan_account_id=hl.id, split={"principal": D(820), "interest_profit": D(480)})
    income.add_breakdown(
        db,
        rec.id,
        {
            "earnings": [{"type": "basic", "amount": D(4500)}, {"type": "fixed_allowance", "amount": D(500)}],
            "employee_deductions": [
                {"type": "employee_epf", "amount": D(550)},
                {"type": "socso", "amount": D("24.75")},
                {"type": "eis", "amount": D("9.90")},
                {"type": "pcb", "amount": D(120)},
            ],
        },
    )
    db.commit()
    p = reports.position(db, OCT(31))
    assert p["cash_and_bank"] == D("5205.35") and p["spendable_cash"] == D("4705.35")  # UAT-10
    assert p["card_outstanding"] == D(260) and p["holding_for_others"] == D(500)
    assert p["net_worth"]["amount"] == D("-259154.65") and not p["net_worth"]["provisional"]
    # reconciliation to S1 (−259,654.65): cash +800 (law firm 2,000 not 2,800), held liability +300 (500 not 200)
    # ⇒ net worth +500, which is the RM500 free gift recognised as income (4400)
    assert (D("5205.35") - D("4405.35")) - (D(500) - D(200)) == D(500)
    assert code_bal(db, "4400") == D(-500)
    assert p["net_worth"]["amount"] - D("-259654.65") == D(500)
    r = reports.period_report(db, OCT(1), OCT(31))
    assert r["gross_merchant_spending"]["total"] == D(2068)  # 8 + 60 + 2,000 law firm (UAT-10)
