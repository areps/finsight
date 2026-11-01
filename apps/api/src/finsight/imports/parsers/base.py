"""Parser plugin interface (FR-IMP-04a). A parser is plain deterministic code: `detect()` says whether a
document is its layout, `parse()` turns it into the common schema. Adding a bank = adding one plugin file,
its profile and golden fixtures. A layout is "supported" only when its golden tests pass (FR-IMP-21)."""

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Protocol

from finsight.imports.schema import ExtractedStatement, ParsedDoc, Profile


@dataclass
class Detection:
    score: float  # 0..1; ≥ CLAIM_THRESHOLD claims the document
    signature: str  # hash of the structural markers found (layout drift detection)
    markers: list[str] = field(default_factory=list)


CLAIM_THRESHOLD = 0.6


class StatementParser(Protocol):
    id: str
    version: str
    institution_code: str | None
    statement_type: str
    profile: Profile
    known_signatures: set[str]  # layouts covered by golden tests; anything else claimed = drift
    supported: bool  # True only for real issuer layouts with passing golden tests; synthetic = False

    def detect(self, doc: ParsedDoc) -> Detection | None: ...

    def parse(self, doc: ParsedDoc) -> ExtractedStatement: ...


class ParseError(Exception):
    """The parser claimed the document but could not read it. Treated as layout drift, never retried."""


def signature(markers: list[str]) -> str:
    return hashlib.sha256("|".join(markers).encode()).hexdigest()[:16]


# ------------------------------------------------------------------ helpers shared by parsers
_AMOUNT = re.compile(r"^-?(RM)?\d{1,3}(,\d{3})*(\.\d{2})$|^-?(RM)?\d+\.\d{2}$")


def is_amount(s: str) -> bool:
    return bool(_AMOUNT.match(s.replace(" ", "")))


def money(s: str, strict: bool = True) -> Decimal:
    """'1,234.50' → 1234.50; '(12.00)', '12.00-' and '-12.00' are negative. Never a float.
    strict (PDF/OCR text): exactly 2 decimals, so a misread never passes as money. CSV exports often drop
    trailing zeros ('113.5', '20'), so CSV uses strict=False: 0–2 decimals."""
    t = s.strip().replace(",", "").replace("RM", "").replace(" ", "")
    neg = False
    if t.startswith("(") and t.endswith(")"):
        neg, t = True, t[1:-1]
    if t.endswith("-"):
        neg, t = True, t[:-1]
    if t.startswith("-"):
        neg, t = True, t[1:]
    try:
        v = Decimal(t)
    except InvalidOperation as e:
        raise ParseError(f"not an amount: {s!r}") from e
    exp = v.as_tuple().exponent
    if (strict and exp != -2) or (not strict and not -2 <= exp <= 0):
        raise ParseError(f"amount must have {'exactly' if strict else 'at most'} 2 decimals: {s!r}")
    v = v.quantize(Decimal("0.01"))
    return -v if neg else v


def parse_date(s: str, fmts: tuple[str, ...]) -> date | None:
    for f in fmts:
        try:
            return datetime.strptime(s.strip(), f).date()  # noqa: DTZ007 - calendar dates, no time zone
        except ValueError:
            continue
    return None
