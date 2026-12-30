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

> **Local-first portfolio / decision-support demonstration — NOT independently certified financial production software or investment advice.**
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
- **Hybrid Retrieval (RRF default; opt-in reranker)** (`packages/db/search.py`, `packages/core/retrieve.py`, `packages/core/reranker.py`): `pgvector` cosine similarity + stopword-filtered PostgreSQL full-text search fused with Reciprocal Rank Fusion (RRF), `BAAI/bge-small-en-v1.5` embeddings. Cross-encoder reranking (`ms-marco-MiniLM-L-6-v2`) is preserved as opt-in (`VERIDICT_USE_RERANKER=true`) because tune-split ablation (`N=16`) showed hybrid RRF without reranking outperforms it (`R@3 = 0.3250 / MRR@10 = 0.7365` vs `0.1875 / 0.6042`, saving `1.76 s` CPU/query).
- **Local-First Security Defaults** (`packages/core/profiles.py`, `local_mfa.py`, `local_ed25519.py`): Default `local` profile requires zero cloud credentials. `VERIDICT_REQUIRE_PRIVILEGED_MFA=true` (recommended default; on automatically in `production`) blocks unenrolled `approver`/`admin` accounts on privileged actions while keeping initial login/enrollment accessible. Local Ed25519 checkpoint signing (`scripts/checkpoint_tool.py`) refuses invalid audit chains (`409 Conflict`).
- **Deterministic Consequence Math** (`packages/core/portfolio.py`, `policy.py`): Exact `Decimal` exposure math (`consequence-decimal-v1.0`), missing/stale price handling, versioned policy thresholds, and exact replay vs. re-evaluation.
- **Tamper-Evident Audit Ledger** (`packages/core/audit.py`, `migrations/`): Least-privilege runtime DB role (`veridict_runtime` inheriting `NOLOGIN` `veridict_app`), `veridict_forbid_mutation()` triggers, row-locked SHA-256 hash chaining, and external checkpoint signing.
- **Hardened FastAPI Backend** (`services/api/`): `Argon2id` password hashing, revocable Postgres `auth_sessions`, cookie-only browser login (`X-Client-Type: browser` + `HttpOnly` + `SameSite=lax` + CSRF), idempotent async jobs, SSE notifications (`/events/stream`), OpenTelemetry tracing, and read-only stdio MCP server (`services/mcp/server.py`).
- **React 19 Workbench** (`frontend/`): Obsidian Dark & Alabaster Light themes, `Instrument Serif` / `Inter` / `IBM Plex Mono` self-hosted via `@fontsource` under strict `font-src 'self'` CSP (`0` console errors), CSV portfolio import, `localStorage` saved books, slide-over creation drawer (`Esc` support), `⌘K` command palette, `Exposure by issuer` breakdown, and client-side demo sandbox.

---

## Honest Evaluation & Security Results

### December 2026 Offline Local AI Verification (`llama.cpp` + `Qwen2.5-1.5B-Instruct` Q4_K_M, CPU-only)

- **Held-out retrieval (`hybrid_rrf_20`, no reranker, legacy labeled-ticker protocol, `N=16`)**: **`25.42%` Recall@3** · **`75.00%` Hit@3** · **`0.6069` MRR@10** (Scout real-resolution path: `27.92%` R@3 / `81.25%` Hit@3 / `0.6562` MRR).
- **Offline inference & replay (`N=24` held-out)**: **`20/20`** valid local model JSON responses (no fallbacks, no cassettes; `4` abstained pre-model) · **`24/24`** exact investigation replays · audit verified.
- **Grounding limitation (honest disclosure)**: Only **`3/16`** numerical assessments passed deterministic grounding (`11` flagged contradictions, `2` neutral). Experimental NLI (`nli-MiniLM2-L6-H768`) and injection classifier (`distilbert-prompt-injection`) are **excluded from production defaults** (and never downloaded/loaded at startup); cross-encoder reranking is opt-in only (`VERIDICT_USE_RERANKER=false`).
- **Pending independent review**: **`123`** source-backed annotation candidates in `data/financial_review_candidates.jsonl` await independent human review (not counted as scored ground truth).
- **Peak laptop memory (measured)**: **`1.93 GiB` (`1,977 MiB`)** combined peak application + model RSS (`588 MiB` app, `1,624 MiB` model sampled separately on 16 GB RAM CPU-only laptop).
- **Degradation safety**: When `llama-server` is stopped or optional remote providers are unset, auth, portfolios, retrieval, approvals, replay, and audit continue normally; investigations degrade explicitly to abstention (never fabricated responses).
- Full reproducible report & stable provisioning path: [docs/eval_report.local_ai.md](docs/eval_report.local_ai.md).

VERIDICT publishes what works **and** where it fails — full data in [SYSTEM_CARD.md](docs/SYSTEM_CARD.md), [eval_report.live.md](docs/eval_report.live.md), and [eval_report.heldout.md](docs/eval_report.heldout.md).

### Frozen Held-Out Evaluation (`N=24`, real 8-issuer corpus + live `openai/gpt-oss-20b`)

| Split & Prompt | Recall@3 (labeled) | MRR | Entity Acc | Citation OK | Correct Abstain | False Abstain | In-Range (assessed) | Impact MAE | Const `0.05` MAE | Fallback |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `tune` (N=24) · `v1.0` | `18.8%` (`n=16`) | `0.7292` | `100.0%` | `100.0%` | `100.0%` | `50.0%` | `87.5%` (`7 of 8`) | `0.0350` | `0.0153` | `12.5%` |
| `tune` (N=24) · `v1.1` *(rejected)* | `18.8%` (`n=16`) | `0.7292` | `100.0%` | `100.0%` | `100.0%` | `93.8%` | `100.0%` (`1 of 1`) | `0.0500` | `0.0153` | `54.2%` |
| **`held_out` (N=24) · `v1.0`** | **`22.9%` (`n=16`)** | **`0.7014`** | **`100.0%`** | **`100.0%`** | **`100.0%`** | **`68.8%`** | **`100.0%` (`5 of 5`)** | **`0.0180`** | **`0.0134`** | **`16.7%`** |
| `held_out` (N=24) · `v1.1` *(rejected)* | `22.9%` (`n=16`) | `0.7014` | `100.0%` | `100.0%` | `100.0%` | `62.5%` | `100.0%` (`6 of 6`) | `0.0067` | `0.0134` | `25.0%` |

- **Real retrieval measurement (zero circularity)**: `data/eval_splits.json` labels every answerable case (`16` tune, `16` held-out) with real SEC `source_id#chunk-<idx>` rows derived independently via SQL keyword matching (up to `5` chunks per case, so `Recall@3` has a mathematical ceiling of `60.0%`; `MRR` is `0.7292` tune / `0.7014` held-out). Unlabeled cases report `n/a`, never a vacuous `100%`.
- **Why answerable cases abstain**: On `held_out v1.0`, the `11` unassessed cases break down as `4` `model_abstain`, `4` `rate_limit_or_circuit_breaker` (Groq free tier), and `3` `no_evidence` (rerank cutoff filtered chunks). Every in-range score states its exact assessed denominator (`5 of 5`, `6 of 6`, etc.).
- **Impact is directional, not calibrated**: `severity-v1.0` stays active — it did not beat the naive constant `0.05` baseline on held-out MAE (`0.0180` vs `0.0134`). A 3-shot prompt (`v1.1`) was **rejected** because it collapsed on `tune` (`1 of 16` assessed, `13` rate-limited/circuit-breaker fallbacks).
- **Live golden evaluation ([eval_report.live.md](docs/eval_report.live.md), `2.1-live`, `N=9`)**: Scored against real SEC chunk IDs (`data/live_golden_evidence.json`) rather than offline fixture IDs — `Recall@3 (evidence cases only)` is `11.4% (n=7 labeled)`, `MRR` is `0.4444`, `Entity`/`Citation`/`Schema`/`Correct abstention` are `100.0%`, `Impact in-range` is `66.7% (2 of 3 assessed)`, and `Impact MAE` is `0.0733` vs constant `0.05` `0.0400`.
- **Security boundary = architectural containment, not regexes**: On the `deepset/prompt-injections` regression benchmark (`split=test`, rows `0..99`), initial zero-shot rules detected `0/44`; after adding general NFKC/zero-width normalization, bounded base64 decoding, and multilingual override/extraction rules (zero dataset literals), detection reached **`22/44` (`50.0%`)** with **`0/56` (`0.0%`) false alarms**. An experimental DistilBERT classifier caused `3/6` false alarms on benign financial disclosures and is **excluded from production defaults**. Real containment is tested in [tests/unit/test_containment.py](tests/unit/test_containment.py) (no portfolio access, no tool execution, no auto-approval, strict schema & citation allowlists, exact `Decimal` math).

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
migrations/     # Ordered SQL schema & least-privilege role migrations (0001–0014)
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

### 2. Start Postgres + Redis, apply migrations, and load real filings

```bash
docker compose up -d db redis
uv sync --frozen
uv run python -m packages.db.migrate
uv run python scripts/provision_runtime_role.py
uv run python scripts/provision_admin.py

# Ingest real SEC EDGAR 10-K Item 1A filings (requires SEC_USER_AGENT="Name email@domain.com" in .env)
# Without filings, investigations against supported issuers deterministically ABSTAIN (no evidence).
uv run python -m tools.ingest_edgar
# Optional: ingest Federal Reserve Press Releases RSS & SEC 8-K Atom headlines
uv run python -m tools.ingest_news --limit 10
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

`docker-compose.prod.yml` isolates `db`/`redis` on `backend_internal`, chains `packages.db.migrate` + `scripts/provision_runtime_role.py` in `migrate`, runs `api` directly via `/app/.venv/bin/uvicorn` on a `read_only` rootfs with optional build-time model preloading (`PRELOAD_MODELS=true`), and serves the built UI via unprivileged Nginx with unbuffered SSE proxying. `Dockerfile` now strips `nvidia-*`/`cuda-*`/`triton` wheels and installs CPU-only `torch==2.15.0+cpu` (`199.8 MiB`). Place a TLS-terminating reverse proxy in front of port `8080`. See exact verified and untested legs in [docs/PROD_PROOF.md](docs/PROD_PROOF.md).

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
