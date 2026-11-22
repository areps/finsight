# Finsight

Personal financial health & intelligence for Malaysia — single user, password-gated, runs on your own machine.

## Quick start (macOS, Docker via Colima)

```bash
cp .env.example .env                 # then set FINSIGHT_SESSION_SECRET (64 hex chars)
make migrate                         # start Postgres, create tables, seed chart of accounts
make password                        # set your Finsight password (server-side; signs out all devices)
make up                              # web + api + db in Docker → http://localhost:3000
```

Local development without Docker for the app: `make api` and `make web` in two terminals.

## Amp orbs

Amp runs `.agents/setup` when preparing a fresh or stale project snapshot. It installs Python 3.14,
Node 22 (matching the web Dockerfile), the `packageManager`-pinned pnpm, backend development/audit
tools, frozen-lockfile frontend dependencies, Tesseract with English + Malay, Playwright Chromium,
and Docker Compose/Buildx. The PostgreSQL 16 image is cached without starting the application.
Warm setup reuses installed dependencies; an exact snapshot skips setup entirely.

After activation and each wake, `.agents/resume` starts Docker and the existing Compose database,
applies migrations and seeds missing reference rows without resetting data. If `.env` is absent,
it creates a private, orb-local development configuration with a fresh session secret and AI off.
Existing `.env` files are left untouched. No owner login, AI key or real financial documents are
installed in the snapshot. Set an app password with `make password` only when a preview needs one.

These hooks target Debian/systemd orbs and Ubuntu/systemd custom orbs with passwordless sudo;
setup selects the distribution's Docker package names and installs `uv` if missing. They do not change your Mac's
setup or choose an orb provider. To validate them manually, run `.agents/setup` twice followed by
`.agents/resume`. Use `make verify` for the existing local quality gate; it does not require Colima
on Linux. For a dev preview, use Amp's supervised services rather than background shell processes.

## Quality
- `make test` — backend tests on real PostgreSQL (scenarios S1–S8, security, guards) + web type check
- `scripts/uat.sh` — automated UAT in a real browser on an isolated stack (Playwright; HTML report in `docs/qa/uat-report/`)
- `make check` — read-only audit of ledger invariants on your database

## Docs
Requirements `docs/SRS.md` · process `docs/SDLC.md` · design `docs/design/phase-1/` · accounting `docs/accounting-model.md` ·
Malaysian rules `docs/domain/malaysia-personal-finance.md` · test report `docs/qa/phase-1-test-report.md`
