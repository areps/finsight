"""Extraction accuracy harness (FR-IMP-08d/18, FR-IMP-22). Measured separately from reconciliation: a statement
can reconcile and still be read wrongly. Per field (date, amount, direction, description) and per tier.

Ground truth: `<name>.truth.json` next to each document:
  {"password": "...optional...", "lines": [{"txn_date": "2026-10-02", "description": "...", "amount": "25.50",
   "direction": "debit"}, ...]}
Runs locally on committed synthetic fixtures, or on a git-ignored folder of the owner's real documents.
It never calls AI (T3 accuracy is measured only on demand, with consent)."""

import json
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from difflib import SequenceMatcher
from pathlib import Path

from finsight.imports import extract, files, pdf
from finsight.imports import validation as v
from finsight.imports.proposals import normalise

FIELDS = ("txn_date", "amount", "direction", "description")
DOC_EXT = {".pdf", ".csv", ".png", ".jpg", ".jpeg"}


@dataclass
class DocResult:
    name: str
    tier: str
    outcome: str
    parser: str | None
    readiness: str | None
    truth_rows: int
    read_rows: int
    correct: dict[str, int] = field(default_factory=dict)
    error: str | None = None


def _key(r: dict) -> tuple:
    return (str(r["txn_date"]), str(Decimal(str(r["amount"]))))


def evaluate_file(path: Path) -> DocResult:
    truth = json.loads(path.with_name(path.stem + ".truth.json").read_text())
    data = path.read_bytes()
    mime = files.sniff(data)
    if mime == "application/pdf":
        data, _ = pdf.decrypt(data, truth.get("password"))
    try:
        res = extract.extract(mime, data)
    except Exception as e:  # report, don't abort the run
        return DocResult(path.name, "?", "error", None, None, len(truth["lines"]), 0, error=f"{type(e).__name__}: {e}")
    got = [ln.model_dump(mode="json") for ln in (res.statement.lines if res.statement else [])]
    want = truth["lines"]
    readiness = None
    if res.statement is not None and res.parser is not None:
        readiness = v.readiness(v.validate(res.statement, res.parser.profile))
    r = DocResult(
        path.name,
        res.tier,
        res.outcome,
        res.parser.id if res.parser else None,
        readiness,
        len(want),
        len(got),
        {f: 0 for f in FIELDS},
        res.error,
    )
    # align rows on (date, amount) so one missed row doesn't shift every later comparison
    sm = SequenceMatcher(a=[_key(w) for w in want], b=[_key(g) for g in got], autojunk=False)
    for blk in sm.get_matching_blocks():
        for i in range(blk.size):
            w, g = want[blk.a + i], got[blk.b + i]
            r.correct["txn_date"] += str(w["txn_date"]) == str(g["txn_date"])
            r.correct["amount"] += Decimal(str(w["amount"])) == Decimal(str(g["amount"]))
            r.correct["direction"] += w["direction"] == g["direction"]
            r.correct["description"] += normalise(w["description"]) == normalise(g["description"])
    return r


def evaluate_dir(directory: Path) -> list[DocResult]:
    out = []
    for p in sorted(directory.rglob("*")):
        if p.suffix.lower() in DOC_EXT and p.with_name(p.stem + ".truth.json").exists():
            r = evaluate_file(p)
            r.name = str(p.relative_to(directory))
            out.append(r)
    return out


def render(results: list[DocResult]) -> str:
    lines = ["Finsight extraction accuracy (no AI calls; ground truth = *.truth.json)", ""]
    lines.append(f"{'document':44} {'tier':4} {'outcome':9} {'ready':10} rows(t/r)  date   amount dir    desc")
    by_tier: dict[str, list[DocResult]] = defaultdict(list)
    for r in results:
        by_tier[r.tier].append(r)
        pct = lambda f, r=r: f"{100 * r.correct.get(f, 0) / r.truth_rows:5.1f}%" if r.truth_rows else "  n/a"  # noqa: E731
        lines.append(
            f"{r.name[:44]:44} {r.tier:4} {r.outcome:9} {str(r.readiness):10} {r.truth_rows:>3}/{r.read_rows:<3}    "
            f"{pct('txn_date')} {pct('amount')} {pct('direction')} {pct('description')}"
            + (f"   ERROR {r.error}" if r.error else "")
        )
    lines += ["", "Per tier (field accuracy over all ground-truth rows):"]
    for tier, rs in sorted(by_tier.items()):
        n = sum(r.truth_rows for r in rs)
        acc = {f: (100 * sum(r.correct.get(f, 0) for r in rs) / n if n else 0.0) for f in FIELDS}
        ready = sum(r.readiness == "ready" for r in rs)
        lines.append(
            f"  {tier}: {len(rs)} document(s), {n} rows — date {acc['txn_date']:.1f}%, amount {acc['amount']:.1f}%, "
            f"direction {acc['direction']:.1f}%, description {acc['description']:.1f}%; "
            f"{ready}/{len(rs)} reconciled ready; runtime AI calls: 0"
        )
    bank = [r for r in results if r.parser and not r.parser.startswith(("reference.", "csv.generic"))]
    lines.append("")
    lines.append(
        f"Bank-specific parsers exercised on SYNTHETIC replicas of real layouts: {len(bank)} document(s). "
        "This is not real-bank accuracy (see real-samples.txt for the owner's documents)."
        if bank
        else "Bank-specific parsers exercised: none (synthetic reference layouts and generic CSV only)."
    )
    return "\n".join(lines)
