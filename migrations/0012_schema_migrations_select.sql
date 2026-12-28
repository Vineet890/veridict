-- Grant read-only migration compatibility check access to veridict_app.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'veridict_app') THEN
        GRANT SELECT ON schema_migrations TO veridict_app;
        REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON schema_migrations FROM veridict_app;
    END IF;
END $$;
