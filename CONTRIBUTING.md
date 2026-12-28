# Contributing to VERIDICT

Thank you for contributing to VERIDICT.

## Prerequisites
- Python 3.13 + `uv`
- Node.js 22+ + `npm`
- Docker Desktop (for local PostgreSQL 17 + `pgvector` and Redis 7)

## Setup
```bash
cp .env.example .env
# Edit placeholders in .env (never commit .env)
docker compose up -d db redis
uv sync --frozen
uv run python -m packages.db.migrate
uv run python scripts/provision_runtime_role.py
uv run python scripts/provision_admin.py
```

## Coding & Safety Conventions
- **Never edit an already-applied SQL migration.** Add a new numbered migration in `migrations/` (`packages/db/migrate.py` enforces immutable SHA-256 checksums under an advisory lock).
- **Use `Decimal` for monetary math** (`ROUND_HALF_EVEN`), never binary floats.
- **Always scope tenant-private DB queries** using `pooled_connection(tenant_id=...)` so PostgreSQL Row-Level Security stays enforced.
- **Never weaken CI checks, security rules, or evaluation labels** to force green builds.
- Keep commits small, focused, and written in conventional format (`feat:`, `fix:`, `test:`, `docs:`, `ci:`).

## Required Local Checks Before Opening a PR
```bash
uv run pytest -m "not integration"
uv run pytest -m integration -k "not test_load_test_10_users_30s"
uvx ruff check packages services tests scripts
uvx bandit -r packages services -ll
VERIDICT_EVAL_MODE=cassette VERIDICT_LLM_PROVIDER_CHAIN=cassette uv run python scripts/compare_eval_baseline.py
cd frontend && npm run build
```

## Pull Request Expectations
- Explain root cause, affected layers, migration impact (if any), and rollback notes.
- Include actual command outputs or CI links; do not fabricate test results.
- Keep secrets, personal portfolios, and generated dumps out of Git.
