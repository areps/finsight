"""One validation engine for every tier (Phase 2 design §3; FR-IMP-08, 08a–g, 10).

Each check returns pass | fail | warn | n/a. `n/a` means the issuer doesn't print that figure (FR-IMP-08f) and never
fails a statement. A statement is `ready` only if no check fails AND at least one balance anchor passed (08g).
Passing every check never means error-free: every statement still goes through review (design D5)."""

from collections import Counter
from dataclasses import asdict, dataclass
from decimal import Decimal

from finsight.imports.schema import ExtractedStatement, Profile

ZERO = Decimal("0.00")
ANCHORS = {"balance_equation", "running_balance", "continuity"}
# card: what each line type does to the amount owed (FR-IMP-08b). Bank/eWallet: credit adds, debit subtracts.
CARD_DEBIT_TYPES = {"purchase", "fee", "interest_charge", "instalment", "cash_advance", "balance_transfer", "fx_fee"}


@dataclass
class Check:
    check: str
    status: str  # pass | fail | warn | n/a
    detail: str
    expected: str | None = None
    actual: str | None = None


def _m(v) -> str | None:
    return None if v is None else f"{Decimal(v):.2f}"


def _movement(st: ExtractedStatement) -> tuple[Decimal, Decimal]:
    dr = sum((ln.amount for ln in st.lines if ln.direction == "debit"), ZERO)
    cr = sum((ln.amount for ln in st.lines if ln.direction == "credit"), ZERO)
    return dr, cr


def expected_closing(st: ExtractedStatement) -> Decimal | None:
    if st.opening_balance is None:
        return None
    dr, cr = _movement(st)
    if st.statement_type == "card":  # balance owed: purchases/charges add, payments/credits subtract
        return st.opening_balance + dr - cr
    return st.opening_balance + cr - dr


def validate(
    st: ExtractedStatement,
    profile: Profile,
    *,
    previous_closing: Decimal | None = None,
    account_masked: str | None = None,
) -> list[Check]:
    out: list[Check] = []
    dr, cr = _movement(st)

    # ---- balance equation (bank/eWallet 08a, card 08b)
    if profile.opening_closing:
        exp = expected_closing(st)
        if st.opening_balance is None or st.closing_balance is None:
            out.append(Check("balance_equation", "fail", "Opening or closing balance is printed but wasn't read."))
        elif exp == st.closing_balance:
            out.append(
                Check("balance_equation", "pass", "Opening + movements = closing.", _m(exp), _m(st.closing_balance))
            )
        else:
            out.append(
                Check(
                    "balance_equation",
                    "fail",
                    f"Opening + movements = {exp:.2f}, but the statement says {st.closing_balance:.2f} "
                    f"(difference {st.closing_balance - exp:.2f}).",
                    _m(exp),
                    _m(st.closing_balance),
                )
            )
    else:
        out.append(Check("balance_equation", "n/a", "This statement doesn't print opening and closing balances."))

    # ---- printed debit/credit totals (each checked only if printed: some issuers print one, not both)
    if profile.debit_credit_totals:
        bad, checked = [], 0
        for name, printed, got in (("debits", st.printed.debit_total, dr), ("credits", st.printed.credit_total, cr)):
            if printed is None:
                continue
            checked += 1
            if printed != got:
                bad.append(f"{name} {_m(got)} vs printed {_m(printed)}")
        if not checked:
            out.append(Check("debit_credit_totals", "fail", "Totals are printed on this layout but weren't read."))
        elif bad:
            out.append(Check("debit_credit_totals", "fail", "Totals don't match: " + "; ".join(bad) + "."))
        else:
            out.append(Check("debit_credit_totals", "pass", "Printed totals match the rows."))
    else:
        out.append(Check("debit_credit_totals", "n/a", "No printed debit/credit totals."))

    # ---- per-card charges on a multi-card statement: each card's rows add up to its own printed charges, so a row
    # attributed to the wrong card is caught even when the statement total still balances
    if profile.per_card_totals or len(st.printed.card_debit_totals) > 1:  # any statement printing ≥2 card sections
        out.append(_per_card(st))

    # ---- running balance continuity, row by row (AT-118)
    if profile.running_balance:
        out.append(_running(st))
    else:
        out.append(Check("running_balance", "n/a", "This statement doesn't print a running balance."))

    # ---- component subtotals (compensating errors, AT-117)
    if profile.components:
        bad = []
        for comp in profile.components:
            printed = st.printed.components.get(comp)
            kinds = set(comp.split("+"))  # issuer groupings, e.g. UOB "Retail Purchase" = purchase+instalment
            got = sum((ln.amount for ln in st.lines if ln.line_type in kinds), ZERO)
            if printed is None or printed != got:
                bad.append(f"{comp.replace('_', ' ')}: rows {got:.2f} vs printed {_m(printed)}")
        out.append(
            Check("component_subtotals", "fail", "Subtotals don't match: " + "; ".join(bad) + ".")
            if bad
            else Check("component_subtotals", "pass", f"{len(profile.components)} printed subtotals match the rows.")
        )
    else:
        out.append(Check("component_subtotals", "n/a", "No printed subtotals."))

    # ---- completeness (08c)
    out.append(_pages(st, profile))
    if profile.row_count:
        n = len(st.lines)
        out.append(
            Check("row_count", "pass", f"{n} rows, as printed.", str(st.printed.row_count), str(n))
            if st.printed.row_count == n
            else Check(
                "row_count",
                "fail",
                f"Read {n} rows; the statement says {st.printed.row_count}.",
                str(st.printed.row_count),
                str(n),
            )
        )
    else:
        out.append(Check("row_count", "n/a", "No printed row count."))
    out.append(_dates(st))
    out.append(_duplicates(st, profile))
    out.append(
        Check(
            "orphan_lines",
            "fail",
            f"{len(st.orphan_lines)} line(s) look like transactions but weren't read: "
            + "; ".join(st.orphan_lines[:3]),
        )
        if st.orphan_lines
        else Check("orphan_lines", "pass", "No unread transaction-like lines.")
    )

    # ---- continuity with the previous statement (also a balance anchor)
    if previous_closing is None or st.opening_balance is None:
        out.append(Check("continuity", "n/a", "No earlier statement for this account to compare with."))
    elif previous_closing == st.opening_balance:
        out.append(
            Check(
                "continuity",
                "pass",
                "Opening balance = previous statement's closing balance.",
                _m(previous_closing),
                _m(st.opening_balance),
            )
        )
    else:
        out.append(
            Check(
                "continuity",
                "fail",
                f"Opening {st.opening_balance:.2f} ≠ previous closing "
                f"{previous_closing:.2f}: a statement may be missing.",
                _m(previous_closing),
                _m(st.opening_balance),
            )
        )

    # ---- sanity
    # every row carries a settled MYR amount by schema (amount > 0); foreign rows keep original_* as metadata
    if st.currency != "MYR":
        out.append(Check("currency", "fail", f"Statement currency {st.currency}; Finsight posts settled MYR only."))
    if account_masked and st.account_masked:
        out.append(
            Check("account_match", "pass", f"Account ending {st.account_masked}.")
            if account_masked == st.account_masked
            else Check(
                "account_match",
                "fail",
                f"Statement is for account ending {st.account_masked}, not {account_masked}.",
                account_masked,
                st.account_masked,
            )
        )
    else:
        out.append(Check("account_match", "n/a", "Account number not printed or not set on the account."))
    return out


def _running(st: ExtractedStatement) -> Check:
    prev = st.opening_balance
    sign = -1 if st.statement_type == "card" else 1
    for i, ln in enumerate(st.lines, 1):
        if ln.running_balance is None:
            return Check("running_balance", "fail", f"Row {i} has no running balance.")
        if prev is not None:
            delta = ln.amount if ln.direction == "credit" else -ln.amount
            exp = prev + sign * delta
            if exp != ln.running_balance:
                return Check(
                    "running_balance",
                    "fail",
                    f"Row {i} ({ln.txn_date}, {ln.description[:40]}): expected balance {exp:.2f}, "
                    f"printed {ln.running_balance:.2f}.",
                    _m(exp),
                    _m(ln.running_balance),
                )
        prev = ln.running_balance
    return Check("running_balance", "pass", f"Running balance continuous over {len(st.lines)} rows.")


def _pages(st: ExtractedStatement, profile: Profile) -> Check:
    problems = []
    if profile.page_numbers:
        total = st.printed.pages_total
        seen = sorted(set(st.printed.page_numbers_seen))
        if not total:
            problems.append("page numbering printed but not read")
        elif seen != list(range(1, total + 1)):
            gone = sorted(set(range(1, total + 1)) - set(seen))
            problems.append(f"page(s) {gone} of {total} not in the file" if gone else f"pages out of order {seen}")
    missing = sorted(set(st.transaction_pages) - set(st.pages_parsed))
    if missing:
        problems.append(f"transaction page(s) {missing} not parsed")
    if problems:
        return Check("pages_complete", "fail", "Possible missing page: " + "; ".join(problems) + ".")
    if not profile.page_numbers and not st.transaction_pages:
        return Check("pages_complete", "n/a", "No page numbering printed.")
    return Check("pages_complete", "pass", "All pages present and parsed.")


def _dates(st: ExtractedStatement) -> Check:
    if not st.period_start or not st.period_end:
        return Check("dates_in_period", "n/a", "Statement period not printed.")
    late = [ln for ln in st.lines if ln.txn_date > st.period_end and (ln.posting_date or ln.txn_date) > st.period_end]
    early = [ln for ln in st.lines if (ln.posting_date or ln.txn_date) < st.period_start]
    if late:
        return Check("dates_in_period", "fail", f"{len(late)} row(s) dated after the statement period.")
    if early:
        return Check("dates_in_period", "warn", f"{len(early)} row(s) posted before the period (prior-period).")
    return Check("dates_in_period", "pass", "Every row is inside the statement period.")


def _duplicates(st: ExtractedStatement, profile: Profile) -> Check:
    key = lambda ln: (ln.txn_date, ln.amount, ln.direction, ln.description.strip().upper(), ln.running_balance)  # noqa: E731
    dupes = [k for k, n in Counter(key(ln) for ln in st.lines).items() if n > 1]
    if not dupes:
        return Check("duplicate_rows", "pass", "No repeated rows.")
    # Identical rows — even with the same running balance (buy, refund, buy again) — can be genuine. A row read
    # twice breaks the running-balance chain, which that check catches; here it is a warning only (D-16).
    return Check("duplicate_rows", "warn", f"{len(dupes)} identical row(s): check they are separate transactions.")


def readiness(checks: list[Check]) -> str:
    if any(c.status == "fail" for c in checks):
        return "failed"
    if any(c.check in ANCHORS and c.status == "pass" for c in checks):
        return "ready"
    return "unanchored"


def report(checks: list[Check]) -> list[dict]:
    return [asdict(c) for c in checks]


def difference(st: ExtractedStatement) -> Decimal | None:
    exp = expected_closing(st)
    if exp is None or st.closing_balance is None:
        return None
    return st.closing_balance - exp


def _per_card(st: ExtractedStatement) -> Check:
    printed = st.printed.card_debit_totals
    if not printed:
        return Check("per_card_totals", "fail", "Each card's charges are printed on this layout but weren't read.")
    unattributed = sum(1 for ln in st.lines if ln.card is None)
    bad = []
    for card, want in printed.items():
        got = sum((ln.amount for ln in st.lines if ln.card == card and ln.direction == "debit"), ZERO)
        if got != want:
            bad.append(f"{card}: rows {got:.2f} vs printed {_m(want)}")
    unknown = {ln.card for ln in st.lines if ln.card is not None} - set(printed)
    if unknown:
        bad.append(f"rows on a card with no printed charges: {', '.join(sorted(unknown))}")
    if unattributed:
        bad.append(f"{unattributed} rows not attributed to a card")
    if bad:
        return Check("per_card_totals", "fail", "Per-card charges don't match: " + "; ".join(bad) + ".")
    return Check("per_card_totals", "pass", f"{len(printed)} cards: each card's rows match its printed charges.")
