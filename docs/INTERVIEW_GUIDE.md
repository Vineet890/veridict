# VERIDICT — Interview & Engineering Handoff Guide

> Based strictly on the implemented code in this repository — no invented metrics, users, or compliance claims.

## 1. Two-Minute Demo Walkthrough
1. **Landing & Mode Honesty**: Open the app; note **Enter Platform** is an offline client-side demo with zero `/api/events` calls, distinct from authenticated live mode.
2. **Real Cited Investigation**: Submit `"Apple faces semiconductor supply chain disruption"` in live mode. Show the real SEC EDGAR 10-K Item 1A passage, source URL, filed date, and SHA-256 hash.
3. **Abstain on Missing Evidence**: Submit a headline for a recognized-but-unloaded issuer (e.g., `NKE`). Show deterministic `ABSTAIN` (`abstain:no-evidence`) without hallucinating or calling the LLM.
4. **Independent Human Gate**: Try approving as the analyst who created the investigation (denied by maker/checker SoD). Approve as a second `approver` user — show the atomic `approval_actions` row, incremented `version`, and `outbox_events` record.
5. **Exact Offline Replay & Audit Verification**: Trigger `exact` replay (recomputes purely from `execution_manifest` + `Decimal` math, zero LLM calls) and run `GET /audit/verify` to confirm SHA-256 chain integrity.

## 2. Architecture & Exact Files to Know
- **Modular monolith + durable worker**: `services/api/` (FastAPI), `services/worker/main.py` (standalone `FOR UPDATE SKIP LOCKED` worker), `services/mcp/server.py` (read-oriented stdio MCP).
- **Database-enforced tenant isolation (`P0-02`)**: `migrations/0011_production_hardening.sql` enables PostgreSQL Row-Level Security (`veridict_current_tenant()`) with **no spoofable bypass GUC**. Runtime role `veridict_runtime` is non-superuser, non-`BYPASSRLS`. `packages/db/connection.py:pooled_connection(tenant_id=...)` sets transaction-local `app.tenant_id` (`is_local=true`), guaranteed reset on commit/rollback.
- **Durable jobs & fencing (`P0-01`)**: `veridict_claim_next_job` (`FOR UPDATE SKIP LOCKED` + monotonic `fencing_token`), `heartbeat_job_fenced`, `complete_job_fenced`, `fail_job_fenced`, and `veridict_reclaim_stale_jobs` (`REQUIRES_RECOVERY` dead-letter after `max_attempts`).
- **Transactional approval state machine (`P0-03`)**: `packages/core/approvals.py:validate_approval_transition()` + `packages/db/control_plane.py:save_approval_bundle()` locking `investigations FOR UPDATE` **before** checking `version`, `owner_id` (SoD), and `locked_outcome`.
- **Dual-control policy registry (`P0-04`)**: `policy_registry_state` singleton + `policy_change_requests` with SQL `CHECK (approved_by IS NULL OR approved_by <> proposed_by)`.
- **Request-bound idempotency (`P0-05`)**: `canonical_request_fingerprint()` SHA-256 over `(tenant_id, scope, full canonical payload)` returning HTTP `409` on key reuse with a different payload.
- **Migration integrity (`P0-13`)**: `packages/db/migrate.py` uses `pg_advisory_xact_lock`, immutable LF-normalized SHA-256 checksums, and `verify_schema_compatible()` wired into `/ready`.
- **Deterministic finance**: `packages/core/portfolio.py` uses pure Python `Decimal` (`ROUND_HALF_EVEN`), never floats; the LLM never sees holdings, prices, or approval rights.
- **Bounded agents & retrieval**: `packages/core/agents.py` (`Scout -> Quant -> Critic`), `packages/db/search.py` (`pgvector` cosine + FTS fused via RRF), `packages/core/reranker.py` (`cross-encoder/ms-marco-MiniLM-L-6-v2`).

## 3. Core Interview Questions & Honest Answers
1. **Why Postgres durable jobs instead of Kafka/Celery?** Fewer moving parts for a single-team modular monolith, transactional consistency with investigations/outbox, and real `FOR UPDATE SKIP LOCKED` + fencing token safety. Trade-off: throughput ceiling lower than Kafka at high event rates.
2. **How do you stop a zombie worker from overwriting a reclaimed job?** Every claim increments `fencing_token`. Both heartbeats and completion use `UPDATE ... WHERE job_id = %s AND status = 'RUNNING' AND fencing_token = %s` — a stale worker gets `rowcount = 0` and cannot overwrite the new owner's state.
3. **Why not use a `SET LOCAL app.rls_bypass = 'on'` flag in RLS?** Any SQL role can run `set_config` on custom GUCs, making it spoofable under SQL injection. Instead, policies only check `app.tenant_id` (fail-closed when unset), and cross-tenant job claiming uses narrow `SECURITY DEFINER` SQL functions owned by the migration role.
4. **How do two approvers racing to approve and reject behave?** `save_approval_bundle()` acquires `SELECT ... FOR UPDATE` on `investigations` first. The winner commits, transitions to `APPROVED`, increments `version`, and inserts the outbox event. The loser wakes up, reads locked outcome `APPROVED` (terminal), raises `InvalidTransitionError` (HTTP `409`).
5. **What is the difference between a valid citation ID and a grounded claim?** An allowlist verifies the model only referenced an ID that existed in the prompt (`citation_validity = 100%`). Grounding verifies the text passage actually entails the claim — still an open item (`AI-04`).
6. **What is your honest LLM security boundary?** Earlier our regex detector caught `0/44` unseen attacks (`deepset/prompt-injections`); after adding NFKC/zero-width normalization, bounded base64 decoding, and general multilingual override/extraction rules (zero dataset literals), it catches **`22/44 (50.0%)`** with **`0/56 (0.0%)` false alarms**. Even at 50%, we do **not** call it the security boundary — it's advisory only. The real boundary is architectural containment: no portfolio access, zero tools, no auto-approval, strict schema/citation allowlists, deterministic `Decimal` math, and human sign-off.
7. **Does hybrid RRF actually help on your real SEC corpus?** Yes — reproducible tune-split ablation (`scripts/ablate_retrieval.py`, `N=16` labeled cases against real 834-chunk Postgres): `hybrid_rrf_20` achieved `Recall@3 = 0.3250` / `MRR@3 = 0.7083`, beating both `vector_only_20` (`0.2875` / `0.6458`) and `lexical_only_20` (`0.2625` / `0.6562`). Doubling candidates to `40` gave zero gain (`0.3250` / `0.7083`), proving the ceiling is `top_k=3` vs multi-chunk Item 1A annotations, not candidate truncation.
8. **Did your LLM beat a naive baseline on impact?** No — on frozen `held_out` (`N=24`), `severity-v1.0` MAE (`0.0180`, `5 of 5` assessed) trailed a constant `0.05` baseline (`0.0134`). A 3-shot prompt (`v1.1`) was rejected because longer prompts triggered Groq free-tier 429s (`1 of 16` assessed on `tune`).
9. **What can local Ed25519 signing and same-machine encrypted backups NOT stop?** A privileged database/host owner can still modify local keys or lose the single laptop. External anchoring (KMS/HSM + independent S3 Object Lock WORM) and off-host PITR/DR remain optional under `VERIDICT_PROFILE=enterprise_cloud` (which fails closed if missing) — documented honestly in `RESIDUAL_RISKS.md`.

## 4. Independent Practice Exercises
1. Implement claim-level entailment verification (`AI-04`) comparing model rationale quotes against cited chunk text.
2. Add an opaque `(created_at, investigation_id)` cursor pagination parameter (`BE-10`) replacing `offset`.
3. Build a background outbox publisher loop draining `outbox_events` (`status = 'PENDING'`) into `notification_events`.
4. Add `source_conflict` detection (`AI-09`) when retrieved 10-K/news passages disagree on direction.
5. Deploy `frontend/` + `services/api/` + `services/worker/` to a real staging environment with TLS (`Caddy`), OIDC, and off-host backups.

## 5. Honest Resume-Safe Facts (Only Verified Evidence)
- Built a full-stack financial-risk investigation control plane (FastAPI, LangGraph, PostgreSQL 17/`pgvector`, Redis, React 19) with **local-first deployment profiles** (`local` / `self_hosted` / fail-closed `enterprise_cloud`), **database-enforced RLS**, **durable `FOR UPDATE SKIP LOCKED` jobs with monotonic fencing**, **local RFC 6238 TOTP MFA + step-up**, **persistent Ed25519 audit checkpoint signing**, **transactional approval state machine**, **dual-control policy activation**, and **AES-256-GCM local backup/restore CLI**.
- Engineered a **real 8-issuer SEC EDGAR 10-K Item 1A corpus (`810`+ chunks)** with reproducible tune-split ablation showing hybrid RRF (`Recall@3 0.3250`, `MRR 0.7083`) beating both vector-only (`0.2875`) and lexical-only (`0.2625`), and exact `BigInt` decimal formatting across the React frontend.
- Published **transparent failure measurements** (unseen injection detection improved `0/44 → 22/44` with `0/56` false alarms while keeping architectural containment primary; held-out MAE `0.0180 vs 0.0134` constant `0.05`; Groq free-tier abstention breakdown) rather than hiding limitations behind synthetic metrics.
