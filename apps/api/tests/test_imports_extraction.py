"""Extraction tiers T0–T2, golden fixtures, layout drift and the validation engine (no ledger involved).
Golden fixtures are committed synthetic documents (tests/fixtures/statements, regenerate with make_statements.py)."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from finsight.core.errors import AppError
from finsight.imports import extract, files, pdf
from finsight.imports import validation as v
from finsight.imports.parsers.base import ParseError, money
from finsight.imports.schema import ExtractedLine, ExtractedStatement, Profile
from tests import synthetic as s

FIX = Path(__file__).parent / "fixtures" / "statements"
GOLDEN = sorted(
    p for p in FIX.rglob("*") if p.suffix in (".pdf", ".csv", ".jpg") and p.with_name(p.stem + ".truth.json").exists()
)
D = s.D


def _run(path: Path):
    data = path.read_bytes()
    mime = files.sniff(data)
    truth = json.loads(path.with_name(path.stem + ".truth.json").read_text())
    if mime == "application/pdf":
        data, _ = pdf.decrypt(data, truth.get("password"))
    return extract.extract(mime, data), truth


def _rows(st):
    return [(ln.txn_date.isoformat(), ln.description, str(ln.amount), ln.direction) for ln in st.lines]


def _truth_rows(truth):
    return [(r["txn_date"], r["description"], r["amount"], r["direction"]) for r in truth["lines"]]


@pytest.mark.req("FR-IMP-21", "FR-IMP-04a", "AT-71", "AT-72", "AT-77", "FR-IMP-08d")
@pytest.mark.parametrize("path", GOLDEN, ids=lambda p: str(p.relative_to(FIX)))
def test_golden_fixture(path):
    """Every committed fixture: either extracted exactly, or — if OCR misread it — never 'ready'.
    A wrong statement must never look reconciled (FR-IMP-08c/10)."""
    res, truth = _run(path)
    assert res.outcome == "claimed", res.error
    checks = v.validate(res.statement, res.parser.profile)
    exact = _rows(res.statement) == _truth_rows(truth)
    if "degraded" not in path.name:
        assert exact, f"{path.name}: rows differ from ground truth"
        assert v.readiness(checks) == ("unanchored" if "no_balances" in path.name else "ready")
    if not exact:
        assert v.readiness(checks) != "ready"
    assert res.tier == {".csv": "T0", ".jpg": "T2"}.get(path.suffix, "T2" if "scan" in path.name else "T1")


@pytest.mark.req("AT-72", "AT-83", "FR-IMP-04")
def test_ocr_reads_scanned_pdf_and_photo_like_the_text_pdf():
    """C4: local OCR end to end (Tesseract must be installed; this test never skips)."""
    spec = s.october_card()
    text = extract.extract("application/pdf", s.render(spec))
    scan = extract.extract("application/pdf", s.scanned_pdf(s.render(spec)))
    photo = extract.extract("image/png", s.image(s.render(spec), "PNG"))
    assert (text.tier, scan.tier, photo.tier) == ("T1", "T2", "T2")
    assert _rows(scan.statement) == _rows(text.statement) == _rows(photo.statement)
    assert scan.ocr_language in ("eng", "eng+msa")


@pytest.mark.req("AT-118", "FR-IMP-08a")
def test_broken_running_balance_on_one_row_fails():
    res = extract.extract("application/pdf", (FIX / "faults/bank_broken_running_balance.pdf").read_bytes())
    checks = {c.check: c for c in v.validate(res.statement, res.parser.profile)}
    assert checks["running_balance"].status == "fail" and "Row 5" in checks["running_balance"].detail
    assert v.readiness(list(checks.values())) == "failed"


@pytest.mark.req("AT-117", "FR-IMP-08b", "FR-IMP-08c")
def test_card_compensating_error_fails_although_balance_reconciles():
    res = extract.extract("application/pdf", (FIX / "faults/card_fee_subtotal_mismatch.pdf").read_bytes())
    checks = {c.check: c for c in v.validate(res.statement, res.parser.profile)}
    assert checks["balance_equation"].status == "pass"
    assert checks["component_subtotals"].status == "fail" and "fee" in checks["component_subtotals"].detail
    assert v.readiness(list(checks.values())) == "failed"


@pytest.mark.req("AT-119", "FR-IMP-08c")
def test_missing_page_detected_although_balance_reconciles():
    """Page 2 holds a +100 / −100 pair, so dropping it leaves the balance equation intact."""
    base = s.october_bank()
    OCT = lambda d: date(2026, 10, d)  # noqa: E731
    rows = (
        base.rows[:2]
        + [
            s.Row(OCT(4), "TRANSFER IN SAVINGS", D(100), "credit"),
            s.Row(OCT(4), "TRANSFER OUT SAVINGS", D(100), "debit"),
        ]
        + base.rows[2:]
    )
    spec = s.Spec(
        rows=rows,
        opening=base.opening,
        period_start=base.period_start,
        period_end=base.period_end,
        rows_per_page=2,
        drop_page=2,
    )
    res = extract.extract("application/pdf", s.render(spec))
    checks = {c.check: c for c in v.validate(res.statement, res.parser.profile)}
    assert checks["balance_equation"].status == "pass"
    assert checks["pages_complete"].status == "fail" and "[2]" in checks["pages_complete"].detail
    assert v.readiness(list(checks.values())) == "failed"


@pytest.mark.req("FR-IMP-04f", "AT-74")
def test_changed_layout_is_drift_not_unknown():
    res = extract.extract("application/pdf", (FIX / "faults/bank_layout_drift.pdf").read_bytes())
    assert res.outcome == "drift" and res.parser.id == "reference.bank.v1"


@pytest.mark.req("FR-IMP-04g")
def test_unknown_layout_claimed_by_nobody():
    from fpdf import FPDF

    p = FPDF()
    p.add_page()
    p.set_font("Helvetica", size=10)
    for i in range(12):
        p.text(20, 20 + 8 * i, f"Some other bank statement line {i} with enough text to count as a text layer")
    res = extract.extract("application/pdf", bytes(p.output()))
    assert (res.outcome, res.parser, res.statement) == ("unknown", None, None)


@pytest.mark.req("AT-76", "FR-IMP-03")
def test_encrypted_pdf_decrypts_locally_and_wrong_password_is_refused():
    data = (FIX / "reference_bank/oct_encrypted.pdf").read_bytes()
    assert pdf.is_encrypted(data)
    for pw, code in ((None, "pdf_password_required"), ("wrong", "pdf_password_wrong")):
        with pytest.raises(AppError) as e:
            pdf.decrypt(data, pw)
        assert e.value.code == code
    plain, pages = pdf.decrypt(data, "synthetic-pdf-pw")
    assert pages == 1 and not pdf.is_encrypted(plain)


@pytest.mark.req("AT-131", "FR-IMP-08f")
def test_checks_not_printed_are_not_applicable_and_never_fail():
    st = ExtractedStatement(
        statement_type="bank",
        opening_balance=D(100),
        closing_balance=D(70),
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 31),
        lines=[ExtractedLine(txn_date=date(2026, 10, 2), description="X", amount=D(30), direction="debit")],
    )
    checks = {c.check: c for c in v.validate(st, Profile(opening_closing=True))}
    assert checks["balance_equation"].status == "pass"
    for na in ("running_balance", "component_subtotals", "row_count", "debit_credit_totals"):
        assert checks[na].status == "n/a"
    assert v.readiness(list(checks.values())) == "ready"


@pytest.mark.req("AT-132", "FR-IMP-08g")
def test_csv_without_balances_is_unanchored_not_rejected():
    res = extract.extract("text/csv", (FIX / "reference_bank/oct_no_balances.csv").read_bytes())
    assert v.readiness(v.validate(res.statement, res.parser.profile)) == "unanchored"


@pytest.mark.req("FR-IMP-01", "AT-28")
def test_upload_type_comes_from_content_not_name():
    assert files.sniff(b"%PDF-1.7 ...") == "application/pdf"
    assert files.sniff(b"\x89PNG\r\n\x1a\n...") == "image/png"
    assert files.sniff(b"\xff\xd8\xff\xe0...") == "image/jpeg"
    assert files.sniff(b"Date,Description,Amount\n01/10/2026,X,1.00\n") == "text/csv"
    for bad in (b"MZ\x90\x00 executable", b"<html><script>alert(1)</script>", b"\x00\x01\x02"):
        with pytest.raises(AppError):
            files.sniff(bad)
    with pytest.raises(AppError):
        files.check_size(b"")
    with pytest.raises(AppError):
        files.check_size(b"x" * (files.MAX_BYTES + 1))


@pytest.mark.req("FR-IMP-06", "ADR-0002")
def test_money_parsing_is_exact():
    assert money("1,234.50") == Decimal("1234.50")
    assert money("(12.00)") == money("12.00-") == money("-12.00") == Decimal("-12.00")
    for bad in ("12.5", "abc", "1.234"):
        with pytest.raises(ParseError):
            money(bad)
    # CSV exports drop trailing zeros; still exact, never more than 2 decimals
    assert money("113.5", strict=False) == Decimal("113.50") and money("20", strict=False) == Decimal("20.00")
    with pytest.raises(ParseError):
        money("1.234", strict=False)


@pytest.mark.req("FR-IMP-08b", "FR-IMP-08c", "FR-ACC-03")
def test_uob_issuer_component_split_and_end_marker_are_checked():
    spec = s.uob_september()
    ok = extract.extract("application/pdf", s.uob_card_pdf(spec, fx={3: ("USD", "10.00")}))
    checks = {c.check: c for c in v.validate(ok.statement, ok.parser.profile)}
    assert checks["component_subtotals"].status == "pass"  # Retail Purchase = purchases + billed EPP
    assert checks["balance_equation"].status == "pass"
    fx = [ln for ln in ok.statement.lines if ln.original_currency]
    assert [(ln.original_currency, str(ln.original_amount)) for ln in fx] == [("USD", "10.00")]  # FR-FX-01
    # an EPP row misread as a fee: the total still balances, the printed split doesn't (compensating error)
    wrong = extract.extract("application/pdf", s.uob_card_pdf(spec))  # printed split follows the truth…
    wrong.statement.lines[4].line_type = "fee"  # …but the EPP row is read as a fee
    checks = {c.check: c for c in v.validate(wrong.statement, wrong.parser.profile)}
    assert checks["balance_equation"].status == "pass" and checks["component_subtotals"].status == "fail"


@pytest.mark.req("FR-IMP-08c", "AT-119")
def test_multi_card_statement_without_its_last_page_fails():
    data = s.alliance_card_pdf(s.alliance_october())
    from io import BytesIO

    import pikepdf

    with pikepdf.open(BytesIO(data)) as p:  # drop the transaction page: totals and current balance disappear
        del p.pages[-1]
        out = BytesIO()
        p.save(out)
    res = extract.extract("application/pdf", out.getvalue())
    assert res.outcome == "drift" or v.readiness(v.validate(res.statement, res.parser.profile)) == "failed"


@pytest.mark.req("FR-IMP-05", "FR-IMP-08a", "G2-C3")
def test_multi_card_statement_keeps_each_cards_identity_and_checks_its_own_charges():
    """Alliance Platinum + Virtual on one statement: one combined liability, but every row carries its card (name +
    last 4 only) — including payments printed before the card number line — and each card's rows must add up to
    that card's printed charges, so a row put on the wrong card fails even though the statement total balances."""
    res = extract.extract("application/pdf", s.alliance_card_pdf(s.alliance_october()))
    st = res.statement
    cards = {ln.card for ln in st.lines}
    assert None not in cards and len(cards) == 2
    assert all(c.endswith(("··2222", "··3333")) for c in cards) and all("0000" not in c for c in cards)
    assert [ln.card for ln in st.lines if ln.direction == "credit"][0].endswith("··2222")  # payment before card no.
    checks = {c.check: c for c in v.validate(st, res.parser.profile)}
    assert checks["per_card_totals"].status == "pass"
    moved = st.model_copy(deep=True)
    other = next(c for c in cards if c != moved.lines[1].card)
    moved.lines[1].card = other  # a debit attributed to the other card
    checks = {c.check: c for c in v.validate(moved, res.parser.profile)}
    assert checks["balance_equation"].status == "pass" and checks["per_card_totals"].status == "fail"


@pytest.mark.req("G2-C3")
def test_card_label_never_holds_a_full_card_number():
    from finsight.imports.schema import ExtractedLine

    with pytest.raises(ValueError):
        ExtractedLine(
            txn_date=date(2026, 10, 1),
            description="x",
            amount="1.00",
            direction="debit",
            card="VISA : 0000 0000 0000 1234",
        )


@pytest.mark.req("FR-ACC-02", "FR-IMP-08a", "G2-C3", "W-P2-04")
def test_maybank_2cards_amex_and_mastercard_each_card_checked_one_liability():
    """Maybank "2 Cards" (AMEX + Mastercard on one statement), committed replica of the owner's real layout:
    statement totals are the sum of each card's section; every row keeps its card; a row on the wrong card fails."""
    res = extract.extract("application/pdf", (FIX / "maybank_2cards_replica/oct.pdf").read_bytes())
    assert res.outcome == "claimed" and res.parser.id == "maybank.card.v1"
    st = res.statement
    assert len(st.lines) == 8 and all(ln.card for ln in st.lines)
    assert sorted(st.printed.card_debit_totals) == ["MAYBANK 2 GOLD AMEX ··2222", "MAYBANK 2 GOLD MASTERCARD ··1111"]
    assert st.opening_balance == s.D("450.00") and st.printed.debit_total == s.D("288.35")
    checks = {c.check: c for c in v.validate(st, res.parser.profile)}
    assert all(checks[k].status == "pass" for k in ("balance_equation", "debit_credit_totals", "per_card_totals"))
    moved = st.model_copy(deep=True)
    debit = next(ln for ln in moved.lines if ln.direction == "debit")
    debit.card = next(c for c in st.printed.card_debit_totals if c != debit.card)
    checks = {c.check: c for c in v.validate(moved, res.parser.profile)}
    assert checks["balance_equation"].status == "pass" and checks["per_card_totals"].status == "fail"


@pytest.mark.req("FR-ACC-02")
def test_maybank_single_card_statement_has_no_per_card_split():
    res = extract.extract("application/pdf", (FIX / "maybank_card_replica/oct.pdf").read_bytes())
    st = res.statement
    assert st.printed.card_debit_totals == {} and all(ln.card is None for ln in st.lines)
    assert "per_card_totals" not in {c.check for c in v.validate(st, res.parser.profile)}
