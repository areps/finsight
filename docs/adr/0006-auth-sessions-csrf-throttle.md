# ADR-0006 — Single-password auth, server-side sessions, CSRF, throttling

- **Status:** Proposed
- **Context:** FR-AUTH-01..07/11, NFR-SEC-07: lightweight but adequate. The password must be changeable on the server without a rebuild.
- **Decision:**
  - The Argon2id hash lives in `auth_credential` (set by `finsight set-password`) or the `FINSIGHT_PASSWORD_HASH` env var, which takes precedence.
  - A `password_version` (or env-hash fingerprint) is stored per session; a mismatch invalidates the session.
  - Opaque 32-byte session tokens; only the SHA-256 is stored. Idle and absolute expiry. ID rotated on login.
  - Cookie: `HttpOnly; Secure; SameSite=Lax`. `Secure` may be disabled only when the base URL is localhost.
  - CSRF: HMAC-signed double-submit token bound to the session, plus an Origin check, on every non-GET request.
  - Throttle: DB-backed failure counts per IP and global. Defaults: 5 failures → 15-minute lockout.
- **Consequences:** No user table or registration flow. Recovery = run `set-password` on the server. Works unchanged wherever the owner later runs it.
