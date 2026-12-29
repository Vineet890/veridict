# VERIDICT — Benchmarks & Raw Report Index

All metrics point to committed, reproducible reports — never fabricated or cherry-picked.

## 1. Authoritative Raw Reports
- Frozen held-out evaluation (`N=24` tune / `N=24` held-out, real 8-issuer corpus, `810` chunks): [eval_report.heldout.md](eval_report.heldout.md) ([JSON](eval_report.heldout.json))
- Live golden evaluation (`2.1-live`, `N=9`, real SEC chunk labels): [eval_report.live.md](eval_report.live.md)
- Offline cassette regression gate (`N=15`): [eval_report.md](eval_report.md)
- Historical Locust load report: [load_test_report.md](load_test_report.md)

## 2. Headline Honest Numbers (`9208d34`)
- **Held-out retrieval (`k=3`, up to 5 real SEC chunks labeled/case → max `Recall@3 = 60.0%`)**: `Recall@3 = 22.9% (n=16)`, `MRR = 0.7014`.
- **Held-out impact (`severity-v1.0`, kept active)**: `In-Range = 100.0% (5 of 5 assessed)`, `MAE = 0.0180` vs constant `0.05` baseline `0.0134`.
- **Held-out abstention breakdown (`v1.0`)**: `5` assessed, `4` `model_abstain`, `3` `no_evidence`, `4` `rate_limit_or_circuit_breaker` (Groq free tier).
- **Why `severity-v1.1` was rejected**: collapsed to `1 of 16` assessed on `tune` (`13` rate-limit/circuit-breaker fallbacks).
- **Unseen prompt-injection benchmark (`deepset/prompt-injections`, `N=100`, zero-shot)**: `0/44` detected (`100.0%` miss rate), `0/56` false alarms. Regex screen is advisory only.
- **Load test caveat**: Read/cached traffic (`investigations.*`, `events.unread-count`) holds `p95 < 500ms` on CI; live LLM p95 is `~33.9s` (`eval_report.live.md`). Concurrent AI throughput is **not** proven by cached read benchmarks.
