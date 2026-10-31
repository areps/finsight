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

## Quality
- `make test` — backend tests on real PostgreSQL (scenarios S1–S8, security, guards) + web type check
- `scripts/uat.sh` — automated UAT in a real browser on an isolated stack (Playwright; HTML report in `docs/qa/uat-report/`)
- `make check` — read-only audit of ledger invariants on your database

## Docs
Requirements `docs/SRS.md` · process `docs/SDLC.md` · design `docs/design/phase-1/` · accounting `docs/accounting-model.md` ·
Malaysian rules `docs/domain/malaysia-personal-finance.md` · test report `docs/qa/phase-1-test-report.md`
