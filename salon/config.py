"""Configurations test / développement / production.

Les trois environnements sont séparés (skill production) : la base de test est
temporaire, le développement utilise une base locale, la production désactive
debug, durcit les cookies et exige les secrets issus de .env / variables
d'environnement. Aucun secret n'est codé en dur.
"""
from __future__ import annotations

import os
import secrets
from datetime import timedelta
from pathlib import Path


_DEFAULT_DOTENV_LOADED = False


def load_dotenv(path: str | Path | None = None) -> None:
    """Charge un fichier .env simple sans dépendance externe.

    Les variables déjà présentes dans l'environnement ne sont jamais écrasées.
    Le fichier par défaut (.env du répertoire courant) n'est chargé qu'une seule
    fois par processus : create_app() appelle load_dotenv() à chaque instanciation,
    sans quoi une variable retirée de l'environnement en cours de route (ex.
    monkeypatch.delenv dans les tests) serait silencieusement réintroduite.
    """
    global _DEFAULT_DOTENV_LOADED
    if path is None:
        if _DEFAULT_DOTENV_LOADED:
            return
        _DEFAULT_DOTENV_LOADED = True
    env_path = Path(path) if path is not None else Path.cwd() / ".env"
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _base() -> dict:
    return {
        "DEBUG": False,
        "TESTING": False,
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": False,
        "PERMANENT_SESSION_LIFETIME": timedelta(hours=8),
        "MAX_CONTENT_LENGTH": 64 * 1024,
        "SQLITE_WAL": True,
        "SQLITE_BUSY_TIMEOUT_MS": 5000,
        "SLOT_STEP_MINUTES": 15,
        "BUFFER_MINUTES": 0,
        "WSGI_WORKERS": max(1, int(os.environ.get("SALON_WORKERS", "2"))),
        "SEED_DEMO": False,
    }


def test_config() -> dict:
    """Configuration de test : secret éphémère, base fournie par la fixture."""
    cfg = _base()
    cfg.update(
        TESTING=True,
        SECRET_KEY=secrets.token_hex(32),
        SALON_PASSWORD_HASH="",
        DATABASE=":memory:",
        SQLITE_WAL=False,
    )
    return cfg


def development_config() -> dict:
    """Configuration de développement : secrets locaux, debug désactivé."""
    cfg = _base()
    cfg.update(
        SECRET_KEY=os.environ.get("SALON_SECRET_KEY") or secrets.token_hex(32),
        SALON_PASSWORD_HASH=os.environ.get("SALON_PASSWORD_HASH", ""),
        DATABASE=os.environ.get("SALON_DATABASE", "instance/salon_dev.db"),
        SEED_DEMO=True,
    )
    return cfg


_EXPLICIT_FALSE_VALUES = {"0", "false", "off", "no", "non"}


def _env_bool(name: str, default: bool) -> bool:
    """Lit un booléen d'environnement de façon conservative.

    Seule une valeur explicitement fausse (false, 0, off, no, non) désactive un
    réglage de sécurité activé par défaut ; une valeur vide ou ambiguë le conserve.
    """
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in _EXPLICIT_FALSE_VALUES


def production_config() -> dict:
    """Configuration de production : secrets obligatoires et cookies sécurisés.

    SESSION_COOKIE_SECURE vaut True par défaut (HTTPS). Pour un accès HTTP en
    Wi-Fi privé de confiance uniquement, scripts/prod.sh exporte explicitement
    SALON_COOKIE_SECURE=false (déconseillé sur un réseau public ou Internet).
    """
    cfg = _base()
    cfg.update(
        SECRET_KEY=os.environ.get("SALON_SECRET_KEY", ""),
        SALON_PASSWORD_HASH=os.environ.get("SALON_PASSWORD_HASH", ""),
        DATABASE=os.environ.get("SALON_DATABASE", "instance/salon.db"),
        SESSION_COOKIE_SECURE=_env_bool("SALON_COOKIE_SECURE", True),
        REQUIRE_PASSWORD_HASH=True,
        SEED_DEMO=False,
    )
    return cfg


CONFIGS = {
    "test": test_config,
    "dev": development_config,
    "development": development_config,
    "prod": production_config,
    "production": production_config,
}


def validate_config(config) -> None:
    """Vérifie les réglages obligatoires avant le démarrage."""
    if not config.get("SECRET_KEY"):
        raise ValueError("SALON_SECRET_KEY est obligatoire (voir .env.example)")
    if (
        config.get("SESSION_COOKIE_SECURE") or config.get("REQUIRE_PASSWORD_HASH")
    ) and not config.get("SALON_PASSWORD_HASH"):
        raise ValueError("SALON_PASSWORD_HASH est obligatoire en production (voir .env.example)")
