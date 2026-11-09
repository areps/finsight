#!/usr/bin/env bash
# RC1 controlled LIVE AI check: real calls to the configured AI endpoint, SYNTHETIC data only, in the disposable
# database finsight_livecheck (dropped and recreated; never your own database). The API key is read from .env
# into this process's environment only — it is never printed or written to the evidence.
# Usage: scripts/live-ai-check.sh        → evidence in docs/qa/evidence/rc1/
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; API="$ROOT/apps/api"; OUT="$ROOT/docs/qa/evidence/rc1"; mkdir -p "$OUT"
[ -f "$ROOT/.env" ] || { echo "No .env"; exit 1; }
KEYLINE="$(grep -E '^FINSIGHT_ANTHROPIC_API_KEY=.+' "$ROOT/.env" || true)"
[ -n "$KEYLINE" ] || { echo "No FINSIGHT_ANTHROPIC_API_KEY in .env — add it there (never paste it in a terminal)."; exit 1; }
export "$KEYLINE"; unset KEYLINE
for v in FINSIGHT_AI_BASE_URL FINSIGHT_AI_CHAT_MODEL FINSIGHT_AI_EXTRACTION_MODEL; do
  line="$(grep -E "^$v=" "$ROOT/.env" || true)"; [ -n "$line" ] && export "$line"
done
export FINSIGHT_TEST_DB=finsight_livecheck FINSIGHT_LIVE_AI=1 PYTHONPATH="$API/src"
export FINSIGHT_LIVE_EVIDENCE="$OUT/live-ai-calls.jsonl"; : > "$FINSIGHT_LIVE_EVIDENCE"
colima status >/dev/null 2>&1 || colima start
docker compose -f "$ROOT/docker-compose.yml" up -d db >/dev/null
{
  echo "Finsight live AI check — $(date '+%Y-%m-%d %H:%M %Z') — commit $(git -C "$ROOT" rev-parse --short HEAD)"
  echo "Endpoint: ${FINSIGHT_AI_BASE_URL:-https://api.anthropic.com}  chat model: ${FINSIGHT_AI_CHAT_MODEL:-default}  document model: ${FINSIGHT_AI_EXTRACTION_MODEL:-default}"
  echo "Database: finsight_livecheck (disposable). Data: synthetic only."
  cd "$API" && .venv/bin/pytest -p no:warnings -p no:cacheprovider -v tests/live
} 2>&1 | tee "$OUT/live-ai.txt"
RC=${PIPESTATUS[0]}
if grep -qF "${FINSIGHT_ANTHROPIC_API_KEY}" "$OUT/live-ai.txt" "$FINSIGHT_LIVE_EVIDENCE"; then
  echo "KEY LEAKED INTO EVIDENCE — files removed"; rm -f "$OUT/live-ai.txt" "$FINSIGHT_LIVE_EVIDENCE"; exit 9
fi
echo "Real responses recorded: $(grep -c response_id "$FINSIGHT_LIVE_EVIDENCE")  → $FINSIGHT_LIVE_EVIDENCE"
exit $RC
