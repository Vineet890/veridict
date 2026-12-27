"""Unit tests for scripts/provision_runtime_role.py credential guards."""

from __future__ import annotations

import pytest

from scripts.provision_runtime_role import extract_runtime_credentials


def test_extract_runtime_credentials_decodes_url_encoding():
    user, password = extract_runtime_credentials(
        "postgresql://admin_user:admin%21pw@db:5432/veridict",
        "postgresql://veridict_runtime:rt%40pw%231@db:5432/veridict",
    )
    assert user == "veridict_runtime"
    assert password == "rt@pw#1"


def test_extract_runtime_credentials_rejects_same_user_as_admin():
    with pytest.raises(ValueError, match="differ"):
        extract_runtime_credentials(
            "postgresql://veridict_admin:a@db:5432/veridict",
            "postgresql://veridict_admin:b@db:5432/veridict",
        )


def test_extract_runtime_credentials_rejects_missing_password():
    with pytest.raises(ValueError, match="password"):
        extract_runtime_credentials(
            "postgresql://veridict_admin:a@db:5432/veridict",
            "postgresql://veridict_runtime@db:5432/veridict",
        )


def test_extract_runtime_credentials_rejects_missing_username():
    with pytest.raises(ValueError, match="username"):
        extract_runtime_credentials(
            "postgresql://veridict_admin:a@db:5432/veridict",
            "postgresql://:pw@db:5432/veridict",
        )
