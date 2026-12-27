# VERIDICT — Evidence-First Financial Risk Control Plane

![VERIDICT Dashboard](assets/hero.gif)

> **Decision-support demonstration — not a trading or investment instruction.**
> VERIDICT is an evidence and control layer for explainable, replayable risk investigations. It does **not** place trades, move money, provide investment advice, or claim regulatory certification.

## Core Invariant

AI may interpret untrusted event and evidence text and propose a bounded assessment (`impact_fraction` in `[0, 1]`, not an event probability). Deterministic, tested application code owns all monetary arithmetic (`Decimal`), policy evaluation, authorization (RBAC), human approvals, and persistent records. The LLM never receives portfolio holdings and never approves its own work.

## Key Capabilities

- **Agent Pipeline** (`packages/core/agents.py`): Bounded LangGraph workflow `Scout → Quant → Critic` — entity resolution with context disambiguation, evidence retrieval, bounded LLM severity judgment (**directional input, not calibrated**), deterministic `Decimal` consequence math, and versioned policy evaluation. Only authenticated human approvers can emit `APPROVED` or `REJECTED`.
- **Hybrid Retrieval & Reranking** (`packages/db/search.py`, `packages/core/reranker.py`, `retrieve.py`): pgvector cosine + stopword-filtered OR-style PostgreSQL FTS with RRF fusion, `BAAI/bge-small-en-v1.5` embeddings, `cross-encoder/ms-marco-MiniLM-L-6-v2` reranking with relevance cutoff (`VERIDICT_RERANK_MIN_SCORE`), and strict issuer filtering.
- **Security Boundary = Architectural Containment** (`tests/unit/test_containment.py`, `packages/core/injection.py`): The LLM never receives portfolio holdings, executes zero tools, holds zero approval authority, and passes strict Pydantic schema + citation allowlist validation with deterministic `Decimal` math. The regex injection screen (`packages/core/injection.py`) is a **best-effort advisory signal only** — on unseen third-party attacks (`deepset/prompt-injections`, N=100), it recorded a **`100.0%` miss rate (`0/44`)** and **`0.0%` false-alarm rate (`0/56`)**, so containment (not regex matching) is the actual boundary.
- **Honest Impact Framing**: On the frozen held-out split (`N=24`, [eval_report.heldout.md](docs/eval_report.heldout.md)), `severity-v1.0` achieved `100.0%` entity accuracy, `100.0%` citation validity, and `100.0%` in-range (`6/6` assessed), yet its MAE (**`0.0200`**) trailed the naive constant `0.05` baseline (**`0.0134`**). Impact estimates are **directional inputs to human review, not calibrated forecasts**.
- **Portfolio UI** (`frontend/src/components/PortfolioEditor.tsx`): Enter custom positions, import CSV (`ticker,quantity,unit_price,currency`), save named books in `localStorage`, and submit idempotent async investigation jobs with `React.lazy` code splitting and an error boundary.
- **Eval Harness** (`packages/core/evals.py`, `scripts/compare_eval_baseline.py`): Regression gates for entity accuracy, recall/precision/MRR/nDCG, citation validity, abstention calibration, schema validity, `expected_drop_range` vs a constant baseline, and red-team obedience/false-flag checks.
- **LLM Gateway, Tracing & MCP** (`packages/core/llm.py`, `tracing.py`, `services/mcp/server.py`): Ordered provider chain with monotonic budget, cassette replay, per-investigation trace spans, and read-only stdio MCP server.

## Data Provenance (Honest Labeling)

- **Real filings (`tools/ingest_edgar.py`)**: Multi-issuer SEC EDGAR 10-K Item 1A filings resolved via `company_tickers.json` (`<=2 req/s`, requires `SEC_USER_AGENT` with contact email), stored with accession, URL, filed date, and content hash. **Recognized ≠ loaded:** the entity registry recognizes **50+ issuers**, while the local corpus currently loads **8** (`AAPL`, `TSLA`, `NVDA`, `AMZN`, `GOOGL`, `META`, `MSFT`, `JPM` — `810` chunks). Unloaded issuers (e.g., `NKE`, `SBUX`, `BA`) deterministically `ABSTAIN`.
- **Real news (`tools/ingest_news.py`)**: Free, terms-clean government feeds via `SafeRssNewsProvider` (`defusedxml`, host allowlist): Federal Reserve Press Releases RSS and SEC EDGAR 8-K Atom.
- **User-provided prices**: Portfolio positions and typed prices in the UI are explicitly labeled **`user-provided (not market data)`**. Optional delayed Stooq quotes (`delayed quote (Stooq)`) remain **off by default** (`VERIDICT_MARKET_ADAPTER_ENABLED=false`).
- **Demo & CI fixtures**: Clicking **Enter Platform** opens client-side sample data with zero `/api/events` calls. CI seeds real exported SEC excerpts (`tests/fixtures/edgar_ci_corpus.json`) so all `search`, `ingest`, `reranker`, and `vector` tests execute without live EDGAR/RSS network calls.
- **Abstain integrity**: Supported issuers with zero indexed filings abstain deterministically (`abstain:no-evidence`) without calling the LLM; fallback search never crosses issuers.

## Quickstart (macOS / Linux / Windows)

### 1. Configure environment

```bash
cp .env.example .env
# PowerShell: Copy-Item .env.example .env
```

Edit `.env` and replace every `REPLACE_WITH_*` placeholder (never commit `.env`):
- `POSTGRES_PASSWORD` and matching password in `MIGRATION_DATABASE_URL`
- `DATABASE_URL` password for the non-superuser `veridict_runtime` role
- `VERIDICT_SESSION_SECRET` and `VERIDICT_AUDIT_SIGNING_KEY`
- `GROQ_API_KEY` (optional for offline tests / demo UI)

### 2. Start Postgres + Redis and apply migrations

```bash
docker compose up -d db redis
uv sync --frozen
uv run python -m packages.db.migrate
```

Provision a user login (for local testing):

```bash
uv run python scripts/provision_admin.py
```

### 3. Run the API & Frontend

```bash
# Terminal 1 — API (loopback only)
uv run uvicorn services.api.main:app --host 127.0.0.1 --port 8000

# Terminal 2 — React Dashboard
cd frontend
npm ci
npm run dev
```

Open `http://127.0.0.1:5173`. To explore the dashboard with sample data and no backend, click **Enter Platform** (or set `VITE_DEMO_MODE=true` in `frontend/.env`).

### 4. Production Deployment Template

`docker-compose.prod.yml` separates internal (`backend_internal`) and outbound (`egress`) networks, runs a one-off `migrate` container (`packages.db.migrate` + `scripts/provision_runtime_role.py`) before `api`, binds uvicorn directly to `0.0.0.0:8000` (`/app/.venv/bin/uvicorn` on a `read_only` rootfs), optionally preloads ML weights (`PRELOAD_MODELS=true`), and serves the built UI via unprivileged Nginx (`frontend/nginx.conf`, proxying `/api/` with SSE buffering disabled). Place a TLS-terminating reverse proxy in front of port `8080`. Verified locally (with explicit untested legs and `9.76 GB` CUDA-wheel image note) in [PROD_PROOF.md](docs/PROD_PROOF.md).

```bash
docker compose -f docker-compose.prod.yml up --build -d
```

## Tests & Verification

```bash
# Fast offline unit & security tests
uv run pytest -m "not integration"

# Database & Redis integration tests (requires running db & redis)
uv run pytest -m integration

# Frontend typecheck & production build
cd frontend && npm run build
```

## Security Notes

- Browser logins send `X-Client-Type: browser` so session authentication uses an `HttpOnly` cookie + CSRF token without exposing bearer tokens to JavaScript.
- Prometheus `/metrics` is **disabled by default** (`VERIDICT_METRICS_ENABLED=false`). When enabled, require `VERIDICT_METRICS_TOKEN` or an authenticated `ADMIN` session.
- Stooq delayed market data adapter is disabled by default (`VERIDICT_MARKET_ADAPTER_ENABLED=false`).

## License

[MIT](LICENSE)
