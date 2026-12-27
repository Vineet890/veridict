"""Idempotently provision the non-superuser DB runtime role from env DSNs.

Reads MIGRATION_DATABASE_URL (admin/owner) and DATABASE_URL (runtime) without
printing credentials or DSNs. Intended for fresh container bootstraps after
`python -m packages.db.migrate` has created the `veridict_app` NOLOGIN role.
"""

from __future__ import annotations

import os
from urllib.parse import unquote, urlparse

import psycopg
from dotenv import load_dotenv
from psycopg import sql


def extract_runtime_credentials(
    migration_url: str,
    runtime_url: str,
) -> tuple[str, str]:
    """Validate and return (username, password) for the non-admin runtime role."""
    mig = urlparse(migration_url)
    rt = urlparse(runtime_url)
    rt_user = unquote(rt.username or "").strip()
    rt_password = unquote(rt.password or "")
    mig_user = unquote(mig.username or "").strip()

    if not rt_user:
        raise ValueError("DATABASE_URL must specify a runtime username.")
    if not rt_password:
        raise ValueError("DATABASE_URL must specify a runtime password.")
    if rt_user == mig_user:
        raise ValueError(
            "DATABASE_URL runtime username must differ from MIGRATION_DATABASE_URL."
        )
    return rt_user, rt_password


def provision_runtime_role(migration_url: str, runtime_url: str) -> str:
    """Create or update the least-privilege runtime LOGIN role.

    Returns 'created' or 'updated'. Never logs or returns passwords.
    """
    rt_user, rt_password = extract_runtime_credentials(migration_url, runtime_url)

    with psycopg.connect(migration_url, autocommit=True, connect_timeout=5) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (rt_user,))
            exists = cur.fetchone() is not None
            if exists:
                action = "updated"
                cur.execute(
                    sql.SQL(
                        "ALTER ROLE {} WITH LOGIN INHERIT NOSUPERUSER NOCREATEDB "
                        "NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD {}"
                    ).format(sql.Identifier(rt_user), sql.Literal(rt_password))
                )
            else:
                action = "created"
                cur.execute(
                    sql.SQL(
                        "CREATE ROLE {} WITH LOGIN INHERIT NOSUPERUSER NOCREATEDB "
                        "NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD {}"
                    ).format(sql.Identifier(rt_user), sql.Literal(rt_password))
                )
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname = 'veridict_app'")
            if cur.fetchone() is None:
                raise RuntimeError(
                    "Role 'veridict_app' missing; run `python -m packages.db.migrate` first."
                )
            cur.execute(sql.SQL("GRANT veridict_app TO {}").format(sql.Identifier(rt_user)))
            cur.execute(
                sql.SQL("REVOKE CREATE ON SCHEMA public FROM {}").format(
                    sql.Identifier(rt_user)
                )
            )
    return action


def main() -> None:
    load_dotenv()
    migration_url = os.getenv("MIGRATION_DATABASE_URL", "").strip()
    runtime_url = os.getenv("DATABASE_URL", "").strip()
    if not migration_url or not runtime_url:
        raise RuntimeError(
            "Both MIGRATION_DATABASE_URL and DATABASE_URL are required."
        )
    rt_user, _ = extract_runtime_credentials(migration_url, runtime_url)
    action = provision_runtime_role(migration_url, runtime_url)
    print(f"Runtime role {rt_user}: {action} (veridict_app granted, CREATE revoked)")


if __name__ == "__main__":
    main()
