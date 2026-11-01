#!/usr/bin/env bash
# Finsight automated UAT: fresh isolated stack (db finsight_uat, api :8001, web :3001) + Playwright suite.
# Usage: scripts/uat.sh            → report in docs/qa/uat-report/index.html
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
API="$ROOT/apps/api"; WEB="$ROOT/apps/web"
LOG="$ROOT/.uat-logs"; mkdir -p "$LOG"
export UAT_PASSWORD="${UAT_PASSWORD:-uat-password-12345}"

colima status >/dev/null 2>&1 || colima start
docker compose -f "$ROOT/docker-compose.yml" up -d db >/dev/null
until docker compose -f "$ROOT/docker-compose.yml" exec -T db pg_isready -U finsight_owner -d finsight >/dev/null 2>&1; do sleep 1; done
docker compose -f "$ROOT/docker-compose.yml" exec -T db psql -q -U finsight_owner -d finsight \
  -c "DROP DATABASE IF EXISTS finsight_uat WITH (FORCE)" -c "CREATE DATABASE finsight_uat" >/dev/null

export FINSIGHT_DATABASE_URL="postgresql+psycopg://finsight_app:finsight_app_dev@127.0.0.1:5433/finsight_uat"
export FINSIGHT_MIGRATION_DATABASE_URL="postgresql+psycopg://finsight_owner:finsight_owner_dev@127.0.0.1:5433/finsight_uat"
export FINSIGHT_SESSION_SECRET="$(python3 -c 'import secrets;print(secrets.token_hex(32))')"
export FINSIGHT_PUBLIC_BASE_URL="http://localhost:3001" FINSIGHT_COOKIE_SECURE=false FINSIGHT_LOGIN_LOCKOUT_MIN=1
export PYTHONPATH="$API/src"   # macOS may hide .pth files (Python 3.14 skips them)
export FINSIGHT_UPLOAD_DIR="$(mktemp -d -t finsight-uat-uploads)"
(cd "$API" && .venv/bin/alembic upgrade head >/dev/null && .venv/bin/finsight seed >/dev/null \
  && FINSIGHT_NEW_PASSWORD="$UAT_PASSWORD" .venv/bin/finsight set-password >/dev/null)

WORKER_PAT="finsight.cli worker --uat"
cleanup_stale() { pkill -f "uvicorn finsight.main:app --host 127.0.0.1 --port 8001" 2>/dev/null || true; pkill -f "next dev -p 3001" 2>/dev/null || true; pkill -f "$WORKER_PAT" 2>/dev/null || true; sleep 1; }
cleanup_stale
rm -rf "$WEB/.next-uat"   # fresh dev build each run (a synced Desktop folder can leave "file 2" duplicates)
if [ "${UAT_COVERAGE:-0}" = "1" ]; then   # measure API coverage while the UI is exercised
  (cd "$API" && COVERAGE_FILE="$API/.coverage.uat" .venv/bin/coverage run --branch --source=finsight -m uvicorn finsight.main:app --host 127.0.0.1 --port 8001 >"$LOG/api.log" 2>&1) & API_PID=$!
  (cd "$API" && COVERAGE_FILE="$API/.coverage.uat-worker" .venv/bin/coverage run --branch --source=finsight -m finsight.cli worker --uat >"$LOG/worker.log" 2>&1) & WORKER_PID=$!
else
  (cd "$API" && .venv/bin/uvicorn finsight.main:app --host 127.0.0.1 --port 8001 >"$LOG/api.log" 2>&1) & API_PID=$!
  (cd "$API" && .venv/bin/python -m finsight.cli worker --uat >"$LOG/worker.log" 2>&1) & WORKER_PID=$!
fi
(cd "$WEB" && FINSIGHT_API_INTERNAL_URL=http://127.0.0.1:8001 NEXT_DIST_DIR=.next-uat pnpm exec next dev -p 3001 >"$LOG/web.log" 2>&1) & WEB_PID=$!
cleanup() { kill -TERM $WORKER_PID 2>/dev/null || true; wait $WORKER_PID 2>/dev/null || true; kill $API_PID $WEB_PID 2>/dev/null || true; pkill -INT -f "uvicorn finsight.main:app --host 127.0.0.1 --port 8001" 2>/dev/null || true; sleep 2; pkill -f "uvicorn finsight.main:app --host 127.0.0.1 --port 8001" 2>/dev/null || true; pkill -f "next dev -p 3001" 2>/dev/null || true; pkill -f "$WORKER_PAT" 2>/dev/null || true; rm -rf "$FINSIGHT_UPLOAD_DIR"; }
trap cleanup EXIT
until curl -sf http://127.0.0.1:8001/api/v1/health >/dev/null; do sleep 1; done
until curl -sf -o /dev/null http://localhost:3001/login; do sleep 1; done
for p in / /setup /transactions /transactions/new /accounts /income /cards /loans /set-aside /reimbursements /commitments /settings /imports /imports/warmup /imports/payslips/warmup; do
  curl -s -o /dev/null "http://localhost:3001$p"   # warm up dev compilation
done

cd "$WEB" && UAT_BASE_URL=http://localhost:3001 pnpm exec playwright test "$@"
(cd "$API" && .venv/bin/finsight check)
