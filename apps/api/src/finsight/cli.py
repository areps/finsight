"""Server-side CLI: `finsight set-password | migrate | seed | check` (FR-AUTH-03)."""

import getpass
import os
import subprocess
import sys
from pathlib import Path

import typer

app = typer.Typer(no_args_is_help=True, help="Finsight server commands")
API_DIR = Path(__file__).resolve().parents[2]


def _db():
    from finsight.core.db import session_factory

    return session_factory()()


@app.command("set-password")
def set_password_cmd() -> None:
    """Set or change the Finsight password. All existing sessions are signed out."""
    from finsight.security.service import set_password

    pw = os.environ.get("FINSIGHT_NEW_PASSWORD") or getpass.getpass("New password: ")
    if "FINSIGHT_NEW_PASSWORD" not in os.environ and getpass.getpass("Repeat password: ") != pw:
        typer.echo("Passwords don't match.", err=True)
        raise typer.Exit(1)
    db = _db()
    try:
        version = set_password(db, pw)
        db.commit()
    except ValueError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(1) from e
    finally:
        db.close()
    typer.echo(f"Password updated (version {version}). All sessions have been signed out.")


@app.command()
def migrate() -> None:
    """Apply database migrations (uses FINSIGHT_MIGRATION_DATABASE_URL)."""
    r = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=API_DIR, check=False)  # noqa: S603
    raise typer.Exit(r.returncode)


@app.command()
def seed() -> None:
    """Seed chart of accounts, institutions and defaults (idempotent)."""
    from finsight.settings.service import seed_all

    db = _db()
    try:
        n = seed_all(db)
        db.commit()
    finally:
        db.close()
    typer.echo(f"Seed complete ({n} new rows).")


@app.command()
def check() -> None:
    """Read-only audit of ledger invariants on the live database."""
    from finsight.reports.integrity import run_checks

    db = _db()
    try:
        problems = run_checks(db)
    finally:
        db.close()
    if problems:
        for p in problems:
            typer.echo(f"FAIL  {p}")
        raise typer.Exit(1)
    typer.echo("All ledger invariants hold.")


@app.command()
def worker(
    once: bool = typer.Option(False, help="Process queued jobs, then exit."),
    uat: bool = typer.Option(False, hidden=True, help="Marker so the UAT script can find its own worker."),
) -> None:
    """Run the document-extraction worker (one job at a time)."""
    import logging
    import signal

    from finsight.imports.jobs import worker_loop

    def _stop(*_):  # SIGTERM (compose / scripts) and SIGINT stop between jobs' polls, cleanly
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)  # background jobs start with SIGINT ignored
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        worker_loop(once=once, idle_s=0.5 if uat else 2.0)
    except KeyboardInterrupt:  # graceful stop (lets coverage write its data)
        pass


@app.command("eval-extraction")
def eval_extraction(
    directory: Path = typer.Argument(..., help="Folder of documents with <name>.truth.json ground truth"),
    out: Path | None = typer.Option(None, help="Write the report here as well"),
) -> None:
    """Measure extraction accuracy per tier against ground truth (FR-IMP-08d/18). No database, no network."""
    from finsight.imports.evaluation import evaluate_dir, render

    text = render(evaluate_dir(directory))
    typer.echo(text)
    if out:
        out.write_text(text)


@app.command("accuracy-report")
def accuracy_report(
    out: Path | None = typer.Option(None, help="Write the report here as well (counts only)"),
) -> None:
    """Owner-verified extraction accuracy per parser, from statements the owner checked in the review screen."""
    from finsight.imports.verification import accuracy_report as report
    from finsight.imports.verification import render_report

    db = _db()
    try:
        text = render_report(report(db))
    finally:
        db.close()
    typer.echo(text)
    if out:
        out.write_text(text)


samples_app = typer.Typer(help="Real statement samples in data/samples/ (local, git-ignored; never sent anywhere)")
app.add_typer(samples_app, name="samples")


@samples_app.command("inspect")
def samples_inspect(
    file: Path | None = typer.Argument(None, help="One sample; default: all"),
    raw: bool = typer.Option(False, "--raw", help="Do not redact (stays on this machine)"),
) -> None:
    """Show each sample's structure for parser authoring (redacted by default)."""
    from finsight.imports import samples

    samples.guard_private()
    for p in [file] if file else samples.documents():
        text = samples.inspect(Path(p).resolve(), redacted=not raw)
        out = Path(p).resolve().with_suffix(".inspect.txt")
        out.write_text(text + "\n")
        typer.echo(text if file else f"wrote {out.relative_to(samples.ROOT)}")


@samples_app.command("truth")
def samples_truth(file: Path = typer.Argument(..., help="Sample to draft ground truth for")) -> None:
    """Draft <name>.truth.json (verified=false) for the owner to check row by row."""
    from finsight.imports import samples

    samples.guard_private()
    typer.echo(f"wrote {samples.truth_draft(Path(file).resolve()).name} — check every row, then set verified: true")


@samples_app.command("check")
def samples_check(out: Path | None = typer.Option(None, help="Also write the (counts-only) report here")) -> None:
    """Validate real samples: tier, parser, every check, accuracy vs owner-verified truth. Never calls AI."""
    from finsight.imports import samples

    text = samples.render(samples.check())
    typer.echo(text)
    if out:
        out.write_text(text + "\n")


if __name__ == "__main__":
    app()
