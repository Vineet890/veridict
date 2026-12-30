# Production Compose Verification Record (`docker-compose.prod.yml`)

> **Update (`2026-12-30`)**: `GROQ_API_KEY` is now **optional** (`${GROQ_API_KEY:-}`) so local-first deployments start cleanly without cloud credentials; `api` mounts a persistent volume (`veridict_prod_keys:/app/.veridict_keys`) for local Ed25519 keys on `read_only: true`; `worker` (`services/worker/main.py`) and Redis `volatile-ttl` are configured. Validated cleanly via `docker compose -f docker-compose.prod.yml config --quiet` with zero `GROQ_API_KEY`.

Executed locally on 2026-12-27 using an isolated Docker Compose project (`-p veridict-prodtest`) with throwaway credentials and a host port override (`127.0.0.1:18080:8080`) so dev containers (`veridict-db`, `veridict-redis`) and volumes (`veridict_pgdata`) were untouched.

## Bugs Found & Fixed During This Run

1. **Missing runtime DB role bootstrap (`docker-compose.prod.yml`)**: Migration `0003_least_privilege_roles.sql` creates only `NOLOGIN` role `veridict_app`. On a fresh DB, `migrate` exited `0` leaving only `veridict_admin` and `veridict_app` — `veridict_runtime` did not exist. Added [provision_runtime_role.py](../scripts/provision_runtime_role.py) (with unit tests in [test_provision_runtime_role.py](../tests/unit/test_provision_runtime_role.py)) and chained it after `packages.db.migrate` in the `migrate` service command.
2. **Read-only filesystem crash (`Dockerfile`)**: `api` runs with `read_only: true` and `tmpfs: [/tmp]`, and `uv run --no-sync uvicorn` crashed in a restart loop (`Failed to initialize cache at /home/veridict/.cache/uv: Read-only file system`). Changed `Dockerfile` `CMD` to invoke `/app/.venv/bin/uvicorn` directly.

## Verified Legs (Observed Live)

| Leg | Evidence |
|---|---|
| `docker-compose.prod.yml` syntax | `compose config --quiet` exited `0`. |
| Image builds (`--build`) | `frontend`: **`76.1 MB`**; `migrate` (`PRELOAD_MODELS=false`): **`9.37 GB`**; `api` (`PRELOAD_MODELS=true`): **`9.76 GB`**. |
| `db` + `redis` startup & isolation | Both `Healthy`. `db` published ports `{"5432/tcp": null}` (no host port); attached only to `internal: true` network `backend_internal`. Outbound TCP to `1.1.1.1:443` from `db` failed with `Network is unreachable`. |
| One-off `migrate` + runtime role | Applied all 10 migrations (`0001_init`–`0010_app_role_trace_grants`), then printed `Runtime role veridict_runtime: created (veridict_app granted, CREATE revoked)`. `pg_roles` confirmed `rolcanlogin=t, rolsuper=f, rolcreatedb=f, rolcreaterole=f, rolbypassrls=f`. |
| `api` bind, `read_only`, production mode | `Healthy`, `read_only: true`, bound to `http://0.0.0.0:8000`. `GET /api/health` → `200`; `GET /api/ready` → `200 {"status":"ready","storage":"postgres"}` (connected as `veridict_runtime`); `GET /api/docs` → `404` (`VERIDICT_ENV=production`). |
| Preloaded offline ML models | Inside `api` with `read_only: true` and `TRANSFORMERS_OFFLINE=1`, loaded `BAAI/bge-small-en-v1.5` (`199/199` weights) and `cross-encoder/ms-marco-MiniLM-L-6-v2` (`105/105` weights) using `local_files_only=True`: output `(1, 384)` and rerank score `-8.7458`. |
| Outbound `egress` network from `api` | `api` attached to both `backend_internal` and `egress`. TLS HTTPS request to `https://api.groq.com/openai/v1/models` succeeded at the network/TLS layer (HTTP `403`, no API key sent). |
| `frontend` Nginx SPA + `/api` proxy | `Healthy`, `read_only: true`, bound to `127.0.0.1:18080:8080`. `GET /` → `200` SPA HTML (`X-Content-Type-Options: nosniff`). `POST /api/auth/login` with `X-Client-Type: browser` → `200`, `access_token` omitted from JSON, `Set-Cookie` carried `HttpOnly; SameSite=lax; Secure`. |
| SSE headers & unbuffered heartbeat | Unauthenticated `GET /api/events/stream` → `401`. Authenticated `GET /api/events/stream` → `200`, `Content-Type: text/event-stream; charset=utf-8`, `Cache-Control: no-cache`, `Transfer-Encoding: chunked`, streamed `: heartbeat` chunks in real time. |

## Known Build Limitation & CPU-Only PyTorch Fix

- **Previous baseline (`9.37 GB` / `9.76 GB`)**: `uv.lock` resolves PyPI's default Linux `torch` wheel, pulling ~20 unused NVIDIA CUDA runtime libraries.
- **CPU-only `Dockerfile` switch (implemented, final image size pending CI)**: `Dockerfile` now strips `torch`, `triton`, `cuda-*`, and `nvidia-*` from `uv export --frozen --no-dev` and installs `torch==2.15.0+cpu` (`199.8 MiB`) from `https://download.pytorch.org/whl/cpu` (keeping `PRELOAD_MODELS` on `/app/.venv/bin/python`). A local rebuild confirmed all `135` CPU packages resolved and installed cleanly with zero NVIDIA/CUDA/Triton downloads; the final `torch==2.15.0+cpu` download timed out on this slow local link (`~30 min`), so the exact rebuilt image size is left to the `container-scan` CI build rather than estimated.

## Explicitly Untested Legs

- **Live `event: notification` push through the prod compose stack**: The probe inserted a raw SQL row bypassing `emit_event` (which invalidates the 60s Redis event cache), so only `: heartbeat` chunks were observed over the 20s window. Application-level `emit_event` SSE delivery is covered by the integration suite, not re-run inside `veridict-prodtest`.
- **Authenticated Groq LLM completion from inside `api`**: Only TLS/HTTP reachability to `api.groq.com` was tested (using a placeholder `GROQ_API_KEY`). No live completion or cassette-mode run was executed inside the prod compose container.
- **External TLS-terminating reverse proxy & HTTPS browser cookie flow**: Plain HTTP `127.0.0.1:18080` was tested; Caddy/Traefik/ALB TLS termination, HSTS in a browser, and `Secure` cookie transport over HTTPS were not tested.
- **Postgres TLS (`ssl=on`), WAL archiving, KMS/external WORM checkpoints, and off-host backups**: Not configured or tested in the local compose template.
- **Multi-replica horizontal scaling / failover / soak testing**: Not tested; single-host compose template only.
