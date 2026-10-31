# Finsight — Architecture

| | |
|---|---|
| Version | 1.1-draft (G1 review revision) |
| Baseline | SRS v0.5 (G0 approved 2026-10-31) |
| Related | `docs/accounting-model.md`, `docs/design/phase-1/*`, `docs/adr/*`, `docs/qa/phase-1-test-plan.md` |

## 1. Shape of the system

**Modular monolith.** One Python API process that owns all business logic and money maths, one Next.js web app that only renders and calls the API, and one PostgreSQL database. No microservices, no message broker. A background worker joins in Phase 2, for document extraction only, using a Postgres-backed job table (ADR-0005).

```
Browser ──HTTPS──▶ Next.js web (apps/web)
                       │  same-origin rewrite /api/* ──▶ FastAPI (apps/api)
                       │                                   │
                       │                                   ├── PostgreSQL 16 (ledger, settings, sessions)
                       │                                   ├── file store: ./data/uploads (Phase 2, outside web root)
                       │                                   └── worker (Phase 2) ── Claude API (only if AI on)
```

- The browser only ever talks to one origin (the web app). Next.js rewrites `/api/*` to FastAPI, so cookies are first-party and CSRF stays simple (ADR-0004).
- **Every** number shown in the UI is computed by the API from the ledger. The web app does no money arithmetic beyond formatting.

## 2. Repository layout

```
/
├── apps/
│   ├── api/                      # Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic 2
│   │   ├── pyproject.toml        # managed with uv
│   │   ├── alembic/              # migrations (upgrade + downgrade, tested)
│   │   ├── src/finsight/
│   │   │   ├── main.py           # app factory, router mounting, middleware
│   │   │   ├── cli.py            # `finsight` CLI: set-password, migrate, seed
│   │   │   ├── core/             # config, db session, money type, errors, clock, ids
│   │   │   ├── security/         # sessions, password hashing, CSRF, throttle, headers
│   │   │   ├── ledger/           # chart of accounts, journals, postings, balances, invariants
│   │   │   ├── accounts/         # financial accounts (bank, card, eWallet, loan…), institutions
│   │   │   ├── funds/            # fund tags: earmarks, held-for-others, unresolved ownership
│   │   │   ├── transactions/     # user-level events + posting templates (event → journal)
│   │   │   ├── income/           # income sources, salary records (manual in Ph 1)
│   │   │   ├── cards/            # card cycles, components, allocations, planned payments, derived card status
│   │   │   ├── loans/            # loan payments awaiting allocation, accruals, reported figures (Ph 1); contracts (Ph 4)
│   │   │   ├── commitments/      # manual commitments, versions, occurrences, payment links (Ph 1); discovery engine (Ph 3) — NO ledger write access
│   │   │   ├── periods/          # calendar / salary-cycle period resolution, payday
│   │   │   ├── reports/          # position (my money), period summary — read-only
│   │   │   ├── onboarding/       # setup state, completeness indicators
│   │   │   └── settings/         # app settings (AI switch placeholder, prefs)
│   │   └── tests/                # unit, property, scenario (AT-xx), integration, api-contract
│   └── web/                      # Next.js 15 (App Router), TypeScript strict, Tailwind, shadcn/ui
│       ├── app/                  # routes (see ui-screens.md)
│       ├── components/           # ui primitives (shadcn) + finsight components
│       ├── lib/api/              # typed client generated from OpenAPI
│       ├── lib/format/           # MYR/date formatting only
│       └── tests/                # Vitest (logic), Playwright (E2E + axe)
├── docs/
├── tests/fixtures/               # synthetic Malaysian fixtures (shared)
├── docker-compose.yml            # web, api, db (worker added Phase 2)
├── .env.example
└── Makefile                      # make db | migrate | test | verify | up
```

## 3. Backend module rules

Each module in `src/finsight/<module>/` has the same shape:

```
<module>/
  README.md      # purpose, public interface, invariants it owns, SRS IDs
  models.py      # SQLAlchemy tables owned by this module
  schemas.py     # Pydantic request/response models
  service.py     # the module's public functions (the only thing other modules import)
  router.py      # FastAPI routes (thin: validate → service → schema)
  rules.py       # pure functions (no I/O), e.g. posting templates, derivations
```

**Dependency direction (to be enforced by an import-linter contract in `make verify`):**

```
routers ─▶ services ─▶ rules (pure)
                    └▶ ledger.service   (the only module that writes journals/postings)
reports ─▶ ledger.service (read) + cards/income/funds/commitments (read)
commitments ─▶ ledger.service (READ ONLY — links to postings, never writes; INV-10)
nothing ─▶ routers
```

- **Only `ledger.service.post_journal()` writes journals and postings.** Other modules build a `JournalDraft` with pure template functions and hand it to the ledger. The ledger validates (balanced, ≥ 2 lines, accounts active, currency MYR, fund-tag rules) and persists in one DB transaction.
- `rules.py` files are pure and deterministic. That's where the money logic lives, so that's where the 95% branch-coverage and mutation-testing targets apply.
- No module reads another module's tables directly. Cross-module reads go through `service.py`.

## 4. Key technical decisions

| Topic | Decision | ADR |
|---|---|---|
| Architecture | Modular monolith, one API, one DB | 0001 |
| Money | `NUMERIC(18,2)` in DB, `decimal.Decimal` in Python (context precision 28, `ROUND_HALF_UP` only at explicit rounding points), transmitted as **strings** in JSON (`"1234.50"`), never floats. Web uses a string/BigInt-cents formatter, no arithmetic. | 0002 |
| Ledger | One `journal` header + `posting` lines, single signed `amount` (debit +, credit −). Balance and immutability **enforced in PostgreSQL** (deferred constraint trigger + update/delete-blocking triggers), not only in Python. | 0002 |
| Earmarks / unresolved ownership | **Fund tag dimension on postings** (`fund_id`), so bank account balances stay whole and keep matching statements (INV-09) while money inside an account can be owned-earmarked, held-for-others or unresolved. | 0003 |
| Web ↔ API | Next.js renders only; same-origin proxy; typed client generated from FastAPI OpenAPI | 0004 |
| Background jobs | None in Phase 1. Phase 2 adds a worker using a Postgres job table (`SELECT … FOR UPDATE SKIP LOCKED`); no Redis | 0005 |
| Auth | Single password (Argon2id), server-side sessions, password version invalidates sessions, double-submit CSRF + Origin check, DB-backed throttle | 0006 |
| Time | All timestamps `timestamptz` UTC; business dates are `date` in `Asia/Kuala_Lumpur`; an injectable `Clock` for tests | — |
| IDs | UUIDv7 primary keys (sortable, opaque, used in URLs) | — |
| Errors | RFC 9457 problem+json; stable `code` values | — |

## 5. Request lifecycle (write path)

```
POST /api/v1/transactions  {kind:"ewallet_reload", …}
 └─ security: session valid? CSRF token + Origin ok? (else 401/403)
 └─ router: Pydantic validates discriminated union by `kind`
 └─ transactions.service.record(event)
      ├─ rules.build_journal(event, accounts) → JournalDraft (pure)
      ├─ ledger.service.post_journal(draft)   → validates, inserts journal+postings
      │     DB: deferred trigger checks Σamount = 0 at COMMIT
      └─ inserts transaction_event (user-facing record → journal_id)
 └─ 201 {event, journal, affected balances}
```

Everything happens in **one DB transaction**. If the journal doesn't balance, the commit fails and nothing is stored.

## 6. Read path (reports)

- Balances = `SUM(posting.amount)` grouped by account (and fund), as of a date.
- Phase 1 runs these directly with indexed aggregate queries. A cached balance table is **deferred** until NFR-PERF measurements show it's needed; the SUM queries stay the source of truth anyway.
- Report definitions are pure functions over balances/postings in `reports/rules.py`. For example, *spendable cash* = liquid asset balances in **free** fund − reserved. Full definitions are in `accounting-model.md` §6.

## 7. Configuration (env)

| Var | Purpose | Default |
|---|---|---|
| `FINSIGHT_DATABASE_URL` | Postgres DSN | — (required) |
| `FINSIGHT_SESSION_SECRET` | HMAC key for CSRF token / signing | — (required) |
| `FINSIGHT_PASSWORD_HASH` | Optional Argon2id hash; overrides DB credential | unset |
| `FINSIGHT_PUBLIC_BASE_URL` | Origin check + cookie domain | `http://localhost:3000` |
| `FINSIGHT_COOKIE_SECURE` | `true`; may be `false` only when base URL is `http://localhost*` | `true` |
| `FINSIGHT_SESSION_IDLE_MIN` / `_ABSOLUTE_HOURS` | Session expiry | 60 / 24 |
| `FINSIGHT_LOGIN_MAX_FAILURES` / `_LOCKOUT_MIN` | Throttle | 5 / 15 |
| `FINSIGHT_TZ` | Business timezone | `Asia/Kuala_Lumpur` |
| `FINSIGHT_AI_ENABLED` | Placeholder (Phase 2+) | `false` |

The app refuses to start if no password credential exists (AT-81) or if `COOKIE_SECURE=false` with a non-localhost base URL.

## 8. What Phase 1 deliberately leaves out
Document upload/extraction, worker, Claude client, matching engine, statutory rules engine, forecasting, AI features. Every table and module these need later attaches to the Phase 1 ledger **without changing its rules**: statement lines link to postings, payslips produce journals through templates, and matching creates or links journals.
