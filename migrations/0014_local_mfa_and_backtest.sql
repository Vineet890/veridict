-- Additive migration 0014: Local TOTP MFA (P0-10/SEC-04) & backtest runs (FIN-08).
-- Preserves all existing tables and rows. Safe to re-run.

CREATE TABLE IF NOT EXISTS user_mfa (
    user_id              TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    secret_b32           TEXT NOT NULL,
    enabled              BOOLEAN NOT NULL DEFAULT FALSE,
    recovery_hashes_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    failed_attempts      INTEGER NOT NULL DEFAULT 0 CHECK (failed_attempts >= 0),
    locked_until         TIMESTAMPTZ,
    last_used_step       BIGINT,
    enrolled_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    confirmed_at         TIMESTAMPTZ
);

ALTER TABLE auth_sessions
    ADD COLUMN IF NOT EXISTS mfa_verified_at TIMESTAMPTZ;

ALTER TABLE auth_sessions
    ADD COLUMN IF NOT EXISTS auth_methods JSONB NOT NULL DEFAULT '["pwd"]'::jsonb;

CREATE TABLE IF NOT EXISTS backtest_runs (
    run_id          TEXT PRIMARY KEY,
    tenant_id       TEXT NOT NULL,
    dataset_version TEXT NOT NULL,
    as_of_cutoff    TIMESTAMPTZ NOT NULL,
    is_synthetic    BOOLEAN NOT NULL DEFAULT TRUE,
    config_json     JSONB NOT NULL,
    metrics_json    JSONB NOT NULL,
    baseline_json   JSONB NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE backtest_runs ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE tablename = 'backtest_runs' AND policyname = 'backtest_runs_tenant_isolation'
    ) THEN
        CREATE POLICY backtest_runs_tenant_isolation ON backtest_runs
            USING (tenant_id = veridict_current_tenant())
            WITH CHECK (tenant_id = veridict_current_tenant());
    END IF;
END $$;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'veridict_app') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON user_mfa TO veridict_app;
        GRANT SELECT, INSERT ON backtest_runs TO veridict_app;
        REVOKE UPDATE, DELETE, TRUNCATE ON backtest_runs FROM veridict_app;
    END IF;
END $$;
