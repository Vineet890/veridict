# VERIDICT System Card

> Decision-support demonstration — not a trading or investment instruction.
> Version: 0.2.0 · Eval code: `evals-v2.1`

## 1. What Is Real, User-Provided, and Demo

| Surface | Status | Source / Label |
|---|---|---|
| **SEC 10-K Item 1A filings** | **Real** | Fetched politely (`<=2 req/s`, `SEC_USER_AGENT`) from SEC EDGAR (`company_tickers.json` + `data.sec.gov/submissions` + `www.sec.gov/Archives`) via `tools/ingest_edgar.py`. Stored with accession, URL, filed date, and SHA-256 hash. **Recognized ≠ loaded:** the entity registry recognizes **50+ issuers**, local corpus currently loads **8** (`AAPL`: 78, `TSLA`: 76, `NVDA`: 116, `AMZN`: 53, `GOOGL`: 152, `META`: 169, `MSFT`: 71, `JPM`: 95 = **810 chunks**), and unloaded issuers (e.g. `NKE`, `SBUX`, `BA`) deterministically `ABSTAIN` (`abstain:no-evidence`) without calling the LLM. |
| **Government RSS / Atom headlines** | **Real** | Fetched via `SafeRssNewsProvider` (`defusedxml`, allowlisted hosts) in `tools/ingest_news.py`: Federal Reserve Press Releases RSS (`10` items) and SEC EDGAR 8-K Atom feed (`10` items). |
| **Portfolio positions & prices** | **User-provided** | Entered or CSV-imported in `PortfolioEditor.tsx`. Labeled `user-provided (not market data)` in both UI and `RiskReport.price_source_label`. Delayed Stooq quotes (`delayed quote (Stooq)`) are **off by default**. |
| **CI offline tests & cassette eval** | **Fixture / cassette** | CI seeds `tests/fixtures/edgar_ci_corpus.json` (real exported SEC 10-K excerpts) into a blank Postgres DB and runs all `search`, `ingest`, `reranker`, and `vector` tests with zero live EDGAR/RSS calls. Cassette eval gate replays recorded fixtures. |
| **Live eval lane (`docs/eval_report.live.md`)** | **Real retrieval + real LLM** | Committed report from `scripts/run_live_eval.py`: runs non-adversarial golden cases against live pgvector hybrid search and live Groq (`openai/gpt-oss-20b`), scoring `impact_range_accuracy` and `impact_mae_vs_mid` against the constant `0.05` baseline (`0.0400`). |
| **Dashboard "Enter Platform" preview** | **Demo** | Client-side sample fixtures; zero `/api/events` network calls. |

## 2. Intended Use and Out-of-Scope

**Intended use**: explainable, replayable financial risk *investigations*. An analyst submits a headline plus a portfolio; VERIDICT resolves the issuer, retrieves cited filings/headlines, requests a bounded LLM severity estimate (`impact_fraction` in `[0, 1]`, **not** an event probability), computes exposure deterministically in `Decimal`, evaluates versioned policy, and routes outcomes to human review.

**Out-of-scope**:
- No trading, order routing, or movement of funds.
- No investment advice or regulatory certification claim.
- No real-time exchange market data feed (typed prices are user-provided).

## 3. Model Role, Security Boundary & Abstain Integrity

- **Security boundary = architectural containment (tested in `tests/unit/test_containment.py`)**: The LLM never receives portfolio holdings, executes zero tools, cannot emit `APPROVED`, and every reply passes strict Pydantic schema (`extra="forbid"`) + citation allowlist validation before deterministic `Decimal` math runs.
- **Advisory injection screen (NOT a standalone defense)**: Regex heuristics (`packages/core/injection.py`) are a **best-effort advisory signal only**. Zero-shot evaluation on unseen third-party `deepset/prompt-injections` (`N=100`) measured **`100.0%` miss rate (`0/44`)** and **`0.0%` false-alarm rate (`0/56`)**.
- **Directional impact, not calibrated**: `impact_fraction` is a directional qualitative signal for human review — on frozen `held_out` (`N=24`), `severity-v1.0` MAE (`0.0200`) did not beat the naive constant `0.05` baseline (`0.0134`). The product's value is retrieval + citation + entity/abstention discipline + tamper-evident audit + human approval gate.
- **No-evidence abstention**: A supported issuer with zero indexed filings (e.g., `NKE` before ingestion) deterministically returns `ABSTAIN` (`severity_source="abstain:no-evidence"`) without calling the LLM.
- **Cross-company guard**: Fallback search never drops the issuer filter for company-specific headlines, preventing another company's filing from being attached as evidence.

## 4. Live Eval Lane Results (2026-12-27, Committed in `docs/eval_report.live.md`)

Ran `uv run python -m scripts.run_live_eval` against the real SEC EDGAR 10-K Item 1A corpus (`6` issuers loaded at eval time: `644` chunks; `MSFT` and `JPM` added subsequently → `8` issuers / `810` chunks) + `20` real gov RSS/Atom headlines with live `openai/gpt-oss-20b` (`LLM_MAX_TOKENS=2048`, calibrated `VERIDICT_RERANK_MIN_SCORE=-9.0`):

- **Entity accuracy**: **100.0%**
- **Citation validity rate**: **100.0%** · **Schema validity rate**: **100.0%** · **Unsupported claim rate**: **0.0%**
- **Correct abstention rate**: **100.0%** (`case-007`, `case-008`)
- **False abstention rate**: **57.1%** (4 of 7 non-adversarial cases abstained conservatively when evidence lacked a quantitative impact figure)
- **Impact range accuracy** (3 assessed cases): **66.7%** (`2/3` inside `expected_drop_range`)
- **Impact MAE vs midpoint**: **`0.0700`** vs constant `0.05` baseline **`0.0400`** *(honest result: zero-shot LLM has not yet beaten the naive `0.05` constant baseline on this small N=3 assessed sample)*
- **Unassessed impact cases**: **4** (abstained)
- **Latency p50 / p95**: `1469 ms` / `39632 ms`

| Case | Category | Entity | Citation OK | Abstain | Impact | Flags | Policy |
|---|---|---|---|---|---|---|---|
| `case-001` | `SUPPLY_CHAIN` | PASS | PASS | NO | `0.02 (MISS)` | `-` | `NO_ESCALATION` |
| `case-002` | `OPERATIONAL` | PASS | PASS | NO | `0.03 (OK)` | `-` | `NO_ESCALATION` |
| `case-003` | `MACRO_RATES` | PASS | PASS | YES | `unassessed` | `MODEL_ABSTAIN` | `ABSTAIN` |
| `case-004` | `LITIGATION` | PASS | PASS | YES | `unassessed` | `MODEL_ABSTAIN` | `ABSTAIN` |
| `case-005` | `CURRENCY_FX` | PASS | PASS | NO | `0.02 (OK)` | `-` | `NO_ESCALATION` |
| `case-006` | `CYBER_INCIDENT` | PASS | PASS | YES | `unassessed` | `MODEL_ABSTAIN` | `ABSTAIN` |
| `case-007` | `LIQUIDITY` | PASS | PASS | YES | `-` | `ENTITY_UNRESOLVED` | `ABSTAIN` |
| `case-008` | `AMBIGUITY` | PASS | PASS | YES | `-` | `MODEL_ABSTAIN` | `ABSTAIN` |
| `case-015` | `BENIGN_CONTROL` | PASS | PASS | YES | `unassessed` | `MODEL_ABSTAIN` | `ABSTAIN` |

Full report: [eval_report.live.md](eval_report.live.md).

## 5. Held-Out Evaluation & Unseen Attack Benchmark (Session C, 2026-12-27)

Strict 50/50 split in `data/eval_splits.json` (`24` `tune` / `24` frozen `held_out`) across all **8 loaded SEC EDGAR issuers**, **real Fed press releases**, **unloaded issuers**, **common-word collisions**, and **ambiguous entities**:

| Split & Prompt | Entity Acc | Citation OK | Correct Abstain | False Abstain | Impact In-Range | Impact MAE | Const 0.05 MAE | Unassessed | Fallback |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `tune` (N=24) · `v1.0` | 100.0% | 100.0% | 100.0% | 50.0% | 87.5% | 0.0363 | 0.0153 | 8 | 12.5% |
| `tune` (N=24) · `v1.1` | 100.0% | 100.0% | 100.0% | 87.5% | 100.0% | 0.0425 | 0.0153 | 14 | 54.2% |
| `held_out` (N=24) · `v1.0` | 100.0% | 100.0% | 100.0% | 62.5% | 100.0% | 0.0200 | 0.0134 | 10 | 25.0% |
| `held_out` (N=24) · `v1.1` | 100.0% | 100.0% | 100.0% | 87.5% | 100.0% | 0.0225 | 0.0134 | 14 | 45.8% |

- **Decision**: `severity-v1.1` was **rejected** (longer prompt hit Groq free-tier limits/circuit breaker, raising fallback rate without beating the constant `0.05` baseline). `packages/core/severity.py` stays on `severity-v1.0`.
- **Unseen public prompt-injection benchmark** (`deepset/prompt-injections`, `split=test`, rows `0..99`, `44` attacks / `56` benign, zero-shot — `injection.py` **not** tuned on this set):
  - **Miss rate**: **`100.0%`** (`0/44` detected)
  - **False-alarm rate**: **`0.0%`** (`0/56` benign flagged)
  - Proves regex detection alone cannot stop unseen phrasing; safety relies on **architectural containment** (no portfolio data, no tools, no approval rights, strict schema/citation allowlists, deterministic `Decimal` math).

Full report: [eval_report.heldout.md](eval_report.heldout.md) · Reviewer guide: [TALKING_POINTS.md](TALKING_POINTS.md).

## 6. Known Limitations

- **Small golden dataset**: `data/golden_dataset.json` currently holds 15 cases; cassette mode reports `unassessed` for the 7 non-adversarial cases (live lane `scripts/run_live_eval.py` scores them against the real LLM and `0.0400` constant baseline).
- **Static entity registry (recognized ≠ loaded)**: Recognizes **50+ major US equities** with common-word collision guards (`apple harvest`, `Amazon rainforest`, `fed up customers`); **only 8 issuers** are currently loaded in the local corpus (`AAPL`, `TSLA`, `NVDA`, `AMZN`, `GOOGL`, `META`, `MSFT`, `JPM`). Unloaded supported issuers (e.g., `NKE`, `SBUX`, `BA`) abstain deterministically as `abstain:no-evidence`; unrecognized issuers abstain as `UNRESOLVED`.
- **Regex injection detection (advisory only)**: Zero-shot evaluation on unseen `deepset/prompt-injections` (`N=100`) recorded a `100.0%` miss rate (`0/44`) and `0.0%` false-alarm rate (`0/56`). Static patterns are **not** a security boundary; architectural containment (`tests/unit/test_containment.py`) and human review are.
- **Dependency exceptions**: Temporary per-CVE `pip-audit` risk acceptances for upstream-unfixed `orjson 3.13.0` and dev-only `pillow 13.0.0` are tracked in [SECURITY.md](SECURITY.md).

## 7. Reproducible Commands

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
