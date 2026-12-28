# VERIDICT — Operational Runbook

## 1. Local & Staging Startup
```bash
cp .env.example .env
# Populate real/local secrets (never commit .env)
docker compose up -d db redis
uv sync --frozen
uv run python -m packages.db.migrate
uv run python scripts/provision_runtime_role.py
uv run python scripts/provision_admin.py
uv run python -m tools.ingest_edgar
uv run python -m tools.ingest_news --limit 10
```
Run processes separately:
```bash
# API (FastAPI)
uv run uvicorn services.api.main:app --host 127.0.0.1 --port 8000

# Standalone Durable Worker (FOR UPDATE SKIP LOCKED + leases + fencing)
uv run python -m services.worker.main

# Frontend
cd frontend && npm ci && npm run dev
```

## 2. Health & Readiness Checks
- **Liveness**: `GET /health` -> `200 {"status": "ok", "service": "veridict"}`
- **Readiness**: `GET /ready` -> `200 {"status": "ready", "storage": "postgres", "schema": "ok (12 migrations)"}`. Returns `503` if PostgreSQL is unreachable OR migrations are missing/checksum-mismatched.

## 3. Migration Failure / Checksum Mismatch
`packages/db/migrate.py` acquires a PostgreSQL advisory lock (`MIGRATION_ADVISORY_LOCK_KEY`) and verifies SHA-256 checksums of every applied migration.
- **Never edit an already-applied migration.** Create a new numbered additive file (`migrations/0013_*.sql`).
- If `verify_schema_compatible()` reports `missing migrations`, re-run `uv run python -m packages.db.migrate` with `MIGRATION_DATABASE_URL`.
- If `checksum mismatch` fires, restore the original migration file from Git rather than altering `schema_migrations`.

## 4. Stuck / Crashed Durable Jobs
- Stale `RUNNING` jobs whose `lease_expires_at <= now()` are reclaimed automatically by `services/worker/main.py` via `veridict_reclaim_stale_jobs()`.
- Jobs below `max_attempts` return to `QUEUED` with capped exponential backoff (`2^attempts` seconds, max `60s`).
- Exhausted jobs move to `REQUIRES_RECOVERY` (dead-letter state) and emit a `job_recovery` warning notification.
- Manual inspection (under tenant RLS context):
  ```sql
  SELECT set_config('app.tenant_id', '<tenant>', true);
  SELECT job_id, status, attempts, fencing_token, worker_id, lease_expires_at, error_code
  FROM investigation_jobs
  ORDER BY updated_at DESC LIMIT 20;
  ```

## 5. Session Revocation & Compromise Response
- Rotate a single user's sessions immediately: `PostgresControlPlaneStore().bump_auth_version(user_id)`.
- Disable an account immediately: `PostgresControlPlaneStore().set_user_active(user_id, False)`.
- Live SSE streams (`/events/stream`) revalidate session status on every poll tick and emit `event: session_expired` before closing.

## 6. Outages & Degraded Modes
- **LLM provider outage / 429s**: Circuit breaker trips and marks investigations `fallback_used=true` / `ABSTAIN` (`rate_limit_or_circuit_breaker`). No silent cassette fallback in production.
- **Redis outage**: Rate limiting/cache degrades per middleware config; core Postgres persistence, audit chain, and durable jobs continue operating.
- **PostgreSQL outage**: `/ready` returns `503`; API fails closed on protected operations.

## 7. Backup, Restore & Rollback
- Take logical backup (never commit dumps): `pg_dump -Fc "$MIGRATION_DATABASE_URL" > veridict_backup.dump`
- Restore into a clean isolated DB, run `uv run python -m packages.db.migrate`, verify `/ready`, run `GET /audit/verify`, and run `exact` replay on a known investigation.
- **Automated off-host backups, WAL/PITR, and timed DR drills** are not yet configured locally (tracked in [RESIDUAL_RISKS.md](engineering/RESIDUAL_RISKS.md)).
