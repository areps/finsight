"""Maybank / Maybank Islamic statement parsers (T1: PDF text layer).

Written from the owner's own statements, read only as a structure view (digits shown as 9, names/descriptions
masked). Real-document validation runs locally with `make samples-check`; nothing here contains personal data.
A layout is marked supported only after it passes on owner-verified ground truth (FR-ACC-04, FR-IMP-21)."""

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from finsight.imports.parsers.base import Detection, ParseError, money, parse_date, signature
from finsight.imports.schema import ExtractedLine, ExtractedStatement, Page, ParsedDoc, Profile, Word

_SIGNED = re.compile(r"^\d{1,3}(,\d{3})*\.\d{2}[+-]$")  # 1,234.50- (out) / 1,234.50+ (in)
_PLAIN = re.compile(r"^\d{1,3}(,\d{3})*\.\d{2}-?$")
_CARD_AMT = re.compile(r"^\d{1,3}(,\d{3})*\.\d{2}(CR)?$")
_DMY = re.compile(r"^\d{2}/\d{2}/\d{2,4}$")
_CARD_LINE = re.compile(r"^(?P<name>.*\b(?:VISA|MASTERCARD|AMEX|AMERICAN EXPRESS)\b.*?)\s*:\s*(?P<num>\d[\d ]{11,})$")
_DM = re.compile(r"^\d{2}/\d{2}$")


def _text(row: list[Word]) -> str:
    return " ".join(w.text for w in row)


def _bbox(row: list[Word]) -> list[float]:
    return [min(w.x0 for w in row), min(w.top for w in row), max(w.x1 for w in row), max(w.bottom for w in row)]


def _header(page: Page, need: tuple[str, ...]) -> int | None:
    for i, row in enumerate(page.lines()):
        words = {w.text.upper().strip("/") for w in row}
        if all(n in words for n in need):
            return i
    return None


# ================================================================== savings / current (Maybank Islamic, Maybank)
class MaybankSavingsParser:
    id = "maybank.savings.v1"
    version = "1"
    institution_code = "MBB"
    statement_type = "bank"
    supported = False  # flips to True only after owner-verified real-sample validation (see docs)
    profile = Profile(opening_closing=True, running_balance=True, debit_credit_totals=True, page_numbers=True)
    COLS = ("ENTRY", "DATE", "TRANSACTION", "DESCRIPTION", "AMOUNT", "STATEMENT", "BALANCE")
    MARKERS = (
        "MAYBANK",
        "ACCOUNT TRANSACTIONS",
        "COLS:ENTRY DATE|TRANSACTION DESCRIPTION|TRANSACTION AMOUNT|STATEMENT BALANCE",
    )
    known_signatures = {signature(list(MARKERS))}

    def _markers(self, doc: ParsedDoc) -> list[str]:
        if doc.source == "csv" or not doc.pages:
            return []
        text = doc.pages[0].text().upper()
        out = [m for m in self.MARKERS[:2] if m in text.replace("/", " ")]
        if _header(doc.pages[0], self.COLS) is not None:
            out.append(self.MARKERS[2])
        return out

    def detect(self, doc: ParsedDoc) -> Detection | None:
        m = self._markers(doc)
        if "MAYBANK" not in m or len(m) < 2:
            return None
        return Detection(score=len(m) / 3, signature=signature(m), markers=m)

    def parse(self, doc: ParsedDoc) -> ExtractedStatement:
        st = ExtractedStatement(statement_type="bank")
        seen_pages: list[int] = []
        ended = False
        for page in doc.pages:
            rows = page.lines()
            for row in rows:
                t = _text(row).upper()
                if t.startswith(("MUKA/", "MUKA /")) or "/PAGE" in t:
                    nums = [w.text for w in row if w.text.isdigit()]
                    if nums:
                        seen_pages.append(int(nums[-1]))
                if st.period_end is None and ("STATEMENT DATE" in t or "結單日期" in t):
                    for w in row:
                        if _DMY.match(w.text):
                            st.period_end = parse_date(w.text, ("%d/%m/%y", "%d/%m/%Y"))
                if st.account_masked is None:
                    for w in row:
                        if re.fullmatch(r"\d{4,}-\d{4,}", w.text) and w.x0 > 380:
                            st.account_masked = w.text
            h = _header(page, self.COLS)
            if h is None:
                continue
            st.transaction_pages.append(page.number)
            for row in rows[h + 1 :]:
                t = _text(row).upper()
                first = row[0].text.upper()
                if first.startswith("PERHAT") or (len(row) >= 3 and row[2].text.upper() == "NOTE"):
                    break  # footer notes
                if t.startswith("BEGINNING BALANCE"):
                    st.opening_balance = money(row[-1].text)
                    continue
                if t.startswith("ENDING BALANCE"):
                    st.closing_balance, ended = money(row[-1].text), True
                    continue
                if t.startswith("TOTAL CREDIT"):
                    st.printed.credit_total = money(row[-1].text)
                    continue
                if t.startswith("TOTAL DEBIT"):
                    st.printed.debit_total = money(row[-1].text)
                    continue
                self._row(st, page, row)
            st.pages_parsed.append(page.number)
        if not st.transaction_pages:
            raise ParseError("transaction table not found")
        st.printed.page_numbers_seen = seen_pages
        # page numbers carry no "of N": the end of the statement (ENDING BALANCE) proves the last page is present
        st.printed.pages_total = max(seen_pages) if seen_pages and ended else None
        return st

    def _row(self, st: ExtractedStatement, page: Page, row: list[Word]) -> None:
        raw = _text(row)
        if not _DMY.match(row[0].text) or row[0].x0 > 80:
            if st.lines and row[0].x0 >= 85:  # wrapped description (counterparty, reference, channel)
                st.lines[-1].description += " " + raw
                st.lines[-1].raw_text = (st.lines[-1].raw_text or "") + "\n" + raw
            elif any(_SIGNED.match(w.text) for w in row):
                st.orphan_lines.append(raw)
            return
        amounts = [w for w in row[1:] if _SIGNED.match(w.text) and w.x0 < 400]
        balances = [w for w in row[1:] if _PLAIN.match(w.text) and w.x0 >= 400]
        if len(amounts) != 1 or len(balances) != 1:
            st.orphan_lines.append(raw)
            return
        amt = amounts[0].text
        direction = "credit" if amt.endswith("+") else "debit"
        desc = " ".join(w.text for w in row[1:] if w not in amounts and w not in balances)
        up = desc.upper()
        if re.search(r"\b(PROFIT|HIBAH|INTEREST|DIVIDEND)\b", up) and direction == "credit":
            lt = "interest_earned"
        elif re.search(r"\b(SERVICE CHARGE|FEE|FEES|CHARGES|STAMP DUTY)\b", up) and direction == "debit":
            lt = "fee"
        else:
            lt = "transfer_in" if direction == "credit" else "transfer_out"
        st.lines.append(
            ExtractedLine(
                page=page.number,
                bbox=_bbox(row),
                raw_text=raw,
                txn_date=parse_date(row[0].text, ("%d/%m/%y", "%d/%m/%Y")),
                description=desc or "(no description)",
                amount=money(amt[:-1]),
                direction=direction,
                running_balance=money(balances[0].text),
                line_type=lt,
            )
        )


# ================================================================== credit card (Maybank Islamic / Maybank)
class MaybankCardParser:
    id = "maybank.card.v1"
    version = "1"
    institution_code = "MBB"
    statement_type = "card"
    supported = False
    profile = Profile(opening_closing=True, debit_credit_totals=True)
    MARKERS = (
        "STATEMENT OF CREDIT CARD ACCOUNT",
        "PENYATA AKAUN KAD KREDIT",
        "COLS:POSTING DATE|TRANSACTION DATE|TRANSACTION DESCRIPTION|AMOUNT(RM)",
    )
    known_signatures = {signature(list(MARKERS))}

    def _markers(self, doc: ParsedDoc) -> list[str]:
        if doc.source == "csv" or not doc.pages:
            return []
        text = doc.pages[0].text().upper()
        out = [m for m in self.MARKERS[:2] if m in text]
        if "POSTING DATE" in text and "TRANSACTION DESCRIPTION" in text and "AMOUNT(RM)" in text.replace(" ", ""):
            out.append(self.MARKERS[2])
        return out

    def detect(self, doc: ParsedDoc) -> Detection | None:
        m = self._markers(doc)
        if not m or "MAYBANK" not in doc.pages[0].text().upper():
            return None
        return Detection(score=len(m) / 3, signature=signature(m), markers=m)

    def parse(self, doc: ParsedDoc) -> ExtractedStatement:
        st = ExtractedStatement(statement_type="card")
        p1 = doc.pages[0].lines()
        for i, row in enumerate(p1):
            toks = [w for w in row if 400 < w.x0 < 570]
            if st.issue_date is None and len(toks) == 6 and toks[1].text.isalpha() and toks[4].text.isalpha():
                st.issue_date = parse_date(" ".join(w.text for w in toks[:3]), ("%d %b %y",))
                st.due_date = parse_date(" ".join(w.text for w in toks[3:]), ("%d %b %y",))
            if _text(row).startswith("Account Number") and i + 1 < len(p1):
                nxt = p1[i + 1]
                digits = [w.text for w in nxt if re.fullmatch(r"\d{4}", w.text)]
                if len(digits) >= 4:
                    st.account_masked = digits[3]
                amts = [w for w in nxt if _CARD_AMT.match(w.text)]
                if len(amts) >= 2:
                    st.printed.minimum_payment = money(amts[1].text.removesuffix("CR"))
        st.period_end = st.issue_date
        # Maybank "2 Cards" statements carry several card sections (e.g. AMEX + Mastercard), each with its own
        # previous balance, monthly totals and sub-total. One combined card liability; each row keeps its card.
        card, section, seen = None, 0, {"opening": False, "credit": False, "debit": False, "closing": False}
        opening = credit = debit = closing = Decimal("0.00")
        cards: list[str] = []
        for page in doc.pages:
            rows = page.lines()
            h = next((i for i, r in enumerate(rows) if _text(r).startswith("Posting Date")), None)
            if h is None:
                continue
            st.transaction_pages.append(page.number)
            for row in rows[h + 1 :]:
                t = _text(row).upper()
                if (cm := _CARD_LINE.match(t)) is not None:
                    digits = re.sub(r"\D", "", cm.group("num"))
                    card = f"{cm.group('name').strip()[:32]} ··{digits[-4:]}"
                    cards.append(card)
                    section = len(st.lines)
                    continue
                if "COMBINED FACILITY LIMIT" in t or "CREDIT LIMIT" in t:
                    nums = [w.text for w in row if re.fullmatch(r"[\d,]+(\.\d{2})?", w.text)]
                    if nums:
                        try:
                            st.printed.credit_limit = Decimal(nums[-1].replace(",", "")).quantize(Decimal("0.01"))
                        except InvalidOperation:
                            pass
                    continue
                if "PREVIOUS STATEMENT BALANCE" in t:
                    opening += self._signed(row[-1].text)
                    seen["opening"] = True
                    continue
                if t.startswith("TOTAL CREDIT THIS MONTH"):
                    if (v := self._amount_in(row)) is not None:
                        credit += v
                        seen["credit"] = True
                    continue
                if t.startswith("TOTAL DEBIT THIS MONTH"):
                    if (v := self._amount_in(row)) is not None:
                        debit += v
                        seen["debit"] = True
                        if card:
                            st.printed.card_debit_totals[card] = v
                    continue
                if t.startswith("SUB TOTAL"):
                    closing += self._signed(row[-1].text)
                    seen["closing"] = True
                    for ln in st.lines[section:]:
                        ln.card = card
                    section = len(st.lines)
                    continue
                self._row(st, page, row)
            st.pages_parsed.append(page.number)
        if not st.transaction_pages:
            raise ParseError("transaction table not found")
        if len(set(cards)) != len(cards):
            raise ParseError("the same card section appears twice")
        st.opening_balance = opening if seen["opening"] else None
        st.closing_balance = closing if seen["closing"] else None
        st.printed.credit_total = credit if seen["credit"] else None
        st.printed.debit_total = debit if seen["debit"] else None
        if len(cards) < 2:  # single-card statement: no per-card split to check
            st.printed.card_debit_totals = {}
            for ln in st.lines:
                ln.card = None
        return st

    @staticmethod
    def _amount_in(row: list[Word]) -> Decimal | None:
        for w in row:
            if _CARD_AMT.match(w.text):
                return money(w.text.removesuffix("CR"))
        return None

    @staticmethod
    def _signed(tok: str) -> Decimal:
        """Card balance owed; a CR balance means the bank owes the owner (negative owed)."""
        v = money(tok.removesuffix("CR"))
        return -v if tok.endswith("CR") else v

    def _row(self, st: ExtractedStatement, page: Page, row: list[Word]) -> None:
        raw = _text(row)
        if len(row) < 3 or not (_DM.match(row[0].text) and _DM.match(row[1].text)):
            if st.lines and row[0].x0 >= 160 and not any(_CARD_AMT.match(w.text) for w in row):
                st.lines[-1].description += " " + raw
            elif any(_CARD_AMT.match(w.text) and w.x0 > 500 for w in row):
                st.orphan_lines.append(raw)
            return
        amt = row[-1]
        if not (_CARD_AMT.match(amt.text) and amt.x0 > 500):
            if re.search(r"\bRATE\b", raw.upper()):  # informational line (e.g. profit rate), no amount
                return
            st.orphan_lines.append(raw)
            return
        credit = amt.text.endswith("CR")
        desc = " ".join(w.text for w in row[2:-1])
        st.lines.append(
            ExtractedLine(
                page=page.number,
                bbox=_bbox(row),
                raw_text=raw,
                txn_date=self._date(st, row[1].text),
                posting_date=self._date(st, row[0].text),
                description=desc or "(no description)",
                amount=money(amt.text.removesuffix("CR")),
                direction="credit" if credit else "debit",
                line_type=self._type(desc.upper(), credit),
            )
        )

    @staticmethod
    def _date(st: ExtractedStatement, dm: str) -> date:
        d, m = int(dm[:2]), int(dm[3:5])
        ref = st.issue_date
        if ref is None:
            raise ParseError("statement date not found")
        year = ref.year - 1 if m > ref.month else ref.year  # dd/mm without a year: never after the statement
        return date(year, m, d)

    @staticmethod
    def _type(up: str, credit: bool) -> str:
        if credit:
            if re.search(r"\b(PAYMENT|THANK YOU|BAYARAN)\b", up):
                return "payment"
            if re.search(r"\b(CASHBACK|REBATE)\b", up):
                return "cashback"
            if re.search(r"\b(REFUND|REVERSAL)\b", up):
                return "refund"
            return "adjustment"
        if re.search(r"\b(PROFIT|FINANCE CHARGE|INTEREST)\b", up):
            return "interest_charge"
        if re.search(r"\b(FEE|FEES|LATE CHARGE|SST|SERVICE TAX)\b", up):
            return "fee"
        if re.search(r"\b(EPP|IPP|INSTALMENT|EZYPAY)\b", up):
            return "instalment"
        if re.search(r"\b(CASH ADVANCE)\b", up):
            return "cash_advance"
        return "purchase"
