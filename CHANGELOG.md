# Changelog

All notable changes to VERIDICT are documented in this file. Versioning follows semantic versioning aligned with `pyproject.toml` (`0.2.0`).

## [Unreleased] — `feat/final-production-readiness`

### Added
- Additive migrations `0011_production_hardening.sql` and `0012_schema_migrations_select.sql` (non-destructive, idempotent):
  - Immutable SHA-256 migration checksums and PostgreSQL advisory lock (`packages/db/migrate.py`, `verify_schema_compatible()`).
  - Row-Level Security policies (`veridict_current_tenant()`, fail-closed when unset, no spoofable bypass GUC) across tenant-private tables (`investigations`, `investigation_jobs`, `market_events` private scope, `idempotency_keys`, `outbox_events`, `approval_actions`, `evidence_sets`, `model_assessments`, `calculation_runs`, `replay_runs`, `notification_events`, `notification_prefs`, `notification_watchlist`).
  - Narrow `SECURITY DEFINER` claim/reclaim functions (`veridict_claim_next_job`, `veridict_reclaim_stale_jobs`).
  - `users.auth_version` / `auth_sessions.auth_version` live authorization validation.
  - `investigations.version` optimistic concurrency check.
  - `policy_registry_state` + dual-control constraint (`approved_by <> proposed_by`) on `policy_change_requests`.
  - `idempotency_keys` table and `outbox_events` transactional outbox.
  - Tenant-namespaced deduplication on `market_events` (`dedupe_namespace`, `visibility_scope`).
- Standalone durable worker entrypoint `services/worker/main.py` (`FOR UPDATE SKIP LOCKED`, heartbeats, fencing, graceful `SIGTERM`/`SIGINT`).
- Explicit approval transition matrix (`packages/core/approvals.py`) and HTTP `409 Conflict` exception hierarchy (`packages/core/errors.py`).
- Dual-control policy endpoints (`POST /policies/proposals`, `POST /policies/proposals/{request_id}/decision`).
- Remediation matrix (`docs/engineering/REMEDIATION_MATRIX.md`) and residual-risk register (`docs/engineering/RESIDUAL_RISKS.md`).
- Repository hygiene files: `.editorconfig`, `.gitattributes`, `CONTRIBUTING.md`, `CHANGELOG.md`.

### Fixed
- `packages/db/control_plane.py` now persists and hydrates all `investigation_jobs` lease, heartbeat, fencing, backoff, and history columns and enforces fenced compare-and-set transitions.
- `packages/core/jobs.py` reclaims stale jobs via PostgreSQL instead of process-local memory and enforces request-bound idempotency fingerprints.
- `services/api/routes.py` revalidates sessions on every SSE tick and enforces maximum stream lifetime (`event: session_expired` / `stream_expired`).
- `services/api/main.py` adds `DELETE`, `X-Client-Type`, `Idempotency-Key`, `Last-Event-ID` to CORS, verifies schema compatibility on `/ready`, and logs unhandled exception metadata with `correlation_id`.
- `packages/core/replay.py` honors captured `execution_manifest` policy flags; `re_evaluate` rejects unknown `policy_version` instead of silently falling back.

## [0.2.0] — 2026-12-27 (`9208d34`)
- Real SEC EDGAR 8-issuer 10-K Item 1A corpus (`810` chunks) + gov RSS/Atom ingestion.
- Independently labeled retrieval evaluations (`data/eval_splits.json`, `data/live_golden_evidence.json`) with per-case abstention reasons and explicit `M of N` denominators.
- Architectural containment test suite (`tests/unit/test_containment.py`), advisory injection regex update, CPU-only PyTorch `Dockerfile` switch, and rewritten `README.md`.
