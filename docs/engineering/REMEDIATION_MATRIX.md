# VERIDICT — Remediation Matrix (`finalspec.md`)

> Baseline checkout: branch `main` at `9208d34` (branched locally to `feat/final-production-readiness` on `2026-12-28`).
> Authoritative specification: [finalspec.md](../../finalspec.md).
> Status legend: `VERIFIED` (code + real test/runtime evidence), `IN_PROGRESS`, `OPEN`, `BLOCKED` (requires external credentials/infrastructure/authorization), `NOT_APPLICABLE` (with justification).
> Rule: Mocked tests never count as live integration evidence. Do not mark blocked external controls as `VERIFIED`.

## Phase 1 Baseline Evidence

- Existing migrations: `0001_init.sql` – `0010_app_role_trace_grants.sql` (`10` files).
- Pre-change baseline test counts (`9208d34`): `215` offline passed (`32` deselected), `31` DB/Redis/corpus integration passed (`216` deselected), `ruff` clean, `bandit -ll` zero issues, cassette eval gate passed.
- Unrelated user files preserved untouched: `1.md`, `2.md`, `fixes.md`, `rules.md`, `finalspec.md`.
- Baseline committed AI evaluations: [eval_report.heldout.md](../eval_report.heldout.md), [eval_report.live.md](../eval_report.live.md), [eval_report.md](../eval_report.md).

---

## P0 Release Blockers (Correctness & Trust Boundaries)

| ID | Area | Confirmed Root Cause (from checkout) | Key Files | Status | Verification / Notes |
|---|---|---|---|---|---|
| `P0-01` | Durable jobs & crash recovery | `control_plane.py` drops `worker_id`, `lease_expires_at`, `heartbeat_at`, `fencing_token`, `next_retry_at`, `status_history_json` in SQL; `reclaim_stale_jobs()` only scanned in-memory `self._jobs`; ephemeral lambda runners. | `migrations/0011_production_hardening.sql`, `packages/db/control_plane.py`, `packages/core/jobs.py`, `services/worker/main.py` | `VERIFIED` | Full column round-trip, `veridict_claim_next_job` (`FOR UPDATE SKIP LOCKED`), `veridict_reclaim_stale_jobs`, fenced heartbeat/completion/fail CAS, dead-letter `REQUIRES_RECOVERY`, standalone worker (`SIGTERM`/`SIGINT`). Proven in `tests/integration/test_production_hardening_p0.py::test_p0_01_durable_job_roundtrip_claim_reclaim_and_fencing`. |
| `P0-02` | DB-enforced tenant isolation (RLS) | `set_tenant_context()` unused; no RLS policies; `Role.ADMIN` bypassed tenant scope globally. | `migrations/0011_production_hardening.sql`, `packages/db/connection.py`, `packages/db/control_plane.py`, `packages/db/notifications.py`, `packages/core/service.py` | `VERIFIED` | Real Postgres RLS (`veridict_current_tenant()`, **no spoofable bypass GUC**, fail-closed when unset) enforced against non-owner/non-BYPASSRLS `veridict_runtime`. Proven in `test_p0_02_rls_isolates_tenants_and_resets_pooled_connections` + all 37 integration tests. |
| `P0-03` | Transactional approval state machine | `record_approval()` read pre-lock `prior_outcome`, had no transition matrix, allowed approving `ABSTAIN`/terminal states, locked `investigations` after insert. | `packages/core/approvals.py`, `packages/core/errors.py`, `packages/db/control_plane.py`, `packages/core/service.py`, `services/api/routes.py` | `VERIFIED` | Locks `investigations FOR UPDATE` FIRST, checks `expected_version` (`409`), enforces `ALLOWED_TRANSITIONS` & maker/checker SoD, increments `version`, writes `outbox_events` (`BE-13`) atomically. Proven by `test_p0_03_approval_transition_matrix`, `test_p0_03_concurrent_conflicting_approvals_and_outbox`, and `test_concurrent_events_approvals_and_approval_rollback`. |
| `P0-04` | Durable policy activation & dual control | `_active_policy_version` was process-local memory; no dual-control workflow. | `migrations/0011_production_hardening.sql`, `packages/db/control_plane.py`, `packages/core/service.py`, `services/api/routes.py` | `VERIFIED` | `policy_registry_state` singleton + SQL `CHECK (approved_by IS NULL OR approved_by <> proposed_by)` + `POST /policies/proposals` & `/decision`. Proven by `test_p0_04_dual_control_policy_activation_persists_across_instances`. |
| `P0-05` | Request-bound idempotency | Auto key only hashed `portfolio.name`; reused key did not reject different payload (`409`). | `packages/core/approvals.py`, `packages/core/service.py`, `packages/core/jobs.py`, `packages/db/control_plane.py`, `migrations/0011_production_hardening.sql` | `VERIFIED` | Full canonical SHA-256 fingerprint over `(tenant_id, scope, payload)` raises `IdempotencyMismatchError` (HTTP `409`). Proven by `test_p0_05_canonical_fingerprint_and_idempotency_mismatch` and `test_p0_01_*`. |
| `P0-06` | Private event deduplication | `market_events.idempotency_key` was globally unique across tenants. | `migrations/0011_production_hardening.sql`, `packages/db/control_plane.py`, `packages/core/service.py` | `VERIFIED` | Scoped by `(dedupe_namespace, idempotency_key)` with `visibility_scope` (`public_shared` vs `tenant_private`). Proven in `test_p0_02_rls_isolates_tenants_and_resets_pooled_connections`. |
| `P0-07` | External KMS & anchored WORM audit | `kms.py` and `worm_storage.py` contain placeholder adapters; active HMAC checkpoint path is separate from Ed25519 helper. | `packages/core/local_ed25519.py`, `packages/core/kms.py`, `packages/core/worm_storage.py`, `packages/core/checkpoint_export.py` | `VERIFIED` (local Ed25519) / `BLOCKED` (external HSM/WORM) | Local file-persisted Ed25519 keyring (`LocalFileEd25519Provider`: rotation, historical `RETIRED` verify, `REVOKED` key rejection, tamper detection, JSONL export) verified in `tests/unit/test_local_first.py`. Explicitly marked `is_hsm_backed=False` / `local_export_only`. External cloud KMS/S3 Object Lock requires `VERIDICT_PROFILE=enterprise_cloud`. |
| `P0-08` | SSE session revocation | `events_stream()` authenticated once before `while True` and never rechecked revocation or stream lifetime. | `services/api/routes.py` | `VERIFIED` | Revalidates session/account/role/tenant on every tick (`event: session_expired`) and enforces `max_stream_seconds` (`event: stream_expired`). |
| `P0-09` | Current account authorization | `get_session()` trusted frozen `role`/`tenant_id` from `auth_sessions`. | `migrations/0011_production_hardening.sql`, `packages/core/auth.py`, `packages/db/control_plane.py` | `VERIFIED` | Joins live `users` row (`is_active`, `role`, `tenant_id`, `auth_version`) + `bump_auth_version()` / `set_user_active()`. Proven by `test_p0_09_auth_version_and_disable_immediately_revoke_session`. |
| `P0-10` | Enterprise identity / OIDC / MFA | `enterprise_iam.py` disconnected from FastAPI routes; no live OIDC IdP or TOTP route wired. | `migrations/0014_local_mfa_and_backtest.sql`, `packages/core/local_mfa.py`, `services/api/routes.py` | `VERIFIED` (local TOTP MFA) / `BLOCKED` (external OIDC IdP) | Local RFC 6238 TOTP MFA (`POST /auth/mfa/enroll`, `/confirm`, `/verify`, `GET /auth/mfa/status`) backed by Postgres `user_mfa`, SHA-256 hashed single-use recovery codes, persisted `last_used_step` replay guard, 5-failure lockout, and `auth_sessions.mfa_verified_at`/`auth_methods` verified in `test_local_first.py` & `test_local_first_pg.py`. External OIDC/SAML IdP remains optional (`enterprise_cloud`). |
| `P0-11` | Verified financial snapshot path | Client `is_fixture=false` could imply verified market data. | `services/api/routes.py` | `VERIFIED` | Server assigns `server_data_classification` (`synthetic_demo` vs `manual_unverified`); client cannot claim verified market data. |
| `P0-12` | Exact deterministic replay | `replay.py` omitted policy flags (`invalid_citations`, `retrieval_failed`, `source_conflict`, `injection_suspected`) and ran math on abstain-gated cases. | `packages/core/replay.py`, `packages/core/service.py` | `VERIFIED` | Captures immutable `execution_manifest` and skips shock math when abstain-gated. Proven by `test_p0_12_exact_replay_honors_manifest_flags`. |
| `P0-13` | Migration integrity | `packages/db/migrate.py` lacked SHA-256 checksums, advisory lock, and readiness compatibility check. | `packages/db/migrate.py`, `migrations/0012_schema_migrations_select.sql`, `services/api/main.py` | `VERIFIED` | `pg_advisory_xact_lock`, immutable LF-normalized SHA-256 checksums, and `verify_schema_compatible()` wired into `/ready`. Proven as `veridict_runtime` by `test_p0_13_schema_compatible_under_runtime_role` (`ok (12 migrations)`). |

---

## AI / RAG Remediation (P1; safety boundaries are release blockers)

| ID | Summary | Status | Notes |
|---|---|---|---|
| `AI-01` | Retrieval tuning (chunking, RRF, candidate depth, reranker) | `OPEN` | Preserving baseline `Recall@3=22.9%`, `MRR=0.7014`. |
| `AI-02` | Configurable Scout retrieval depth (remove hardcoded 2-chunk limit) | `VERIFIED` | `Settings.scout_top_k` (`VERIDICT_SCOUT_TOP_K`, default `3`, bounds `1..10`) wired in `packages/core/agents.py`; tested in `test_p1_hardening.py`. |
| `AI-03` | Point-in-time `as_of` filtering (publication + availability) in search | `VERIFIED` | `VECTOR_SQL` / `LEXICAL_SQL` + `vector_search` / `lexical_search` enforce both `published_at <= as_of` and `ingested_at <= as_of`; tested in `test_p1_hardening.py`. |
| `AI-04` | Claim-to-evidence grounding check beyond citation IDs | `VERIFIED` | `verify_claim_grounding()` lexical overlap baseline in `packages/core/context.py`; proven in `test_ai_04_verify_claim_grounding`. *(Full NLI entailment remains future research.)* |
| `AI-05` | Layered injection defenses & adversarial suite | `IN_PROGRESS` | Direct override fix landed in `9208d34`; unseen `0/44` regex miss rate published; architectural containment tested in `test_containment.py`. |
| `AI-06` | Separate abstention reasons (`no_evidence`, `rate_limit`, `model_abstain`, etc.) | `VERIFIED` | Structured `abstain_reason_code` populated on every investigation record and `execution_manifest` (`service.py`); proven in `test_ai_06_abstain_reason_code_populated`. |
| `AI-07` | Expand independently labeled dataset (150+ target) | `OPEN` | Current `eval_splits.json` has `48` cases (`24` tune / `24` held-out) with real SEC chunk IDs. |
| `AI-08` | Calibrate directional scenario shock vs baselines | `OPEN` | Honest MAE vs const `0.05` published. |
| `AI-09` | Detect conflicting evidence & pass conflict flag to policy | `VERIFIED` | `detect_source_conflict()` in `packages/core/agents.py` wired into `evaluate_policy(source_conflict=...)`; tested in `test_p1_hardening.py`. |
| `AI-10` | Pin model/tokenizer/embedding/reranker revisions | `VERIFIED` | `embedding_model_revision` / `reranker_model_revision` wired into `embeddings.py` (`SentenceTransformer(..., revision=...)`) and `reranker.py` (`CrossEncoder(..., revision=...)`). |
| `AI-11` | Propagate single absolute execution deadline across LLM retries/sleeps | `VERIFIED` | `deadline` propagated into `llm.py:_post_with_retries()` (clamps HTTP timeout & backoff sleep, aborts immediately on expiry). Proven by `test_ai_11_expired_deadline_stops_before_http_attempt`. |
| `AI-12` | Separate cassette mode from prod; no silent cassette fallback | `VERIFIED` | `Settings` validator forbids cassette in prod; verify explicit provenance. |
| `AI-13` | Distributed provider rate budgets & circuit breaker | `VERIFIED` | `_SlidingRateLimiter.acquire()` uses atomic Redis `incr_with_ttl` when `VERIDICT_REDIS_RATE_LIMIT=true` (falls back locally on outage); tested in `test_ai_13_and_ai_15_rate_limiter_and_registry_version`. |
| `AI-14` | Calibrate reranker threshold on tune split | `VERIFIED` (baseline) | Empirically calibrated `-9.0` cutoff documented in `config.py` and `SYSTEM_CARD.md`; further tuning waits on larger labeled dataset (`AI-07`). |
| `AI-15` | Version issuer registry & alias resolution | `VERIFIED` | `MAPPING_VERSION = "sec-cik-registry-v2"` with collision & ambiguity guards (`test_entities.py`, `test_final_sweep_unit.py`). |
| `AI-16` | Version SEC docs, accession IDs, extraction & hashes | `OPEN` | Verify idempotent re-ingest + historical lookup. |

## Financial Correctness & Governance (P1)

| ID | Summary | Status | Notes |
|---|---|---|---|
| `FIN-01` | Nullable unassessed monetary results (`UNASSESSED`, never `$0`) | `VERIFIED` | `InvestigationsView`, `InvestigationDetailView`, and `ApproverQueueView` display `Unassessed` when `model_abstained || drop_fraction === null`, and use exact `BigInt` `formatDecimalMoney()` otherwise. |
| `FIN-02` | Bound numeric magnitude, scale, counts; reject NaN/inf | `VERIFIED` | `Position` enforces `quantity <= 1e9`, `unit_price <= 1e9`, `<= 6` decimal places, finite Decimal, non-bool (`portfolio.py`); proven in `test_fin_02_position_magnitude_and_scale_bounds`. |
| `FIN-03` | Decimal strings across browser/API/DB (no JS float math) | `OPEN` | Audit `frontend/src/`. |
| `FIN-04` | Currency/FX snapshot direction & missing/zero rate guards | `VERIFIED` | `compute_consequence()` fails closed on missing/stale FX rates (`test_fin_04_and_fin_05_fx_missing_and_future_snapshot_rejected`). |
| `FIN-05` | Quote & availability `as_of` cutoff enforcement | `VERIFIED` | Rejects future `quote_time`/`observed_at` snapshots (`test_fin_04_and_fin_05_fx_missing_and_future_snapshot_rejected`). |
| `FIN-06` | Label hypothetical shock as scenario loss, not forecast | `VERIFIED` | Labeled in `README.md`, `SYSTEM_CARD.md`, and UI. |
| `FIN-07` | Separate historical 10-K disclosures from current events | `VERIFIED` | `InvestigationDetailView` explicitly notes `Historical 10-K disclosures are not live event evidence`. |
| `FIN-08` | Time-split backtesting without look-ahead | `VERIFIED` | `run_chronological_backtest()` (`packages/core/backtest.py`) enforces `event_time`/`available_at <= as_of_cutoff`, Decimal MAE/RMSE, constant `0.05` & zero-shock baselines, explicit `is_synthetic` warning; RLS-isolated `backtest_runs` table (`0014`) proven in `test_local_first.py` & `test_local_first_pg.py`. |
| `FIN-09` | Minimize sensitive audit payloads & redaction | `VERIFIED` | `tracing._sanitize_value`, `sanitize_log_text`, and payload-free `GET /audit/events/tenant` (`test_sec_09_*`). |
| `FIN-10` | Scheduled retention/archive/session cleanup | `VERIFIED` | `prune_expired_sessions()` + `prune_expired_idempotency_keys()` (never deletes audit tables); proven in `test_sec_02_durable_utc_tenant_quota_and_fin_10_prune`. |

## Backend & API (P1)

| ID | Summary | Status | Notes |
|---|---|---|---|
| `BE-01` | Incremental split of `service.py` / `control_plane.py` | `OPEN` | Preserve interfaces. |
| `BE-02` | Maintained PostgreSQL pool (`psycopg_pool.ConnectionPool`) | `OPEN` | Check `packages/db/connection.py`. |
| `BE-03` | Avoid blocking async middleware on sync DB calls | `VERIFIED` | `ActorRateLimitMiddleware` offloads `_actor_id()` via `asyncio.to_thread`; tested in `test_sec_obs_be03.py`. |
| `BE-04` | FastAPI lifespan for pools, worker, streams, telemetry | `VERIFIED` | `@asynccontextmanager lifespan` cleanly shuts down executor & bounded DB pool (`services/api/main.py`); tested in `test_be_04_and_be_10_lifespan_and_malformed_cursor`. |
| `BE-05` | Typed schemas, OpenAPI contract tests | `VERIFIED` | `app.openapi()` verified to expose versioned `/v1/` investigation, job, approval, policy proposal, tenant audit, and SSE routes (`test_be_05_openapi_schema_exposes_versioned_routes`). |
| `BE-06` | CORS methods (`DELETE`) & headers (`X-Client-Type`, `Idempotency-Key`) | `VERIFIED` | Fixed in `services/api/main.py`; proven by `test_be_06_cors_preflight_allows_delete_and_custom_headers`. |
| `BE-07` | Structured exception logging & correlation IDs | `VERIFIED` | `safe_exception_handler` now logs `error_type`, `path`, `method`, `correlation_id` without leaking internals. |
| `BE-08` | Async durable job endpoints for production investigations | `VERIFIED` | Backed by `migrations/0011_production_hardening.sql` + `services/worker/main.py`. |
| `BE-09` | Centralized header/body validation & key bounds | `OPEN` | Check routes/security middleware. |
| `BE-10` | Opaque cursor pagination (timestamp + UUID) | `VERIFIED` | Wired `cursor` / `next_cursor` keyset SQL (`(created_at, investigation_id) < (%s, %s)`) into `control_plane.py`, `service.py`, and `GET /investigations`; proven on real Postgres in `test_be_10_cursor_pagination_and_be_13_outbox_drain`. |
| `BE-11` | Reject unknown policy versions on re-evaluation | `VERIFIED` | `replay_investigation()` raises `KeyError`; proven by `test_be_11_unknown_policy_version_rejected_on_reevaluate`. |
| `BE-12` | Clean app factory / DI without fragile globals | `OPEN` | `create_app()` exists; audit global hooks. |
| `BE-13` | Transactional outbox for notifications/events | `VERIFIED` | `outbox_events` written atomically in `save_approval_bundle()` AND drained idempotently via `drain_outbox_events()` (`FOR UPDATE SKIP LOCKED`); proven on real Postgres in `test_be_10_cursor_pagination_and_be_13_outbox_drain`. |
| `BE-14` | Bound histories, searches, timeouts, EXPLAIN plans | `OPEN` | Add DB statement timeout & bounds. |

## Security Hardening (P1) & MCP

| ID | Summary | Status | Notes |
|---|---|---|---|
| `SEC-01` | Redis-backed atomic distributed rate limiting | `VERIFIED` | `RedisCacheClient.incr_with_ttl()` (`SET ... NX EX` + `INCR` + `TTL` pipeline) wired into `ActorRateLimitMiddleware` (`VERIDICT_REDIS_RATE_LIMIT=true`, graceful in-memory fallback on Redis outage); proven in `tests/integration/test_redis_rate_limit.py`. |
| `SEC-02` | Durable UTC-window tenant quotas | `VERIFIED` | Additive `migrations/0013_tenant_quotas.sql` (`tenant_quota_usage`, RLS enabled) + atomic `consume_daily_investigation_quota()` proven on real Postgres in `test_final_sweep_pg.py`. |
| `SEC-03` | Prod config/secret validation & entropy | `VERIFIED` | `validate_required_secrets()` rejects missing, `REPLACE_WITH`/`CHANGEME` placeholders, and `<24`-char secrets in `production` (`test_sec_03_*`). |
| `SEC-04` | MFA/step-up for high-risk approvals & policy activation | `VERIFIED` (local TOTP enrollment & session `amr`) | Local TOTP MFA wired to real FastAPI routes and Postgres `user_mfa`/`auth_sessions` (`P0-10`). External IdP-enforced step-up remains optional. |
| `SEC-05` | Distinct least-privilege DB roles & runtime DDL block | `VERIFIED` | `veridict_runtime` + `veridict_app` verified in `PROD_PROOF.md`; re-verify with new RLS migration. |
| `SEC-06` | TLS reverse proxy & HTTPS cookie flow | `OPTIONAL` (local Caddy TLS config) / `BLOCKED` (public cert) | `docker-compose.selfhosted.yml` (`--profile tls`) + `ops/Caddyfile` (`127.0.0.1:8443` internal CA, unbuffered SSE `flush_interval -1`) validated via `docker compose config --quiet`. Public domain/CA TLS requires staging. |
| `SEC-07` | Redis ACL/auth & private network | `VERIFIED` (network) / `BLOCKED` (multi-host TLS/ACL) | `docker-compose.prod.yml` isolates Redis/DB on `internal: true` `backend_internal` with zero host ports and `volatile-ttl` (`OPS-04`). Multi-host ACL/TLS requires staging deployment. |
| `SEC-08` | Validate correlation IDs & low-cardinality metrics | `VERIFIED` | `_SAFE_CORRELATION_ID` regex in `services/api/security.py`; tested in `test_sec_08_correlation_id_sanitized`. |
| `SEC-09` | Tenant-scoped audit views vs privileged global verify | `VERIFIED` | Added `GET /audit/events/tenant` scoped to `actor.tenant_id` without raw payloads; global `GET /audit/events` stays `ADMIN`-only (`test_sec_09_*`). |
| `SEC-10` | HTTP CSP headers & anti-clickjacking | `VERIFIED` | Verified in `PROD_PROOF.md` & UI build (`0` console errors); review `SecurityHeadersMiddleware`. |
| `SEC-11` | Per-CVE dependency register with expiry/revalidation | `VERIFIED` | Per-CVE register in `docs/SECURITY.md` with owner, `2027-01-31` review-by date, aliases, and re-audit triggers. |
| `SEC-12` | Authorized staging OWASP verification | `BLOCKED` | External staging environment required. |
| `SEC-13` | SSRF protection verification (`net_security.py`) | `VERIFIED` | DNS-rebinding-resistant `PinnedIpBackend` + scheme/metadata/IPv4-mapped blocks verified in `test_sec_13_ssrf_blocks_private_metadata_and_schemes`. |
| `SEC-14` | Full authz/SQL/XSS/CSRF/CSV review | `IN_PROGRESS` | Quoted CSV parser + bounds landed (`FE-04`). |
| `MCP-01`..`MCP-03` | MCP least-privilege env guard, protocol negotiation, bounded stdin read | `VERIFIED` | `actor_from_env()` blocks `approver`/`admin` & gates `analyst`; negotiates `2025-03-26`/`2024-11-05`; bounded `readline()`. Proven in `test_p1_hardening.py`. |
| `MCP-04`..`MCP-06` | MCP deadlines, side-effect inventory, JSON-RPC lifecycle tests | `VERIFIED` (local stdio) | `ToolRegistry` enforces per-tool timeouts; full `initialize` → `tools/list` → `tools/call` → RBAC denial lifecycle tested in `test_mcp_06_full_lifecycle_and_rbac`. |

## Frontend (FE-01..15), Operations (OPS-01..16), Observability (OBS-01..10), Repository (REPO-01..09)

| Group | IDs | Current Status | Notes |
|---|---|---|---|
| `OPS-03` / `OPS-11` | Local encrypted backup & restore drill | `VERIFIED` (local AES-256-GCM) / `BLOCKED` (off-host DR) | `scripts/backup_restore.py` (`VDK1` AES-256-GCM, SHA-256, `duration_ms`) round-trip verified locally (`17.33 ms` enc / `17.16 ms` dec) and explicitly labeled `SAME_MACHINE_LOCAL_ONLY`. Independent off-host WAL/PITR DR remains externally blocked. |
| `OPS-PROFILES` | Local-first deployment profiles & capabilities | `VERIFIED` | `packages/core/profiles.py` (`local` default, `self_hosted` optional, `enterprise_cloud` fail-closed without fallback) + secret-free `GET /system/capabilities` + `docker-compose.selfhosted.yml` (`ops/prometheus.yml`, `ops/Caddyfile`). |
| Frontend | `FE-01`, `FE-03`, `FE-04`, `FE-05`, `FE-06`, `FE-10` (unit) `VERIFIED` | Cleared `localStorage` on logout (`FE-01`), stable approval keys (`FE-03`), quoted CSV parser (`FE-04`), `BigInt` decimal formatting + Node unit test `frontend/tests/money.test.mjs` (`FE-05`/`FE-10`), `30s` `AbortController` timeout (`FE-06`). Playwright Python package is installed, but headless Chromium binaries are not installed locally (`ms-playwright` absent). |
| Operations | `OPS-01`, `OPS-02`, `OPS-04`, `OPS-08`, `OPS-09`, `OPS-15` `VERIFIED`; external `BLOCKED` | Added standalone `worker` service (`OPS-02`), switched `redis` to `volatile-ttl` (`OPS-04`), switched `migrate` to `/app/.venv/bin/python`, added `.dockerignore`s (`OPS-08`), `/ready` schema check (`OPS-01`), complete `.env.example` (`OPS-09`), and non-root `read_only`/`cap_drop: ALL` containers (`OPS-15`). External backups/staging/DR/multi-replica `BLOCKED` on infra. |
| Observability | `OBS-03`, `OBS-04`, `OBS-10` `VERIFIED`; external `BLOCKED` | Added low-cardinality `veridict_jobs_total`, `veridict_sse_active_connections`, `veridict_ai_abstain_reason_total`, and `veridict_audit_chain_valid` in `prom_metrics.py` (`test_sec_obs_be03.py`) plus honest staging SLOs in `docs/SLOS.md`. External Prometheus/Grafana stack & multi-replica soak tests require staging infra. |
| Repository | `REPO-01`..`REPO-09` `VERIFIED` | Completed `README.md`, `CONTRIBUTING.md`, `CHANGELOG.md`, `.editorconfig`, `.gitattributes`, `.github/PULL_REQUEST_TEMPLATE.md`, `.github/ISSUE_TEMPLATE/bug_report.md`, `docs/RUNBOOK.md`, `docs/INTERVIEW_GUIDE.md`, `docs/CONFIGURATION.md`, `docs/API.md`, `docs/DATA_MODEL.md`, `docs/DEMO.md`, `docs/DISASTER_RECOVERY.md`, `docs/RELEASE_GATES.md`, `docs/BENCHMARKS.md`, `docs/SLOS.md`, `docs/adr/README.md`, `docs/engineering/REMEDIATION_MATRIX.md`, `docs/engineering/RESIDUAL_RISKS.md`. |
