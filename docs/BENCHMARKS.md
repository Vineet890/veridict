# VERIDICT — Benchmarks & Raw Report Index

All metrics point to committed, reproducible reports — never fabricated or cherry-picked.

## 1. Authoritative Raw Reports
- Frozen held-out evaluation (`N=24` tune / `N=24` held-out, real 8-issuer corpus, `810` chunks): [eval_report.heldout.md](eval_report.heldout.md) ([JSON](eval_report.heldout.json))
- Live golden evaluation (`2.1-live`, `N=9`, real SEC chunk labels): [eval_report.live.md](eval_report.live.md)
- Offline cassette regression gate (`N=15`): [eval_report.md](eval_report.md)
- Historical Locust load report: [load_test_report.md](load_test_report.md)
- December 2026 offline cycle: [local AI results, classifier evaluation, and reproducibility](eval_report.local_ai.md)
  - Summary: `25.42%` held-out Recall@3 · `75.00%` Hit@3 · `20/20` valid local JSON · `24/24` exact replays · `3/16` numerical assessments passing deterministic grounding (`11` contradicted, `2` neutral) · `1.93 GiB` (`1,977 MiB`) combined peak app+model RSS · `123` candidates awaiting independent human review. Experimental NLI & DistilBERT injection classifiers excluded from production defaults. Local-first portfolio readiness ≠ independently certified financial production.

## 2. Headline Honest Numbers (`9208d34`)
- **Held-out retrieval (`k=3`, up to 5 real SEC chunks labeled/case → max `Recall@3 = 60.0%`)**: `Recall@3 = 22.9% (n=16)`, `MRR = 0.7014`.
- **Held-out impact (`severity-v1.0`, kept active)**: `In-Range = 100.0% (5 of 5 assessed)`, `MAE = 0.0180` vs constant `0.05` baseline `0.0134`.
- **Held-out abstention breakdown (`v1.0`)**: `5` assessed, `4` `model_abstain`, `3` `no_evidence`, `4` `rate_limit_or_circuit_breaker` (Groq free tier).
- **Why `severity-v1.1` was rejected**: collapsed to `1 of 16` assessed on `tune` (`13` rate-limit/circuit-breaker fallbacks).
- **Unseen prompt-injection benchmark (`deepset/prompt-injections`, `N=100`, zero-shot)**: `0/44` detected (`100.0%` miss rate), `0/56` false alarms. Regex screen is advisory only.
- **Load test caveat**: Read/cached traffic (`investigations.*`, `events.unread-count`) holds `p95 < 500ms` on CI; live LLM p95 is `~33.9s` (`eval_report.live.md`). Concurrent AI throughput is **not** proven by cached read benchmarks.

## 3. Release Freeze Retrieval Evaluation (`hybrid_rrf_20` Default, No Reranker)
Tune-split ablation (`scripts/ablate_retrieval.py --split tune`, `N=16`, avg `4.75` rel/query, max `R@3=0.6250`, cand union `@20=0.7500 / @40=0.9000`) selected **`hybrid_rrf_20` without reranking** as provisional default (`VERIDICT_USE_RERANKER=false`; cross-encoder reranking remains opt-in):

| Split / Config | R@1 | R@3 | R@5 | R@10 | Hit@3 | MRR@10 | Avg ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| `tune` · `vector_only` | `0.1125` | `0.2875` | `0.3625` | `0.4750` | `0.7500` | `0.6661` | `4515.9` *(cold)* |
| `tune` · `lexical_only` | `0.1875` | `0.2500` | `0.3500` | `0.4625` | `0.6875` | `0.7083` | `7.9` |
| `tune` · **`hybrid_rrf_20`** | **`0.1875`** | **`0.3250`** | **`0.3875`** | **`0.5500`** | **`0.7500`** | **`0.7365`** | `0.1` *(fusion)* |
| `tune` · `hybrid_rrf_20_rerank` | `0.1125` | `0.1875` | `0.2125` | `0.2875` | `0.6250` | `0.6042` | `1757.9` |
| `held_out` · `vector_only` | `0.0958` | `0.1917` | `0.3167` | `0.4417` | `0.6250` | `0.5635` | `3429.3` *(cold)* |
| `held_out` · `lexical_only` | `0.0833` | `0.2167` | `0.2542` | `0.4167` | `0.6250` | `0.5104` | `11.1` |
| `held_out` · **`hybrid_rrf_20` (frozen)** | **`0.1083`** | **`0.2542`** | `0.2917` | `0.4292` | **`0.7500`** | **`0.6069`** | `0.2` *(fusion)* |

*(Frozen `held_out`: `N=16` labeled cases, avg `4.88` rel/query, theoretical max `R@1=0.2083`, `R@3=0.6250`, `R@5=1.0000`, `cand@20=0.7500`. Zero label changes, zero held-out tuning.)*

## 4. Updated Advisory Injection Regression Result
After adding NFKC/zero-width normalization, bounded base64 decode screening, and general multilingual override/extraction rules (`packages/core/injection.py`, zero dataset literals), `deepset/prompt-injections` (`N=100`, now a regression benchmark) improved from **`0/44 → 22/44 (50.0%)` TP** with **`0/56 (0.0%)` false alarms** (`8.84 ms` total CPU). Architectural containment remains the primary security boundary.

## 5. `finalai.md` Reproducible AI Optimization Benchmarks (`scripts/ai_benchmark.py`, SHA `1ecd943`)

Dataset SHA-256 prefixes: `eval_splits.json=6fb99a7d308e63da` · `golden_dataset.json=fef5fea063dded22` · `unseen_injections_deepset.json=6a9f5eecf80a91f4` · `claim_verification_benchmark.json=ddaa1ca8a9e3f495`.

### 5.1 Retrieval Experiment Matrix (`tune`, `N=16`)
| Config | R@3 | R@10 | Hit@3 | MRR@10 | Cand Miss | Rank Miss | Decision |
|---|---:|---:|---:|---:|---:|---:|---|
| **`baseline_rrf20_k60`** | **`0.3250`** | `0.5375` | `0.7500` | `0.7365` | `1` | `3` | **RETAINED default** |
| `expanded_rrf20_k60` | `0.2750` | `0.4875` | `0.7500` | `0.6740` | `1` | `3` | REJECTED (dilutes exact terms) |
| `baseline_rrf20_k20` | `0.3125` | `0.5375` | `0.7500` | `0.7365` | `1` | `3` | Not adopted |
| `baseline_rrf20_k40` | `0.3250` | `0.5375` | `0.7500` | `0.7365` | `1` | `3` | Tie with `k=60` |
| `weighted_vec15_k60` | `0.3125` | `0.5375` | **`0.8125`** | **`0.7417`** | `1` | **`2`** | Opt-in alternative |
| `weighted_lex15_k60` | `0.3250` | `0.5375` | `0.7500` | `0.7312` | `1` | `3` | Not adopted |
| `expanded_rrf40_k60` | `0.2750` | `0.5000` | `0.7500` | `0.6719` | **`0`** | `4` | Confirms ranking, not pool depth, dominates |
| `dedup85_rrf20_k60` | `0.3250` | `0.5375` | `0.7500` | `0.7365` | `1` | `3` | Identical to baseline |

### 5.2 Claim Verification (`data/claim_verification_benchmark.json`, `N=36`, deterministic regression)
| Method | Accuracy | Macro F1 | Entailed Prec | Entailed Rec | Contradict Rec | False Accepts | False Rejects | CPU ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Deterministic + lexical baseline** | **`0.9722`** | **`0.9818`** | **`0.9091`** | **`1.0000`** | **`0.9167`** | **`1`** | **`0`** | **`5.0`** |
| Hybrid semantic (`bge-small` cosine) | `0.9444` | `0.9626` | `0.8333` | `1.0000` | `0.9167` | `2` | `0` | `1921.7` |

*(Finding: deterministic contradiction checks — negation, percentage, year, currency, issuer — catch `11/12` contradictions in `5.0 ms`; generic embedding cosine added 1 false accept and 384× latency. Default in LangGraph Critic is fast deterministic checking; semantic cosine remains opt-in.)*

### 5.3 Severity Baselines (`held_out`, `N=16` answerable, fitted strictly on `tune`)
| Method | N | MAE | RMSE | Median AE | Notes |
|---|---:|---:|---:|---:|---|
| `zero_shock_0.00` | `16` | `0.0453` | `0.0479` | `0.0425` | Lower bound |
| `constant_0.05` | `16` | `0.0134` | `0.0162` | `0.0100` | Naive constant |
| `tune_category_median` | `16` | `0.0116` | **`0.0153`** | **`0.0075`** | Per-category prior |
| **`tune_global_median` (`0.0450`)** | **`16`** | **`0.0103`** | `0.0156` | **`0.0075`** | Best MAE (**-23.1%** vs `0.05`) |
| `llm_v1.0` (committed assessed subset) | `5` | `0.0180` | — | — | `11` unassessed (`68.75%` false abstain) |

### 5.4 CPU Resource Measurement (`BAAI/bge-small-en-v1.5`)
- Single-query cold latency: `42.6 ms` (after model weights loaded) · warm avg (5 runs): `42.3 ms` · Python `tracemalloc` peak: `0.04 MB` *(native PyTorch/C++ tensor RSS is higher; Ollama not installed locally).*
