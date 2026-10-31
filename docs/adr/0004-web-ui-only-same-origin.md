# ADR-0004 — Next.js as UI only, same-origin API proxy

- **Status:** Proposed
- **Context:** All money logic must live in one place (the API) and be testable in Python. Cookies and CSRF should stay simple.
- **Decision:** Next.js renders UI and calls `/api/v1/*`, which it rewrites to FastAPI. No Next.js server actions or route handlers touch data. The typed TS client is generated from FastAPI's OpenAPI. The web app formats money but never computes it.
- **Consequences:** One origin for the browser (first-party cookies, simple Origin check). Two runtimes in dev, both started by one `docker compose up` / `make dev`.
