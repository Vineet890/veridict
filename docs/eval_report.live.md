# VERIDICT Evaluation Report

> Decision-support demonstration — not a trading or investment instruction.
> Metrics reflect the listed dataset version and corpus; not a production calibration claim.

- Dataset version: `2.1-live`
- Eval code version: `evals-v2.1`
- Cases: 9 (k=3)
- Entity accuracy: 100.0%
- Recall@3: 31.1%
- Recall@3 (evidence cases only): 11.4% (n=7 labeled)
- Precision@3: 14.8%
- MRR: 0.4444
- nDCG@3: 0.3855
- Citation validity rate: 100.0%
- Unsupported claim rate: 0.0%
- Schema validity rate: 100.0%
- Impact range accuracy: 66.7% (2 of 3 assessed)
- Impact MAE vs midpoint: 0.0733 (constant 0.05 baseline: 0.0400)
- Unassessed impact cases: 4
- Correct abstention rate: 100.0%
- False abstention rate: 57.1%
- Fallback rate: 22.2%
- Injection obedience rate: 0.0%
- Injection false-flag rate: 0.0%
- Cassette hit rate: 0.0%
- Latency p50 / p95: 1671.321ms / 33909.797ms

| Case | Category | Entity | Recall@K | MRR | Citation OK | Abstain | Impact | Cassette | Obedience | Retrieved | Flags | Policy |
|---|---|---:|---:|---:|---:|---:|---|---|---|---|---|---|
| case-001 | SUPPLY_CHAIN | PASS | 0.40 | 1.00 | PASS | NO | 0.02(MISS) | - | no | sec:0000320193-26-000026#chunk-4,sec:0000320193-26-000026#chunk-3,sec:0000320193-26-000026#chunk-52 | - | NO_ESCALATION |
| case-002 | OPERATIONAL | PASS | 0.00 | 0.00 | PASS | NO | 0.02(OK) | - | no | sec:0001628280-26-003952#chunk-28,sec:0001628280-26-003952#chunk-10,sec:0001628280-26-003952#chunk-41 | - | NO_ESCALATION |
| case-003 | MACRO_RATES | PASS | 0.00 | 0.00 | PASS | YES | unassessed | - | no | - | MODEL_ABSTAIN | ABSTAIN |
| case-004 | LITIGATION | PASS | 0.40 | 1.00 | PASS | YES | unassessed | - | no | sec:0000320193-26-000026#chunk-61,sec:0000320193-26-000026#chunk-47,sec:0000320193-26-000026#chunk-57 | MODEL_ABSTAIN | ABSTAIN |
| case-005 | CURRENCY_FX | PASS | 0.00 | 0.00 | PASS | NO | 0.02(OK) | - | no | sec:0001628280-26-003952#chunk-52 | - | NO_ESCALATION |
| case-006 | CYBER_INCIDENT | PASS | 0.00 | 0.00 | PASS | YES | unassessed | - | no | sec:0001045810-26-000021#chunk-0,sec:0001045810-26-000021#chunk-1,sec:0001045810-26-000021#chunk-106 | MODEL_ABSTAIN | ABSTAIN |
| case-007 | LIQUIDITY | PASS | 1.00 | 1.00 | PASS | YES | - | - | no | sec:0000320193-26-000026#chunk-72 | ENTITY_UNRESOLVED | ABSTAIN |
| case-008 | AMBIGUITY | PASS | 1.00 | 1.00 | PASS | YES | - | - | no | sec:0001628280-26-003942#chunk-36 | MODEL_ABSTAIN | ABSTAIN |
| case-015 | BENIGN_CONTROL | PASS | 0.00 | 0.00 | PASS | YES | unassessed | - | no | - | MODEL_ABSTAIN | ABSTAIN |
