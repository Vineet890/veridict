## Summary
- Root cause / change description:
- Affected layers (`packages/`, `services/`, `migrations/`, `frontend/`, `docs/`):

## Migration & Security Impact
- [ ] No already-applied SQL migration was edited (additive only).
- [ ] All tenant-private DB queries use `pooled_connection(tenant_id=...)` under RLS.
- [ ] No secrets, `.env`, DB dumps, or personal portfolio data committed.
- [ ] Evaluation labels, CI checks, and security assertions were not weakened.

## Verification Evidence
- Offline tests (`uv run pytest -m "not integration"`):
- Integration tests (`uv run pytest -m integration -k "not test_load_test_10_users_30s"`):
- Lint / SAST (`ruff`, `bandit -ll`):
- Frontend (`npm run build` / `node --experimental-strip-types --test tests/money.test.mjs`):
