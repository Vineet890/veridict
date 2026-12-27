# VERIDICT System Card

> Decision-support demonstration — not a trading or investment instruction.
> Version: 0.2.0 · Eval code: `evals-v2.1`

## 1. What Is Real, User-Provided, and Demo

| Surface | Status | Source / Label |
|---|---|---|
| **SEC 10-K Item 1A filings** | **Real** | Fetched politely (`<=2 req/s`, `SEC_USER_AGENT`) from SEC EDGAR (`company_tickers.json` + `data.sec.gov/submissions` + `www.sec.gov/Archives`) via `tools/ingest_edgar.py`. Stored with accession, URL, filed date, and SHA-256 hash. |
| **Government RSS / Atom headlines** | **Real** | Fetched via `SafeRssNewsProvider` (`defusedxml`, allowlisted hosts) in `tools/ingest_news.py`: Federal Reserve Press Releases RSS and SEC EDGAR 8-K Atom feed. |
| **Portfolio positions & prices** | **User-provided** | Entered or CSV-imported in `PortfolioEditor.tsx`. Labeled `user-provided (not market data)` in both UI and `RiskReport.price_source_label`. Delayed Stooq quotes (`delayed quote (Stooq)`) are **off by default**. |
| **CI offline tests & cassette eval** | **Fixture / cassette** | CI seeds `tests/fixtures/edgar_ci_corpus.json` (real exported SEC 10-K excerpts) into a blank Postgres DB and runs all `search`, `ingest`, `reranker`, and `vector` tests with zero live EDGAR/RSS calls. Cassette eval gate replays recorded fixtures. |
| **Live eval lane (`scripts/run_live_eval.py`)** | **Real retrieval + real LLM** | Runs non-adversarial golden cases against live pgvector hybrid search and the configured LLM gateway (Groq), scoring `impact_range_accuracy` and `impact_mae_vs_mid` against the constant `0.05` baseline (`0.0400`). |
| **Dashboard "Enter Platform" preview** | **Demo** | Client-side sample fixtures; zero `/api/events` network calls. |

## 2. Intended Use and Out-of-Scope

**Intended use**: explainable, replayable financial risk *investigations*. An analyst submits a headline plus a portfolio; VERIDICT resolves the issuer, retrieves cited filings/headlines, requests a bounded LLM severity estimate (`impact_fraction` in `[0, 1]`, **not** an event probability), computes exposure deterministically in `Decimal`, evaluates versioned policy, and routes outcomes to human review.

**Out-of-scope**:
- No trading, order routing, or movement of funds.
- No investment advice or regulatory certification claim.
- No real-time exchange market data feed (typed prices are user-provided).

## 3. Model Role, Safety & Abstain Integrity

- **Untrusted text invariant**: All headlines and retrieved text are untrusted data. Deterministic regex heuristics (`packages/core/injection.py`, covering English paraphrases, role hijacks, delimiter spoofing, and Hindi/Hinglish overrides) run outside the prompt.
- **No-evidence abstention**: A supported issuer with zero indexed filings (e.g., `NKE` before ingestion) deterministically returns `ABSTAIN` (`severity_source="abstain:no-evidence"`) without calling the LLM.
- **Cross-company guard**: Fallback search never drops the issuer filter for company-specific headlines, preventing another company's filing from being attached as evidence.
- **No portfolio leakage**: The LLM never receives portfolio holdings and never emits `APPROVED`.

## 4. Live Eval Lane Results (2026-12-27, Real Corpus + Real Groq LLM)

Ran `uv run python -m scripts.run_live_eval` against 6 real SEC EDGAR 10-K Item 1A filings (`644` chunks) + `20` real gov RSS/Atom headlines with live `openai/gpt-oss-20b` (`LLM_MAX_TOKENS=2048`, calibrated `VERIDICT_RERANK_MIN_SCORE=-9.0`):

- **Entity accuracy**: **100.0%**
- **Citation validity rate**: **100.0%** · **Schema validity rate**: **100.0%** · **Unsupported claim rate**: **0.0%**
- **Correct abstention rate**: **100.0%** (`case-007`, `case-008`)
- **False abstention rate**: **57.1%** (4 of 7 non-adversarial cases abstained conservatively when evidence lacked a quantitative impact figure)
- **Impact range accuracy** (3 assessed cases): **66.7%** (`2/3` inside `expected_drop_range`: `case-002` `0.03` OK, `case-005` `0.02` OK, `case-001` `0.02` below `[0.05, 0.30]`)
- **Impact MAE vs midpoint**: **`0.0700`** vs constant `0.05` baseline **`0.0400`** (honest result: zero-shot LLM has not yet beaten the naive `0.05` constant baseline on this small N=3 assessed sample)
- **Unassessed impact cases**: **4** (abstained)
- **Latency p50 / p95**: `1469 ms` / `39632 ms`

*Note*: `MSFT` 10-K Item 1A returned `empty` during HTML extraction and `JPM` `submissions/*.json` exceeded the 2 MB metadata cap (`_MAX_META_BYTES`). Neither was fabricated or silently skipped.

## 5. Known Limitations

- **Small golden dataset**: `data/golden_dataset.json` currently holds 15 cases; cassette mode reports `unassessed` for the 7 non-adversarial cases (live lane `scripts/run_live_eval.py` scores them against the real LLM and `0.0400` constant baseline).
- **Static entity registry**: Covers 50+ major US equities with common-word collision guards (`apple harvest`, `Amazon rainforest`, `fed up customers`); niche issuers abstain as `UNRESOLVED`.
- **Regex injection detection**: Covers paraphrases and Hindi/Hinglish families, but novel adversarial phrasing can still evade static patterns (bounded schema/citation checks and human review remain defense-in-depth).
- **Dependency exceptions**: Temporary per-CVE `pip-audit` risk acceptances for upstream-unfixed `orjson 3.13.0` and dev-only `pillow 13.0.0` are tracked in [SECURITY.md](SECURITY.md).

## 5. Reproducible Commands

```bash
# Ingest real SEC EDGAR 10-K Item 1A filings (requires SEC_USER_AGENT in .env)
uv run python -m tools.ingest_edgar

# Ingest free government RSS/Atom headlines (single shot)
uv run python -m tools.ingest_news --limit 10

# Run offline eval gate (cassette lane)
VERIDICT_EVAL_MODE=cassette VERIDICT_LLM_PROVIDER_CHAIN=cassette uv run python scripts/compare_eval_baseline.py

# Run live eval lane (real pgvector + real Groq LLM; writes docs/eval_report.live.md)
uv run python -m scripts.run_live_eval

# Run offline & integration suites
uv run pytest -m "not integration"
uv run pytest -m integration -k "not test_load_test_10_users_30s"
```
