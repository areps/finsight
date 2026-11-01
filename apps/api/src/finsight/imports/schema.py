"""Common extraction schema. Every tier (CSV profile, PDF parser, OCR + parser, Claude) produces an
`ExtractedStatement`; the same validation then decides pass/fail (FR-IMP-04a/04c). Unknown → None (FR-IMP-06)."""

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


# ------------------------------------------------------------------ what a parser sees
@dataclass
class Word:
    text: str
    x0: float
    top: float
    x1: float
    bottom: float


@dataclass
class Page:
    number: int  # 1-based
    width: float
    height: float
    words: list[Word] = field(default_factory=list)

    def lines(self, tolerance: float = 3.0) -> list[list[Word]]:
        """Words grouped into visual lines, left to right. A word joins a line when it overlaps the line's vertical
        band (so small glyphs like '-' or ',' that OCR boxes lower still stay on their line)."""
        rows: list[tuple[float, float, list[Word]]] = []
        for w in sorted(self.words, key=lambda w: ((w.top + w.bottom) / 2, w.x0)):
            mid = (w.top + w.bottom) / 2
            if rows and (rows[-1][0] - tolerance / 2 <= mid <= rows[-1][1] + tolerance / 2):
                top, bottom, ws = rows[-1]
                rows[-1] = (min(top, w.top), max(bottom, w.bottom), ws + [w])
            else:
                rows.append((w.top, w.bottom, [w]))
        return [sorted(ws, key=lambda w: w.x0) for _, _, ws in rows]

    def text(self) -> str:
        return "\n".join(" ".join(w.text for w in r) for r in self.lines())


@dataclass
class ParsedDoc:
    """Document content handed to `detect()`/`parse()`. `pages` for PDF/image, `rows` for CSV."""

    source: Literal["pdf_text", "ocr", "csv"]
    pages: list[Page] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    ocr_language: str | None = None

    def full_text(self) -> str:
        if self.source == "csv":
            return "\n".join(",".join(r) for r in self.rows[:5])
        return "\n".join(p.text() for p in self.pages)


# ------------------------------------------------------------------ what a parser produces
class Profile(BaseModel):
    """Which figures this issuer prints (FR-IMP-08f). Checks only run for printed fields."""

    model_config = ConfigDict(extra="forbid")
    opening_closing: bool = False
    running_balance: bool = False
    debit_credit_totals: bool = False
    row_count: bool = False
    page_numbers: bool = False
    components: list[str] = Field(default_factory=list)  # line types with a printed subtotal
    per_card_totals: bool = False  # multi-card statement printing each card's own charges


class ExtractedLine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page: int | None = None
    bbox: list[float] | None = None  # x0, top, x1, bottom in PDF points
    raw_text: str | None = None
    txn_date: date
    posting_date: date | None = None
    description: str = Field(min_length=1)
    amount: Decimal = Field(gt=0)
    direction: Literal["debit", "credit"]
    running_balance: Decimal | None = None
    line_type: str = "other"
    original_currency: str | None = None
    original_amount: Decimal | None = None
    # Which card on a multi-card statement (e.g. Alliance Platinum + Virtual): name + last 4 digits only.
    card: str | None = Field(None, max_length=40)

    @field_validator("card")
    @classmethod
    def _card_masked(cls, v):
        if v is not None and re.search(r"\d{5,}", v.replace(" ", "")):
            raise ValueError("card label holds the last 4 digits only")
        return v

    @field_validator("amount", "running_balance", "original_amount")
    @classmethod
    def _cents(cls, v):
        if v is None:
            return v
        q = v.quantize(Decimal("0.01"))
        if q != v:
            raise ValueError("money has at most 2 decimal places")
        return q


class Printed(BaseModel):
    """Statement-level figures exactly as printed. Missing → None."""

    model_config = ConfigDict(extra="forbid")
    debit_total: Decimal | None = None
    credit_total: Decimal | None = None
    row_count: int | None = None
    pages_total: int | None = None
    page_numbers_seen: list[int] = Field(default_factory=list)
    components: dict[str, Decimal] = Field(default_factory=dict)
    minimum_payment: Decimal | None = None
    credit_limit: Decimal | None = None
    card_debit_totals: dict[str, Decimal] = Field(default_factory=dict)  # per card label → printed charges


class ExtractedStatement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    statement_type: Literal["bank", "card", "ewallet"]
    institution_code: str | None = None
    account_masked: str | None = None  # last 4 digits only
    period_start: date | None = None
    period_end: date | None = None
    issue_date: date | None = None
    due_date: date | None = None
    opening_balance: Decimal | None = None
    closing_balance: Decimal | None = None
    currency: str = "MYR"
    printed: Printed = Field(default_factory=Printed)
    lines: list[ExtractedLine] = Field(default_factory=list)
    transaction_pages: list[int] = Field(default_factory=list)  # pages holding the transaction table
    pages_parsed: list[int] = Field(default_factory=list)
    orphan_lines: list[str] = Field(default_factory=list)  # text that looks like a transaction but wasn't parsed

    @field_validator("account_masked")
    @classmethod
    def _last4(cls, v):
        if v is None:
            return v
        digits = "".join(c for c in v if c.isdigit())
        return digits[-4:] or None
