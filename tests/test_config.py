"""Tests des configurations test / dev / prod (skill production)."""
from __future__ import annotations

import os
from datetime import timedelta

import pytest

from salon import create_app
from salon.config import load_dotenv


def test_config_test_has_ephemeral_secret_and_no_debug():
    app = create_app("test")
    assert app.config["TESTING"] is True
    assert app.config["DEBUG"] is False
    assert app.config["SECRET_KEY"]
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"
    assert app.config["SESSION_COOKIE_SECURE"] is False
    assert app.config["SQLITE_BUSY_TIMEOUT_MS"] > 0
    assert app.config["WSGI_WORKERS"] >= 1


def test_config_prod_requires_secret_and_password_hash(monkeypatch):
    monkeypatch.delenv("SALON_SECRET_KEY", raising=False)
    monkeypatch.delenv("SALON_PASSWORD_HASH", raising=False)
    with pytest.raises(ValueError, match="SALON_SECRET_KEY"):
        create_app("prod")

    monkeypatch.setenv("SALON_SECRET_KEY", "prod-secret-from-env")
    with pytest.raises(ValueError, match="SALON_PASSWORD_HASH"):
        create_app("prod")


def test_config_prod_disables_debug_and_secures_cookies(tmp_path, monkeypatch):
    monkeypatch.setenv("SALON_SECRET_KEY", "prod-secret-from-env")
    monkeypatch.setenv("SALON_PASSWORD_HASH", "pbkdf2_sha256$100000$salt$hash")
    monkeypatch.setenv("SALON_DATABASE", str(tmp_path / "prod.db"))
    app = create_app("prod")
    assert app.config["DEBUG"] is False
    assert app.config["TESTING"] is False
    assert app.config["SESSION_COOKIE_SECURE"] is True
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["PERMANENT_SESSION_LIFETIME"] == timedelta(hours=8)
    assert app.config["SQLITE_WAL"] is True


def test_config_dev_defaults():
    app = create_app("dev")
    assert app.config["DEBUG"] is False
    assert app.config["TESTING"] is False
    assert app.config["SECRET_KEY"]


def test_load_dotenv_does_not_override_existing_env(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text('SALON_TEST_UNIQUE="from_file"\nSALON_ENV=from_file\n', encoding="utf-8")
    monkeypatch.setenv("SALON_ENV", "from_env")
    monkeypatch.delenv("SALON_TEST_UNIQUE", raising=False)
    load_dotenv(env_file)
    assert os.environ["SALON_TEST_UNIQUE"] == "from_file"
    assert os.environ["SALON_ENV"] == "from_env"
