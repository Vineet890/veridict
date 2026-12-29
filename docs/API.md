# VERIDICT — API Reference

All routes are mounted at both `/` and `/v1/` (OpenAPI schema served at `/openapi.json` outside `production`).

## Authentication & CSRF
- **Browser**: `POST /auth/login` with header `X-Client-Type: browser` sets an `HttpOnly`, `SameSite=lax` (`Secure` in prod) cookie and omits `access_token` from JSON. Mutating requests (`POST`, `PUT`, `PATCH`, `DELETE`) require header `X-CSRF-Token`.
- **CLI / API**: `POST /auth/login` without `X-Client-Type: browser` returns `access_token` for `Authorization: Bearer <token>`.
- **Live revocation (`P0-09`)**: Sessions validate against live `users.is_active` and `users.auth_version`.

## Key Endpoints
| Method & Path | Min Role | Notes |
|---|---|---|
| `GET /health` | Public | Liveness check (`200`). |
| `GET /ready` | Public | Readiness check: verifies Postgres connectivity **and** `verify_schema_compatible()` (`503` if missing/mismatched migrations). |
| `POST /auth/login` / `POST /auth/logout` / `GET /auth/me` | Public / Auth | Session fixation defense revokes prior cookie session on login. |
| `POST /events` | `analyst` | Tenant-namespaced idempotent event intake (`P0-06`). |
| `POST /investigations` | `analyst` | Sync bounded investigation; requires optional `Idempotency-Key` (`409` on payload mismatch, `P0-05`). Response includes `server_data_classification` (`synthetic_demo` \| `manual_unverified`, `P0-11`). |
| `POST /investigations/jobs` | `analyst` | Enqueues durable Postgres job (`202 Accepted`, `P0-01`). `409` on idempotency payload mismatch. |
| `GET /investigations/jobs/{job_id}` / `POST .../cancel` | `viewer` / `analyst` | Tenant-scoped job status, lease/history metadata, cancellation. |
| `GET /investigations` / `GET /investigations/{id}` | `viewer` | RLS-enforced tenant isolation (`P0-02`). |
| `GET /investigations/{id}/trace` / `/evidence` | `viewer` | Agent spans and cited SEC/RSS passages. |
| `POST /investigations/{id}/approvals` | `approver` | Transactional `FOR UPDATE` state machine (`P0-03`), optional `expected_version` (`409` if stale), maker/checker SoD (`403`), terminal-state guard (`409`), atomic `outbox_events` (`BE-13`). |
| `POST /investigations/{id}/replay` | `analyst` | `exact` (manifest-faithful offline replay, `P0-12`) or `re_evaluate` (rejects unknown `policy_version`, `BE-11`). |
| `GET /policies` / `POST /policies/proposals` / `POST /policies/proposals/{request_id}/decision` | `viewer` / `admin` | Durable dual-control policy activation (`proposer != approver`, `P0-04`). |
| `GET /audit/verify` / `GET /audit/events` | `viewer` / `admin` | SHA-256 hash chain verification. |
| `GET /events/stream` | Auth | SSE notification stream; revalidates session each tick (`event: session_expired`, `P0-08`) and caps lifetime (`event: stream_expired`). |
| `GET /filings/{ticker}` / `GET /evidence/search` | `viewer` | Public shared SEC EDGAR corpus access. |

## Standard Error Codes
- `400` validation error · `401` missing/expired/revoked session · `403` RBAC, CSRF, or maker/checker denial · `404` missing or cross-tenant resource · `409` idempotency payload mismatch, stale `version`, or invalid approval state transition · `413` body > `max_body_bytes` · `429` rate limit · `503` Postgres/schema/retrieval unavailable.
