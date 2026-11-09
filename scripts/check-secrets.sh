#!/usr/bin/env bash
# Lightweight stand-in for gitleaks: tracked files must not contain secrets, password hashes or real-looking
# account/card numbers (CLAUDE.md conventions). Fixtures are synthetic; test-only dev passwords are allowed.
set -uo pipefail
cd "$(dirname "$0")/.."
FILES=$(git ls-files | grep -vE '(^|/)(pnpm-lock\.yaml|.*\.png|.*\.ttf|.*\.ico|.*\.pdf)$')
found=0
check() {  # check <label> <regex>
  local hits
  # Hypothesis replay seeds (long numbers printed by failing property tests) are not account numbers
  # AI provider response IDs in the live-AI evidence are opaque hex request IDs, not account numbers
  hits=$(echo "$FILES" | xargs grep -nIE -e "$2" 2>/dev/null | grep -vE 'check-secrets\.sh|hypothesis-seed=|@seed\(' \
    | sed -E 's/"response_id": "[0-9a-f]+"/"response_id": "<id>"/g' | grep -E -e "$2" || true)
  if [ -n "$hits" ]; then echo "== $1"; echo "$hits"; found=1; fi
}
check "private keys" '-----BEGIN [A-Z ]*PRIVATE KEY-----'
check "argon2 password hashes" '\$argon2(id|i|d)\$v='
check "API keys" '(sk-ant-[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9]{32,}|fiq-[0-9a-f]{20,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{36})'
check "card-like 16-digit numbers" '(^|[^0-9])[3-6][0-9]{3}[ -]?[0-9]{4}[ -]?[0-9]{4}[ -]?[0-9]{4}([^0-9]|$)'
check "account-like 12+ digit runs" '(^|[^0-9.])[0-9]{12,}([^0-9]|$)'
# owner documents must never be tracked: nothing under data/, and no document-type file outside the synthetic fixtures
docs=$(git ls-files | grep -E '^data/|\.(pdf|csv|png|jpe?g|xlsx?)$' \
  | grep -vE '^apps/api/tests/fixtures/|^docs/brand/|^apps/web/public/|^apps/web/app/|^docs/qa/uat-report/|^apps/web/tests/e2e/shots/' || true)
if [ -n "$docs" ]; then echo "== documents tracked outside the synthetic fixtures"; echo "$docs"; found=1; fi
for f in .env .env.local apps/api/.env apps/web/.env.local; do
  git ls-files --error-unmatch "$f" >/dev/null 2>&1 && { echo "== tracked env file: $f"; found=1; }
done
if [ "$found" = 0 ]; then echo "No secrets, password hashes or account-like numbers in $(echo "$FILES" | wc -l | tr -d ' ') tracked files."; fi
exit "$found"
