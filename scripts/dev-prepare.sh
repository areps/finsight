#!/usr/bin/env bash
# Prepare the owner's development database for hands-on use — never resets or overwrites data.
#   1. shows which database will be touched and refuses test/UAT databases
#   2. backs it up (pg_dump) to data/backups/ (git-ignored, owner-only)
#   3. applies migrations (additive) and the idempotent seed
#   4. runs the read-only ledger audit
# Usage: make dev-prepare        (asks before changing anything)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
[ -f .env ] || { echo "No .env — copy .env.example and fill it in first."; exit 1; }
set -a; . ./.env; set +a
export PYTHONPATH="$ROOT/apps/api/src"
URL="${FINSIGHT_MIGRATION_DATABASE_URL:-$FINSIGHT_DATABASE_URL}"
DB="${URL##*/}"; HOSTPORT="$(echo "$URL" | sed -E 's#.*@([^/]+)/.*#\1#')"
echo "Target database: $DB at $HOSTPORT  (from .env)"
case "$DB" in *test*|*uat*|*migcheck*) echo "Refusing: '$DB' is a test/UAT database, not your dev data."; exit 1 ;; esac

colima status >/dev/null 2>&1 || colima start
docker compose up -d db >/dev/null
until docker compose exec -T db pg_isready -U finsight_owner -d "$DB" </dev/null >/dev/null 2>&1; do sleep 1; done

API="$ROOT/apps/api"
REV=$(cd "$API" && .venv/bin/alembic current </dev/null 2>/dev/null | tail -1 || true)
echo "Current schema revision: ${REV:-none}"
docker compose exec -T db psql -U finsight_owner -d "$DB" -Atc \
  "select 'accounts: '||count(*) from financial_account union all select 'journals: '||count(*) from journal" \
  </dev/null 2>/dev/null || echo "(no data tables yet)"
read -r -p "Back up '$DB', then migrate and seed it? Nothing is deleted. [y/N] " ok
[ "$ok" = "y" ] || { echo "Nothing changed."; exit 0; }

mkdir -p data/backups && chmod 700 data/backups
BK="data/backups/$DB-$(date +%Y%m%d-%H%M%S).sql"
docker compose exec -T db pg_dump -U finsight_owner -d "$DB" </dev/null > "$BK"
chmod 600 "$BK"
echo "Backup: $BK ($(wc -c < "$BK" | tr -d ' ') bytes)  — restore with: docker compose exec -T db psql -U finsight_owner -d $DB < $BK"

(cd "$API" && .venv/bin/alembic upgrade head && .venv/bin/finsight seed && .venv/bin/finsight check)
echo "Schema now: $(cd "$API" && .venv/bin/alembic current 2>/dev/null | tail -1)"
HAS_PW=$(docker compose exec -T db psql -U finsight_owner -d "$DB" -Atc "select count(*) from auth_credential" </dev/null)
if [ "$HAS_PW" = "0" ]; then
  echo "Next: set your password with  make password  , then start with  make api  +  make worker  +  make web  (or make up)."
else
  echo "Next: make api  +  make worker  +  make web  (or make up)."
fi
