<div align="center">

# VERIDICT

**Evidence-first financial risk investigations with deterministic math, tamper-evident audit logging, and human-only approvals.**

[![CI](https://github.com/Vineet890/veridict/actions/workflows/ci.yml/badge.svg)](https://github.com/Vineet890/veridict/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-black.svg)](LICENSE)
[![Python 3.13](https://img.shields.io/badge/Python-3.13-black.svg)](pyproject.toml)
[![React 19](https://img.shields.io/badge/React-19-black.svg)](frontend/package.json)
[![PostgreSQL 17](https://img.shields.io/badge/PostgreSQL-17%20%2B%20pgvector-black.svg)](docker-compose.yml)

<br />

<img src="assets/hero.gif" alt="VERIDICT dashboard walkthrough showing landing page, investigations workbench, cited case detail, and ledger verification" width="100%" />

</div>

> **Decision-support demonstration — not investment or trading advice.**
> VERIDICT is an evidence and control layer for explainable, replayable risk investigations. It does **not** execute trades, move money, provide investment advice, or claim regulatory certification.

---

## Core Invariant

**AI interprets text; deterministic code owns the decision boundary.**

- The LLM receives only sanitized headline text and `<untrusted_evidence>` chunks — **never** portfolio holdings, prices, or approval authority.
- Every model response passes strict Pydantic v2 validation (`extra="forbid"`, rejecting `str`/`bool` numeric coercion) and a citation allowlist check before downstream math runs.
- Pure `Decimal` arithmetic (`ROUND_HALF_EVEN`), versioned policy evaluation, RBAC authorization, SHA-256 hash-chained audit logging, and human-only sign-off (`APPROVED` / `REJECTED`) live outside the model.

---

## Architecture

```mermaid
flowchart LR
    subgraph Sources["Primary Public Sources"]
        EDGAR["SEC EDGAR 10-K Item 1A<br/>(<=2 req/s, SHA-256 hashed)"]
        RSS["Gov RSS / Atom Feeds<br/>(Fed Press + SEC 8-K)"]
    end

    subgraph Knowledge["1. Knowledge Layer"]
        INGEST["Chunk & Embed<br/>(bge-small-en-v1.5)"]
        PG[("PostgreSQL 17<br/>pgvector + FTS")]
        SEARCH["Hybrid Search (RRF)<br/>+ Cross-Encoder Rerank"]
    end

    subgraph Pipeline["2–3. Bounded Agent Pipeline (LangGraph)"]
        SCOUT["Scout<br/>Entity resolution &<br/>strict issuer filter"]
        QUANT["Quant<br/>LLM directional estimate<br/>(no portfolio access)"]
        CRITIC["Critic<br/>Schema + citation check<br/>& Decimal math"]
    end

    subgraph Governance["4. Governance & Control Plane"]
        POLICY["Versioned Policy Engine<br/>(never auto-approves)"]
        HUMAN["Human Approver Gate<br/>(RBAC + written rationale)"]
        AUDIT[("Append-Only Audit Ledger<br/>SHA-256 chain + triggers")]
    end

    subgraph Delivery["API & Dashboard"]
        API["FastAPI (veridict_runtime)<br/>HttpOnly Cookie + CSRF + SSE"]
        REDIS[("Redis 7<br/>Cache & Rate Limits")]
        UI["React 19 + Vite + Tailwind v4<br/>(Obsidian Dark / Alabaster Light)"]
    end

    EDGAR --> INGEST
    RSS --> INGEST
    INGEST --> PG
    PG --> SEARCH
    UI --> API
    API --> REDIS
    API --> SCOUT
    SEARCH --> SCOUT
    SCOUT --> QUANT
    QUANT --> CRITIC
    CRITIC --> POLICY
    POLICY --> HUMAN
    POLICY --> AUDIT
    HUMAN --> AUDIT
    AUDIT --> API
```

Read the full layer breakdown in [docs/architecture.md](docs/architecture.md) and threat model in [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md).

---

## Interface Walkthrough

| Obsidian Dark — Landing | Alabaster Light — Landing |
| :---: | :---: |
| <img src="assets/screenshots/landing-dark.png" alt="VERIDICT landing page in Obsidian Dark theme" width="480" /> | <img src="assets/screenshots/landing-light.png" alt="VERIDICT landing page in Alabaster Light theme" width="480" /> |

| Investigations Workbench & Exposure Breakdown | Cited Case Review & Directional Exposure |
| :---: | :---: |
| <img src="assets/screenshots/investigations-dark.png" alt="Investigations workbench with table, watchlist, and exposure by severity" width="480" /> | <img src="assets/screenshots/detail-dark.png" alt="Investigation detail showing SEC EDGAR citations, policy rationale, and directional exposure" width="480" /> |

| Audit & System — Chained Ledger Verification | Mobile Responsive (`390×844`) |
| :---: | :---: |
| <img src="assets/screenshots/system-dark.png" alt="Audit and system screen showing verified hash-chained ledger records" width="480" /> | <img src="assets/screenshots/mobile-dark.png" alt="VERIDICT investigations workbench on mobile viewport" width="220" /> |

---

## Key Capabilities

- **Bounded LangGraph Pipeline** (`packages/core/agents.py`): `Scout → Quant → Critic` with context-aware entity disambiguation, zero tools, strict issuer scoping, and deterministic `abstain:no-evidence` when no filing exists for a supported issuer.
- **Hybrid Retrieval & Reranking** (`packages/db/search.py`, `packages/core/reranker.py`): `pgvector` cosine similarity + stopword-filtered PostgreSQL full-text search fused with Reciprocal Rank Fusion (RRF), `BAAI/bge-small-en-v1.5` embeddings, and `cross-encoder/ms-marco-MiniLM-L-6-v2` reranking calibrated from measured real logits (`VERIDICT_RERANK_MIN_SCORE=-9.0`).
- **Deterministic Consequence Math** (`packages/core/portfolio.py`, `policy.py`): Exact `Decimal` exposure math (`consequence-decimal-v1.0`), missing/stale price handling, versioned policy thresholds, and exact replay vs. re-evaluation.
- **Tamper-Evident Audit Ledger** (`packages/core/audit.py`, `migrations/`): Least-privilege runtime DB role (`veridict_runtime` inheriting `NOLOGIN` `veridict_app`), `veridict_forbid_mutation()` triggers, row-locked SHA-256 hash chaining, and external checkpoint signing.
- **Hardened FastAPI Backend** (`services/api/`): `Argon2id` password hashing, revocable Postgres `auth_sessions`, cookie-only browser login (`X-Client-Type: browser` + `HttpOnly` + `SameSite=lax` + CSRF), idempotent async jobs, SSE notifications (`/events/stream`), OpenTelemetry tracing, and read-only stdio MCP server (`services/mcp/server.py`).
- **React 19 Workbench** (`frontend/`): Obsidian Dark & Alabaster Light themes, `Instrument Serif` / `Inter` / `IBM Plex Mono` self-hosted via `@fontsource` under strict `font-src 'self'` CSP (`0` console errors), CSV portfolio import, `localStorage` saved books, slide-over creation drawer (`Esc` support), `⌘K` command palette, `Exposure by issuer` breakdown, and client-side demo sandbox.

---

## Honest Evaluation & Security Results

VERIDICT publishes what works **and** where it fails — full data in [SYSTEM_CARD.md](docs/SYSTEM_CARD.md), [eval_report.live.md](docs/eval_report.live.md), and [eval_report.heldout.md](docs/eval_report.heldout.md).

### Frozen Held-Out Evaluation (`N=24`, real 8-issuer corpus + live `openai/gpt-oss-20b`)

| Split & Prompt | Entity Acc | Citation OK | Correct Abstain | False Abstain | In-Range | Impact MAE | Const `0.05` MAE | Fallback |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `tune` (N=24) · `v1.0` | `100.0%` | `100.0%` | `100.0%` | `50.0%` | `87.5%` | `0.0363` | `0.0153` | `12.5%` |
| `tune` (N=24) · `v1.1` *(rejected)* | `100.0%` | `100.0%` | `100.0%` | `87.5%` | `100.0%` | `0.0425` | `0.0153` | `54.2%` |
| **`held_out` (N=24) · `v1.0`** | **`100.0%`** | **`100.0%`** | **`100.0%`** | **`62.5%`** | **`100.0%`** (`6/6`) | **`0.0200`** | **`0.0134`** | **`25.0%`** |
| `held_out` (N=24) · `v1.1` *(rejected)* | `100.0%` | `100.0%` | `100.0%` | `87.5%` | `100.0%` | `0.0225` | `0.0134` | `45.8%` |

- **Impact is directional, not calibrated**: `severity-v1.0` did not beat the naive constant `0.05` baseline on held-out MAE (`0.0200` vs `0.0134`). A 3-shot prompt (`v1.1`) was tested and **rejected** because longer prompts triggered Groq free-tier rate limits (`fallback` rose `25.0% → 45.8%`).
- **Security boundary = architectural containment, not regexes**: On unseen third-party attacks (`deepset/prompt-injections`, `split=test`, rows `0..99`, zero-shot without tuning), the regex screen recorded a **`100.0%` miss rate (`0/44`)** and **`0.0%` false-alarm rate (`0/56`)**. Regex detection is strictly advisory; real containment is tested in [tests/unit/test_containment.py](tests/unit/test_containment.py) (no portfolio access, no tool execution, no auto-approval, strict schema & citation allowlists, exact `Decimal` math).

---

## Data Provenance

| Surface | Status | Details |
| --- | --- | --- |
| **SEC 10-K Item 1A filings** | **Real** | Resolved via `company_tickers.json` (`<=2 req/s`, `SEC_USER_AGENT`), stored with accession, URL, filed date, and SHA-256 hash. **Recognized ≠ loaded:** `50+` issuers recognized; `8` loaded locally (`AAPL`, `TSLA`, `NVDA`, `AMZN`, `GOOGL`, `META`, `MSFT`, `JPM` — `810` chunks). Unloaded issuers deterministically `ABSTAIN`. |
| **Government RSS / Atom** | **Real** | `tools/ingest_news.py` (`defusedxml`, host allowlist): Federal Reserve Press Releases RSS and SEC EDGAR 8-K Atom. |
| **Portfolio positions & prices** | **User-provided** | Entered or CSV-imported and labeled **`user-provided (not market data)`**. Optional Stooq delayed quotes stay **off by default**. |
| **CI fixtures & Demo UI** | **Fixture / Demo** | CI seeds committed real SEC excerpts (`tests/fixtures/edgar_ci_corpus.json`) so all `search`/`ingest`/`reranker`/`vector` tests run offline. **Enter Platform** uses client-side sample data with zero `/api/events` calls. |

---

## Repository Structure

```text
packages/
  core/         # LangGraph agents, LLM gateway, Pydantic contracts, Decimal math, policy, auth, evals, tracing
  data/         # Polite SEC EDGAR fetcher & defusedxml RSS/Atom news reader
  db/           # Connection pool, pgvector+FTS hybrid search, repository, notifications, Redis cache
services/
  api/          # FastAPI app, cookie/CSRF auth, routes, SSE stream, async jobs, middleware
  mcp/          # Read-only stdio MCP server
frontend/       # React 19 + TypeScript + Vite + Tailwind v4 dashboard + Nginx prod image
migrations/     # Ordered SQL schema & least-privilege role migrations (0001–0010)
scripts/        # Provisioning, runtime-role bootstrap, eval runners, load test, hero GIF generator
tools/          # SEC EDGAR & gov RSS ingest CLIs + verification helpers
tests/          # Offline unit/security/containment + DB/Redis/corpus integration + Locust load tests
docs/           # Architecture, system card, eval reports, threat model, security register, prod proof
assets/         # Hero walkthrough GIF & README screenshots
```

---

## Quickstart

### 1. Configure environment

```bash
cp .env.example .env
# PowerShell: Copy-Item .env.example .env
```

Replace every `REPLACE_WITH_*` placeholder in `.env` (never commit `.env`):
- `POSTGRES_PASSWORD` and matching password in `MIGRATION_DATABASE_URL`
- `DATABASE_URL` password for the non-superuser `veridict_runtime` role
- `VERIDICT_SESSION_SECRET` and `VERIDICT_AUDIT_SIGNING_KEY`
- `GROQ_API_KEY` *(optional for offline tests or demo UI)*

### 2. Start Postgres + Redis and apply migrations

```bash
docker compose up -d db redis
uv sync --frozen
uv run python -m packages.db.migrate
uv run python scripts/provision_runtime_role.py
uv run python scripts/provision_admin.py
```

### 3. Run API & Dashboard

```bash
# Terminal 1 — FastAPI (loopback)
uv run uvicorn services.api.main:app --host 127.0.0.1 --port 8000

# Terminal 2 — React Dashboard
cd frontend
npm ci
npm run dev
```

Open `http://127.0.0.1:5173`. Click **Enter Platform** to explore with client-side sample data (no backend required), or sign in with your provisioned account.

### 4. Production Compose Template

`docker-compose.prod.yml` isolates `db`/`redis` on `backend_internal`, chains `packages.db.migrate` + `scripts/provision_runtime_role.py` in `migrate`, runs `api` directly via `/app/.venv/bin/uvicorn` on a `read_only` rootfs with optional build-time model preloading (`PRELOAD_MODELS=true`), and serves the built UI via unprivileged Nginx with unbuffered SSE proxying. Place a TLS-terminating reverse proxy in front of port `8080`. See exact verified and untested legs (plus the `9.76 GB` CUDA-wheel image note) in [docs/PROD_PROOF.md](docs/PROD_PROOF.md).

```bash
docker compose -f docker-compose.prod.yml up --build -d
```

---

## Verification & CI Gates

Every PR runs offline tests, seeded blank-DB integration tests (`search`, `ingest`, `reranker`, `vector`), an isolated serial Locust load test (`p95 < 500ms`), eval regression gates, `gitleaks`, `ruff`, `bandit`, `pip-audit` on exported `uv.lock`, frontend build + `npm audit`, and Trivy container scanning + SBOM generation.

```bash
# Offline unit, security & containment tests
uv run pytest -m "not integration"

# DB, Redis, search, ingest, reranker & vector integration tests
uv run pytest -m integration -k "not test_load_test_10_users_30s"

# Serial 10-user 30s Locust load test
uv run pytest tests/integration/test_load_test_db_path.py -v

# Lint, SAST & frontend build
uvx ruff check packages services tests scripts
uvx bandit -r packages services -ll
cd frontend && npm run build
```

---

## Documentation

| Document | Purpose |
| --- | --- |
| [docs/architecture.md](docs/architecture.md) | System layers, `Decimal` methodology, audit model, security controls |
| [docs/SYSTEM_CARD.md](docs/SYSTEM_CARD.md) | What is real vs. user-provided vs. demo, intended use, limits |
| [docs/TALKING_POINTS.md](docs/TALKING_POINTS.md) | Concise engineering summary, real debugging stories, honest failures |
| [docs/eval_report.heldout.md](docs/eval_report.heldout.md) | Frozen held-out split (`v1.0` vs rejected `v1.1`) & unseen `0/44` injection test |
| [docs/eval_report.live.md](docs/eval_report.live.md) | Real EDGAR retrieval + live LLM evaluation report |
| [docs/eval_report.md](docs/eval_report.md) | Offline cassette regression gate report |
| [docs/load_test_report.md](docs/load_test_report.md) | Locust 10-user load test results |
| [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md) | Trust boundaries, STRIDE mitigations, residual risks |
| [docs/SECURITY.md](docs/SECURITY.md) | Per-CVE `pip-audit` risk acceptance register |
| [docs/PROD_PROOF.md](docs/PROD_PROOF.md) | Local `docker-compose.prod.yml` verification record (verified + untested) |
| [docs/DATABASE_ARCHITECTURE.md](docs/DATABASE_ARCHITECTURE.md) | Schema, roles, indexes, and immutability triggers |
| [docs/LLM_PROVIDER_CHAIN.md](docs/LLM_PROVIDER_CHAIN.md) | Gateway routing, retries, circuit breaker, cassette mode |
| [docs/NOTIFICATIONS.md](docs/NOTIFICATIONS.md) | Notification schema, visibility predicate, SSE streaming |
| [docs/TRACING.md](docs/TRACING.md) | Per-investigation spans & OpenTelemetry export |
| [docs/DESIGN_RATIONALE.md](docs/DESIGN_RATIONALE.md) | Earlier UI design notes & geometric mark specification |

## License

[MIT](LICENSE)
