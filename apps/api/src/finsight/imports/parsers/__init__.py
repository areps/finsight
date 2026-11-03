"""Parser registry. Order doesn't matter: the highest detection score claims the document; a tie is ambiguous."""

from finsight.imports.parsers.base import CLAIM_THRESHOLD, Detection, StatementParser
from finsight.imports.parsers.csv_profiles import GENERIC
from finsight.imports.parsers.maybank import MaybankCardParser, MaybankSavingsParser
from finsight.imports.parsers.reference import ReferenceBankParser, ReferenceCardParser
from finsight.imports.parsers.uob_alliance import AllianceCardParser, UobCardParser
from finsight.imports.schema import ParsedDoc


def _payslip_parsers() -> list:
    from finsight.imports.payslips import MtdYtdPayslipParser, ReferencePayslipParser

    return [MtdYtdPayslipParser(), ReferencePayslipParser()]


PARSERS: list[StatementParser] = [
    MaybankSavingsParser(),
    MaybankCardParser(),
    UobCardParser(),
    AllianceCardParser(),
    ReferenceBankParser(),
    ReferenceCardParser(),
    *GENERIC,
    *_payslip_parsers(),
]


def by_id(parser_id: str) -> StatementParser | None:
    return next((p for p in PARSERS if p.id == parser_id), None)


def claim(doc: ParsedDoc) -> tuple[StatementParser | None, Detection | None, str]:
    """→ (parser, detection, outcome).

    outcome: 'claimed' (known layout) · 'drift' (a parser recognises its issuer but the layout differs from every
    layout its golden tests cover, FR-IMP-04f) · 'ambiguous' (two parsers claim equally) · 'unknown' (nobody).
    """
    seen = [(p, d) for p in PARSERS if (d := p.detect(doc)) is not None and d.score > 0]
    if not seen:
        return None, None, "unknown"
    seen.sort(key=lambda pd: pd[1].score, reverse=True)
    (top, det) = seen[0]
    if len(seen) > 1 and seen[1][1].score == det.score:
        return None, None, "ambiguous"
    if det.score < CLAIM_THRESHOLD or det.signature not in top.known_signatures:
        return top, det, "drift"
    return top, det, "claimed"
