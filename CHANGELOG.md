# Changelog

All notable changes to VERIDICT are documented in this file. Versioning follows semantic versioning aligned with `pyproject.toml` (`0.2.0`).

## [Unreleased] — `feat/final-production-readiness`

### Added
- Final AI optimization & evaluation suite (`finalai.md`):
  - Deterministic grounded financial query expansion (`packages/core/query_expand.py`, opt-in after tune ablation showed dilution).
  - Weighted RRF (`vector_weight`, `lexical_weight`, `rrf_k`) & Jaccard near-duplicate suppression in `packages/db/search.py`.
  - Hybrid deterministic + semantic claim verifier (`packages/core/claim_verify.py`: invalid citation, negation flip, percentage/year/currency/issuer contradiction checks + optional `bge-small` cosine) wired into LangGraph Critic (`packages/core/agents.py`).
  - Structured 10-state assessment eligibility/abstention taxonomy (`packages/core/abstention.py`).
  - Deterministic severity baseline & shrinkage calibration (`packages/core/severity_calibration.py`) proving `tune_global_median` (`MAE=0.0103`, `N=16`) beats both `constant_0.05` (`0.0134`) and zero-shot `llm_v1.0` (`0.0180`, `5` assessed).
  - Optional loopback-only `ollama` local LLM provider adapter in `packages/core/llm.py` (`VERIDICT_LOCAL_LLM_URL`, SSRF-guarded to loopback; skips cleanly when unconfigured).
  - Committed 36-case deterministic claim-verification benchmark (`data/claim_verification_benchmark.json`), reproducible multi-mode runner (`scripts/ai_benchmark.py`), and `tests/unit/test_ai_optimization.py` (`7/7` passed).
- Local-first completion controls (`finalspecremaining.md`):
  - Deployment profiles (`packages/core/profiles.py`: `local` default, `self_hosted` optional, `enterprise_cloud` fail-closed without fallback) and secret-free `GET /system/capabilities`.
  - Additive migration `0014_local_mfa_and_backtest.sql` (`user_mfa`, `auth_sessions.mfa_verified_at` / `auth_methods`, RLS-protected `backtest_runs`).
  - Local RFC 6238 TOTP MFA (`packages/core/local_mfa.py`) wired to `GET /auth/mfa/status`, `POST /auth/mfa/enroll`, `POST /auth/mfa/confirm`, `POST /auth/mfa/verify`, `POST /auth/mfa/disable` (SHA-256 hashed single-use recovery codes, persisted replay guard, 5-failure lockout, step-up checks on policy decision & checkpoint signing).
  - Persistent local Ed25519 checkpoint signing keyring (`packages/core/local_ed25519.py`), `scripts/checkpoint_tool.py`, and `POST /audit/checkpoints/sign` (rotation, historical verification, revocation, JSONL export; explicitly `is_hsm_backed=False`).
  - Chronological look-ahead-free backtest engine (`run_chronological_backtest()` in `packages/core/backtest.py`, Decimal MAE/RMSE vs `0.05` and `0.00` baselines, `is_synthetic` labeling; existing `run_backtest()` preserved).
  - Encrypted local backup/restore CLI (`scripts/backup_restore.py`, AES-256-GCM `VDK1`, SHA-256 + `duration_ms`, labeled `SAME_MACHINE_LOCAL_ONLY`), safe retention maintenance CLI (`scripts/maintenance.py`), cross-platform task runner (`scripts/veridict_ctl.py`), and tune-split retrieval ablation script (`scripts/ablate_retrieval.py`).
  - Layered advisory injection normalization (`packages/core/injection.py`: NFKC, zero-width stripping, bounded base64 decode, general EN/DE/ES/HI patterns — unseen `deepset` improved `0/44 → 22/44` with `0/56` false alarms; architectural containment remains primary).
  - Exact `BigInt` decimal multiply/validation (`frontend/src/lib/money.ts`, `PortfolioEditor.tsx`, `ApproverQueueView.tsx`), `sessionStorage` job recovery across browser refresh (`frontend/src/App.tsx`), and `AI-16` filing provenance fields on `GET /filings/{ticker}`.
  - Optional self-hosted Compose profile (`docker-compose.selfhosted.yml`, `ops/prometheus.yml`, `ops/Caddyfile`).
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
- Final release acceptance fixes (`final.md`):
  - **Continuous frontend job recovery (`FE-02`)**: added `frontend/src/lib/jobRecovery.ts` (`activeJobStorageKey`, bounded exponential backoff `pollDurableJob`, preserves ID on transient network blips/foreground pause, aborts cleanly on unmount/logout/account switch; `5/5` Node tests) wired into `frontend/src/App.tsx`.
  - **Privileged MFA policy enforcement (`P0-10`/`SEC-04`)**: `VERIDICT_REQUIRE_PRIVILEGED_MFA=true` now blocks **unenrolled** `approver`/`admin` users on approvals, policy creation/approval, checkpoint signing, and key rotation (`401`) while keeping login/enrollment accessible; added `POST /audit/keys/rotate`.
  - **Audit checkpoint correctness (`P0-07`)**: `POST /audit/checkpoints/sign` refuses invalid chains (`409 Conflict`), `LocalFileEd25519Provider` uses thread/PID-safe atomic manifest replacement, and `scripts/checkpoint_tool.py` rejects empty JSONL files, out-of-order sequences, conflicting duplicate sequences, and missing trusted anchors.
  - **Full DB backup & restore drill (`OPS-03`/`OPS-11`)**: `scripts/verify_full_restore_drill.py` verified full schema+data (`8,585,955` B), encryption, wrong-key/corruption rejection, restore into disposable DB (`1,739 ms`), 10/10 exact table counts, 15 RLS tables, audit head parity, and fail-closed `veridict_runtime` (`SAME_MACHINE_LOCAL_ONLY`).
  - **Real Playwright Chromium E2E (`tests/e2e/test_browser_e2e.py`)**: installed Chromium 161 and verified landing, offline demo nav, desktop/mobile overflow, reduced motion, and in-browser live login -> capabilities -> MFA enroll -> logout -> `401` revoked.
  - **Detailed retrieval diagnostics (`scripts/ablate_retrieval.py`)**: measured `Recall@1/3/5/10`, `Hit@3`, `MRR@10`, candidate recall (`@20=0.75 / @40=0.90`), theoretical max (`R@3=0.6250`), latency, and uncovered that `ms-marco-MiniLM-L-6-v2` reranking drops `R@3` `0.3250 → 0.1875`.
  - **`.gitignore`**: added `*.enc`, `.veridict_keys/`, and `checkpoints*.jsonl`.
- `packages/db/control_plane.py` now persists and hydrates all `investigation_jobs` lease, heartbeat, fencing, backoff, and history columns and enforces fenced compare-and-set transitions.
- `packages/core/jobs.py` reclaims stale jobs via PostgreSQL instead of process-local memory and enforces request-bound idempotency fingerprints.
- `services/api/routes.py` revalidates sessions on every SSE tick and enforces maximum stream lifetime (`event: session_expired` / `stream_expired`).
- `services/api/main.py` adds `DELETE`, `X-Client-Type`, `Idempotency-Key`, `Last-Event-ID` to CORS, verifies schema compatibility on `/ready`, and logs unhandled exception metadata with `correlation_id`.
- `packages/core/replay.py` honors captured `execution_manifest` policy flags; `re_evaluate` rejects unknown `policy_version` instead of silently falling back.

## [0.2.0] — 2026-12-27 (`9208d34`)
- Real SEC EDGAR 8-issuer 10-K Item 1A corpus (`810` chunks) + gov RSS/Atom ingestion.
- Independently labeled retrieval evaluations (`data/eval_splits.json`, `data/live_golden_evidence.json`) with per-case abstention reasons and explicit `M of N` denominators.
- Architectural containment test suite (`tests/unit/test_containment.py`), advisory injection regex update, CPU-only PyTorch `Dockerfile` switch, and rewritten `README.md`.
