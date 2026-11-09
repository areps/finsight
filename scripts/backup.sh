#!/usr/bin/env bash
# Back up Finsight: the database (pg_dump, custom format) + the retained documents (uploads), then PROVE the backup
# by restoring it into the disposable database finsight_restorecheck and comparing every table's row count and the
# ledger audit. Files go to data/backups/ (git-ignored, owner-only, 0600). Never touches your live data.
# Usage: make backup                      (COMPOSE_PROJECT_NAME / FINSIGHT_DB_NAME override for tests)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
if [ -f .env ]; then  # .env fills in only what isn't already set (explicit settings win)
  while IFS= read -r line; do k="${line%%=*}"; [ -z "${!k+x}" ] && export "$line"; done < <(grep -E '^[A-Z_][A-Z0-9_]*=' .env)
fi
DB="${FINSIGHT_DB_NAME:-finsight}"; CHECK_DB="finsight_restorecheck"
DC=(docker compose)
mkdir -p data/backups && chmod 700 data/backups
STAMP="$(date +%Y%m%d-%H%M%S)"; BASE="data/backups/$DB-$STAMP"
colima status >/dev/null 2>&1 || colima start
"${DC[@]}" up -d db >/dev/null
until "${DC[@]}" exec -T db pg_isready -U finsight_owner -d "$DB" </dev/null >/dev/null 2>&1; do sleep 1; done
psql_() { "${DC[@]}" exec -T db psql -U finsight_owner -v ON_ERROR_STOP=1 -At "$@" </dev/null; }

# 1. database
"${DC[@]}" exec -T db pg_dump -U finsight_owner -d "$DB" -Fc </dev/null > "$BASE.dump"
chmod 600 "$BASE.dump"
# 2. retained documents (the uploads volume); empty archive if there are none yet
VOL="$("${DC[@]}" config --format json | python3 -c 'import json,sys; c=json.load(sys.stdin); print(c["name"]+"_uploads")')"
if docker volume inspect "$VOL" >/dev/null 2>&1; then
  docker run --rm -v "$VOL":/u:ro --entrypoint tar postgres:16-alpine -C /u -cf - . > "$BASE.uploads.tar"
else
  tar -cf "$BASE.uploads.tar" -T /dev/null
fi
chmod 600 "$BASE.uploads.tar"
( shasum -a 256 "$BASE.dump" "$BASE.uploads.tar" ) > "$BASE.sha256"; chmod 600 "$BASE.sha256"
echo "Backup: $BASE.dump ($(wc -c < "$BASE.dump" | tr -d ' ') bytes), $BASE.uploads.tar ($(tar -tf "$BASE.uploads.tar" | grep -vc '/$') files)"

# 3. prove it: restore into a disposable database and compare
counts() {  # every table's exact row count
  psql_ -d "$1" -c "select string_agg(t || '=' || n, ' ' order by t) from (
    select table_name t, (xpath('/row/c/text()', query_to_xml('select count(*) c from public.'||quote_ident(table_name), false, true, '')))[1]::text::int n
    from information_schema.tables where table_schema='public' and table_type='BASE TABLE') x"
}
psql_ -d "$DB" -c "select 1" >/dev/null
psql_ -d postgres -c "DROP DATABASE IF EXISTS $CHECK_DB WITH (FORCE)" >/dev/null
psql_ -d postgres -c "CREATE DATABASE $CHECK_DB" >/dev/null
"${DC[@]}" exec -T db pg_restore -U finsight_owner -d "$CHECK_DB" --no-owner --exit-on-error < "$BASE.dump"
LIVE="$(counts "$DB")"; RESTORED="$(counts "$CHECK_DB")"
ARC=0; AUDIT="$(cd apps/api && FINSIGHT_DATABASE_URL="postgresql+psycopg://finsight_owner:${FINSIGHT_DB_OWNER_PASSWORD:-finsight_owner_dev}@127.0.0.1:${FINSIGHT_DB_PORT:-5433}/$CHECK_DB" \
  FINSIGHT_SESSION_SECRET="restore-check-$(python3 -c 'print("x"*40)')" PYTHONPATH="$ROOT/apps/api/src" .venv/bin/finsight check 2>&1 | tail -3)" || ARC=$?
psql_ -d postgres -c "DROP DATABASE IF EXISTS $CHECK_DB WITH (FORCE)" >/dev/null
echo "Ledger audit of the restored copy: $AUDIT"
if [ "$LIVE" = "$RESTORED" ] && [ "$ARC" = 0 ]; then
  echo "restore check: OK — $(echo "$LIVE" | wc -w | tr -d ' ') tables, identical row counts ($(echo "$LIVE" | tr ' ' '\n' | grep -E '^(journal|posting|financial_account|document)=' | tr '\n' ' '))"
else
  echo "restore check: FAILED — the backup files are kept, but do not rely on them"; diff <(echo "$LIVE" | tr ' ' '\n') <(echo "$RESTORED" | tr ' ' '\n') || true; exit 1
fi
