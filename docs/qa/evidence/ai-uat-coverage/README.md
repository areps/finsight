# AI conversation races and UAT coverage collection

Requirement scope: CR-009, FR-AI-01..04, NFR-AI-01; SDLC local verification and money-module coverage gate. This is a regression fix, not a new feature, phase approval or G3 acceptance.

## Reproduction and focused verification

Command: `UAT_COVERAGE=1 scripts/uat.sh phase45.uat.spec.ts phase5c.uat.spec.ts`

- `ai-race-before.txt`: with the original production pages, hold a creation-time session snapshot until the first answer/drafts are visible, then deliver it. Both the earlier assistant's draft cards and Ask's consent request disappear: 2 failed, 1 passed, 4 not run. This demonstrates the stale-response race rather than relying on a randomly failing timing window.
- `ai-race-after.txt`: the same delayed-read assertions pass after removing the redundant session-ID effects. Additional assertions cover reopening conversations, draft confirmation, and attaching a file before sending the first message: all 7 passed; all ledger invariants hold. No original assertions were removed or weakened.

Creation and mutation responses already contain session state; selecting an existing conversation now fetches it explicitly. First-message creation, consent and attachment initialization use the existing busy/error handling. Attachment refresh reads the newly created session ID directly rather than a stale render's ID.

## Coverage collection

Uvicorn 0.54 restores and re-raises SIGTERM after graceful shutdown. A real-server probe (start under coverage, request `/api/v1/health`, send SIGTERM, wait, inspect measured lines) lost its coverage file before `[tool.coverage.run] sigterm = true` and saved the health request afterward.

The UAT runner removes previous UAT coverage files before launch, signals its owned processes once, and waits for the API and worker before returning. Next is started directly so its PID owns shutdown. This prevents coverage combination from racing teardown or silently reusing an older UAT run's data.

## Full verification

Command: `scripts/verify.sh ai-uat-coverage` (the full `make verify` gate with a dedicated evidence directory; default 300 Hypothesis examples per property).

See `SUMMARY.txt` for the actual final result and the individual check logs alongside it. `coverage-combined.txt` combines pytest, API and worker coverage; `uat.txt` records the full browser suite. All automated AI browser tests use the offline scripted provider, not a live Anthropic-compatible endpoint. Live AI tests remain opt-in; this run does not establish external-provider availability.
