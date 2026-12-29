# VERIDICT — Repeatable Demo Guide

## Mode 1: Offline Client-Side Demo (No Backend Required)
1. Start the frontend (`cd frontend && npm ci && npm run dev`) and open `http://127.0.0.1:5173`.
2. Click **Enter Platform**. Sample fixtures render locally with **zero** `/api/events` calls.

## Mode 2: Full Live Local Stack (Real Postgres + Redis + SEC Filings)
1. Configure `.env`, start `docker compose up -d db redis`, run migrations, provision runtime + admin users, and ingest real filings (`uv run python -m tools.ingest_edgar` + `uv run python -m tools.ingest_news --limit 10`).
2. Start API (`uvicorn services.api.main:app --host 127.0.0.1 --port 8000`), worker (`python -m services.worker.main`), and frontend (`npm run dev`).
3. **Scenario A — Cited filing**: Submit `"Apple faces semiconductor supply chain disruption"` with a synthetic portfolio (`user-provided (not market data)`). Inspect the real SEC 10-K Item 1A citation, URL, filed date, and SHA-256 hash.
4. **Scenario B — Abstain on unloaded issuer**: Submit a headline for `NKE` (recognized in registry, unloaded locally). Observe deterministic `ABSTAIN` (`abstain:no-evidence`) with zero hallucination.
5. **Scenario C — Dual-control approval**: Attempt approval as the creating analyst (`403` SoD). Approve as a second `approver` user (`200`), then retry with a fresh idempotency key (`409` terminal state).
6. **Scenario D — Exact replay & audit verification**: Run `exact` replay (manifest-driven, zero LLM calls) and verify chain integrity at `GET /audit/verify`.
