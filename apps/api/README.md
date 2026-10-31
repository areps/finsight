# Finsight API

FastAPI + PostgreSQL. All money logic lives here; the web app only displays.

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
docker compose up -d db                       # from repo root (Colima)
export FINSIGHT_MIGRATION_DATABASE_URL=postgresql+psycopg://finsight_owner:finsight_owner_dev@127.0.0.1:5433/finsight
export FINSIGHT_DATABASE_URL=postgresql+psycopg://finsight_app:finsight_app_dev@127.0.0.1:5433/finsight
export FINSIGHT_SESSION_SECRET=$(python3 -c "import secrets;print(secrets.token_hex(32))")
export FINSIGHT_COOKIE_SECURE=false           # localhost only
.venv/bin/finsight migrate && .venv/bin/finsight seed && .venv/bin/finsight set-password
.venv/bin/uvicorn finsight.main:app --reload --port 8000
.venv/bin/pytest                              # needs the db container
```

Modules: `ledger` (only writer of journals) · `accounts` · `transactions` · `funds` · `income` · `loans` ·
`cards` · `commitments` (never writes the ledger) · `reports` · `settings` · `security`.
