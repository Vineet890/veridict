# VERIDICT — Data Model & Migrations (`0001`–`0012`)

## Entity Overview
```mermaid
erDiagram
    documents ||--o{ chunks : contains
    users ||--o{ auth_sessions : owns
    market_events ||--o{ investigations : triggers
    investigations ||--o{ evidence_sets : cites
    investigations ||--o{ model_assessments : records
    investigations ||--o{ calculation_runs : computes
    investigations ||--o{ approval_actions : approves
    investigations ||--o{ replay_runs : replays
    investigations ||--o{ traces : traces
    traces ||--o{ spans : contains
    policy_versions ||--o| policy_registry_state : active
```

## Tenant Boundaries & Row-Level Security (`P0-02`)
- **Public shared corpus**: `documents`, `chunks` (SEC EDGAR 10-K Item 1A + gov RSS/Atom) — readable by authenticated tenants.
- **Mixed scope**: `market_events` (`visibility_scope = 'public_shared'` OR `tenant_id = veridict_current_tenant()`). Unique index on `(dedupe_namespace, idempotency_key)` prevents cross-tenant private event collisions (`P0-06`).
- **Tenant-private (RLS enabled, fail-closed when `app.tenant_id` unset, no spoofable bypass GUC)**: `investigations`, `investigation_jobs`, `idempotency_keys`, `outbox_events`, `approval_actions`, `evidence_sets`, `model_assessments`, `calculation_runs`, `replay_runs`, `notification_events`, `notification_prefs`, `notification_watchlist`.
- **Append-only triggers (`veridict_forbid_mutation()`)**: `audit_events`, `approval_actions`, `policy_versions`, `calculation_runs`, `notification_events`.

## Migration Sequence (`packages/db/migrate.py`)
Applied under `pg_advisory_xact_lock` with immutable LF-normalized SHA-256 checksums (`P0-13`):
`0001_init` · `0002_control_plane` · `0003_least_privilege_roles` · `0004_sessions` · `0005_security_hardening` · `0006_enterprise_foundation` · `0007_traces` · `0008_notifications` · `0009_notification_event_id_default` · `0010_app_role_trace_grants` · `0011_production_hardening` (RLS, `auth_version`, `version`, `policy_registry_state`, `idempotency_keys`, `outbox_events`, `SECURITY DEFINER` claim/reclaim functions) · `0012_schema_migrations_select` (`veridict_app` read-only `/ready` check).

Never edit an already-applied migration — always add a new numbered additive SQL file.
