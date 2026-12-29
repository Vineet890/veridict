-- Additive migration 0013: Durable UTC-window tenant quotas (SEC-02).
-- Enforces PostgreSQL RLS using veridict_current_tenant() (no bypass GUC).

CREATE TABLE IF NOT EXISTS tenant_quota_usage (
    tenant_id           TEXT NOT NULL,
    utc_day             DATE NOT NULL,
    investigations_used INTEGER NOT NULL DEFAULT 0 CHECK (investigations_used >= 0),
    active_jobs         INTEGER NOT NULL DEFAULT 0 CHECK (active_jobs >= 0),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, utc_day)
);

ALTER TABLE tenant_quota_usage ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE tablename = 'tenant_quota_usage' AND policyname = 'tenant_quota_usage_isolation'
    ) THEN
        CREATE POLICY tenant_quota_usage_isolation ON tenant_quota_usage
            USING (tenant_id = veridict_current_tenant())
            WITH CHECK (tenant_id = veridict_current_tenant());
    END IF;
END $$;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'veridict_app') THEN
        GRANT SELECT, INSERT, UPDATE ON tenant_quota_usage TO veridict_app;
        REVOKE DELETE, TRUNCATE ON tenant_quota_usage FROM veridict_app;
    END IF;
END $$;
