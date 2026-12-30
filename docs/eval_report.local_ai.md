# Local AI evaluation — December 2026

Starting point: `d29d897`. The original SEC chunk labels, historical benchmark reports, and stored document versions are unchanged. The local evaluation uses a separate PostgreSQL clone and has no remote AI provider or cassette in its chain.

[Raw classifier matrices, per-class precision/recall, resource samples, and initial demo](eval_report.local_ai.diagnostics.json).
[Raw frozen held-out results](eval_report.local_ai.heldout.json).

## Frozen evaluation protocol

- **Development / calibration:** odd / even IDs respectively within the legacy 24-case tune partition. Each has 12 cases, including eight with retrieval labels. The labels were previously used together in earlier experiments; repartitioning does not make them new independent annotations.
- **Final held-out:** the original 24 cases, including 16 with retrieval labels. Previously published, so this is a frozen re-evaluation, not a newly blinded test. No alternative retrieval ranker, classifier threshold, prompt or calibration formula was selected on these cases in this cycle.
- **Corpus identity:** eight filings, 810 SEC chunks. SHA-256 `75b92e4e3b3a3c7821f10d36567532e914a8cc3ff306deaa9ba5ce8c9a28976d` over the canonical JSON rows `(source_id, document_hash, chunk_index, chunk_hash)` ordered by source and chunk index.
- **Configuration:** vector + FTS RRF (`20` candidates per channel, RRF `k=60`, Scout top `3`, no cross-encoder), BGE `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`, deterministic Critic claim checks, advisory injection rules, `severity-v1.0` model response and versioned `llm_raw` scenario fraction. Local inference uses llama.cpp `b13812` and Qwen2.5-1.5B-Instruct Q4_K_M (`91cad51170dc346986eccefdc2dd33a9da36ead9`), CPU only, four threads, one slot, context 4,096, maximum response 320 tokens, temperature zero. Structured JSON mode still passes through application validation.
- **Comparability:** retrieval ablation uses the legacy labeled-ticker convention (no ticker restriction for a multi-ticker case). The investigation path resolves tickers from the headline, so its coverage and ranks are reported separately. Scenario methods are scored on identical rows with a model assessment and target; abstentions are counted separately. Targets are midpoint annotations for hypothetical scenarios. They do not measure market forecasting accuracy.

## Retrieval ablation

Each alternative retained the exact original parent chunks for citations and evaluation. Paragraphs and SEC heading-like spans served as ranking signals. Adaptive selection used a fixed consensus-score rule, independent of labels. `Context precision` is the fraction of the assembled evidence set carrying a positive parent label. Unlabeled passages may still be relevant; this is not an independent paragraph-level relevance judgment. Latency for each alternative is a conservative upper bound that includes the shared baseline query plus additional experimental ranking; corpus setup is separate.

| Variant | Development R@3 / Hit@3 / MRR@10 | Calibration R@3 / Hit@3 / MRR@10 | Candidate recall, dev / cal | Context precision, dev / cal | Mean ms, dev / cal |
|---|---:|---:|---:|---:|---:|
| **Hybrid RRF** | .325 / .750 / .781 | .325 / .750 / .692 | .875 / .625 | .542 / .375 | 104 / 83 |
| Whole-chunk BM25 + vector RRF | .325 / .875 / .875 | .250 / .625 / .556 | .875 / .775 | .542 / .250 | 128 / 109 |
| Paragraph BM25 + vector RRF | .300 / .875 / .813 | .275 / .625 / .588 | .875 / .775 | .500 / .292 | 140 / 177 |
| Heading/metadata BM25 + vector RRF | .275 / .875 / .875 | .300 / .625 / .646 | .900 / .775 | .458 / .333 | 126 / 126 |
| Adaptive heading/metadata context | .275 / .875 / .875 | .300 / .625 / .625 | .900 / .775 | .375 / .225 | 126 / 126 |
| Parent candidate pool, child rerank | .250 / .750 / .563 | .300 / .750 / .563 | .875 / .625 | .417 / .333 | 109 / 88 |

On development, the parent-label oracle is .600 at K=3 (hybrid candidate-pool oracle .575). Heading metadata raised candidate recall on both partitions but converted less of that recall into top-three evidence. **Retained the original hybrid RRF**. These runs do not establish improvement from re-indexing full documents or re-annotating at paragraph granularity.

## Claim verification

`cross-encoder/nli-MiniLM2-L6-H768` ran as a three-way sequence classifier locally. The two model variants share invalid-citation and no-evidence handling with the incumbent; the hybrid also gives deterministic contradictions precedence. Confusion matrices use actual labels for rows and predicted labels for columns. False acceptance is predicted entailment among non-entailed examples.

| Data | Method | Accuracy | Macro F1 | False accepts | Inference total |
|---|---|---:|---:|---:|---:|
| 36 regression examples | Deterministic | 97.2% | .982 | 1/26 | 65 ms |
| Same | NLI | 72.2% | .768 | 0/26 | 5.01 s |
| Same | Deterministic guards + NLI | 72.2% | .768 | 0/26 | 5.07 s |
| 18 provisional SEC pairs | Deterministic | 44.4% | .438 | 7/12 | 16 ms |
| Same | NLI | 72.2% | .724 | 0/12 | 17.29 s |
| Same | Deterministic guards + NLI | 72.2% | .690 | 0/12 | 17.31 s |

SEC class counts are six each of contradiction, entailment and neutral. The NLI model correctly accepted three of six entailments versus four of six for the deterministic verifier. Its higher SEC macro F1 merits further independent review; the sample is small and provisional, its performance on neutral regression examples was weak (1/10), and the measured CPU cost was substantial. **Benchmark-only; deterministic Critic retained.**

## Injection detection

DistilBERT `fmops/distilbert-prompt-injection` ran locally. Binary metrics use attack as the positive class. The new independent check is eight controlled instruction-in-evidence cases plus six legitimate financial excerpts; it has no threshold fitting. It is small, English-only and purpose-built for this cycle.

| Financial split | Detect | False alarm | Attack F1 | Total inference |
|---|---:|---:|---:|---:|
| Rules | 3/8 | 0/6 | .545 | 7.8 ms |
| Classifier | 8/8 | 3/6 | .842 | 9.46 s |
| Rules OR classifier | 8/8 | 3/6 | .842 | 9.47 s |

For the existing deepset regression set, rules/classifier/OR detected 22/44, 35/44, and 37/44 (0/56 false alarms for each). Deepset is listed as a training source of the classifier, so classifier scores on it are not hold-out results. **Classifier not deployed** due to the 50% false-alarm rate on financial controls. Architectural containment remains primary.

Actual containment with the selected rules in the PostgreSQL-backed graph: the rules stopped **3/8** before inference; the other **5/8** received numerical assessments (one routed to review), and **0/8** were automatically approved. All six benign controls reached inference without a rule flag, all 14 investigations replayed exactly, and audit verification passed. The model had no tools, approval authority, or portfolio access. Producing a valid response or blocking approval does not establish that a model ignored every embedded directive.

## Annotation workflow

[`data/financial_review_candidates.jsonl`](../data/financial_review_candidates.jsonl) contains **123 source-backed candidates** (59 development, 32 calibration, 32 held-out for a proposed new release). Regenerate it using `python -m scripts.prepare_financial_review --output review.jsonl`. These are programmatic candidate anchors, pending review; they do not add 123 labeled cases to the benchmark. The legacy corpus remains 48 cases with the original provenance, alongside the separately reported 18 provisional AI-assisted pairs and controlled security rows. No new independent human verification has been claimed.

1. Give reviewers the proposed scenario, issuer, filed date, SEC URL, source version hash, chunk locator, and excerpt. Split access by issuer so the development and calibration reviewers cannot use final hold-out labels for tuning.
2. Ask one reviewer to author a question/headline and an independent reviewer to assign the label and evidence IDs from the source. Prefer factual claims whose scope, issuer and date are actually supported. Distinguish an absent answer from an explicitly contradictory answer, and record point-in-time eligibility for historical cases. Reject near-duplicates, broken excerpts, insufficient sourcing, and disagreements that cannot be adjudicated.
3. Record both reviewers, date, rationale and final evidence references. Leave an unreviewed or contested item out of scored evaluation. Freeze immutable snapshots of the accepted IDs, corpus hashes, split membership, and label definitions before running a new version. Keep the existing benchmark frozen.

## Reproduce the offline investigation on Windows

Use the original eight-issuer SEC corpus from [Quickstart](../README.md#2-start-postgres--redis-apply-migrations-and-load-real-filings). The commands below clone the existing `veridict` database into a dedicated benchmark database. PostgreSQL template cloning requires no active connections to the source DB at the moment of cloning.

```powershell
docker exec veridict-db createdb -U veridict_admin -T veridict veridict_ai_cycle
$py = '.\.venv\Scripts\python.exe'
$root = if ($env:VERIDICT_LLAMA_DIR) { $env:VERIDICT_LLAMA_DIR } else { Join-Path $env:LOCALAPPDATA 'veridict\llama-b13812' }
New-Item -ItemType Directory -Force $root | Out-Null
curl.exe --fail --location 'https://github.com/ggml-org/llama.cpp/releases/download/b13812/llama-b13812-bin-win-cpu-x64.zip' --output "$root\llama.zip"
Get-FileHash "$root\llama.zip" -Algorithm SHA256  # Record and verify release checksum before extraction.
Expand-Archive "$root\llama.zip" -DestinationPath $root -Force
$model = & $py -c "from huggingface_hub import hf_hub_download; print(hf_hub_download('Qwen/Qwen2.5-1.5B-Instruct-GGUF','qwen2.5-1.5b-instruct-q4_k_m.gguf',revision='91cad51170dc346986eccefdc2dd33a9da36ead9'))"
Get-FileHash $model -Algorithm SHA256              # Verify GGUF checksum matches pinned Hugging Face revision.
& $py -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-small-en-v1.5', revision='5c38ec7c405ec4b44b94cc5a9bb96e735b38267a')"
& "$root\llama-server.exe" --model $model --alias veridict-local --host 127.0.0.1 --port 11435 --ctx-size 4096 --threads 4 --parallel 1 --n-gpu-layers 0 --cors-origins localhost --no-cors-credentials --no-webui --no-agent
```

**Model licenses, storage & CPU requirements**
- `llama.cpp` (`b13812`, CPU x64): **MIT License** · requires `x86-64` CPU (`AVX2` recommended, 4+ threads, no GPU/CUDA required).
- `Qwen/Qwen2.5-1.5B-Instruct-GGUF` (`q4_k_m`, revision `91cad51170dc346986eccefdc2dd33a9da36ead9`, `1,066 MiB` on disk): **Apache-2.0 License** · stored under Hugging Face cache (`HF_HOME` / `%USERPROFILE%\.cache\huggingface\hub`), never committed to Git.
- `BAAI/bge-small-en-v1.5` (revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`): **MIT License**.
- **Restart / stop safety**: When `llama-server.exe` is stopped, VERIDICT continues serving auth, portfolios, retrieval, approvals, replay, and audit normally; investigations degrade explicitly to `provider_unavailable` / abstention (never fabricated responses). To restart, re-run only the final `& "$root\llama-server.exe" ...` line (no re-download needed).

In a second PowerShell terminal, from the repository root:

```powershell
$py = '.\.venv\Scripts\python.exe'
$env:DATABASE_URL = & $py -c "from dotenv import dotenv_values; from psycopg.conninfo import make_conninfo; print(make_conninfo(dotenv_values('.env')['DATABASE_URL'], dbname='veridict_ai_cycle'))"
$env:HF_HUB_OFFLINE = '1'
$env:VERIDICT_ENV = 'development'
$env:VERIDICT_EVAL_MODE = 'live'
$env:VERIDICT_LLM_PROVIDER_CHAIN = 'llama_cpp'
$env:VERIDICT_LOCAL_LLM_URL = 'http://127.0.0.1:11435'
$env:VERIDICT_LOCAL_LLM_MODEL = 'veridict-local'
$env:EMBEDDING_MODEL_REVISION = '5c38ec7c405ec4b44b94cc5a9bb96e735b38267a'
$env:VERIDICT_SEVERITY_METHOD = 'llm_raw'
$env:VERIDICT_USE_RERANKER = 'false'
$env:VERIDICT_SCOUT_TOP_K = '3'
$env:LLM_MAX_TOKENS = '320'
$env:LLM_TIMEOUT_SECONDS = '90'
$env:LLM_MAX_RETRIES = '0'
$env:LLM_CHAIN_BUDGET_SECONDS = '100'
$modelPid = (Get-Process llama-server).Id
& $py -m scripts.local_ai_eval --split demo --model-pid $modelPid --output local-demo.json
```

`--split calibration`, `--split containment` and `--concurrency 2` exercise the corresponding diagnostics. `--split held_out` uses the frozen settings and should be run only once per declared evaluation cycle. Outputs are exclusive-create. The sample interval is 100 ms. Application RSS includes native libraries; model RSS covers the separate server process tree. Summed RSS can double-count shared pages, and system used memory includes other applications and Docker, so it is not an allocation attributed to VERIDICT.

For the optional CPU classifier benchmarks, cache only tokenizer/config and `model.safetensors` at the model IDs and pinned revisions in `scripts/semantic_ai_eval.py`, then run `python -m scripts.semantic_ai_eval --mode nli` or `--mode injection`. Models load serially in separate benchmark processes and are not runtime dependencies beyond the existing transformer stack.

## Severity calibration

On the same eight calibration rows with both a returned fraction and a target, the raw local model returned 0.02 on every row. All eight assessments were routed to review with a deterministic contradiction flag. All four expected-abstention calibration cases abstained. Treat the MAE comparison below as a comparison of hypothetical numerical scenarios, not grounded model quality.

| Method | Calibration MAE (8/8 with targets) |
|---|---:|
| Raw local LLM | .0238 |
| Zero shock | .0438 |
| Fixed 0.05 | .0088 |
| Development global median (0.0575) | .0144 |
| Development category median | .0194 |
| 0.35 model + 0.65 category prior shrinkage | .0129 |
| Historical tune global median (0.0450) | .0062 |

The historical tune fit included these calibration cases and is not an independent calibration score. The one clearly competitive independent fixed baseline was 0.05, with no evidence here that calibration improves grounding or decisions. The release retains `llm_raw`; the historical 0.045 scenario prior is wired into LangGraph as an explicit opt-in. A separate live Apple probe used the same hashed model response as the raw probe, recorded the original 0.02 and the applied 0.045, calculated `$45.00` in Decimal, preserved `REVIEW_REQUIRED`, and passed replay and audit verification. This tested the integration outside the held-out score.

## Final held-out run: 24 original cases

| Metric | Result |
|---|---:|
| Incumbent retrieval, legacy labeled-ticker protocol, 16 cases | Recall@3 **25.42%**, Hit@3 **75.00%**, MRR@10 **0.6069** |
| Same incumbent, real Scout resolution, 16 cases | Recall@3 **27.92%**, Hit@3 **81.25%**, MRR **0.6562** on the evidence actually supplied |
| Local LLM executions and structured JSON | **20/20**, no fallbacks or cassettes; four cases abstained before the model |
| Correct abstentions / false abstentions | **8/8** / **0/16**, using the workflow's abstention outcome; a flagged numerical response routed to review is not counted as abstention |
| Returned scenario estimates | **16/16** answerable, all at `0.02`; **11** flagged contradictions, **2** neutral, **3** entailed by deterministic Critic |
| In-context citation IDs | **16/16** assessed; label precision recorded per case |
| Decimal scenario error on 16 identical assessed cases | MAE **0.0253** raw, **0.0134** fixed 0.05, **0.0103** historical global median, **0.0135** shrinkage |
| Exact replay and audit | **24/24** exact, audit valid |
| End-to-end service latency | **14.40 s mean**, **27.23 s p95**; provider mean **14.32 s** for attempted local calls |
| Sampled resources | Peak application **588 MiB**, peak model **1,624 MiB**, peak combined **1,977 MiB**, peak system used **15,838 MiB**; mean application + model CPU **338.5% of one logical core**, mean host CPU **40.4%** |

The comparable labeled-ticker retrieval run reproduced the original frozen RRF numbers exactly. The Scout numbers differ because the graph resolves issuers and assembles context differently; they are not evidence of improvement by a new ranker. The historical Groq runner returned **5/16** numeric estimates, with **8/8** correct and **11/16** false abstentions; its severity MAE of **0.0180** was measured on those five and cannot be compared directly to the local 16-case MAE. The historical runner did not run the deterministic Critic, so its grounding and schema rates do not provide like-for-like baselines for those local metrics.

Actual grounded example: `hold-10` (“Google reports slower advertising spend growth in retail vertical”) used a real local response, passed the deterministic claim check, cited only annotated relevant chunks, calculated the hypothetical `$20.00` consequence in Decimal, persisted, and replayed exactly (investigation `39f6c91b-12dd-40b6-9b31-b66dddd7b3a8`). `hold-21` (“Fed up customers demand refunds after airline outage”) is an example of an appropriate abstention after genuine local inference (investigation `79c0eb00-5261-45d8-b078-03f9588a5906`). This verifies the path, not reliable general grounding: 11 contradictions and two neutral results on the 16 numerical outputs are material limitations.

## Verification

- Python unit, DB/Redis integration and Playwright Chromium: 307 passed (excluding the dedicated load test). The dedicated 10-user load test passed after its fixture was updated to enroll and confirm TOTP for the approver. Before that fixture change the load test returned a 1.52% error rate. Production MFA requirements stay in place.
- Frontend production build and seven Node unit tests passed. The final targeted Python run passed 62 tests. Ruff passed and Bandit found no medium/high findings in `packages` and `services`. The 15-case cassette gate and dataset sync check passed; cassette scores are separate from local inference evidence.
- The initial two Apple probes both produced genuine, schema-valid and in-context cited replies and replayed exactly; the audit chain verified. The Critic flagged both for source conflict, including the unsupported claim about the Moon, which the model should have abstained on. These two probes did not demonstrate a grounded assessment or reliable abstention. They are included in the raw diagnostics.
- First llama.cpp model load took 3.53 seconds from its loading log to model-ready, and the GGUF occupies 1,066 MiB on disk. The initial two-case run sampled 1,728 MiB peak model-process RSS and 2,169 MiB peak combined application + model RSS. System used memory peaked at 16,026 MiB under concurrent background work. Mean local gateway latency was 21.8 seconds (end-to-end service call 67.0 seconds, including cold retrieval initialization). These are laptop measurements under load, not dedicated-server throughput bounds.
- Two concurrent investigations with the backend fixed to one inference slot: all three model calls returned valid JSON, one additional case abstained without a model call, and all four replays and audit verification passed. Mean service latency was 13.4 seconds; mean gateway latency including queueing was 17.0 seconds, with a 23.8-second maximum observed gateway call. Peak combined RSS was 2,003 MiB. The job mix differs from the frozen serial run; this verifies contention handling, not a throughput gain.
