## What and why

<!-- One or two sentences. Link the CR / phase / gate if any. -->

## Requirement IDs

<!-- Every PR lists the FR-* / NFR-* / AT-* / INV-* / CR-* it touches. Tests carry the same IDs. -->

## Verification (local — there is no CI)

- [ ] `make verify` PASS on this branch's head commit: `<sha>` — evidence in `docs/qa/evidence/...`
- [ ] or: focused tests only (docs/config change) — list them:
- [ ] Secrets scan clean; no `.env`, real statements/payslips, backups or real account numbers

## Owner decisions

- [ ] No approval or G3 acceptance recorded on the owner's behalf
- [ ] Migration? Back up first (`make backup`) before `make start`
