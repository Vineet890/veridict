<div align="center">

# VERIDICT

**Local-first agentic AI platform for evidence-grounded financial risk investigations, deterministic scenario analysis, and auditable human governance.**

[![CI](https://github.com/Vineet890/veridict/actions/workflows/ci.yml/badge.svg)](https://github.com/Vineet890/veridict/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-black.svg)](LICENSE)
[![Python 3.13](https://img.shields.io/badge/Python-3.13-black.svg)](pyproject.toml)
[![PostgreSQL 17](https://img.shields.io/badge/PostgreSQL-17%20%2B%20pgvector-black.svg)](docker-compose.yml)
[![React 19](https://img.shields.io/badge/React-19-black.svg)](frontend/package.json)

<br />

<img src="assets/hero.gif" alt="VERIDICT dashboard walkthrough showing landing page, investigations workbench, cited case review, and audit ledger verification" width="100%" />

</div>

## Overview

Financial risk teams review incoming news against regulatory filings under strict audit requirements. Generic chat wrappers blur model speculation with financial math and allow untrusted text to influence decisions.

VERIDICT separates text interpretation from decision authority:

- **Models interpret untrusted text only.** LLMs receive sanitized headlines and `<untrusted_evidence>` passages — never portfolio holdings, prices, tools, or approval permissions.
- **Deterministic code owns the boundary.** Pydantic schema validation, citation allowlists, claim contradiction checks, `Decimal` exposure math (`ROUND_HALF_EVEN`), versioned policy evaluation, RBAC, and SHA-256 hash-chained audit logging execute outside the model.
- **Human governance is mandatory.** No investigation auto-approves; privileged actions enforce maker/checker separation of duties and optional/production-default TOTP MFA step-up.

VERIDICT is a local-first risk investigation platform — not an automated trading system, execution venue, or investment advisor.

## Key Engineering Highlights

- **Bounded LangGraph pipeline** (`packages/core/agents.py`): `Scout → Quant → Critic` workflow with issuer disambiguation, cross-company isolation, and deterministic `abstain:no-evidence` when indexed filings are absent.
- **Hybrid RAG on PostgreSQL** (`packages/db/search.py`): `pgvector` cosine search + full-text search fused via Reciprocal Rank Fusion (`k=60`, `BAAI/bge-small-en-v1.5`). Cross-encoder reranking (`ms-marco-MiniLM-L-6-v2`) stays opt-in (`VERIDICT_USE_RERANKER=false`).
- **Offline CPU inference** (`packages/core/llm.py`): Loopback-only `llama.cpp` (`Qwen2.5-1.5B-Instruct` Q4_K_M) and optional `ollama` adapters alongside optional remote providers (`groq`, `openrouter`). Missing or stopped models degrade explicitly to abstention.
- **Claim verification & eligibility** (`packages/core/claim_verify.py`, `abstention.py`): Deterministic checks catch invalid citations, negation flips, and percentage/year/currency/issuer contradictions (`5.0 ms` CPU); structured 10-state eligibility taxonomy separates retrieval gaps, conflicts, rate limits, and model abstentions.
- **Durable execution & tenant isolation** (`services/worker/main.py`, `migrations/`): PostgreSQL `FOR UPDATE SKIP LOCKED` job queue with monotonic fencing tokens, lease heartbeats, fail-closed Row-Level Security (`veridict_runtime`, non-superuser, non-`BYPASSRLS`), and transactional outbox.
- **Identity, audit & exact replay** (`packages/core/local_mfa.py`, `local_ed25519.py`, `replay.py`): Argon2id hashing, HttpOnly cookie + CSRF sessions, RFC 6238 TOTP MFA with hashed recovery codes and persisted replay protection, append-only audit triggers, local Ed25519 checkpoint signing, and zero-LLM exact replay from immutable execution manifests.
- **React 19 workbench** (`frontend/`): Obsidian Dark / Alabaster Light themes, `BigInt` decimal formatting, CSV portfolio import, tenant/actor-scoped durable job recovery across refreshes, live SSE notifications, and an offline client-side demo mode.

## Quickstart

**Prerequisites:** Python `3.13`, [`uv`](https://docs.astral.sh/uv/), Node.js `22`, and Docker Desktop / Engine. No paid API keys or cloud accounts are required.

### Option A — Immediate frontend demo (no backend required)

```bash
cd frontend
npm ci
npm run dev
```

Open `http://127.0.0.1:5173` and select **Enter Platform**. This mode uses client-side sample fixtures and makes zero `/api/events` calls.

### Option B — Full local stack (PostgreSQL, Redis, API, worker, UI)

Initial setup requires internet access once to install dependencies, pull container images, cache `BAAI/bge-small-en-v1.5`, and download SEC EDGAR filings. Afterward, local operation runs offline.

```bash
cp .env.example .env                    # PowerShell: Copy-Item .env.example .env
# Edit .env: set POSTGRES_PASSWORD, MIGRATION_DATABASE_URL, DATABASE_URL,
# VERIDICT_SESSION_SECRET, VERIDICT_AUDIT_SIGNING_KEY, and SEC_USER_AGENT.

docker volume create veridict_pgdata    # Required once on a fresh clone (external volume)
docker compose up -d db redis

uv sync --frozen
uv run python -m packages.db.migrate
uv run python scripts/provision_runtime_role.py
uv run python scripts/provision_admin.py

# Load real SEC EDGAR 10-K Item 1A filings (8 issuers, 810 chunks) + gov RSS headlines
uv run python -m tools.ingest_edgar
uv run python -m tools.ingest_news --limit 10
```

Start the three local processes in separate terminals:

```bash
# Terminal 1 — FastAPI control plane
uv run uvicorn services.api.main:app --host 127.0.0.1 --port 8000

# Terminal 2 — Standalone durable job worker
uv run python -m services.worker.main

# Terminal 3 — React dashboard
cd frontend && npm ci && npm run dev
```

- **Privileged MFA**: In `.env`, `VERIDICT_REQUIRE_PRIVILEGED_MFA=true` enforces TOTP enrollment and step-up verification for `approver`/`admin` actions (`POST /auth/mfa/enroll` → `/confirm`). Set `false` only for temporary local convenience.
- **Offline CPU LLM**: To run genuine local generation without remote APIs, follow the pinned `llama.cpp` + `Qwen2.5-1.5B-Instruct` setup (configurable `VERIDICT_LLAMA_DIR`, SHA-256 checks, restart notes) in [docs/eval_report.local_ai.md](docs/eval_report.local_ai.md#reproduce-the-offline-investigation-on-windows). Stopping `llama-server` degrades investigations cleanly to abstention while all non-LLM features stay online.
- **Containerized stack**: `docker compose -f docker-compose.prod.yml up --build -d` runs `db`, `redis`, `migrate`, `api`, `worker`, and unprivileged Nginx `frontend` on port `8080` with persistent `veridict_prod_keys` storage for local Ed25519 keys. Remote `GROQ_API_KEY` is optional. See [docs/PROD_PROOF.md](docs/PROD_PROOF.md) and optional observability/TLS profiles in `docker-compose.selfhosted.yml`.

## Architecture & Lifecycle

<p align="center">
  <img src="assets/architecture.svg" alt="VERIDICT system architecture showing FastAPI, standalone worker, bounded LangGraph pipeline, untrusted LLM boundary, deterministic verification, PostgreSQL pgvector, Redis, and human approval gate" width="100%" />
</p>

1. An analyst submits a headline and user-provided portfolio (`user-provided (not market data)`). The API writes an idempotent durable job to PostgreSQL.
2. The standalone worker claims the job via `FOR UPDATE SKIP LOCKED` with a monotonic fencing token and runs `Scout → Quant → Critic`.
3. `Scout` resolves entities and retrieves cited SEC 10-K / gov RSS passages via hybrid RRF (opt-in cross-encoder reranking is off by default). Missing evidence deterministically abstains.
4. `Quant` invokes the configured local or optional remote model with untrusted text only and strict JSON output constraints.
5. `Critic` validates schema and citations, runs deterministic contradiction checks, computes hypothetical exposure in `Decimal`, and evaluates versioned policy.
6. Flagged or material cases route to an independent human `approver` (maker/checker SoD + optimistic locking). All state transitions append to the SHA-256 hash-chained audit ledger and support zero-LLM exact replay.

### Interface Previews

| Investigations Workbench (Sample / Live Mode) | Cited Case Review & Exposure |
| :---: | :---: |
| <img src="assets/screenshots/investigations-dark.png" alt="Investigations workbench showing table, watchlist, and exposure breakdown" width="460" /> | <img src="assets/screenshots/detail-dark.png" alt="Case detail view displaying cited SEC EDGAR passage, policy rationale, and directional exposure" width="460" /> |

Additional light-mode, landing, audit verification, and mobile screenshots are in [docs/DEMO.md](docs/DEMO.md).

## Selected Verification & Evaluation Results

Structured JSON compliance, retrieval recall, claim grounding, replay correctness, and security containment are tracked separately so format validity is never conflated with analytical accuracy.

| Category | Metric | Result | Scope / Report |
| --- | --- | --- | --- |
| Retrieval (`hybrid_rrf_20`) | Recall@3 / Hit@3 / MRR@10 | `25.42%` / `75.00%` / `0.6069` | Frozen `held_out` (`N=16` labeled, max `R@3=62.5%`) · [local AI report](docs/eval_report.local_ai.md) |
| Local LLM format | Valid structured JSON | `20/20` (no fallbacks/cassettes) | `Qwen2.5-1.5B-Instruct` Q4_K_M, CPU-only · [local AI report](docs/eval_report.local_ai.md) |
| Claim grounding | Passed deterministic Critic | `3/16` (`11` contradicted, `2` neutral) | Same `held_out` numerical outputs · [local AI report](docs/eval_report.local_ai.md) |
| Exact replay & audit | Manifest replay / hash chain | `24/24` exact, ledger valid | Zero LLM calls on replay · [local AI report](docs/eval_report.local_ai.md) |
| Scenario baselines | MAE (`tune_global_median` vs `0.05`) | `0.0103` vs `0.0134` | `held_out` (`N=16`, hypothetical midpoints) · [BENCHMARKS.md](docs/BENCHMARKS.md) |
| Advisory injection screen | `deepset` regression TPR / FPR | `22/44` (`50.0%`) / `0/56` (`0.0%`) | `N=100`, advisory only; containment primary · [BENCHMARKS.md](docs/BENCHMARKS.md) |
| Resource footprint | Combined peak app + model RSS | `1.93 GiB` (`1,977 MiB`) | `588 MiB` app + `1,624 MiB` model sampled separately (16 GB laptop) |
| Backup & restore drill | Full schema+data restore | `8.59 MB`, `1.74 s`, 10/10 tables | `SAME_MACHINE_LOCAL_ONLY` · `scripts/verify_full_restore_drill.py` |
| CI pipeline | All 8 GitHub Actions jobs | Passing (`1e788a5`) | [run #52729806353](https://github.com/Vineet890/veridict/actions/runs/52729806353) (includes `browser-e2e` & `backend-load-test`) |

Experimental NLI (`nli-MiniLM2-L6-H768`), DistilBERT injection (`distilbert-prompt-injection`), and cross-encoder reranking models are excluded from production defaults. `123` source-backed annotation candidates in `data/financial_review_candidates.jsonl` await independent human review and are not counted as scored ground truth.

```bash
# Common verification commands
uv run pytest -m "not integration and not e2e" -q --strict-markers
uv run pytest -m integration -k "not test_load_test_10_users_30s" -q
uv run pytest tests/e2e/test_browser_e2e.py -v --strict-markers
uvx ruff check packages services tests scripts && uvx bandit -r packages services -ll
cd frontend && npm run build
```

## Technology Stack

| Layer | Technologies |
| --- | --- |
| AI & Retrieval | LangGraph, `sentence-transformers` (`BAAI/bge-small-en-v1.5`), `pgvector`, PostgreSQL FTS (RRF), `llama.cpp` (`Qwen2.5-1.5B-Instruct` GGUF), optional Groq/OpenRouter/Ollama |
| Backend & Worker | Python 3.13, FastAPI, Pydantic v2, `psycopg` v3, Argon2id, RFC 6238 TOTP, Ed25519 (`cryptography`), OpenTelemetry |
| Storage | PostgreSQL 17 (`pgvector`, RLS, append-only triggers), Redis 7 (cache & optional rate limits) |
| Frontend | React 19, TypeScript, Vite 6, Tailwind CSS v4, Playwright Chromium |
| Tooling & Security | `uv`, Docker Compose, GitHub Actions, `ruff`, `bandit`, `pip-audit`, `gitleaks`, Trivy, Locust, stdio MCP |

## Repository Structure

```text
packages/     # Core pipeline, RAG, claim verification, Decimal math, MFA, Ed25519, DB adapters
services/     # FastAPI API (services/api), durable worker (services/worker), stdio MCP (services/mcp)
frontend/     # React 19 dashboard, BigInt money helpers, durable job recovery, Node tests, Nginx image
migrations/   # Ordered additive SQL migrations & least-privilege roles (0001–0014)
scripts/      # Provisioning, ctl runner, backup/restore, checkpoints, maintenance, eval & benchmark CLIs
tools/        # SEC EDGAR 10-K & government RSS ingestion CLIs
data/         # Evaluation splits, deterministic benchmarks, and pending review candidates
tests/        # Unit, containment, real Postgres/Redis integration, Locust load, Playwright E2E
docs/         # Architecture, system card, benchmarks, runbooks, threat model, interview guide
assets/       # Architecture SVG, hero GIF, and product screenshots
```

## Documentation Index

| Document | Contents |
| --- | --- |
| [docs/architecture.md](docs/architecture.md) · [docs/DATABASE_ARCHITECTURE.md](docs/DATABASE_ARCHITECTURE.md) | System layers, schema, RLS, triggers, audit design |
| [docs/SYSTEM_CARD.md](docs/SYSTEM_CARD.md) · [docs/BENCHMARKS.md](docs/BENCHMARKS.md) | Provenance, intended use, evaluation tables, ablation results |
| [docs/eval_report.local_ai.md](docs/eval_report.local_ai.md) · [docs/eval_report.heldout.md](docs/eval_report.heldout.md) | Local offline inference & historical held-out reports |
| [docs/CONFIGURATION.md](docs/CONFIGURATION.md) · [docs/DEMO.md](docs/DEMO.md) · [docs/RUNBOOK.md](docs/RUNBOOK.md) | Env reference, repeatable demo, extra screenshots, operations |
| [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md) · [docs/SECURITY.md](docs/SECURITY.md) | Trust boundaries, STRIDE mitigations, per-CVE register |
| [docs/PROD_PROOF.md](docs/PROD_PROOF.md) · [docs/DISASTER_RECOVERY.md](docs/DISASTER_RECOVERY.md) | Container verification and local encrypted backup/restore |
| [docs/RELEASE_GATES.md](docs/RELEASE_GATES.md) · [docs/engineering/REMEDIATION_MATRIX.md](docs/engineering/REMEDIATION_MATRIX.md) | CI gates, requirement tracking, [RESIDUAL_RISKS.md](docs/engineering/RESIDUAL_RISKS.md) |
| [docs/INTERVIEW_GUIDE.md](docs/INTERVIEW_GUIDE.md) | Code walkthrough, architecture trade-offs, Q&A |

## Scope & Limitations

VERIDICT is engineered for **local-first portfolio and decision-support evaluation** — not independently certified financial production deployment.

- Portfolio prices are user-provided (`not market data`).
- Scenario estimates are hypothetical inputs to human review, not calibrated market forecasts.
- Small local models exhibit material grounding gaps (`3/16` passing deterministic Critic checks on `held_out`); external human review of the `123` candidate anchors remains open.
- Recognized issuers (`50+`) exceed locally indexed filings (`8` issuers, `810` chunks); unloaded issuers abstain deterministically.
- External HSM/KMS, independent S3 Object Lock WORM, commercial OIDC/SAML IdPs, public CA TLS, off-host PITR/DR, third-party penetration testing, and multi-host HA remain optional integrations under `VERIDICT_PROFILE=enterprise_cloud` (which fails closed when unconfigured).

## License

[MIT](LICENSE)
