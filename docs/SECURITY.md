# Security Notes & Dependency Risk Acceptance

This document tracks security posture notes and **explicit, per-CVE** temporary
exceptions for upstream-unfixed advisories reported by `pip-audit` against the
exported `uv.lock`. Silent or blanket ignores are prohibited.

## `pip-audit` Per-CVE Exception Register (Audited: 2026-12-27)

Running `uv export --frozen --no-hashes --no-emit-project -o /tmp/requirements-audit.txt`
followed by `uvx pip-audit -r /tmp/requirements-audit.txt --no-deps --disable-pip --format json`
reports **9 findings across 5 unique advisories** (the 4 `orjson` PYSEC IDs each
appear twice in `pip-audit`'s output — once from the PYSEC record and once from
the mirrored GHSA/OSV record, giving `4 × 2 + 1 = 9`).

Both packages are currently at the **latest release on PyPI** with **empty
`fix_versions`** (no patched release exists upstream).

| Ignored ID | Aliases | Package & Version (Latest PyPI) | Dependency Path | Summary & Local Exposure | Re-Audit Trigger |
|---|---|---|---|---|---|
| `PYSEC-2026-4403` | `CVE-2026-111182`, `GHSA-8w9h-qcf8-jg86` | `orjson 3.13.0` | Transitive via `langgraph -> langgraph-sdk -> orjson` | Object-key 64-bit hash collision cache reuse in `orjson.loads()`. VERIDICT auth/policy/audit paths use stdlib `json`, not `orjson.loads()` on untrusted JWT/auth payloads. | Remove ignore on next `langgraph-sdk` / `orjson` bump (`>3.13.0`) or PyPI advisory fix. |
| `PYSEC-2026-4404` | `CVE-2026-111186`, `GHSA-gxwc-9pfr-x84p` | `orjson 3.13.0` | Transitive via `langgraph -> langgraph-sdk -> orjson` | Compact serializer buffer overflow on crafted list of strings + numbers in `orjson.dumps()`. No user-supplied arbitrary list is serialized directly via `orjson.dumps()` on API routes (FastAPI uses `JSONResponse` / stdlib `json`). | Remove ignore on next `langgraph-sdk` / `orjson` bump (`>3.13.0`) or PyPI advisory fix. |
| `PYSEC-2026-4405` | `CVE-2026-111189`, `GHSA-xx49-6mph-j9xm` | `orjson 3.13.0` | Transitive via `langgraph -> langgraph-sdk -> orjson` | Released `memoryview` read in `orjson.loads()`. Application code never passes `memoryview` objects to `orjson.loads()`. | Remove ignore on next `langgraph-sdk` / `orjson` bump (`>3.13.0`) or PyPI advisory fix. |
| `PYSEC-2026-4406` | `CVE-2026-120506`, `GHSA-x24x-6cph-g679` | `orjson 3.13.0` | Transitive via `langgraph -> langgraph-sdk -> orjson` | Nested-array closing bracket buffer overflow in `orjson.dumps()`. API routes enforce `max_body_bytes` and use stdlib `json` serialization; `orjson` is only reachable indirectly through `langgraph-sdk`. | Remove ignore on next `langgraph-sdk` / `orjson` bump (`>3.13.0`) or PyPI advisory fix. |
| `CVE-2026-137940` | `GHSA-rr9w-vmjp-9cg9` | `pillow 13.0.0` | **Dev-only** (`dependency-groups.dev`), used solely by `scripts/make_hero_gif.py` | `ImageMath` `INT32_MIN / -1` divide overflow on crafted mode-`I` TIFF. Pillow is **not installed in production Docker images** (`uv sync --frozen --no-dev`) and never processes untrusted TIFF uploads. | Remove ignore on next `pillow` bump (`>13.0.0`) or PyPI advisory fix. |

### Re-Audit Cadence & Ownership (`SEC-11`)
- **Owner**: repository maintainer (assign team handle before multi-contributor staging rollout).
- **Current exception review-by date**: `2027-01-31` (or immediately on any `langgraph-sdk`, `orjson`, or `pillow` lockfile bump).
- Remove each `--ignore-vuln` flag from `.github/workflows/ci.yml` immediately once PyPI publishes a patched version.
- Never add a blanket ignore (`--ignore-vuln` without an entry here, owner, expiry, and justification).
