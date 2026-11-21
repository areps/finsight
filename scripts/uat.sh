#!/usr/bin/env bash
# Finsight automated UAT: fresh isolated stack (db finsight_uat, api :8001, web :3001) + Playwright suite.
# Usage: scripts/uat.sh            → report in docs/qa/uat-report/index.html
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
API="$ROOT/apps/api"; WEB="$ROOT/apps/web"
LOG="$ROOT/.uat-logs"; mkdir -p "$LOG"
export UAT_PASSWORD="${UAT_PASSWORD:-uat-password-12345}"
UDB="${FINSIGHT_UAT_DB:-finsight_uat}"
case "$UDB" in finsight_*uat*) ;; *) echo "Refusing: UAT drops '$UDB'; its name must look like finsight_*uat*."; exit 1 ;; esac
 AP="${UAT_API_PORT:-8001}"; WP="${UAT_WEB_PORT:-3001}"  # per-worktree overrides

if command -v colima >/dev/null 2>&1; then
  colima status >/dev/null 2>&1 || colima start
fi
docker compose -f "$ROOT/docker-compose.yml" up -d db >/dev/null
until docker compose -f "$ROOT/docker-compose.yml" exec -T db pg_isready -U finsight_owner -d finsight >/dev/null 2>&1; do sleep 1; done
docker compose -f "$ROOT/docker-compose.yml" exec -T db psql -q -U finsight_owner -d finsight \
  -c "DROP DATABASE IF EXISTS $UDB WITH (FORCE)" -c "CREATE DATABASE $UDB" >/dev/null

export FINSIGHT_DATABASE_URL="postgresql+psycopg://finsight_app:finsight_app_dev@127.0.0.1:5433/$UDB"
export FINSIGHT_MIGRATION_DATABASE_URL="postgresql+psycopg://finsight_owner:finsight_owner_dev@127.0.0.1:5433/$UDB"
export FINSIGHT_SESSION_SECRET="$(python3 -c 'import secrets;print(secrets.token_hex(32))')"
export FINSIGHT_PUBLIC_BASE_URL="http://localhost:$WP" FINSIGHT_COOKIE_SECURE=false FINSIGHT_LOGIN_LOCKOUT_MIN=1
# CR-009: the assistant runs against an offline scripted provider on this local stack (never the network; the app
# refuses this flag unless the base URL is localhost with insecure cookies). The owner AI switch stays off by default.
export FINSIGHT_AI_ENABLED=true FINSIGHT_ANTHROPIC_API_KEY=uat-not-a-real-key FINSIGHT_AI_FAKE_PROVIDER=true
export PYTHONPATH="$API/src"   # macOS may hide .pth files (Python 3.14 skips them)
export FINSIGHT_UPLOAD_DIR="$(mktemp -d -t finsight-uat-uploads.XXXXXX)"
(cd "$API" && .venv/bin/alembic upgrade head >/dev/null && .venv/bin/finsight seed >/dev/null \
  && FINSIGHT_NEW_PASSWORD="$UAT_PASSWORD" .venv/bin/finsight set-password >/dev/null)

WORKER_PAT="finsight.cli worker --uat"
cleanup_stale() { pkill -f "uvicorn finsight.main:app --host 127.0.0.1 --port $AP" 2>/dev/null || true; pkill -f "next dev -p $WP" 2>/dev/null || true; sleep 1; }  # workers are killed by PID only (parallel-safe; each process is exec-ed so $! is its own PID, not a subshell)
cleanup_stale
# A worker orphaned by an earlier killed run (parent gone) keeps claiming jobs from the UAT database with a deleted
# upload folder, so imports fail with FileNotFoundError. Refuse to run rather than flake; name them to stop by hand.
STALE=""
for p in $(pgrep -f "$WORKER_PAT" 2>/dev/null); do
  [ "$(ps -o ppid= -p "$p" | tr -d ' ')" = "1" ] || continue
  [ "$(lsof -a -p "$p" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p')" = "$API" ] && STALE="$STALE $p"
done
if [ -n "$STALE" ]; then echo "Stale UAT worker(s) from an earlier run in this folder:$STALE — stop them with: kill$STALE"; exit 1; fi
rm -rf "$WEB/.next-uat"   # fresh dev build each run (a synced Desktop folder can leave "file 2" duplicates)
if [ "${UAT_COVERAGE:-0}" = "1" ]; then   # measure API coverage while the UI is exercised
  (cd "$API" && exec env COVERAGE_FILE="$API/.coverage.uat" .venv/bin/coverage run --branch --source=finsight -m uvicorn finsight.main:app --host 127.0.0.1 --port $AP >"$LOG/api.log" 2>&1) & API_PID=$!
  (cd "$API" && exec env COVERAGE_FILE="$API/.coverage.uat-worker" .venv/bin/coverage run --branch --source=finsight -m finsight.cli worker --uat >"$LOG/worker.log" 2>&1) & WORKER_PID=$!
else
  (cd "$API" && exec .venv/bin/uvicorn finsight.main:app --host 127.0.0.1 --port $AP >"$LOG/api.log" 2>&1) & API_PID=$!
  (cd "$API" && exec .venv/bin/python -m finsight.cli worker --uat >"$LOG/worker.log" 2>&1) & WORKER_PID=$!
fi
(cd "$WEB" && exec env FINSIGHT_API_INTERNAL_URL=http://127.0.0.1:$AP NEXT_DIST_DIR=.next-uat pnpm exec next dev -p $WP >"$LOG/web.log" 2>&1) & WEB_PID=$!
cleanup() { kill -TERM $WORKER_PID 2>/dev/null || true; wait $WORKER_PID 2>/dev/null || true; kill $API_PID $WEB_PID 2>/dev/null || true; pkill -INT -f "uvicorn finsight.main:app --host 127.0.0.1 --port $AP" 2>/dev/null || true; sleep 2; pkill -f "uvicorn finsight.main:app --host 127.0.0.1 --port $AP" 2>/dev/null || true; pkill -f "next dev -p $WP" 2>/dev/null || true; kill -9 $WORKER_PID 2>/dev/null || true; rm -rf "$FINSIGHT_UPLOAD_DIR"; }
trap cleanup EXIT
wait_for() { for _ in $(seq 180); do curl -sf -o /dev/null "$1" && return 0; sleep 1; done; echo "UAT: $1 did not come up — see $LOG/"; tail -5 "$LOG/api.log" "$LOG/web.log"; exit 1; }
wait_for http://127.0.0.1:$AP/api/v1/health
wait_for http://localhost:$WP/login
for p in / /setup /transactions /transactions/new /accounts /income /cards /loans /set-aside /reimbursements /commitments /settings /imports /imports/warmup /imports/payslips/warmup /instalments /bnpl /debt-calendar /spending /cash-flow /unmatched /assistant /forecast /budgets /reviews /ask; do
  curl -s -o /dev/null "http://localhost:$WP$p"   # warm up dev compilation
done

cd "$WEB" && UAT_BASE_URL=http://localhost:$WP pnpm exec playwright test "$@"
(cd "$API" && exec .venv/bin/finsight check)
