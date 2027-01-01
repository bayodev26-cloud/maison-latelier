"""Connexion SQLite par requête, schéma et transactions courtes (skill production).

- WAL + busy_timeout + foreign_keys activés.
- `isolation_level=None` : pas de transaction implicite ; les écritures critiques
  utilisent explicitement `BEGIN IMMEDIATE` (un seul écrivain à la fois).
- Connexion stockée dans `flask.g`, fermée par `teardown_appcontext`.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path

from flask import current_app, g

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def connect(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(f"PRAGMA busy_timeout = {int(current_app.config['SQLITE_BUSY_TIMEOUT_MS'])}")
    if current_app.config.get("SQLITE_WAL") and str(db_path) != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
    return conn


def get_db() -> sqlite3.Connection:
    conn = getattr(g, "_salon_db", None)
    if conn is None:
        conn = g._salon_db = connect(current_app.config["DATABASE"])
    return conn


def close_db(exception=None) -> None:
    conn = getattr(g, "_salon_db", None)
    if conn is not None:
        conn.close()
        g._salon_db = None


@contextmanager
def write_transaction(conn: sqlite3.Connection):
    """Transaction d'écriture courte et sérialisée (BEGIN IMMEDIATE)."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    else:
        if conn.in_transaction:
            conn.execute("COMMIT")


def _seed_demo(conn: sqlite3.Connection) -> None:
    """Valeurs de démonstration validées au cadrage (uniquement si la base est vide)."""
    if conn.execute("SELECT COUNT(*) FROM services").fetchone()[0]:
        return
    services = [
        ("Coupe", 30, 3500),
        ("Coupe + brushing", 60, 6000),
        ("Coloration", 90, 9000),
        ("Balayage", 120, 13000),
        ("Coiffure mariée", 90, 12000),
    ]
    conn.executemany("INSERT INTO services (name, duration_min, price_cents) VALUES (?, ?, ?)", services)
    conn.executemany(
        "INSERT INTO stylists (id, name) VALUES (?, ?)",
        [(1, "Camille"), (2, "Inès"), (3, "Lucas")],
    )
    # Lun–sam 09h–12h30 et 14h–19h (pause 12h30–14h), dimanche fermé.
    hours = [(day, start, end) for day in range(6) for start, end in [(540, 750), (840, 1140)]]
    conn.executemany(
        "INSERT INTO opening_hours (weekday, start_min, end_min) VALUES (?, ?, ?)", hours
    )


def init_db(app) -> None:
    """Crée les tables et, si demandé, les données de démonstration."""
    schema = SCHEMA_PATH.read_text(encoding="utf-8")
    with app.app_context():
        conn = get_db()
        conn.executescript(schema)
        if app.config.get("SEED_DEMO"):
            with write_transaction(conn):
                _seed_demo(conn)
