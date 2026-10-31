# ADR-0001 — Modular monolith

- **Status:** Proposed (Phase 1 G1)
- **Context:** Single-user personal app; correctness and maintainability matter more than scale (NFR-TECH-02/06). The user asked for no overengineering.
- **Decision:** One FastAPI service with domain modules (`ledger`, `accounts`, `funds`, `transactions`, `income`, `cards`, `periods`, `reports`, `onboarding`, `settings`, `security`). One PostgreSQL database. Next.js web app for UI only. Module boundaries are enforced with import-linter: only `ledger.service` writes journals/postings; modules call each other via `service.py` only.
- **Consequences:** Simple local run and testing; strong transactional guarantees (one DB transaction per business event). Scaling out isn't a goal. Boundaries rely on CI contracts rather than network separation.
