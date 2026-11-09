#!/usr/bin/env bash
# Restore a Finsight backup made by `make backup` INTO YOUR LIVE DATABASE — replaces everything in it.
# Safety: asks you to type the database name; takes a fresh backup of the current data first; stops the app while
# restoring; restores the documents; runs the ledger audit; starts the app again.
# Usage: make restore FILE=data/backups/finsight-YYYYmmdd-HHMMSS.dump
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
if [ -f .env ]; then  # .env fills in only what isn't already set (explicit settings win)
  while IFS= read -r line; do k="${line%%=*}"; [ -z "${!k+x}" ] && export "$line"; done < <(grep -E '^[A-Z_][A-Z0-9_]*=' .env)
fi
DUMP="${1:?usage: scripts/restore.sh data/backups/<name>.dump}"; TAR="${DUMP%.dump}.uploads.tar"; SUM="${DUMP%.dump}.sha256"
DB="${FINSIGHT_DB_NAME:-finsight}"
[ -f "$DUMP" ] || { echo "No such backup: $DUMP"; exit 1; }
[ -f "$SUM" ] && shasum -a 256 -c "$SUM" >/dev/null || { echo "Checksum missing or wrong for $DUMP — refusing."; exit 1; }
echo "This REPLACES all data in database '$DB' with $DUMP (and its documents)."
read -r -p "Type the database name ($DB) to continue: " ok; [ "$ok" = "$DB" ] || { echo "Nothing changed."; exit 1; }
FINSIGHT_DB_NAME="$DB" scripts/backup.sh   # safety copy of what is there now (verified)
docker compose stop web worker api >/dev/null 2>&1 || true
docker compose exec -T db psql -U finsight_owner -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS $DB WITH (FORCE)" -c "CREATE DATABASE $DB" </dev/null >/dev/null
docker compose exec -T db pg_restore -U finsight_owner -d "$DB" --exit-on-error < "$DUMP"
VOL="$(docker compose config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["name"]+"_uploads")')"
if [ -f "$TAR" ]; then
  docker volume create "$VOL" >/dev/null
  docker run --rm -i -v "$VOL":/u --entrypoint sh postgres:16-alpine -c 'find /u -mindepth 1 -delete && tar -C /u -xf - && chown -R 1000:1000 /u && chmod 700 /u' < "$TAR"
fi
(cd apps/api && FINSIGHT_DATABASE_URL="postgresql+psycopg://finsight_owner:${FINSIGHT_DB_OWNER_PASSWORD:-finsight_owner_dev}@127.0.0.1:${FINSIGHT_DB_PORT:-5433}/$DB" \
  PYTHONPATH="$ROOT/apps/api/src" .venv/bin/finsight check)
docker compose up -d >/dev/null
echo "Restored. Sign in with your password from the backup; if you changed it since, run: make password"
