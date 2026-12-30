# VERIDICT — Configuration Reference

Copy `.env.example` to `.env` before starting locally. Never commit `.env` or real secrets.

## Required Secrets (Non-Demo / Production)
| Variable | Purpose | Failure Behavior |
|---|---|---|
| `POSTGRES_PASSWORD` | Password for migration/owner PostgreSQL role | Compose fails / migration fails |
| `MIGRATION_DATABASE_URL` | Admin/owner DSN used **only** by `packages/db/migrate.py` | Migration refuses to run |
| `DATABASE_URL` | Least-privilege runtime DSN (`veridict_runtime`, `rolsuper=f, rolbypassrls=f`) | API `/ready` returns `503` |
| `VERIDICT_SESSION_SECRET` | Session signing/entropy check | Rejected by `validate_required_secrets` in prod |
| `VERIDICT_AUDIT_SIGNING_KEY` | HMAC checkpoint signing key (never stored in DB) | Checkpoint signing disabled if unset |

## Modes & Core Runtime
| Variable | Default | Notes |
|---|---|---|
| `VERIDICT_ENV` | `development` | `development` \| `test` \| `production`. Cassette mode & loopback auth bypass are forbidden in `production`. |
| `VERIDICT_AUTH_DISABLED_LOOPBACK_DEV` | `false` | Dev loopback-only convenience; rejected outside `development` or non-loopback bind host. |
| `VERIDICT_DB_POOL_SIZE` | `4` | Bounded connection pool (`1..10`). |
| `VERIDICT_DB_STATEMENT_TIMEOUT_MS` | `5000` | Per-connection Postgres statement timeout. |
| `VERIDICT_JOB_LEASE_SECONDS` | `60` | Durable worker lease duration (`services/worker/main.py`). |
| `VERIDICT_WORKER_POLL_SECONDS` | `1.0` | Worker queue poll interval. |
| `VERIDICT_CORS_ORIGINS` | `http://127.0.0.1:5173,http://localhost:5173` | Wildcard `*` forbidden. |

## Retrieval, AI & Ingestion

For offline inference, select `VERIDICT_LLM_PROVIDER_CHAIN=llama_cpp` (or `ollama`) and set `VERIDICT_LOCAL_LLM_URL` to a loopback origin. A single-provider chain excludes both cloud providers and cassettes. `VERIDICT_SEVERITY_METHOD=llm_raw` is the release default; `global_median` is an opt-in hypothetical scenario prior for eligible model assessments. See the [local benchmark](eval_report.local_ai.md) for measured tradeoffs and the CPU profile.
| Variable | Default | Notes |
|---|---|---|
| `VERIDICT_LLAMA_DIR` | `%LOCALAPPDATA%\veridict\llama-b13812` | Stable directory for optional local `llama-server.exe` binary (never a temp folder). |
| `VERIDICT_LOCAL_LLM_URL` | *(unset)* | Optional loopback-only `llama.cpp` / `ollama` endpoint (e.g., `http://127.0.0.1:11435`). |
| `VERIDICT_LOCAL_LLM_MODEL` | `veridict-local` | Model alias served by local `llama-server`. |
| `VERIDICT_REQUIRE_PRIVILEGED_MFA` | `true` in `production` (`false` in dev unless set) | Enforces TOTP MFA enrollment + recent step-up on `approver`/`admin` privileged routes. |
| `VERIDICT_USE_RERANKER` | `false` | Opt-in cross-encoder reranking (`ms-marco-MiniLM-L-6-v2`); disabled by default after tune ablation. |
| `GROQ_API_KEY` | *(unset)* | Optional for offline tests or client-side demo UI. |
| `GROQ_MODEL` | `openai/gpt-oss-20b` | Primary model ID. |
| `VERIDICT_LLM_PROVIDER_CHAIN` | `cassette,groq,openrouter` | Must be `cassette` in eval mode; forbidden in `production`. |
| `VERIDICT_LLM_MAX_TOKENS` | `2048` | Sized for reasoning tokens + JSON body. |
| `VERIDICT_SCOUT_TOP_K` | `3` | Adaptive per-issuer chunk retrieval limit (`1..10`, `AI-02`). |
| `VERIDICT_RERANK_MIN_SCORE` | `-9.0` | Calibrated cross-encoder cutoff (`ms-marco-MiniLM-L-6-v2`). |
| `SEC_USER_AGENT` | *(unset)* | Required by SEC EDGAR (`Name email@domain.com`) for `tools/ingest_edgar.py`. |

## Security & Observability
| Variable | Default | Notes |
|---|---|---|
| `VERIDICT_METRICS_ENABLED` | `false` | Exposes `/metrics` only when enabled + token/admin auth. |
| `VERIDICT_METRICS_TOKEN` | *(unset)* | Bearer token required for `/metrics` scraper access. |
| `VERIDICT_MCP_ROLE` | `viewer` | Stdio MCP forbids `approver`/`admin`; `analyst` requires `VERIDICT_MCP_ALLOW_ANALYST=1`. |
