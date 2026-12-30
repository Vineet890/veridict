# VERIDICT — Repeatable Demo Guide

## Mode 1: Offline Client-Side Demo (No Backend Required)
1. Start the frontend (`cd frontend && npm ci && npm run dev`) and open `http://127.0.0.1:5173`.
2. Click **Enter Platform**. Sample fixtures render locally with **zero** `/api/events` network calls.

## Mode 2: Full Live Local Stack (Real Postgres + Redis + SEC Filings)
1. Copy `.env.example` to `.env`, set passwords/secrets, run `docker volume create veridict_pgdata`, then `docker compose up -d db redis`.
2. Run `uv sync --frozen`, `uv run python -m packages.db.migrate`, `uv run python scripts/provision_runtime_role.py`, and `uv run python scripts/provision_admin.py`.
3. Ingest real filings: `uv run python -m tools.ingest_edgar` and `uv run python -m tools.ingest_news --limit 10`.
4. Start API (`uvicorn services.api.main:app --host 127.0.0.1 --port 8000`), standalone worker (`python -m services.worker.main`), and frontend (`npm run dev`).
5. **Scenario A — Cited filing**: Submit `"Apple faces semiconductor supply chain disruption"` with a synthetic portfolio (`user-provided (not market data)`). Inspect the real SEC 10-K Item 1A citation, URL, filed date, and SHA-256 hash.
6. **Scenario B — Abstain on unloaded issuer**: Submit a headline for `NKE` (recognized in registry, unloaded locally). Observe deterministic `ABSTAIN` (`abstain:no-evidence`).
7. **Scenario C — MFA & dual-control approval**: Enroll TOTP (`/auth/mfa/enroll` → `/confirm`). Attempt approval as the creating analyst (`403` SoD). Approve as a second MFA-verified `approver` (`200`), then retry with a fresh idempotency key (`409` terminal state).
8. **Scenario D — Exact replay & audit verification**: Run `exact` replay (manifest-driven, zero LLM calls), verify `GET /audit/verify`, and sign/verify a local checkpoint via `python -m scripts.checkpoint_tool sign-db` / `verify`.

For offline CPU-only LLM generation using `llama.cpp` + `Qwen2.5-1.5B-Instruct`, see [eval_report.local_ai.md](eval_report.local_ai.md#reproduce-the-offline-investigation-on-windows).

## Additional Product Screenshots

| Obsidian Dark — Landing | Alabaster Light — Landing |
| :---: | :---: |
| <img src="../assets/screenshots/landing-dark.png" alt="VERIDICT landing page in Obsidian Dark theme" width="460" /> | <img src="../assets/screenshots/landing-light.png" alt="VERIDICT landing page in Alabaster Light theme" width="460" /> |

| Audit & System — Chained Ledger Verification | Mobile Responsive (`390×844`) |
| :---: | :---: |
| <img src="../assets/screenshots/system-dark.png" alt="Audit and system screen showing verified hash-chained ledger records" width="460" /> | <img src="../assets/screenshots/mobile-dark.png" alt="VERIDICT investigations workbench on mobile viewport" width="220" /> |
