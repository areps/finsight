"""T0 CSV profiles: column mapping as data (FR-IMP-04a). A profile claims a CSV by its header row.
Generic profiles cover the common shapes; bank-specific CSV profiles are added like any parser when samples arrive."""

from dataclasses import dataclass, field

from finsight.imports.parsers.base import Detection, ParseError, money, parse_date, signature
from finsight.imports.schema import ExtractedLine, ExtractedStatement, ParsedDoc, Profile

DATE_FMTS = ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d %b %Y", "%d/%m/%y")


@dataclass
class CsvProfile:
    id: str
    columns: dict[str, str]  # role -> header name (lower-case): date, description, debit, credit, amount, balance
    version: str = "1"
    institution_code: str | None = None
    statement_type: str = "bank"
    supported: bool = False  # generic shapes: usable, but not a claim of support for any bank
    known_signatures: set[str] = field(default_factory=set)

    def __post_init__(self):
        self.known_signatures = {signature(["CSV:" + "|".join(sorted(self.columns.values()))])}

    @property
    def profile(self) -> Profile:
        return Profile(running_balance="balance" in self.columns)

    def _header(self, doc: ParsedDoc) -> tuple[int, dict[str, int]] | None:
        want = set(self.columns.values())
        for i, row in enumerate(doc.rows[:10]):
            names = [c.strip().lower() for c in row]
            if want <= set(names) and set(names) <= want | {""}:
                return i, {role: names.index(h) for role, h in self.columns.items()}
        return None

    def detect(self, doc: ParsedDoc) -> Detection | None:
        if doc.source != "csv":
            return None
        h = self._header(doc)
        if not h:
            return None
        markers = ["CSV:" + "|".join(sorted(self.columns.values()))]
        return Detection(score=1.0, signature=signature(markers), markers=markers)

    def parse(self, doc: ParsedDoc) -> ExtractedStatement:
        h = self._header(doc)
        if not h:
            raise ParseError("CSV header not found")
        start, idx = h
        st = ExtractedStatement(statement_type=self.statement_type)
        for n, row in enumerate(doc.rows[start + 1 :], start + 2):
            if not any(c.strip() for c in row):
                continue

            def cell(role: str, row=row) -> str:
                return row[idx[role]].strip() if role in idx and idx[role] < len(row) else ""

            d = parse_date(cell("date"), DATE_FMTS)
            if d is None:
                st.orphan_lines.append(f"row {n}: {','.join(row)[:80]}")
                continue
            if "amount" in idx:
                v = money(cell("amount"), strict=False)
                direction, amt = ("credit", v) if v > 0 else ("debit", -v)
            else:
                dr, cr = cell("debit"), cell("credit")
                if bool(dr) == bool(cr):
                    st.orphan_lines.append(f"row {n}: {','.join(row)[:80]}")
                    continue
                direction, amt = ("debit", money(dr, strict=False)) if dr else ("credit", money(cr, strict=False))
            if amt <= 0:
                st.orphan_lines.append(f"row {n}: zero amount")
                continue
            bal = cell("balance")
            st.lines.append(
                ExtractedLine(
                    page=None,
                    raw_text=",".join(row),
                    txn_date=d,
                    description=cell("description") or "(no description)",
                    amount=amt,
                    direction=direction,
                    running_balance=money(bal, strict=False) if bal else None,
                    line_type="other",
                )
            )
        if st.lines:
            st.period_start = min(ln.txn_date for ln in st.lines)
            st.period_end = max(ln.txn_date for ln in st.lines)
            first, last = st.lines[0], st.lines[-1]
            if first.running_balance is not None and last.running_balance is not None:
                # the last printed balance is the closing balance; the opening follows from the first printed
                # balance and its row (used for continuity with the previous statement, not as its own check)
                st.closing_balance = last.running_balance
                delta = first.amount if first.direction == "credit" else -first.amount
                st.opening_balance = (
                    first.running_balance - delta if self.statement_type != "card" else (first.running_balance + delta)
                )
        return st


GENERIC = [
    CsvProfile(
        "csv.generic.dcb.v1",
        {"date": "date", "description": "description", "debit": "debit", "credit": "credit", "balance": "balance"},
    ),
    CsvProfile(
        "csv.generic.dc.v1", {"date": "date", "description": "description", "debit": "debit", "credit": "credit"}
    ),
    CsvProfile(
        "csv.generic.ab.v1", {"date": "date", "description": "description", "amount": "amount", "balance": "balance"}
    ),
    CsvProfile("csv.generic.a.v1", {"date": "date", "description": "description", "amount": "amount"}),
]
