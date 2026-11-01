"""Synthetic reference layouts ("REFERENCE BANK (SYNTHETIC)"). They prove the T1/T2 path end to end with
coordinate-based parsing, exactly as a real bank parser would. They are NOT a real issuer's layout and are never
claimed as bank support (`supported = False`); real parsers are added when redacted samples arrive (OI-07)."""

import re
from datetime import date

from finsight.imports.parsers.base import Detection, ParseError, is_amount, money, parse_date, signature
from finsight.imports.schema import ExtractedLine, ExtractedStatement, Page, ParsedDoc, Printed, Profile, Word

DATE_FMTS = ("%d/%m/%Y",)
_DATE = re.compile(r"^\d{2}/\d{2}/\d{4}$")
_PAGE = re.compile(r"Page (\d+) of (\d+)")


def _find(text: str, label: str) -> str | None:
    m = re.search(re.escape(label) + r"\s*:?\s*([^\n]+)", text)
    return m.group(1).strip() if m else None


def _amount_after(text: str, label: str):
    v = _find(text, label)
    if v is None:
        return None
    tok = v.split()[0]
    return money(tok) if is_amount(tok) else None


def _int_after(text: str, label: str) -> int | None:
    v = (_find(text, label) or "").split()
    return int(v[0]) if v and v[0].isdigit() else None


def _period(text: str) -> tuple[date | None, date | None]:
    m = re.search(r"(\d{2}/\d{2}/\d{4})\s*-\s*(\d{2}/\d{2}/\d{4})", text)
    if not m:
        return None, None
    return parse_date(m.group(1), DATE_FMTS), parse_date(m.group(2), DATE_FMTS)


def _header_row(page: Page, names: list[str]) -> tuple[int, dict[str, Word]] | None:
    for i, row in enumerate(page.lines()):
        words = {w.text.upper(): w for w in row}
        if all(n in words for n in names):
            return i, {n: words[n] for n in names}
    return None


def _page_numbers(doc: ParsedDoc) -> tuple[list[int], int | None]:
    seen, total = [], None
    for p in doc.pages:
        m = _PAGE.search(p.text())
        if m:
            seen.append(int(m.group(1)))
            total = int(m.group(2))
    return seen, total


def _rows(page: Page, header_idx: int, stop_words: tuple[str, ...]):
    """Yield (row words) between the table header and the first stop line."""
    for row in page.lines()[header_idx + 1 :]:
        first = " ".join(w.text for w in row[:3]).upper()
        if any(first.startswith(s) for s in stop_words):
            break
        yield row


def _bbox(row: list[Word]) -> list[float]:
    return [min(w.x0 for w in row), min(w.top for w in row), max(w.x1 for w in row), max(w.bottom for w in row)]


def _nearest(word: Word, cols: dict[str, Word]) -> str:
    """Amounts are right-aligned under their column heading."""
    return min(cols, key=lambda c: abs(cols[c].x1 - word.x1))


class ReferenceBankParser:
    id = "reference.bank.v1"
    version = "1"
    institution_code = None
    statement_type = "bank"
    supported = False  # synthetic layout: proves the pipeline, never claimed as bank support
    profile = Profile(
        opening_closing=True, running_balance=True, debit_credit_totals=True, row_count=True, page_numbers=True
    )
    COLS = ["DATE", "DESCRIPTION", "DEBIT", "CREDIT", "BALANCE"]
    STOP = ("TOTAL DEBITS", "CLOSING BALANCE", "NUMBER OF")
    known_signatures = {signature(["REFERENCE BANK (SYNTHETIC)", "STATEMENT OF ACCOUNT", "COLS:" + "|".join(COLS)])}

    def _markers(self, doc: ParsedDoc) -> list[str]:
        text = doc.pages[0].text().upper() if doc.pages else ""
        markers = [m for m in ("REFERENCE BANK (SYNTHETIC)", "STATEMENT OF ACCOUNT") if m in text]
        if doc.pages and _header_row(doc.pages[0], self.COLS):
            markers.append("COLS:" + "|".join(self.COLS))
        return markers

    def detect(self, doc: ParsedDoc) -> Detection | None:
        if doc.source == "csv" or not doc.pages:
            return None
        markers = self._markers(doc)
        if "REFERENCE BANK (SYNTHETIC)" not in markers:
            return None
        return Detection(score=len(markers) / 3, signature=signature(markers), markers=markers)

    def parse(self, doc: ParsedDoc) -> ExtractedStatement:
        text = "\n".join(p.text() for p in doc.pages)
        start, end = _period(text)
        acct = _find(text, "Account Number")
        seen, total = _page_numbers(doc)
        st = ExtractedStatement(
            statement_type="bank",
            account_masked=acct,
            period_start=start,
            period_end=end,
            opening_balance=_amount_after(text, "Opening Balance"),
            closing_balance=_amount_after(text, "Closing Balance"),
            printed=Printed(
                debit_total=_amount_after(text, "Total Debits"),
                credit_total=_amount_after(text, "Total Credits"),
                row_count=_int_after(text, "Number of transactions"),
                pages_total=total,
                page_numbers_seen=seen,
            ),
        )
        for page in doc.pages:
            h = _header_row(page, self.COLS)
            if not h:
                continue
            st.transaction_pages.append(page.number)
            idx, cols = h
            amount_cols = {k: cols[k] for k in ("DEBIT", "CREDIT", "BALANCE")}
            for row in _rows(page, idx, self.STOP):
                self._row(st, page, row, amount_cols)
            st.pages_parsed.append(page.number)
        if not st.transaction_pages:
            raise ParseError("transaction table not found")
        return st

    def _row(self, st: ExtractedStatement, page: Page, row: list[Word], cols: dict[str, Word]) -> None:
        raw = " ".join(w.text for w in row)
        if not _DATE.match(row[0].text):
            if st.lines and not any(is_amount(w.text) for w in row):  # wrapped description
                st.lines[-1].description += " " + raw
                st.lines[-1].raw_text = (st.lines[-1].raw_text or "") + "\n" + raw
            elif any(is_amount(w.text) for w in row):
                st.orphan_lines.append(raw)
            return
        amounts = [w for w in row[1:] if is_amount(w.text)]
        desc = " ".join(w.text for w in row[1:] if w not in amounts)
        by_col = {_nearest(w, cols): money(w.text) for w in amounts}
        if not desc or "BALANCE" not in by_col or ("DEBIT" in by_col) == ("CREDIT" in by_col):
            st.orphan_lines.append(raw)
            return
        direction = "debit" if "DEBIT" in by_col else "credit"
        d = parse_date(row[0].text, DATE_FMTS)
        upper = desc.upper()
        if re.search(r"\b(INTEREST|HIBAH|PROFIT)\b", upper):
            lt = "interest_earned" if direction == "credit" else "interest_charge"
        elif re.search(r"\b(SERVICE CHARGE|FEE|FEES)\b", upper):
            lt = "fee"
        else:
            lt = "transfer_in" if direction == "credit" else "transfer_out"
        st.lines.append(
            ExtractedLine(
                page=page.number,
                bbox=_bbox(row),
                raw_text=raw,
                txn_date=d,
                description=desc,
                amount=by_col["DEBIT" if direction == "debit" else "CREDIT"],
                direction=direction,
                running_balance=by_col["BALANCE"],
                line_type=lt,
            )
        )


_FOREIGN = re.compile(r"\b(USD|SGD|EUR|GBP|AUD|JPY|THB|IDR|CNY|HKD)\s+([\d,]+\.\d{2})\b")

CARD_COMPONENTS = {
    "PURCHASES": "purchase",
    "FEES": "fee",
    "INTEREST": "interest_charge",
    "PAYMENTS": "payment",
    "REFUNDS": "refund",
}


class ReferenceCardParser:
    id = "reference.card.v1"
    version = "1"
    institution_code = None
    statement_type = "card"
    supported = False
    profile = Profile(opening_closing=True, page_numbers=True, components=list(CARD_COMPONENTS.values()))
    COLS = ["DATE", "DESCRIPTION", "AMOUNT"]
    STOP = ("SUMMARY", "NEW BALANCE")
    known_signatures = {signature(["REFERENCE CARD (SYNTHETIC)", "CARD STATEMENT", "COLS:" + "|".join(COLS)])}

    def _markers(self, doc: ParsedDoc) -> list[str]:
        text = doc.pages[0].text().upper() if doc.pages else ""
        markers = [m for m in ("REFERENCE CARD (SYNTHETIC)", "CARD STATEMENT") if m in text]
        if doc.pages and _header_row(doc.pages[0], self.COLS):
            markers.append("COLS:" + "|".join(self.COLS))
        return markers

    def detect(self, doc: ParsedDoc) -> Detection | None:
        if doc.source == "csv" or not doc.pages:
            return None
        markers = self._markers(doc)
        if "REFERENCE CARD (SYNTHETIC)" not in markers:
            return None
        return Detection(score=len(markers) / 3, signature=signature(markers), markers=markers)

    def parse(self, doc: ParsedDoc) -> ExtractedStatement:
        text = "\n".join(p.text() for p in doc.pages)
        seen, total = _page_numbers(doc)
        comps = {}
        for label, lt in CARD_COMPONENTS.items():
            m = re.search(rf"\b{label}\s+([\d,]+\.\d{{2}})", text.upper())
            if m:
                comps[lt] = money(m.group(1))
        sd = _find(text, "Statement Date")
        dd = _find(text, "Payment Due Date")
        st = ExtractedStatement(
            statement_type="card",
            account_masked=_find(text, "Card Number"),
            issue_date=parse_date(sd.split()[0], DATE_FMTS) if sd else None,
            due_date=parse_date(dd.split()[0], DATE_FMTS) if dd else None,
            opening_balance=_amount_after(text, "Previous Balance"),
            closing_balance=_amount_after(text, "New Balance"),
            printed=Printed(
                components=comps,
                minimum_payment=_amount_after(text, "Minimum Payment"),
                credit_limit=_amount_after(text, "Credit Limit"),
                pages_total=total,
                page_numbers_seen=seen,
            ),
        )
        st.period_start, st.period_end = _period(text)
        for page in doc.pages:
            h = _header_row(page, self.COLS)
            if not h:
                continue
            st.transaction_pages.append(page.number)
            idx, _ = h
            for row in _rows(page, idx, self.STOP):
                self._row(st, page, row)
            st.pages_parsed.append(page.number)
        if not st.transaction_pages:
            raise ParseError("transaction table not found")
        return st

    def _row(self, st: ExtractedStatement, page: Page, row: list[Word]) -> None:
        raw = " ".join(w.text for w in row)
        credit = row[-1].text.upper() == "CR"
        body = row[:-1] if credit else row
        if not _DATE.match(row[0].text):
            if st.lines and not any(is_amount(w.text) for w in row):
                st.lines[-1].description += " " + raw
            elif any(is_amount(w.text) for w in row):
                st.orphan_lines.append(raw)
            return
        if len(body) < 3 or not is_amount(body[-1].text):
            st.orphan_lines.append(raw)
            return
        desc = " ".join(w.text for w in body[1:-1])
        upper = desc.upper()
        if credit:
            lt = (
                "payment"
                if re.search(r"\bPAYMENT\b", upper)
                else "refund"
                if re.search(r"\bREFUND\b", upper)
                else "adjustment"
            )
        elif re.search(r"\b(FX FEE|FOREIGN TRANSACTION FEE|CROSS BORDER FEE)\b", upper):
            lt = "fx_fee"
        elif re.search(r"\b(LATE CHARGE|FEE|FEES|ANNUAL FEE)\b", upper):
            lt = "fee"
        elif re.search(r"\b(FINANCE CHARGE|INTEREST)\b", upper):
            lt = "interest_charge"
        elif re.search(r"\b(EPP|IPP|INSTALMENT)\b", upper):
            lt = "instalment"
        else:
            lt = "purchase"
        fx = _FOREIGN.search(desc)  # e.g. "AMAZON US USD 10.00": settled MYR is the row amount (FR-FX)
        st.lines.append(
            ExtractedLine(
                page=page.number,
                bbox=_bbox(row),
                raw_text=raw,
                txn_date=parse_date(row[0].text, DATE_FMTS),
                description=desc,
                amount=money(body[-1].text),
                direction="credit" if credit else "debit",
                line_type=lt,
                original_currency=fx.group(1) if fx else None,
                original_amount=money(fx.group(2)) if fx else None,
            )
        )
