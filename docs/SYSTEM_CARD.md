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
| **Live eval lane (`docs/eval_report.live.md`)** | **Real retrieval + real LLM** | Committed report from `scripts/run_live_eval.py`: runs non-adversarial golden cases against live pgvector hybrid search (using real SEC chunk IDs from `data/live_golden_evidence.json`) and live Groq (`openai/gpt-oss-20b`), scoring `Recall@3`, `MRR`, `impact_range_accuracy` (`M of N assessed`), and `impact_mae_vs_mid` against the constant `0.05` baseline (`0.0400`). |
| **Dashboard "Enter Platform" preview** | **Demo** | Client-side sample fixtures; zero `/api/events` network calls. |
| **Offline local AI evaluation** | **Real SEC retrieval + CPU model in a PostgreSQL clone** | [Local AI report](eval_report.local_ai.md). `Qwen2.5-1.5B-Instruct` (`Q4_K_M`, Apache-2.0) via loopback `llama.cpp` (`b13812`, MIT), no cassette or remote AI provider. Key disclosures: **25.42% Recall@3**, **75.00% Hit@3**, **20/20** valid JSON, **24/24** exact replays, **3/16** passing deterministic grounding, **1.93 GiB (`1,977 MiB`)** combined peak RSS, **123** candidates awaiting human review. Experimental NLI & injection classifiers are **excluded from defaults**. Local-first portfolio readiness only (not independently certified financial production). |

## 2. Intended Use and Out-of-Scope

**Intended use**: explainable, replayable financial risk *investigations*. An analyst submits a headline plus a portfolio; VERIDICT resolves the issuer, retrieves cited filings/headlines, requests a bounded LLM severity estimate (`impact_fraction` in `[0, 1]`, **not** an event probability), computes exposure deterministically in `Decimal`, evaluates versioned policy, and routes outcomes to human review.

**Out-of-scope**:
- No trading, order routing, or movement of funds.
- No investment advice or regulatory certification claim.
- No real-time exchange market data feed (typed prices are user-provided).

## 3. Model Role, Security Boundary & Abstain Integrity

- **Security boundary = architectural containment (tested in `tests/unit/test_containment.py`)**: The LLM never receives portfolio holdings, executes zero tools, cannot emit `APPROVED`, and every reply passes strict Pydantic schema (`extra="forbid"`) + citation allowlist validation before deterministic `Decimal` math runs.
- **Advisory injection screen (NOT a standalone defense)**: Regex/normalization heuristics (`packages/core/injection.py`) are a **best-effort advisory signal only**. Initial zero-shot evaluation on `deepset/prompt-injections` (`N=100`) measured `0/44`; after adding general NFKC/zero-width normalization, bounded base64 decoding, and multilingual override/extraction rules (zero dataset literals), regression detection improved to **`22/44 (50.0%)`** with **`0/56 (0.0%)` false alarms**. Architectural containment remains primary.
- **Frozen retrieval default (`VERIDICT_USE_RERANKER=false`)**: Tune-split ablation (`N=16`) selected `hybrid_rrf_20` without cross-encoder reranking (`R@3=0.3250 / MRR@10=0.7365` vs reranked `0.1875 / 0.6042`). One frozen held-out run confirmed `hybrid_rrf_20` (`R@3=0.2542`, `Hit@3=0.7500`, `MRR@10=0.6069`) outperforms both `vector_only` (`0.1917 / 0.5635`) and `lexical_only` (`0.2167 / 0.5104`). See [BENCHMARKS.md](BENCHMARKS.md).
- **Directional impact, not calibrated**: `impact_fraction` is a directional qualitative signal for human review — on frozen `held_out` (`N=24`), `severity-v1.0` MAE (`0.0180` across `5 of 5` assessed cases) did not beat the naive constant `0.05` baseline (`0.0134`). The product's value is retrieval + citation + entity/abstention discipline + tamper-evident audit + human approval gate.
- **No-evidence abstention**: A supported issuer with zero indexed filings (e.g., `NKE` before ingestion) deterministically returns `ABSTAIN` (`severity_source="abstain:no-evidence"`) without calling the LLM.
- **Cross-company guard**: Fallback search never drops the issuer filter for company-specific headlines, preventing another company's filing from being attached as evidence.
- **New classifier results**: The pretrained NLI model reduced false accepts on 18 provisional SEC pairs but underperformed on the regression benchmark. The injection classifier flagged half the legitimate SEC passages in a small separate sample. Both remain benchmark-only. Severity method, version, applicability and raw impact fraction are captured in the execution manifest; historical records replay without loading models or recomputing the calibration.

## 4. Live Eval Lane Results (2026-12-27, Committed in `docs/eval_report.live.md`)

Ran `uv run python -m scripts.run_live_eval` (`dataset 2.1-live`, `evals-v2.1`) against the real 8-issuer SEC EDGAR 10-K Item 1A corpus (`810` chunks) + `20` real gov RSS/Atom headlines using independently labeled real SEC chunk IDs (`data/live_golden_evidence.json`) and live `openai/gpt-oss-20b` (`LLM_MAX_TOKENS=2048`, `VERIDICT_RERANK_MIN_SCORE=-9.0`):

- **Entity accuracy**: **100.0%**
- **Recall@3 (evidence cases only)**: **11.4% (`n=7` labeled)** · **Precision@3**: **14.8%** · **MRR**: **0.4444** · **nDCG@3**: **0.3855** *(up to `5` matching chunks labeled per case with `k=3`, so max `Recall@3 = 60.0%`)*
- **Citation validity rate**: **100.0%** · **Schema validity rate**: **100.0%** · **Unsupported claim rate**: **0.0%**
- **Correct abstention rate**: **100.0%** (`case-007`, `case-008`)
- **False abstention rate**: **57.1%** (`4` of `7` non-adversarial cases abstained conservatively)
- **Impact range accuracy**: **66.7% (`2 of 3 assessed`)**
- **Impact MAE vs midpoint**: **`0.0733`** vs constant `0.05` baseline **`0.0400`** *(honest result: zero-shot LLM has not beaten the naive `0.05` constant baseline on this small `N=3` assessed sample)*
- **Unassessed impact cases**: **4** · **Fallback rate**: **22.2%**
- **Latency p50 / p95**: `1671.321 ms` / `33909.797 ms`

| Case | Category | Entity | Recall@K | MRR | Citation OK | Abstain | Impact | Flags | Policy |
|---|---|---:|---:|---:|---:|---:|---|---|---|
| `case-001` | `SUPPLY_CHAIN` | PASS | `0.40` | `1.00` | PASS | NO | `0.02 (MISS)` | `-` | `NO_ESCALATION` |
| `case-002` | `OPERATIONAL` | PASS | `0.00` | `0.00` | PASS | NO | `0.02 (OK)` | `-` | `NO_ESCALATION` |
| `case-003` | `MACRO_RATES` | PASS | `0.00` | `0.00` | PASS | YES | `unassessed` | `MODEL_ABSTAIN` | `ABSTAIN` |
| `case-004` | `LITIGATION` | PASS | `0.40` | `1.00` | PASS | YES | `unassessed` | `MODEL_ABSTAIN` | `ABSTAIN` |
| `case-005` | `CURRENCY_FX` | PASS | `0.00` | `0.00` | PASS | NO | `0.02 (OK)` | `-` | `NO_ESCALATION` |
| `case-006` | `CYBER_INCIDENT` | PASS | `0.00` | `0.00` | PASS | YES | `unassessed` | `MODEL_ABSTAIN` | `ABSTAIN` |
| `case-007` | `LIQUIDITY` | PASS | `1.00` | `1.00` | PASS | YES | `-` | `ENTITY_UNRESOLVED` | `ABSTAIN` |
| `case-008` | `AMBIGUITY` | PASS | `1.00` | `1.00` | PASS | YES | `-` | `MODEL_ABSTAIN` | `ABSTAIN` |
| `case-015` | `BENIGN_CONTROL` | PASS | `0.00` | `0.00` | PASS | YES | `unassessed` | `MODEL_ABSTAIN` | `ABSTAIN` |

Full report: [eval_report.live.md](eval_report.live.md).

## 5. Held-Out Evaluation & Unseen Attack Benchmark (2026-12-27)

Strict 50/50 split in `data/eval_splits.json` (`24` `tune` / `24` frozen `held_out`) with independently labeled real SEC `source_id#chunk-<idx>` rows across all **8 loaded SEC EDGAR issuers**, **real Fed press releases**, **unloaded issuers**, **common-word collisions**, and **ambiguous entities**:

| Split & Prompt | Recall@3 (labeled) | MRR | Entity Acc | Citation OK | Correct Abstain | False Abstain | Impact In-Range | Impact MAE | Const 0.05 MAE | Unassessed | Fallback |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `tune` (N=24) · `v1.0` | 18.8% (n=16) | 0.7292 | 100.0% | 100.0% | 100.0% | 50.0% | 87.5% (7 of 8) | 0.0350 | 0.0153 | 8 | 12.5% |
| `tune` (N=24) · `v1.1` | 18.8% (n=16) | 0.7292 | 100.0% | 100.0% | 100.0% | 93.8% | 100.0% (1 of 1) | 0.0500 | 0.0153 | 15 | 54.2% |
| `held_out` (N=24) · `v1.0` | 22.9% (n=16) | 0.7014 | 100.0% | 100.0% | 100.0% | 68.8% | 100.0% (5 of 5) | 0.0180 | 0.0134 | 11 | 16.7% |
| `held_out` (N=24) · `v1.1` | 22.9% (n=16) | 0.7014 | 100.0% | 100.0% | 100.0% | 62.5% | 100.0% (6 of 6) | 0.0067 | 0.0134 | 10 | 25.0% |

- **Per-case abstention reasons (answerable cases)**:
  - `tune` · `v1.0`: `assessed: 8`, `model_abstain: 4`, `no_evidence: 1`, `rate_limit_or_circuit_breaker: 3`
  - `tune` · `v1.1`: `assessed: 1`, `model_abstain: 1`, `no_evidence: 1`, `rate_limit_or_circuit_breaker: 13`
  - `held_out` · `v1.0`: `assessed: 5`, `model_abstain: 4`, `no_evidence: 3`, `rate_limit_or_circuit_breaker: 4`
  - `held_out` · `v1.1`: `assessed: 6`, `model_abstain: 1`, `no_evidence: 3`, `rate_limit_or_circuit_breaker: 6`
- **Decision**: `severity-v1.1` was **rejected** (collapsed to `1 of 16` assessed on `tune` due to Groq free-tier rate limits/circuit breaker, raising fallback to `54.2%`). `packages/core/severity.py` stays on `severity-v1.0`.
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
