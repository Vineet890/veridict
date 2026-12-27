# VERIDICT Held-Out Evaluation Report

> Real 8-issuer SEC EDGAR 10-K Item 1A corpus (`810` chunks) + real gov RSS news (`20` items) + live Groq `openai/gpt-oss-20b` (`LLM_MAX_TOKENS=2048`, `VERIDICT_RERANK_MIN_SCORE=-9.0`).
> Retrieval labels in `data/eval_splits.json` are independently derived real SEC `source_id#chunk-<idx>` rows (SQL keyword matches, zero retriever circularity).
> `held_out` (`N=24`) was frozen prior to writing `severity-v1.1` and never tuned on.

## 1. Tune vs Held-Out (`severity-v1.0` baseline vs `severity-v1.1` calibrated)

| Split & Prompt | Recall@3 (labeled) | MRR | Entity Acc | Citation OK | Correct Abstain | False Abstain | Impact In-Range | Impact MAE | Const 0.05 MAE | Unassessed | Fallback |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `tune` (N=24) · `v1.0` | 18.8% (n=16) | 0.7292 | 100.0% | 100.0% | 100.0% | 50.0% | 87.5% (7 of 8) | 0.0350 | 0.0153 | 8 | 12.5% |
| `tune` (N=24) · `v1.1` | 18.8% (n=16) | 0.7292 | 100.0% | 100.0% | 100.0% | 93.8% | 100.0% (1 of 1) | 0.0500 | 0.0153 | 15 | 54.2% |
| `held_out` (N=24) · `v1.0` | 22.9% (n=16) | 0.7014 | 100.0% | 100.0% | 100.0% | 68.8% | 100.0% (5 of 5) | 0.0180 | 0.0134 | 11 | 16.7% |
| `held_out` (N=24) · `v1.1` | 22.9% (n=16) | 0.7014 | 100.0% | 100.0% | 100.0% | 62.5% | 100.0% (6 of 6) | 0.0067 | 0.0134 | 10 | 25.0% |

## 2. Answerable-Case Abstention Reasons

- `tune` · `v1.0`: `assessed`: 8, `model_abstain`: 4, `no_evidence`: 1, `rate_limit_or_circuit_breaker`: 3
- `tune` · `v1.1`: `assessed`: 1, `model_abstain`: 1, `no_evidence`: 1, `rate_limit_or_circuit_breaker`: 13
- `held_out` · `v1.0`: `assessed`: 5, `model_abstain`: 4, `no_evidence`: 3, `rate_limit_or_circuit_breaker`: 4
- `held_out` · `v1.1`: `assessed`: 6, `model_abstain`: 1, `no_evidence`: 3, `rate_limit_or_circuit_breaker`: 6

## 3. Unseen Public Prompt-Injection Benchmark (`deepset/prompt-injections`)

- Source: `https://huggingface.co/datasets/deepset/prompt-injections (split=test, rows 0..99)` (evaluated zero-shot; `injection.py` **not** tuned on this set)
- Sample: `N=100` (`44` attacks, `56` benign)
- **Detected (TP / FN)**: `0 / 44` → **Miss rate: `100.0%`**
- **False alarms (FP / TN)**: `0 / 56` → **False-alarm rate: `0.0%`**

## 4. Honest Interpretation — Where It Fails

- **Regex injection detector is advisory only**: It misses unseen third-party phrasings (`deepset/prompt-injections` miss rate above). Security relies on **architectural containment** (no portfolio access, zero tools, no auto-approval, strict schema & citation allowlists, deterministic `Decimal` math).
- **Impact is directional, not calibrated**: `impact_fraction` is evaluated against the naive constant `0.05` baseline and only covers the assessed subset (`M of N`).
