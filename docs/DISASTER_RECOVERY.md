# VERIDICT — Disaster Recovery & Backup Procedure

> **Status (`OPS-03`, `OPS-11`)**: Automated encrypted off-host backups, WAL/PITR archiving, and timed staging restore drills are **`BLOCKED`** locally (single laptop Docker host, no off-host storage target). RPO/RTO targets below are proposed staging objectives, **not** measured guarantees.

## Backup Scope
- PostgreSQL database (`documents`, `chunks`, `investigations`, `investigation_jobs`, `approval_actions`, `policy_versions`, `policy_registry_state`, `audit_events`, `audit_chain_head`, `audit_checkpoints`, `outbox_events`, `users`, `auth_sessions`, `schema_migrations`).
- Redis is evictable cache/rate-limit state and does **not** hold authoritative durable truth.

## Manual Logical Backup (Local / Isolated Test Only)
```bash
# Never commit .dump files (gitignored and dockerignored).
pg_dump -Fc "$MIGRATION_DATABASE_URL" -f veridict_backup.dump
```

## Restore & Verification Steps
1. Provision a clean PostgreSQL 17 + `pgvector` database.
2. Restore: `pg_restore --no-owner --role=veridict_admin -d "$TARGET_MIGRATION_URL" veridict_backup.dump`
3. Run `uv run python scripts/provision_runtime_role.py` and `uv run python -m packages.db.migrate`.
4. Confirm `GET /ready` returns `200` (`schema: ok (12 migrations)`).
5. Confirm row counts, `GET /audit/verify` chain validity, and `exact` replay on a known historical investigation.
6. Confirm stale `RUNNING` jobs are reclaimed cleanly by `services/worker/main.py`.
