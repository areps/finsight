#!/usr/bin/env bash
# Finsight local automated verification — the G2 gate suite (SDLC v0.5; there is no CI).
# Runs every mandatory check and keeps its output as evidence in docs/qa/evidence/<phase>/.
# Usage: scripts/verify.sh [phase-dir]      (default: phase-2)
#        FINSIGHT_HYPOTHESIS_EXAMPLES=500 scripts/verify.sh   # more property-test examples
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
API="$ROOT/apps/api"; WEB="$ROOT/apps/web"
OUT="$ROOT/docs/qa/evidence/${1:-phase-2}"; mkdir -p "$OUT"
export PYTHONPATH="$API/src" FINSIGHT_HYPOTHESIS_EXAMPLES="${FINSIGHT_HYPOTHESIS_EXAMPLES:-300}"
MONEY="src/finsight/ledger/*,src/finsight/transactions/*,src/finsight/funds/*,src/finsight/income/*,src/finsight/loans/*,src/finsight/cards/*,src/finsight/reports/*,src/finsight/commitments/*,src/finsight/spending/*,src/finsight/relationships/*,src/finsight/discovery/*,src/finsight/bnpl/*,src/finsight/instalments/*,src/finsight/debtcal/*,src/finsight/assistant/*,src/finsight/forecast/*,src/finsight/budgets/*"
declare -a RESULTS; FAIL=0

# RC1: one verification at a time (overlapping runs share the test databases and starve the machine)
LOCK="$ROOT/.verify.lock"
if ! mkdir "$LOCK" 2>/dev/null; then
  OTHER="$(cat "$LOCK/pid" 2>/dev/null || true)"
  if [ -n "$OTHER" ] && kill -0 "$OTHER" 2>/dev/null; then echo "Another verification is running (pid $OTHER). Not starting a second one."; exit 3; fi
  rm -rf "$LOCK"; mkdir "$LOCK"   # stale lock from a killed run
fi
echo $$ > "$LOCK/pid"; trap 'rm -rf "$LOCK"' EXIT
# RC1 data safety: the suite drops/downgrades this database — only a disposable name is allowed
case "${FINSIGHT_TEST_DB:-finsight_test}" in finsight_*test*) ;; *) echo "Refusing: FINSIGHT_TEST_DB must look like finsight_*test*."; exit 1 ;; esac

step() {  # step <name> <evidence-file> <command...>
  local name="$1" file="$2"; shift 2
  printf '%-34s' "$name"
  if "$@" >"$OUT/$file" 2>&1; then echo "PASS"; RESULTS+=("PASS  $name  ($file)")
  else echo "FAIL  (see $OUT/$file)"; RESULTS+=("FAIL  $name  ($file)"); FAIL=1; fi
}

if command -v colima >/dev/null 2>&1; then
  colima status >/dev/null 2>&1 || colima start
fi
docker compose -f "$ROOT/docker-compose.yml" up -d db >/dev/null

step "Backend lint (ruff)" ruff.txt bash -c "cd '$API' && .venv/bin/ruff check src tests"
step "Backend tests + properties (pytest)" pytest-coverage.txt bash -c \
  "cd '$API' && COVERAGE_FILE=.coverage.pytest .venv/bin/pytest -p no:warnings --durations=15 --cov=finsight --cov-branch --cov-report=term"
step "Local OCR end to end (mandatory)" ocr.txt bash -c "command -v tesseract >/dev/null || \
  { echo 'OCR: SKIPPED — NOT PASSED (Tesseract is not installed; brew install tesseract tesseract-lang)'; exit 1; }; \
  tesseract --version | head -1; tesseract --list-langs | tail -n +2 | tr '\\n' ' '; echo; \
  cd '$API' && .venv/bin/pytest -p no:warnings -v -k 'ocr or scan or photo' tests/test_imports_extraction.py tests/test_imports_e2e.py"
step "Extraction accuracy (no AI)" extraction-accuracy.txt bash -c \
  "cd '$API' && .venv/bin/finsight eval-extraction tests/fixtures/statements"
step "Migrations upgrade/downgrade/upgrade" migrations.txt bash -c "cd '$API' && \
  export FINSIGHT_MIGRATION_DATABASE_URL=postgresql+psycopg://finsight_owner:finsight_owner_dev@127.0.0.1:5433/${FINSIGHT_TEST_DB:-finsight_test} && \
  .venv/bin/alembic upgrade head && .venv/bin/alembic downgrade 0004 && .venv/bin/alembic upgrade head && .venv/bin/alembic check"
step "Worked examples S1-S8 (design)" worked-examples.txt bash -c \
  "python3 '$ROOT/docs/design/phase-1/verification/worked_examples.py' | tee /dev/stderr | diff - '$ROOT/docs/design/phase-1/verification/worked_examples.out.txt'"
step "Security: bandit" bandit.txt bash -c "cd '$API' && .venv/bin/bandit -q -r src -lll"
step "Security: pip-audit" pip-audit.txt bash -c "cd '$API' && .venv/bin/pip-audit --skip-editable"
step "Web type check (tsc)" web-typecheck.txt bash -c "cd '$WEB' && npx tsc --noEmit"
step "Web production build" web-build.txt bash -c "cd '$WEB' && NEXT_DIST_DIR=.next-verify pnpm build && rm -rf .next-verify"
step "Security: pnpm audit" pnpm-audit.txt bash -c "cd '$WEB' && pnpm audit --audit-level high"
step "Browser UAT (Playwright)" uat.txt env UAT_COVERAGE=1 "$ROOT/scripts/uat.sh"
step "Coverage (pytest + UAT combined)" coverage-combined.txt bash -c "set -o pipefail; cd '$API' && \
  COVERAGE_FILE=.coverage.combined .venv/bin/coverage combine --keep .coverage.pytest .coverage.uat .coverage.uat-worker && \
  echo '== all backend' && COVERAGE_FILE=.coverage.combined .venv/bin/coverage report | tail -1 && \
  echo '== money modules (services + models; W-01 scope: Phase 1 modules + Phase 3/4 money modules)' && \
  COVERAGE_FILE=.coverage.combined .venv/bin/coverage report --include='$MONEY' --omit='*/router.py' --fail-under=95 | tail -1 && \
  echo '== HTTP routers (were routes.py; outside W-01 scope)' && \
  COVERAGE_FILE=.coverage.combined .venv/bin/coverage report --include='src/finsight/*/router.py,src/finsight/routes.py' | tail -1"

# last, so it also checks the evidence this run just wrote (not a previous run's)
step "Secrets / real-data scan" secrets.txt "$ROOT/scripts/check-secrets.sh"

{
  echo "Finsight local verification — $(date '+%Y-%m-%d %H:%M %Z') — commit $(git -C "$ROOT" rev-parse --short HEAD)$(git -C "$ROOT" diff --quiet || echo '+uncommitted')"
  echo "Hypothesis examples per property test: $FINSIGHT_HYPOTHESIS_EXAMPLES"
  printf '%s\n' "${RESULTS[@]}"
  [ "$FAIL" = 0 ] && echo "RESULT: all checks passed" || echo "RESULT: FAILED"
} | tee "$OUT/SUMMARY.txt"
exit "$FAIL"
