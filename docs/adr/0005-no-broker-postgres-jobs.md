# ADR-0005 — No message broker; Postgres-backed jobs from Phase 2

- **Status:** Proposed
- **Context:** Phase 1 has no background work. Phase 2 extraction (PDF parsing, OCR, optional Claude) must be async (NFR-PERF-02).
- **Decision:** Phase 1 ships without a worker. Phase 2 adds a `job` table claimed with `SELECT … FOR UPDATE SKIP LOCKED` by a worker process running the same codebase. No Redis or other broker.
- **Consequences:** Fewer moving parts. Throughput is ample for one user. Jobs are transactional with the data they touch.
