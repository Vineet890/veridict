# ADR: ARGUS → VERIDICT Rename

- **Former name**: ARGUS · **New name**: VERIDICT (brand), `veridict` (slugs/ids/env prefix `VERIDICT_`)
- **Date**: 2026-12-22 · **Scope**: living surfaces only — README, living docs (SYSTEM_CARD, TRACING, LLM_PROVIDER_CHAIN, ADVERSARIAL_EVALS, CLAUDE_DESKTOP_CONFIG, and other non-historical docs), frontend brand, pyproject, FastAPI title/OpenAPI, MCP server name + tool descriptions, CI display names/image tags, compose container/image names, scripts, tests.

## Preserved as ARGUS (historical / physical)

- `docs/engineering_logs/*`, dated decision history, git history — former name retained.
- ~~Physical Postgres identifiers~~ — **migrated 2026-12-22** (see below). Historical engineering logs still reference `argus_*` names.
- `.env` (local secrets file) — untouched; `VERIDICT_*` names are canonical.

## Env shim (REMOVED)

The one-release deprecation window is over: `_apply_env_aliases()` and all `ARGUS_*` fallback handling were deleted from `packages/core/config.py` (chore/shim-removal). `VERIDICT_*` is the only accepted prefix; `ARGUS_*` env vars are now ignored. `tools/verification/*` scripts were updated to emit `VERIDICT_*` names. Historical engineering logs still reference `ARGUS_*`.

## Physical migration (EXECUTED — chore/physical-migration)

Completed via dump/restore on a fresh `veridict_pgdata` volume:

- Database `argus` → `veridict`; bootstrap role `argus` → `veridict_admin`; group role `argus_app` → `veridict_app`; login role `argus_runtime` → `veridict_runtime` (membership preserved: `veridict_runtime IN veridict_app`).
- Volume `argus_pgdata` retired; `veridict_pgdata` (and `veridict_prod_pgdata` in compose.prod) now canonical. Old `argus_pgdata` volume is no longer referenced by compose.
- Dump identifiers rewritten pre-restore (`OWNER TO`, `GRANT ... TO` role names) so the restored catalog is self-consistent under the new names.
- **WORM continuity verified**: `audit_chain_head` last_sequence=252, last_hash=`93f99372eb69d692b90951ab28c436d143c90d38f5c0c6889c771432a7d53a71` — identical before and after migration.
- Migration ledger survived intact: runner reports `Applied migrations: []` on the restored database.
- `tests/integration/test_app_role_privileges.py` now loads `.env` via `load_dotenv()` and uses `veridict_*` DSN defaults — app-role privilege tests exercise the real runtime credentials.
- Post-apply reconciliation (chore/final-argus-removal): migration sources 0002–0010 were edited to `veridict_*` identifiers after they had already been applied. The ledger stores version names only (no checksums), and the live catalog was already renamed by the physical migration, so applied files were safe to reconcile. Fresh installs now create `veridict_app` / `veridict_forbid_*` directly — proven end-to-end on scratch DB `veridict_fresh_proof` (all 10 migrations + `provision_runtime_role.py` + app-role privilege tests green).
