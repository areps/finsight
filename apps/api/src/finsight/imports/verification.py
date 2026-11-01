"""Owner validation of extracted statements (Phase 2 G2 condition 2).

The owner checks each row (and the header) against the source page shown beside it, and corrects what is wrong in
the review screen — no JSON editing. A statement is *owner-verified* once every row and the header are checked.
Extraction accuracy is then measured against what the owner confirmed, which is independent of the parser:
- a row is correct when the owner marked it as matching and none of its fields differ from what was extracted;
- a row the owner edited (or marked wrong) counts as wrong, field by field;
- a row the owner had to add is a missed row; an extracted row the owner removed is a spurious row.
Nothing here touches the ledger: checks are about reading the document, not about posting it."""

from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.core.errors import Conflict, Unprocessable
from finsight.imports.models import Document, Statement, StatementLine
from finsight.imports.service import HEADER_FIELDS, audit, get_statement, lines_of

ROW_FIELDS = ("txn_date", "posting_date", "description", "amount", "direction", "running_balance", "card")
HEADER_CHECKED = tuple(f for f in HEADER_FIELDS if f != "financial_account_id")


def _now() -> datetime:
    return datetime.now(UTC)


def _check(result: str, fields: list[str] | None, note: str | None, allowed: tuple[str, ...]) -> dict:
    if result not in ("ok", "wrong"):
        raise Unprocessable("check_invalid", "A check is either 'matches the document' or 'wrong'.")
    fields = list(fields or [])
    if any(f not in allowed for f in fields):
        raise Unprocessable("check_invalid", "Unknown field in the check.")
    if result == "wrong" and not fields and not (note and note.strip()):
        raise Unprocessable("check_invalid", "Say which field is wrong, or add a note.")
    return {"result": result, "fields": fields if result == "wrong" else [], "note": note, "at": _now().isoformat()}


def changed_fields(ln: StatementLine) -> list[str]:
    """Fields the owner changed relative to the extraction (empty for rows the owner added)."""
    if ln.extracted is None:
        return []
    out = []
    for f in ROW_FIELDS:
        was, now = ln.extracted.get(f), getattr(ln, f)
        if f in ("amount", "running_balance"):
            was = Decimal(str(was)) if was is not None else None
        elif f in ("txn_date", "posting_date"):
            now = now.isoformat() if now is not None else None
        if was != now:
            out.append(f)
    return out


def check_line(db: Session, ln: StatementLine, result: str | None, fields=None, note=None) -> StatementLine:
    st = get_statement(db, ln.statement_id)
    if ln.state == "removed":
        raise Conflict("line_removed", "This row was removed; there is nothing to check.")
    ln.owner_check = None if result is None else _check(result, fields, note, ROW_FIELDS)
    if result != "ok":
        st.owner_verified_at = None
    audit(db, "statement_line_checked", line_id=ln.id, result=result, fields=fields)
    db.flush()
    return ln


def check_rows(db: Session, st: Statement, page: int | None) -> int:
    """'Every unchecked row on this page matches the document' — after the owner has looked at the page."""
    n = 0
    for ln in lines_of(db, st):
        if ln.owner_check is None and (page is None or ln.page == page):
            ln.owner_check = _check("ok", None, None, ROW_FIELDS)
            n += 1
    audit(db, "statement_rows_checked", statement_id=st.id, page=page, rows=n)
    db.flush()
    return n


def check_header(db: Session, st: Statement, result: str | None, fields=None, note=None) -> Statement:
    st.owner_header_check = None if result is None else _check(result, fields, note, HEADER_CHECKED)
    if result != "ok":
        st.owner_verified_at = None
    audit(db, "statement_header_checked", statement_id=st.id, result=result, fields=fields)
    db.flush()
    return st


def progress(db: Session, st: Statement) -> dict:
    lines = lines_of(db, st)
    unchecked = [ln.line_no for ln in lines if ln.owner_check is None]
    return {
        "rows": len(lines),
        "rows_checked": len(lines) - len(unchecked),
        "unchecked_pages": sorted({ln.page for ln in lines if ln.owner_check is None and ln.page is not None}),
        "header_checked": st.owner_header_check is not None,
        "verified_at": st.owner_verified_at.isoformat() if st.owner_verified_at else None,
        "accuracy": statement_accuracy(db, st) if st.owner_verified_at else None,
    }


def verify(db: Session, st: Statement) -> Statement:
    p = progress(db, st)
    if p["rows_checked"] < p["rows"] or not p["header_checked"]:
        raise Conflict(
            "verification_incomplete",
            f"{p['rows'] - p['rows_checked']} rows and "
            f"{'no' if p['header_checked'] else 'the'} header still to check against the document.",
        )
    if st.tier == "T4" and all(ln.extracted is None for ln in lines_of(db, st)):
        raise Conflict("nothing_extracted", "This statement was typed in by hand; there is no extraction to verify.")
    st.owner_verified_at = _now()
    audit(db, "statement_owner_verified", statement_id=st.id)
    db.flush()
    return st


def statement_accuracy(db: Session, st: Statement) -> dict:
    lines = lines_of(db, st, include_removed=True)
    extracted = [ln for ln in lines if ln.extracted is not None]
    kept = [ln for ln in extracted if ln.state != "removed"]
    missed = sum(1 for ln in lines if ln.extracted is None and ln.state != "removed")
    spurious = sum(1 for ln in extracted if ln.state == "removed")
    wrong_rows, fields_wrong = 0, 0
    for ln in kept:
        bad = set(changed_fields(ln))
        if ln.owner_check and ln.owner_check.get("result") == "wrong":
            bad |= set(ln.owner_check.get("fields") or []) or {"(row)"}
        wrong_rows += bool(bad)
        fields_wrong += len(bad)
    hdr = st.owner_header_check or {}
    header_wrong = set(hdr.get("fields") or []) if hdr.get("result") == "wrong" else set()
    if st.extracted_header:
        for f in HEADER_CHECKED:
            if _norm(st.extracted_header.get(f)) != _norm(getattr(st, f)):
                header_wrong.add(f)
    truth_rows = len(kept) + missed
    correct = len(kept) - wrong_rows
    return {
        "rows_truth": truth_rows,
        "rows_extracted": len(extracted),
        "rows_correct": correct,
        "rows_wrong": wrong_rows,
        "rows_missed": missed,
        "rows_spurious": spurious,
        "fields_checked": len(kept) * len(ROW_FIELDS),
        "fields_wrong": fields_wrong,
        "header_fields_wrong": sorted(header_wrong),
        "header_measured": st.extracted_header is not None,
        "row_accuracy": _pct(correct, truth_rows + spurious),
        "field_accuracy": _pct(len(kept) * len(ROW_FIELDS) - fields_wrong, len(kept) * len(ROW_FIELDS)),
    }


def _norm(v) -> str | None:
    """Comparable form of a header value: dates as ISO text, money as a Decimal (so 100.0 == 100.00)."""
    if v is None:
        return None
    try:
        return str(Decimal(str(v)).quantize(Decimal("0.01")))
    except ArithmeticError:
        return v.isoformat() if hasattr(v, "isoformat") else str(v)


def _pct(a: int, b: int) -> str | None:
    return f"{Decimal(100 * a) / Decimal(b):.1f}" if b else None


def accuracy_report(db: Session) -> list[dict]:
    """Owner-verified extraction accuracy per parser (FR-IMP-08d / 18). Counts only — no descriptions or amounts."""
    from finsight.imports.parsers import PARSERS

    supported = {p.id: p.supported for p in PARSERS}
    agg: dict[str, dict] = defaultdict(lambda: defaultdict(int))
    headers_wrong: dict[str, int] = defaultdict(int)
    for st, doc in db.execute(
        select(Statement, Document)
        .join(Document, Document.id == Statement.document_id)
        .where(Statement.owner_verified_at.is_not(None))
    ):
        key = doc.parser_id or f"tier {st.tier}"
        a = statement_accuracy(db, st)
        g = agg[key]
        g["statements"] += 1
        for k in (
            "rows_truth",
            "rows_correct",
            "rows_wrong",
            "rows_missed",
            "rows_spurious",
            "fields_checked",
            "fields_wrong",
        ):
            g[k] += a[k]
        headers_wrong[key] += len(a["header_fields_wrong"])
    out = []
    for key, g in sorted(agg.items()):
        out.append(
            {
                "parser_id": key,
                "synthetic": key.startswith(("reference.", "csv.generic")),
                "supported_flag": supported.get(key, False),
                **g,
                "header_fields_wrong": headers_wrong[key],
                "row_accuracy": _pct(g["rows_correct"], g["rows_truth"] + g["rows_spurious"]),
                "field_accuracy": _pct(g["fields_checked"] - g["fields_wrong"], g["fields_checked"]),
            }
        )
    return out


def render_report(rows: list[dict]) -> str:
    lines = [
        "Owner-verified extraction accuracy (independent evidence: rows checked by the owner against the document)",
        f"generated {_now().date().isoformat()}; counts only, no descriptions, amounts or account numbers",
        "",
    ]
    if not rows:
        lines.append("NOT RUN — no statement has been verified by the owner yet.")
    for r in rows:
        lines.append(
            f"{r['parser_id']}{' (synthetic layout)' if r['synthetic'] else ''}: {r['statements']} statements, "
            f"{r['rows_truth']} rows; correct {r['rows_correct']}, wrong {r['rows_wrong']}, "
            f"missed {r['rows_missed']}, spurious {r['rows_spurious']}; "
            f"row accuracy {r['row_accuracy']}%, field accuracy {r['field_accuracy']}%, "
            f"header fields wrong {r['header_fields_wrong']}"
        )
    return "\n".join(lines) + "\n"
