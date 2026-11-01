"""UOB and Alliance Bank credit card statement parsers (T1: PDF text layer).

Written from the owner's own statements read as a structure view (digits as 9, names/descriptions masked).
Validated locally with `make samples-check`; `supported` stays False until the owner verifies ground truth."""

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from finsight.imports.parsers.base import Detection, ParseError, signature
from finsight.imports.schema import ExtractedLine, ExtractedStatement, Page, ParsedDoc, Profile, Word

_AMT = re.compile(r"^(\d{1,3}(,\d{3})*)?\.\d{2}$")
_DMY = re.compile(r"^\d{2}/\d{2}/\d{2}$")
_CARD_NO = re.compile(r"^(.+?)\s*:\s*(?:\d{4}\s+){3}(\d{4})$")  # "CARD NAME : nnnn nnnn nnnn 1234"
_MON = {
    m: i for i, m in enumerate(("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"), 1)
}


def _m(tok: str) -> Decimal:
    t = tok.replace(",", "")
    if t.startswith("."):
        t = "0" + t  # UOB prints zero as ".00"
    try:
        return Decimal(t).quantize(Decimal("0.01"))
    except InvalidOperation as e:
        raise ParseError(f"not an amount: {tok!r}") from e


def _text(row: list[Word]) -> str:
    return " ".join(w.text for w in row)


def _bbox(row: list[Word]) -> list[float]:
    return [min(w.x0 for w in row), min(w.top for w in row), max(w.x1 for w in row), max(w.bottom for w in row)]


def _card_type(up: str, credit: bool) -> str:
    if credit:
        if re.search(r"\b(PAYMENT|THANK YOU|BAYARAN)\b", up):
            return "payment"
        if re.search(r"\b(CASH ?BACK|REBATE)\b", up):
            return "cashback"
        if re.search(r"\b(REFUND|REVERSAL)\b", up):
            return "refund"
        return "adjustment"
    if re.search(r"\b(FINANCE CHARGE|INTEREST|PROFIT)\b", up):
        return "interest_charge"
    if re.search(r"\b(FEE|FEES|LATE CHARGE|SST|SERVICE TAX|STAMP DUTY)\b", up):
        return "fee"
    if re.search(r"\b(CASH ADVANCE)\b", up):
        return "cash_advance"
    if re.search(r"\b(EPP|IPP|INSTALMENT|INSTALLMENT|FLEXIPAY|EZYPAY)\b", up):
        return "instalment"
    return "purchase"


def _year_for(ref: date, month: int) -> int:
    return ref.year - 1 if month > ref.month else ref.year  # rows never post after the statement date


# ================================================================== UOB
class UobCardParser:
    id = "uob.card.v1"
    version = "1"
    institution_code = "UOB"
    statement_type = "card"
    supported = False
    # printed: previous balance, credits/payments, retail purchases, cash advance, total balance due
    # UOB's summary: "Retail Purchase" includes billed EPP instalments; "Debit / Fees" is every other non-cash debit
    profile = Profile(
        opening_closing=True,
        debit_credit_totals=True,
        components=["purchase+instalment", "cash_advance", "fee+interest_charge+fx_fee"],
    )
    MARKERS = (
        "UNITED OVERSEAS BANK",
        "CREDIT / PAYMENT",
        "COLS:TRANSACTION DATE|TRANSACTION DESCRIPTION|TRANSACTION AMOUNT",
    )
    known_signatures = {signature(list(MARKERS))}

    def _markers(self, doc: ParsedDoc) -> list[str]:
        if doc.source == "csv" or not doc.pages:
            return []
        text = "\n".join(p.text() for p in doc.pages).upper()
        out = [m for m in self.MARKERS[:2] if m in text]
        if "TRANSACTION DATE TRANSACTION DESCRIPTION TRANSACTION AMOUNT" in text:
            out.append(self.MARKERS[2])
        return out

    def detect(self, doc: ParsedDoc) -> Detection | None:
        m = self._markers(doc)
        if "UNITED OVERSEAS BANK" not in m:
            return None
        return Detection(score=len(m) / 3, signature=signature(m), markers=m)

    @staticmethod
    def _dmy(toks: list[str]) -> date | None:
        if len(toks) >= 3 and toks[0].isdigit() and toks[1].upper() in _MON and toks[2].isdigit():
            return date(2000 + int(toks[2]), _MON[toks[1].upper()], int(toks[0]))
        return None

    def parse(self, doc: ParsedDoc) -> ExtractedStatement:
        st = ExtractedStatement(statement_type="card")
        ended = False
        summary_next = False
        for page in doc.pages:
            rows = page.lines()
            in_table = False
            for row in rows:
                t = _text(row)
                up = t.upper()
                if up.startswith("STATEMENT DATE") and st.issue_date is None:
                    st.issue_date = self._dmy([w.text for w in row if 140 < w.x0 < 200])
                    amts = [w.text for w in row if _AMT.match(w.text) and w.x0 > 380]
                    if amts:
                        st.printed.minimum_payment = _m(amts[-1])
                    continue
                if up.startswith("PAYMENT DUE DATE") and st.due_date is None:
                    st.due_date = self._dmy([w.text for w in row if 140 < w.x0 < 200])
                    continue
                if up.startswith("PREVIOUS BALANCE CREDIT / PAYMENT"):
                    summary_next = True
                    continue
                if summary_next and len([w for w in row if _AMT.match(w.text)]) == 6:
                    a = [_m(w.text) for w in row if _AMT.match(w.text)]
                    st.opening_balance, st.printed.credit_total = a[0], a[1]
                    st.printed.components = {
                        "purchase+instalment": a[3],
                        "cash_advance": a[4],
                        "fee+interest_charge+fx_fee": a[2],
                    }
                    st.closing_balance = a[5]
                    summary_next = False
                    continue
                if up.startswith("TRANSACTION DATE TRANSACTION DESCRIPTION"):
                    in_table = True
                    if page.number not in st.transaction_pages:
                        st.transaction_pages.append(page.number)
                    continue
                if not in_table:
                    continue
                if "END OF STATEMENT" in up:
                    ended = True
                    in_table = False
                    continue
                if (
                    up.startswith(
                        ("SUB-TOTAL", "MINIMUM PAYMENT DUE", "PREVIOUS BALANCE", "PREVIOUS", "CREDIT LIMIT", "CARD")
                    )
                    or "**" in t
                ):
                    if up.startswith("SUB-TOTAL"):
                        sub = [w.text for w in row if _AMT.match(w.text)]
                        if sub and st.closing_balance is not None and _m(sub[-1]) != st.closing_balance:
                            st.orphan_lines.append("SUB-TOTAL differs from Total Balance Due")
                    continue
                self._row(st, page, row)
            if page.number in st.transaction_pages:
                st.pages_parsed.append(page.number)
        if not st.transaction_pages:
            raise ParseError("transaction table not found")
        if not ended:
            st.orphan_lines.append("END OF STATEMENT not found: a page may be missing")
        st.period_end = st.issue_date
        st.printed.debit_total = None  # UOB prints the debit split, not one total: checked as components
        return st

    def _row(self, st: ExtractedStatement, page: Page, row: list[Word]) -> None:
        raw = _text(row)
        if st.issue_date is None:
            raise ParseError("statement date not found")
        toks = [w.text for w in row]
        dated = len(toks) >= 3 and toks[0].isdigit() and toks[1].upper() in _MON and row[0].x0 < 120
        if not dated:
            # foreign-currency line under a transaction: "<CCY> <original amount>"
            if st.lines and len(row) == 2 and re.fullmatch(r"[A-Z]{3}", toks[0]) and _AMT.match(toks[1]):
                st.lines[-1].original_currency, st.lines[-1].original_amount = toks[0], _m(toks[1])
            elif st.lines and not any(_AMT.match(x) for x in toks):
                st.lines[-1].description += " " + raw
            elif any(_AMT.match(x) for x in toks):
                st.orphan_lines.append(raw)
            return
        credit = toks[-1] == "CR"
        body = row[:-1] if credit else row
        amt = body[-1]
        if not _AMT.match(amt.text) or amt.x0 < 480:
            st.orphan_lines.append(raw)
            return
        mon = _MON[toks[1].upper()]
        desc = " ".join(w.text for w in body[2:-1])
        st.lines.append(
            ExtractedLine(
                page=page.number,
                bbox=_bbox(row),
                raw_text=raw,
                txn_date=date(_year_for(st.issue_date, mon), mon, int(toks[0])),
                description=desc or "(no description)",
                amount=_m(amt.text),
                direction="credit" if credit else "debit",
                line_type=_card_type(desc.upper(), credit),
            )
        )


# ================================================================== Alliance Bank
class AllianceCardParser:
    id = "alliance.card.v1"
    version = "1"
    institution_code = "ABMB"
    statement_type = "card"
    supported = False
    profile = Profile(opening_closing=True, debit_credit_totals=True, per_card_totals=True)
    MARKERS = (
        "ALLIANCE BANK",
        "PAYMENT ADVICE",
        "COLS:TRANSACTION DATE|POSTING DATE|TRANSACTION DESCRIPTION|AMOUNT (RM)",
    )
    known_signatures = {signature(list(MARKERS))}

    def _markers(self, doc: ParsedDoc) -> list[str]:
        if doc.source == "csv" or not doc.pages:
            return []
        text = "\n".join(p.text() for p in doc.pages).upper()
        out = [m for m in self.MARKERS[:2] if m in text]
        if "TRANSACTION DATE POSTING DATE TRANSACTION DESCRIPTION AMOUNT (RM)" in text:
            out.append(self.MARKERS[2])
        return out

    def detect(self, doc: ParsedDoc) -> Detection | None:
        m = self._markers(doc)
        if "ALLIANCE BANK" not in m:
            return None
        return Detection(score=len(m) / 3, signature=signature(m), markers=m)

    def parse(self, doc: ParsedDoc) -> ExtractedStatement:
        st = ExtractedStatement(statement_type="card")
        opening, charges, ended = Decimal("0.00"), Decimal("0.00"), False
        seen_prev = 0
        card: str | None = None  # the card whose section we are in (name + last 4 digits)
        section = 0
        for page in doc.pages:
            rows = page.lines()
            in_table = False
            for row in rows:
                t = _text(row)
                up = t.upper()
                if up.startswith("TARIKH PENYATA") and st.issue_date is None:
                    d = [w.text for w in row if _DMY.match(w.text)]
                    if d:
                        st.issue_date = self._d(d[0])
                if "TARIKH BAYARAN" in up and st.due_date is None:
                    d = [w.text for w in row if _DMY.match(w.text)]
                    if d:
                        st.due_date = self._d(d[-1])
                if up.startswith("TRANSACTION DATE POSTING DATE"):
                    in_table = True
                    st.transaction_pages.append(page.number)
                    continue
                if not in_table:
                    continue
                amts = [w for w in row if _AMT.match(w.text)]
                if up.startswith("PREVIOUS STATEMENT BALANCE"):
                    # a card's section opens here; its payment rows can come before the card number line
                    card, section = None, len(st.lines)
                    if amts:
                        v = _m(amts[-1].text)
                        opening += -v if row[-1].text == "CR" else v
                        seen_prev += 1
                    continue
                if up.startswith("CHARGES THIS MONTH"):
                    if amts:
                        charges += _m(amts[-1].text)
                        if card:
                            st.printed.card_debit_totals[card] = _m(amts[-1].text)
                    continue
                if (cm := _CARD_NO.match(t)) is not None:
                    card = f"{cm.group(1).strip()[:32]} ··{cm.group(2)}"
                    for ln in st.lines[section:]:
                        ln.card = card
                    continue
                if up.startswith("CURRENT BALANCE"):
                    if amts:
                        v = _m(amts[-1].text)
                        st.closing_balance = -v if row[-1].text == "CR" else v
                        ended = True
                    continue
                if up.startswith("TOTAL MINIMUM PAYMENT"):
                    if amts:
                        st.printed.minimum_payment = _m(amts[-1].text)
                    continue
                if not _DMY.match(row[0].text):
                    continue  # card name / card number / cardholder name lines inside the table
                self._row(st, page, row, card)
            if page.number in st.transaction_pages:
                st.pages_parsed.append(page.number)
        if not st.transaction_pages:
            raise ParseError("transaction table not found")
        if not ended:
            st.orphan_lines.append("CURRENT BALANCE not found: a page may be missing")
        st.opening_balance = opening if seen_prev else None
        st.printed.debit_total = charges  # Σ "CHARGES THIS MONTH" over the cards on this statement
        st.period_end = st.issue_date
        return st

    @staticmethod
    def _d(s: str) -> date:
        d, m, y = (int(x) for x in s.split("/"))
        return date(2000 + y, m, d)

    def _row(self, st: ExtractedStatement, page: Page, row: list[Word], card: str | None) -> None:
        raw = _text(row)
        credit = row[-1].text == "CR"
        body = row[:-1] if credit else row
        amt = body[-1]
        if len(body) < 4 or not _DMY.match(body[1].text) or not _AMT.match(amt.text) or amt.x0 < 450:
            st.orphan_lines.append(raw)
            return
        desc = " ".join(w.text for w in body[2:-1])
        st.lines.append(
            ExtractedLine(
                page=page.number,
                bbox=_bbox(row),
                raw_text=raw,
                txn_date=self._d(body[0].text),
                posting_date=self._d(body[1].text),
                description=desc or "(no description)",
                amount=_m(amt.text),
                direction="credit" if credit else "debit",
                line_type=_card_type(desc.upper(), credit),
                card=card,
            )
        )
