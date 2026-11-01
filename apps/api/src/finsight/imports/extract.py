"""Deterministic extraction, tiers T0–T2 (no database, no network). Used by the worker and the accuracy harness.

CSV → T0 · PDF with a text layer → T1 · scanned PDF / PNG / JPEG → T2 (local OCR, then the same parsers).
The outcome says what happens next; validation (not the parser's confidence) decides pass/fail."""

import csv
import io
from collections.abc import Callable
from dataclasses import dataclass, field

from finsight.imports import ocr, pdf
from finsight.imports.parsers import claim
from finsight.imports.parsers.base import Detection, ParseError, StatementParser
from finsight.imports.schema import ExtractedStatement, ParsedDoc


@dataclass
class Extraction:
    tier: str
    outcome: str  # claimed | drift | ambiguous | unknown
    parser: StatementParser | None = None
    detection: Detection | None = None
    statement: ExtractedStatement | None = None
    payslip: object | None = None  # ExtractedPayslip when a payslip parser claimed the document
    ocr_language: str | None = None
    error: str | None = None
    notes: list[str] = field(default_factory=list)


def read_csv(data: bytes) -> list[list[str]]:
    try:
        txt = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        txt = data.decode("latin-1")
    try:
        dialect = csv.Sniffer().sniff(txt[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    return [row for row in csv.reader(io.StringIO(txt), dialect)]


def parsed_doc(mime: str, data: bytes, cancelled: Callable[[], bool] = lambda: False) -> tuple[ParsedDoc, str]:
    """`data` is the decrypted working copy for PDFs. → (document content, tier)."""
    if mime == "text/csv":
        return ParsedDoc("csv", rows=read_csv(data)), "T0"
    if mime == "application/pdf":
        pages = pdf.text_pages(data)
        if pdf.has_text_layer(pages):
            return ParsedDoc("pdf_text", pages=pages), "T1"
        return ParsedDoc("ocr", pages=ocr.ocr_pdf(data, cancelled), ocr_language=ocr.languages()), "T2"
    return ParsedDoc("ocr", pages=ocr.ocr_image(data, cancelled), ocr_language=ocr.languages()), "T2"


def extract(mime: str, data: bytes, cancelled: Callable[[], bool] = lambda: False) -> Extraction:
    doc, tier = parsed_doc(mime, data, cancelled)
    parser, det, outcome = claim(doc)
    res = Extraction(tier=tier, outcome=outcome, parser=parser, detection=det, ocr_language=doc.ocr_language)
    if parser is None:
        return res
    try:
        out = parser.parse(doc)
        if parser.statement_type == "payslip":
            res.payslip = out
        else:
            res.statement = out
    except (ParseError, ValueError) as e:  # ValueError: schema rejected a parsed value
        res.outcome, res.error = "drift", f"{type(e).__name__}: {e}"[:500]
    return res
