# Post-migration verification — `~/Desktop/INFIN` → `~/dev/finsight` (2026-11-01)

| Item | Result |
|---|---|
| `make verify` | **PASS — exit code 0** (`SUMMARY.txt`, 15:48 +08, commit `825c580`) |
| Backend tests (pytest, real PostgreSQL) | 128 passed, 0 failed, 0 skipped |
| Hypothesis property tests | 300 examples each, all pass (Phase 1 invariants + PROP-I overlap/no-loss/no-double-post) |
| Ledger invariant audit (`finsight check` after UAT) | All ledger invariants hold |
| Browser UAT (Playwright) | 24/24 (Phase 1 14, Phase 2 10) |
| Local OCR (mandatory) | 8/8, Tesseract with **eng + msa** |
| Coverage | all backend 88%; money modules 97% (target 95%); HTTP routers 85% |
| Lint / type check / production build | ruff clean; tsc clean; web build OK |
| Security | bandit no high findings; pip-audit no known vulnerabilities (own package not on PyPI, skipped by the tool); pnpm audit none; secrets scan none in 228 tracked files |
| Migrations | 0001→0006 upgrade / downgrade / upgrade; `alembic check` no drift |
| Old Desktop path | none in the Python env, web dependencies (reinstalled clean) or config; only in historical evidence logs written before the move |
| Dev database | reachable (Docker volume, unaffected). Intentionally empty: 0 accounts, 0 journals, no password, schema at 0003. Upgrade verified on a disposable clone: 0003 → 0006, `alembic check` clean, ledger invariants hold. The owner runs `make migrate` + `make password` before hands-on UAT |
| Uploaded documents | none existed (no `data/uploads/`; the dev DB never had the `document` table), so none could be lost |

Runs before this one, all failing, were investigated:
- a self-inflicted secrets false positive;
- **D-15** (commit after response) and **D-16** (repeated purchase at the same balance), both real defects, fixed with regression tests;
- a stale-evidence secrets hit, fixed by running the scan last.
