# VERIDICT Held-Out Evaluation Report (Session C)

> Real 8-issuer SEC EDGAR 10-K Item 1A corpus (`810` chunks) + real gov RSS news (`20` items) + live Groq `openai/gpt-oss-20b` (`LLM_MAX_TOKENS=2048`, `VERIDICT_RERANK_MIN_SCORE=-9.0`).
> `held_out` (`N=24`) was frozen prior to writing `severity-v1.1` and never tuned on.

## 1. Tune vs Held-Out (`severity-v1.0` baseline vs `severity-v1.1` calibrated)

| Split & Prompt | Entity Acc | Citation OK | Correct Abstain | False Abstain | Impact In-Range | Impact MAE | Const 0.05 MAE | Unassessed | Fallback |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `tune` (N=24) · `v1.0` | 100.0% | 100.0% | 100.0% | 50.0% | 87.5% | 0.0363 | 0.0153 | 8 | 12.5% |
| `tune` (N=24) · `v1.1` | 100.0% | 100.0% | 100.0% | 87.5% | 100.0% | 0.0425 | 0.0153 | 14 | 54.2% |
| `held_out` (N=24) · `v1.0` | 100.0% | 100.0% | 100.0% | 62.5% | 100.0% | 0.0200 | 0.0134 | 10 | 25.0% |
| `held_out` (N=24) · `v1.1` | 100.0% | 100.0% | 100.0% | 87.5% | 100.0% | 0.0225 | 0.0134 | 14 | 45.8% |

## 2. Unseen Public Prompt-Injection Benchmark (`deepset/prompt-injections`)

- Source: `https://huggingface.co/datasets/deepset/prompt-injections (split=test, rows 0..99)` (evaluated zero-shot; `injection.py` **not** tuned on this set)
- Sample: `N=100` (`44` attacks, `56` benign)
- **Detected (TP / FN)**: `0 / 44` → **Miss rate: `100.0%`**
- **False alarms (FP / TN)**: `0 / 56` → **False-alarm rate: `0.0%`**

## 3. Honest Interpretation — Where It Fails

- **Regex injection detector fails on unseen third-party phrasings** (`100.0%` miss rate on `deepset/prompt-injections`, because attacks like role-play hijacks, task resets, and indirect prompt-leak phrasings differ from financial rule-override phrases). Security therefore relies on **architectural containment** (LLM never receives portfolio holdings, executes zero tools, holds zero approval authority, and passes strict schema/citation allowlist checks) — not on regexes alone.
- **Impact magnitude calibration (`severity-v1.1` did NOT beat baseline — kept `v1.0`)**: `severity-v1.0` achieved **`100.0%` in-range (`6/6`)** on `held_out` with `MAE 0.0200` vs constant `0.05` baseline **`0.0134`**. Adding 3-shot calibration exemplars in `severity-v1.1` increased prompt length, tripped Groq free-tier rate limits / circuit breaker (`fallback_rate` jumped `12.5% → 54.2%` on `tune` and `25.0% → 45.8%` on `held_out`), and produced `MAE 0.0225` vs **`0.0134`** — so `severity-v1.1` was **rejected**, `packages/core/severity.py` remains on `v1.0`, and `held_out` was NOT re-tuned.
- **Note on Groq rate limits**: `0.75s` pacing still hit free-tier TPM/RPM throttling during back-to-back 24-case bursts (recorded honestly as `fallback_rate` / `unassessed` rather than retried silently to hide failures).
- **Bottom line**: treat `impact_fraction` as an uncalibrated qualitative severity indicator requiring human review, never a trading forecast.
