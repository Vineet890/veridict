# VERIDICT — Honest Engineering Talking Points

Quick, defensible summary of what actually works, what does **not** yet work, and why the architecture is designed this way.

## What Is Real (Zero Budget, Public Sources)
- **8 real SEC EDGAR 10-K Item 1A filings (`810` chunks)**: `AAPL`, `TSLA`, `NVDA`, `AMZN`, `GOOGL`, `META`, `MSFT`, `JPM` resolved via `company_tickers.json` and fetched at `<=2 req/s` with accession, URL, filed date, and SHA-256 hash.
- **20 real government RSS/Atom headlines**: Federal Reserve Press Releases RSS (`10`) + SEC EDGAR 8-K Atom (`10`) via `defusedxml` allowlisted reader.
- **User-provided portfolios & prices**: Editable/CSV-importable with `localStorage` persistence; explicitly labeled **`user-provided (not market data)`**. Optional Stooq delayed quotes stay **off by default**.
- **Demo preview**: Client-side fixtures only, zero `/api/events` network calls.

## Real Safety & Reliability Wins
- **Security boundary = architectural containment, not regexes**: The regex injection screen is framed strictly as a **best-effort advisory signal** (`0/44` detected on unseen `deepset/prompt-injections`, `0/56` false alarms). Actual protection is tested in CI (`tests/unit/test_containment.py`): the model **never receives portfolio holdings**, **executes zero tools**, **cannot emit `APPROVED`**, fails closed on schema violations or fabricated citations (`INVALID_CITATIONS`), and hands off to exact `Decimal` math + human review.
- **Impact is directional, not calibrated**: The product's value is retrieval + citation + entity/abstention discipline + tamper-evident audit + human gate — not precise price-impact prediction.
- **Recognized ≠ loaded (`abstain:no-evidence`)**: Registry recognizes `50+` US equities with collision guards (`apple harvest`, `Amazon rainforest`, `fed up customers`). Only `8` issuers are loaded locally; unloaded issuers (e.g., `NKE`, `SBUX`, `BA`) deterministically `ABSTAIN` without calling the LLM.
- **Zero cross-company leakage**: Fallback search never drops the issuer filter for company-specific headlines.
- **Browser cookie-only auth & protected `/metrics`**: Browser login omits `access_token` from JSON (`HttpOnly` cookie + CSRF); `/metrics` is off by default and requires `VERIDICT_METRICS_TOKEN` or `ADMIN`.
- **Hard CI coverage**: Blank Postgres + Redis integration job seeds committed real 8-issuer EDGAR excerpts and runs **all** `search`, `ingest`, `reranker`, and `vector` tests; Locust load test runs serially in its own job (`p95 < 500ms`); `pip-audit` audits the exported `uv.lock` with a per-CVE register in [SECURITY.md](SECURITY.md).

## Where It Fails (Measured Honestly)
- **Unseen third-party prompt injections**: `100.0%` miss rate (`0/44`) and `0.0%` false-alarm rate (`0/56`) on `deepset/prompt-injections` test rows `0..99` (zero-shot, untuned). Regexes miss persona hijacks (`"act as an interviewer"`), task resets, and indirect prompt leaks — which is why architectural containment is the real security boundary.
- **Impact MAE vs naive baseline & abstention breakdown**: On frozen `held_out` (`N=24`) with independently labeled real SEC chunk IDs (`Recall@3` `22.9%` / ceiling `60.0%`, `MRR` `0.7014`), `severity-v1.0` hit `100.0%` entity accuracy, `100.0%` citation validity, `100.0%` correct abstention, and `100.0%` in-range (`5 of 5` assessed), yet its MAE (**`0.0180`**) trailed the naive constant `0.05` baseline (**`0.0134`**). Of the `11` unassessed answerable cases, `4` were `model_abstain`, `4` were `rate_limit_or_circuit_breaker` (Groq free tier), and `3` were `no_evidence` (rerank cutoff). A bounded 3-shot prompt (`severity-v1.1`) was tested and **rejected** because it collapsed on `tune` (`1 of 16` assessed, `13` rate-limited/circuit-breaker fallbacks).
- **Free-tier LLM latency & rate limits**: Back-to-back evaluation bursts hit Groq 429s / circuit breaker (`12.5%–54.2%` fallback rate); live single-request latency is typically `~1.5s–3.1s`.
- **Real data parsing lessons**: `MSFT` split `"ITEM 1A. RIS\nK FACTORS"` across inline HTML/newlines, and `JPM`'s submissions JSON was `4.64 MB` (> old `2 MB` cap). Both now have red-on-old / green-on-new regression tests in `tests/unit/test_sec_parser.py`.
