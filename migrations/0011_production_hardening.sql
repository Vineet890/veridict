-- Additive production-hardening migration (P0-01, P0-02, P0-03, P0-04, P0-05, P0-06, P0-09, P0-13, BE-13).
-- Preserves all existing tables, triggers, and rows. Safe to re-run (idempotent guards).

-- 1. P0-13: Immutable migration checksums.
ALTER TABLE schema_migrations
    ADD COLUMN IF NOT EXISTS checksum_sha256 TEXT;

-- 2. P0-09: Account authorization version for live session revalidation.
ALTER TABLE users
    ADD COLUMN IF NOT EXISTS auth_version INTEGER NOT NULL DEFAULT 1;

ALTER TABLE auth_sessions
    ADD COLUMN IF NOT EXISTS auth_version INTEGER NOT NULL DEFAULT 1;

-- 3. P0-03: Optimistic-concurrency version on investigations (checked under FOR UPDATE).
ALTER TABLE investigations
    ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1;

-- 4. P0-04: Durable active policy pointer + dual-control constraint.
CREATE TABLE IF NOT EXISTS policy_registry_state (
    id              INTEGER PRIMARY KEY CHECK (id = 1),
    active_version  TEXT NOT NULL REFERENCES policy_versions(version),
    updated_by      TEXT NOT NULL DEFAULT 'system',
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE policy_change_requests
    ADD COLUMN IF NOT EXISTS activated_by TEXT;
ALTER TABLE policy_change_requests
    ADD COLUMN IF NOT EXISTS activated_at TIMESTAMPTZ;

ALTER TABLE policy_change_requests
    DROP CONSTRAINT IF EXISTS policy_change_requests_status_check;
ALTER TABLE policy_change_requests
    ADD CONSTRAINT policy_change_requests_status_check
    CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED', 'ACTIVE'));

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'policy_change_requests_dual_control_chk'
    ) THEN
        ALTER TABLE policy_change_requests
            ADD CONSTRAINT policy_change_requests_dual_control_chk
            CHECK (approved_by IS NULL OR approved_by <> proposed_by);
    END IF;
END $$;

-- 5. P0-05: Request-bound idempotency registry.
CREATE TABLE IF NOT EXISTS idempotency_keys (
    tenant_id           TEXT NOT NULL,
    scope               TEXT NOT NULL,
    actor_id            TEXT NOT NULL,
    idempotency_key     TEXT NOT NULL,
    request_fingerprint TEXT NOT NULL,
    status              TEXT NOT NULL CHECK (status IN ('IN_PROGRESS', 'COMPLETED')),
    status_code         INTEGER,
    response_json       JSONB,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at          TIMESTAMPTZ NOT NULL DEFAULT (now() + INTERVAL '24 hours'),
    PRIMARY KEY (tenant_id, scope, idempotency_key)
);

CREATE INDEX IF NOT EXISTS idempotency_keys_expires_idx
    ON idempotency_keys (expires_at);

ALTER TABLE investigations
    ADD COLUMN IF NOT EXISTS request_fingerprint TEXT;

-- 6. P0-01: Durable job claim fields & indexes.
ALTER TABLE investigation_jobs
    ADD COLUMN IF NOT EXISTS job_type TEXT NOT NULL DEFAULT 'run_investigation';
ALTER TABLE investigation_jobs
    ADD COLUMN IF NOT EXISTS request_fingerprint TEXT;

CREATE INDEX IF NOT EXISTS investigation_jobs_claimable_idx
    ON investigation_jobs (status, next_retry_at, created_at)
    WHERE status = 'QUEUED';

-- 7. P0-06: Private vs shared event deduplication namespace.
ALTER TABLE market_events
    ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'default';
ALTER TABLE market_events
    ADD COLUMN IF NOT EXISTS visibility_scope TEXT NOT NULL DEFAULT 'tenant_private';
ALTER TABLE market_events
    ADD COLUMN IF NOT EXISTS dedupe_namespace TEXT NOT NULL DEFAULT 'default';

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'market_events_visibility_scope_chk'
    ) THEN
        ALTER TABLE market_events
            ADD CONSTRAINT market_events_visibility_scope_chk
            CHECK (visibility_scope IN ('public_shared', 'tenant_private'));
    END IF;
END $$;

UPDATE market_events
SET dedupe_namespace = CASE
    WHEN visibility_scope = 'public_shared' THEN '__public__'
    ELSE tenant_id
END
WHERE dedupe_namespace = 'default' AND tenant_id <> 'default';

ALTER TABLE market_events
    DROP CONSTRAINT IF EXISTS market_events_idempotency_key_key;

CREATE UNIQUE INDEX IF NOT EXISTS market_events_ns_idempotency_idx
    ON market_events (dedupe_namespace, idempotency_key);

-- 8. BE-13: Transactional outbox for durable notification/event delivery.
CREATE TABLE IF NOT EXISTS outbox_events (
    outbox_id      TEXT PRIMARY KEY,
    tenant_id      TEXT NOT NULL,
    event_type     TEXT NOT NULL,
    dedupe_key     TEXT NOT NULL UNIQUE,
    payload_json   JSONB NOT NULL,
    status         TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'PUBLISHED', 'FAILED')),
    attempts       INTEGER NOT NULL DEFAULT 0,
    next_retry_at  TIMESTAMPTZ,
    last_error     TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    published_at   TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS outbox_events_pending_idx
    ON outbox_events (status, next_retry_at, created_at)
    WHERE status = 'PENDING';

-- 9. P0-02: Tenant context helper & Row-Level Security (fail-closed when app.tenant_id is unset).
-- No spoofable app.rls_bypass GUC is permitted in policies.
CREATE OR REPLACE FUNCTION veridict_current_tenant() RETURNS TEXT AS $$
    SELECT NULLIF(current_setting('app.tenant_id', true), '');
$$ LANGUAGE sql STABLE;

-- Narrow SECURITY DEFINER worker claim & stale-job reclaim functions owned by migration role.
CREATE OR REPLACE FUNCTION veridict_claim_next_job(
    p_worker_id TEXT,
    p_lease_seconds INTEGER,
    p_now TIMESTAMPTZ DEFAULT now()
)
RETURNS TABLE (
    job_id TEXT,
    idempotency_key TEXT,
    owner_id TEXT,
    tenant_id TEXT,
    status TEXT,
    attempts INTEGER,
    max_attempts INTEGER,
    request_json JSONB,
    result_investigation_id TEXT,
    error_code TEXT,
    cancel_requested BOOLEAN,
    worker_id TEXT,
    lease_expires_at TIMESTAMPTZ,
    heartbeat_at TIMESTAMPTZ,
    fencing_token BIGINT,
    next_retry_at TIMESTAMPTZ,
    status_history_json JSONB,
    job_type TEXT,
    request_fingerprint TEXT,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_job_id TEXT;
BEGIN
    SELECT j.job_id INTO v_job_id
    FROM investigation_jobs j
    WHERE j.status = 'QUEUED'
      AND j.cancel_requested = FALSE
      AND (j.next_retry_at IS NULL OR j.next_retry_at <= p_now)
    ORDER BY j.created_at ASC
    FOR UPDATE SKIP LOCKED
    LIMIT 1;

    IF v_job_id IS NULL THEN
        RETURN;
    END IF;

    RETURN QUERY
    UPDATE investigation_jobs j
    SET status = 'RUNNING',
        attempts = j.attempts + 1,
        worker_id = p_worker_id,
        fencing_token = j.fencing_token + 1,
        heartbeat_at = p_now,
        lease_expires_at = p_now + make_interval(secs => GREATEST(1, p_lease_seconds)),
        next_retry_at = NULL,
        status_history_json = j.status_history_json || jsonb_build_array(
            jsonb_build_object(
                'status', 'RUNNING',
                'detail', format('claimed by %s attempt=%s fence=%s', p_worker_id, j.attempts + 1, j.fencing_token + 1),
                'at', p_now
            )
        ),
        updated_at = p_now
    WHERE j.job_id = v_job_id
    RETURNING
        j.job_id, j.idempotency_key, j.owner_id, j.tenant_id, j.status,
        j.attempts, j.max_attempts, j.request_json, j.result_investigation_id,
        j.error_code, j.cancel_requested, j.worker_id, j.lease_expires_at,
        j.heartbeat_at, j.fencing_token, j.next_retry_at, j.status_history_json,
        j.job_type, j.request_fingerprint, j.created_at, j.updated_at;
END;
$$;

CREATE OR REPLACE FUNCTION veridict_reclaim_stale_jobs(
    p_now TIMESTAMPTZ DEFAULT now()
)
RETURNS TABLE (
    job_id TEXT,
    tenant_id TEXT,
    new_status TEXT,
    attempts INTEGER
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    rec RECORD;
    v_new_status TEXT;
    v_next_retry TIMESTAMPTZ;
    v_detail TEXT;
    v_backoff INTEGER;
BEGIN
    FOR rec IN
        SELECT j.job_id, j.tenant_id, j.attempts, j.max_attempts
        FROM investigation_jobs j
        WHERE j.status = 'RUNNING'
          AND j.lease_expires_at IS NOT NULL
          AND j.lease_expires_at <= p_now
        FOR UPDATE SKIP LOCKED
    LOOP
        IF rec.attempts >= rec.max_attempts THEN
            v_new_status := 'REQUIRES_RECOVERY';
            v_next_retry := NULL;
            v_detail := 'lease_expired_dead_letter';
        ELSE
            v_backoff := LEAST(60, CAST(POWER(2, GREATEST(0, rec.attempts)) AS INTEGER));
            v_new_status := 'QUEUED';
            v_next_retry := p_now + make_interval(secs => v_backoff);
            v_detail := format('lease_expired_reclaimed_backoff_%ss', v_backoff);
        END IF;

        UPDATE investigation_jobs j
        SET status = v_new_status,
            worker_id = NULL,
            lease_expires_at = NULL,
            next_retry_at = v_next_retry,
            status_history_json = j.status_history_json || jsonb_build_array(
                jsonb_build_object(
                    'status', v_new_status,
                    'detail', v_detail,
                    'at', p_now
                )
            ),
            updated_at = p_now
        WHERE j.job_id = rec.job_id;

        job_id := rec.job_id;
        tenant_id := rec.tenant_id;
        new_status := v_new_status;
        attempts := rec.attempts;
        RETURN NEXT;
    END LOOP;
END;
$$;

-- Enable RLS on tenant-private tables (non-owner runtime roles must set app.tenant_id).
ALTER TABLE investigations ENABLE ROW LEVEL SECURITY;
ALTER TABLE investigation_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE market_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE idempotency_keys ENABLE ROW LEVEL SECURITY;
ALTER TABLE outbox_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE approval_actions ENABLE ROW LEVEL SECURITY;
ALTER TABLE evidence_sets ENABLE ROW LEVEL SECURITY;
ALTER TABLE model_assessments ENABLE ROW LEVEL SECURITY;
ALTER TABLE calculation_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE replay_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE notification_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE notification_prefs ENABLE ROW LEVEL SECURITY;
ALTER TABLE notification_watchlist ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'investigations' AND policyname = 'investigations_tenant_isolation') THEN
        CREATE POLICY investigations_tenant_isolation ON investigations
            USING (tenant_id = veridict_current_tenant())
            WITH CHECK (tenant_id = veridict_current_tenant());
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'investigation_jobs' AND policyname = 'investigation_jobs_tenant_isolation') THEN
        CREATE POLICY investigation_jobs_tenant_isolation ON investigation_jobs
            USING (tenant_id = veridict_current_tenant())
            WITH CHECK (tenant_id = veridict_current_tenant());
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'market_events' AND policyname = 'market_events_tenant_isolation') THEN
        CREATE POLICY market_events_tenant_isolation ON market_events
            USING (visibility_scope = 'public_shared' OR tenant_id = veridict_current_tenant())
            WITH CHECK (visibility_scope = 'public_shared' OR tenant_id = veridict_current_tenant());
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'idempotency_keys' AND policyname = 'idempotency_keys_tenant_isolation') THEN
        CREATE POLICY idempotency_keys_tenant_isolation ON idempotency_keys
            USING (tenant_id = veridict_current_tenant())
            WITH CHECK (tenant_id = veridict_current_tenant());
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'outbox_events' AND policyname = 'outbox_events_tenant_isolation') THEN
        CREATE POLICY outbox_events_tenant_isolation ON outbox_events
            USING (tenant_id = veridict_current_tenant())
            WITH CHECK (tenant_id = veridict_current_tenant());
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'approval_actions' AND policyname = 'approval_actions_tenant_isolation') THEN
        CREATE POLICY approval_actions_tenant_isolation ON approval_actions
            USING (EXISTS (SELECT 1 FROM investigations i WHERE i.investigation_id = approval_actions.investigation_id AND i.tenant_id = veridict_current_tenant()))
            WITH CHECK (EXISTS (SELECT 1 FROM investigations i WHERE i.investigation_id = approval_actions.investigation_id AND i.tenant_id = veridict_current_tenant()));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'evidence_sets' AND policyname = 'evidence_sets_tenant_isolation') THEN
        CREATE POLICY evidence_sets_tenant_isolation ON evidence_sets
            USING (EXISTS (SELECT 1 FROM investigations i WHERE i.investigation_id = evidence_sets.investigation_id AND i.tenant_id = veridict_current_tenant()))
            WITH CHECK (EXISTS (SELECT 1 FROM investigations i WHERE i.investigation_id = evidence_sets.investigation_id AND i.tenant_id = veridict_current_tenant()));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'model_assessments' AND policyname = 'model_assessments_tenant_isolation') THEN
        CREATE POLICY model_assessments_tenant_isolation ON model_assessments
            USING (EXISTS (SELECT 1 FROM investigations i WHERE i.investigation_id = model_assessments.investigation_id AND i.tenant_id = veridict_current_tenant()))
            WITH CHECK (EXISTS (SELECT 1 FROM investigations i WHERE i.investigation_id = model_assessments.investigation_id AND i.tenant_id = veridict_current_tenant()));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'calculation_runs' AND policyname = 'calculation_runs_tenant_isolation') THEN
        CREATE POLICY calculation_runs_tenant_isolation ON calculation_runs
            USING (EXISTS (SELECT 1 FROM investigations i WHERE i.investigation_id = calculation_runs.investigation_id AND i.tenant_id = veridict_current_tenant()))
            WITH CHECK (EXISTS (SELECT 1 FROM investigations i WHERE i.investigation_id = calculation_runs.investigation_id AND i.tenant_id = veridict_current_tenant()));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'replay_runs' AND policyname = 'replay_runs_tenant_isolation') THEN
        CREATE POLICY replay_runs_tenant_isolation ON replay_runs
            USING (EXISTS (SELECT 1 FROM investigations i WHERE i.investigation_id = replay_runs.original_investigation_id AND i.tenant_id = veridict_current_tenant()))
            WITH CHECK (EXISTS (SELECT 1 FROM investigations i WHERE i.investigation_id = replay_runs.original_investigation_id AND i.tenant_id = veridict_current_tenant()));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'notification_events' AND policyname = 'notification_events_tenant_isolation') THEN
        CREATE POLICY notification_events_tenant_isolation ON notification_events
            USING (tenant_id = veridict_current_tenant())
            WITH CHECK (tenant_id = veridict_current_tenant());
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'notification_prefs' AND policyname = 'notification_prefs_tenant_isolation') THEN
        CREATE POLICY notification_prefs_tenant_isolation ON notification_prefs
            USING (tenant_id = veridict_current_tenant())
            WITH CHECK (tenant_id = veridict_current_tenant());
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'notification_watchlist' AND policyname = 'notification_watchlist_tenant_isolation') THEN
        CREATE POLICY notification_watchlist_tenant_isolation ON notification_watchlist
            USING (tenant_id = veridict_current_tenant())
            WITH CHECK (tenant_id = veridict_current_tenant());
    END IF;
END $$;

-- Least-privilege grants for veridict_app.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'veridict_app') THEN
        GRANT SELECT, INSERT, UPDATE ON policy_registry_state, idempotency_keys, outbox_events TO veridict_app;
        GRANT DELETE ON idempotency_keys TO veridict_app;
        REVOKE DELETE, TRUNCATE ON policy_registry_state, outbox_events FROM veridict_app;
        GRANT EXECUTE ON FUNCTION veridict_current_tenant() TO veridict_app;
        GRANT EXECUTE ON FUNCTION veridict_claim_next_job(TEXT, INTEGER, TIMESTAMPTZ) TO veridict_app;
        GRANT EXECUTE ON FUNCTION veridict_reclaim_stale_jobs(TIMESTAMPTZ) TO veridict_app;
    END IF;
END $$;
