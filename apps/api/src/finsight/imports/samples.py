"""Real statement samples: local, git-ignored validation of bank parsers (docs/qa/real-sample-workflow.md).

Everything here runs on this machine only. Nothing is sent anywhere (no AI calls). Samples live in
`data/samples/` (inside the git-ignored `data/`). The written evidence holds counts and percentages only —
never descriptions, amounts, names or account numbers."""

import json
import re
import subprocess  # noqa: S404 - fixed git arguments only
from dataclasses import dataclass, field
from pathlib import Path

from finsight.imports import extract, files, pdf
from finsight.imports import validation as v
from finsight.imports.parsers import PARSERS
from finsight.imports.proposals import normalise
from finsight.imports.schema import ParsedDoc

REPO = Path(__file__).resolve().parents[5]
ROOT = REPO / "data" / "samples"
DOC_EXT = {".pdf", ".csv", ".png", ".jpg", ".jpeg"}
FIELDS = ("txn_date", "amount", "direction", "description")


class SamplesNotPrivate(Exception):
    pass


def guard_private(root: Path = ROOT) -> None:
    """Refuse to run if any sample could reach git (tracked, staged, or not ignored)."""
    rel = root.relative_to(REPO)
    tracked = subprocess.run(  # noqa: S603 - fixed git arguments, paths we built
        ["git", "-C", str(REPO), "ls-files", "--", str(rel)],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    if tracked:
        raise SamplesNotPrivate(f"git tracks files under {rel}: {tracked.splitlines()[:3]} — remove them from git.")
    probe = str(rel / "probe.pdf")
    ignored = (
        subprocess.run(  # noqa: S603 - fixed git arguments, paths we built
            ["git", "-C", str(REPO), "check-ignore", "-q", probe],  # noqa: S607
            check=False,
        ).returncode
        == 0
    )
    if not ignored:
        raise SamplesNotPrivate(f"{rel} is not git-ignored. Add it to .gitignore before adding statements.")


def documents(root: Path = ROOT) -> list[Path]:
    if not root.exists():
        return []
    return sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in DOC_EXT)


def _passwords(root: Path) -> dict[str, str]:
    f = root / "passwords.local"
    out = {}
    if f.exists():
        for line in f.read_text().splitlines():
            if line.strip() and not line.startswith("#"):
                name, _, pw = line.strip().partition(" ")
                out[name] = pw.strip()
    return out


def _redactions(root: Path) -> list[str]:
    f = root / "redact.local"
    return [x.strip() for x in f.read_text().splitlines() if x.strip()] if f.exists() else []


def load(path: Path, root: Path = ROOT) -> tuple[str, bytes]:
    data = path.read_bytes()
    mime = files.sniff(data)
    if mime == "application/pdf":
        pws = _passwords(root)
        rel = str(path.relative_to(root)) if path.is_relative_to(root) else path.name
        pw = pws.get(rel) or pws.get(path.name)
        data, _ = pdf.decrypt(data, pw)
    return mime, data


def redact(text: str, extra: list[str]) -> str:
    """Mask account/card/reference numbers (digit runs of 5+, keeping amounts like 1,234.50) and owner-listed
    strings (name, address). Dates and amounts stay: they are what a parser is written against."""
    for s in extra:
        text = re.sub(re.escape(s), "[REDACTED]", text, flags=re.IGNORECASE)
    hide = lambda m: re.sub(r"\d", "#", m.group(0))  # noqa: E731
    text = re.sub(r"\b\d{4}(?: \d{4}){2,3}\b", hide, text)  # spaced card numbers 1234 5678 9012 3456
    # any token made only of digits and dashes with 5+ digits (account, card, reference numbers);
    # dates (with /) and amounts (with . or ,) are kept: parsers are written against them
    return re.sub(
        r"(?<!\S)[\d-]*\d[\d-]*(?!\S)",
        lambda m: hide(m) if sum(c.isdigit() for c in m.group(0)) >= 5 else m.group(0),
        text,
    )


def inspect(path: Path, *, redacted: bool = True, root: Path = ROOT) -> str:
    """Structure dump for parser authoring: text-layer or not, pages, which parser claims it, layout markers,
    and each text line with its x-position. Run locally; read the redacted output, not the PDF."""
    mime, data = load(path, root)
    doc, tier = extract.parsed_doc(mime, data)
    extra = _redactions(root) if redacted else []
    out = [f"# {path.relative_to(root)}  ({mime}, tier {tier}, {len(doc.pages) or len(doc.rows)} pages/rows)"]
    for p in PARSERS:
        det = p.detect(doc)
        if det:
            out.append(
                f"#  claimed by {p.id}: score {det.score:.2f}, signature {det.signature}, "
                f"known={det.signature in p.known_signatures}, markers {det.markers}"
            )
    if not any(p.detect(doc) for p in PARSERS):
        out.append("#  no parser claims this layout")
    if doc.source == "csv":
        for r in doc.rows[:60]:
            out.append(redact(" | ".join(r), extra) if redacted else " | ".join(r))
        return "\n".join(out)
    for page in doc.pages:
        out.append(f"\n## page {page.number}  ({page.width:.0f}×{page.height:.0f} pt)")
        for row in page.lines():
            cells = "  ".join(f"[{w.x0:5.0f}-{w.x1:5.0f}] {w.text}" for w in row)
            out.append(redact(cells, extra) if redacted else cells)
    return "\n".join(out)


def truth_draft(path: Path, root: Path | None = None) -> Path:
    """Write <name>.truth.json from the current extraction, marked verified=false. The OWNER checks every row
    against the PDF, corrects it and sets verified=true. Unverified drafts never count as accuracy evidence."""
    mime, data = load(path, root or path.parent)
    res = extract.extract(mime, data)
    lines = (
        []
        if res.statement is None
        else [
            {
                "txn_date": ln.txn_date.isoformat(),
                "description": ln.description,
                "amount": str(ln.amount),
                "direction": ln.direction,
            }
            for ln in res.statement.lines
        ]
    )
    t = path.with_name(path.stem + ".truth.json")
    if t.exists() and json.loads(t.read_text()).get("verified"):
        raise FileExistsError(f"{t.name} is already owner-verified; not overwritten.")
    t.write_text(
        json.dumps(
            {
                "verified": False,
                "parser": res.parser.id if res.parser else None,
                "note": "Check every row against the PDF, fix it, then set verified to true.",
                "lines": lines,
            },
            indent=1,
        )
        + "\n"
    )
    return t


@dataclass
class SampleResult:
    label: str  # anonymised: "<folder> #n"
    tier: str
    outcome: str
    parser: str | None
    supported: bool
    rows: int
    checks: dict[str, str] = field(default_factory=dict)
    readiness: str | None = None
    truth: str = "none"  # none | unverified | verified
    accuracy: dict[str, float] = field(default_factory=dict)
    error: str | None = None


def check(root: Path = ROOT) -> list[SampleResult]:
    guard_private(root)
    out: list[SampleResult] = []
    counters: dict[str, int] = {}
    for path in documents(root):
        folder = path.parent.name if path.parent != root else "(root)"
        counters[folder] = counters.get(folder, 0) + 1
        label = f"{folder} #{counters[folder]}"
        try:
            mime, data = load(path, root)
            res = extract.extract(mime, data)
        except Exception as e:  # report, never abort the run
            out.append(SampleResult(label, "?", "error", None, False, 0, error=type(e).__name__))
            continue
        st = res.statement
        r = SampleResult(
            label,
            res.tier,
            res.outcome,
            res.parser.id if res.parser else None,
            bool(res.parser and res.parser.supported),
            len(st.lines) if st else 0,
            error=res.error,
        )
        if st is not None and res.parser is not None:
            checks = v.validate(st, res.parser.profile)
            r.checks = {c.check: c.status for c in checks}
            r.readiness = v.readiness(checks)
        elif res.payslip is not None:  # payslips: payroll arithmetic checks (FR-INC-10); "rows" = payslip items
            from finsight.imports.payslips import validate_payslip

            checks = validate_payslip(res.payslip)
            r.rows = len(res.payslip.items)
            r.checks = {c.check: c.status for c in checks}
            r.readiness = "failed" if v.readiness(checks) == "failed" else "ready"  # same rule as the app
        t = path.with_name(path.stem + ".truth.json")
        if t.exists():
            truth = json.loads(t.read_text())
            r.truth = "verified" if truth.get("verified") else "unverified"
            if r.truth == "verified" and st is not None:
                r.accuracy = _accuracy(truth["lines"], [ln.model_dump(mode="json") for ln in st.lines])
        out.append(r)
    return out


def _accuracy(want: list[dict], got: list[dict]) -> dict[str, float]:
    from decimal import Decimal
    from difflib import SequenceMatcher

    key = lambda x: (str(x["txn_date"]), str(Decimal(str(x["amount"]))))  # noqa: E731
    sm = SequenceMatcher(a=[key(w) for w in want], b=[key(g) for g in got], autojunk=False)
    ok = {f: 0 for f in FIELDS}
    for blk in sm.get_matching_blocks():
        for i in range(blk.size):
            w, g = want[blk.a + i], got[blk.b + i]
            ok["txn_date"] += str(w["txn_date"]) == str(g["txn_date"])
            ok["amount"] += Decimal(str(w["amount"])) == Decimal(str(g["amount"]))
            ok["direction"] += w["direction"] == g["direction"]
            ok["description"] += normalise(w["description"]) == normalise(g["description"])
    n = len(want) or 1
    acc = {f: round(100 * ok[f] / n, 1) for f in FIELDS}
    acc["rows_read"] = len(got)
    acc["rows_truth"] = len(want)
    return acc


def render(results: list[SampleResult]) -> str:
    lines = ["Finsight REAL bank-statement samples (local, git-ignored; no AI calls; counts only, no contents)", ""]
    if not results:
        lines.append("RESULT: NOT RUN — no samples in data/samples/. Real bank-parser support is NOT claimed.")
        return "\n".join(lines)
    for r in results:
        failing = [k for k, s in r.checks.items() if s == "fail"]
        acc = (
            f"date {r.accuracy['txn_date']}% amount {r.accuracy['amount']}% dir {r.accuracy['direction']}% "
            f"desc {r.accuracy['description']}% ({r.accuracy['rows_read']}/{r.accuracy['rows_truth']} rows)"
            if r.accuracy
            else f"accuracy NOT MEASURED (truth: {r.truth})"
        )
        lines.append(
            f"{r.label:28} tier {r.tier:3} {r.outcome:9} parser {r.parser or '-':24} "
            f"supported={r.supported} rows {r.rows:3} ready={r.readiness} failing={failing or '-'} | {acc}"
            + (f" | ERROR {r.error}" if r.error else "")
        )
    claimed = [
        r
        for r in results
        if r.supported
        and r.truth == "verified"
        and r.readiness == "ready"
        and r.accuracy
        and all(r.accuracy[f] == 100.0 for f in FIELDS)
    ]
    lines += [
        "",
        f"Documents: {len(results)}; owner-verified truth: {sum(r.truth == 'verified' for r in results)}; "
        f"meeting the support bar (supported parser, all checks pass, 100% vs verified truth): {len(claimed)}",
        "Runtime AI calls: 0 (this check never calls AI).",
    ]
    return "\n".join(lines)


__all__ = ["check", "render", "inspect", "truth_draft", "guard_private", "documents", "ParsedDoc"]
