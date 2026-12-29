# VERIDICT — Service-Level Objectives (Proposed Staging Targets)

> Measured against single-host local / GitHub Actions runner workloads — **not** commercial SLAs or multi-region availability guarantees.

| Surface | Objective | Current Measured Evidence | Notes |
|---|---|---|---|
| Read APIs (`GET /investigations`, `GET /investigations/{id}`) | `p95 < 500ms`, `< 1%` error rate | `investigations.list` `p95 = 320ms` locally; `~36-39ms` in prior cached 30-user report | Excludes cold startup warmup. |
| Notification unread count (`GET /events/unread-count`) | `p95 < 2000ms` (miss path), Redis-cached hit path `< 100ms` | Verified in `test_load_test_db_path.py` & `test_notifications_cached_db_path.py` | 5s TTL; fail-open if Redis unavailable. |
| Async durable investigation jobs | At-least-once execution, monotonic fencing, `REQUIRES_RECOVERY` dead-lettering | Verified in `test_p0_01_durable_job_roundtrip_claim_reclaim_and_fencing` | Live LLM latency bounded by `llm_chain_budget_seconds` (`60s`); observed live `p95 = 33.9s`. |
| Audit chain integrity (`GET /audit/verify`) | `100%` chain validity across append-only writes | Verified continuously by integration suite | External anchoring required to detect superuser rewrite (`P0-07`, `BLOCKED`). |
| Migration readiness (`GET /ready`) | `503` on missing or checksum-mismatched migrations | Verified as `veridict_runtime` (`ok (12 migrations)`) | Immutable LF-normalized SHA-256 checksums. |
