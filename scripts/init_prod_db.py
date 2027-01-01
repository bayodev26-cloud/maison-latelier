#!/usr/bin/env python3
"""Initialise une nouvelle base de production à partir du catalogue de dev.

Copie UNIQUEMENT :
- les prestations (`services`),
- les coiffeurs (`stylists`, y compris leur statut actif/inactif),
- les horaires d'ouverture (`opening_hours`),
- le réglage de marge entre RDV (`settings.buffer_min`).

Ne copie JAMAIS : `appointments`, `waitlist`, `blocks` (données d'essai ou réelles).
Crée la cible atomiquement en permissions 0o600 sans jamais écraser une base
existante (O_CREAT | O_EXCL) et ouvre la source en lecture seule (`Path.as_uri()`
percent-encodé + mode=ro + transaction de lecture cohérente).
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "salon" / "adapters" / "sqlite" / "schema.sql"


def read_catalog(source: Path) -> dict[str, list[tuple]]:
    # as_uri() percent-encode correctement les caractères comme '?', '#' ou '%'.
    uri = f"{source.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, isolation_level=None)
    try:
        conn.execute("PRAGMA query_only = ON")
        # Transaction de lecture explicite : les 4 SELECT voient le même instantané
        # cohérent de la base source même si dev écrit en parallèle (WAL).
        conn.execute("BEGIN")
        try:
            catalog = {
                "services": conn.execute(
                    "SELECT id, name, duration_min, price_cents FROM services ORDER BY id"
                ).fetchall(),
                "stylists": conn.execute(
                    "SELECT id, name, active FROM stylists ORDER BY id"
                ).fetchall(),
                "opening_hours": conn.execute(
                    "SELECT weekday, start_min, end_min FROM opening_hours "
                    "ORDER BY weekday, start_min"
                ).fetchall(),
                "settings": conn.execute(
                    "SELECT key, value FROM settings WHERE key = 'buffer_min'"
                ).fetchall(),
            }
            conn.execute("COMMIT")
            return catalog
        finally:
            if conn.in_transaction:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
    finally:
        conn.close()


def _remove_quietly(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def init_prod_db(source: Path, target: Path) -> None:
    source = source.resolve()
    target = target.resolve()
    if target == source:
        raise ValueError("La base cible doit être différente de la base source.")
    if not source.is_file():
        raise ValueError(f"Base source introuvable : {source}")
    if target.exists():
        raise FileExistsError(
            f"La base de production existe déjà : {target} (aucune modification effectuée)."
        )

    # Lecture complète de la source AVANT toute création de fichier cible.
    catalog = read_catalog(source)
    schema = SCHEMA_PATH.read_text(encoding="utf-8")

    target.parent.mkdir(parents=True, exist_ok=True)

    fd: int | None = None
    created = False
    conn: sqlite3.Connection | None = None
    try:
        # Création atomique exclusive (non-écrasement garanti par l'OS même en cas
        # de concurrence) et privée 0o600 dès le premier octet (pas de fenêtre umask).
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        created = True
        try:
            os.close(fd)
        finally:
            fd = None

        conn = sqlite3.connect(str(target), isolation_level=None)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(schema)
        conn.execute("BEGIN IMMEDIATE")
        conn.executemany(
            "INSERT INTO services (id, name, duration_min, price_cents) VALUES (?, ?, ?, ?)",
            catalog["services"],
        )
        conn.executemany(
            "INSERT INTO stylists (id, name, active) VALUES (?, ?, ?)",
            catalog["stylists"],
        )
        conn.executemany(
            "INSERT INTO opening_hours (weekday, start_min, end_min) VALUES (?, ?, ?)",
            catalog["opening_hours"],
        )
        conn.executemany(
            "INSERT INTO settings (key, value) VALUES (?, ?)", catalog["settings"]
        )
        conn.execute("COMMIT")
        conn.close()
        conn = None
    except BaseException:
        if conn is not None:
            try:
                if conn.in_transaction:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
            finally:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
            conn = None
        # Supprimer d'abord d'éventuels fichiers journaux/annexes puis la cible partielle
        # (cette cible a été créée par nous via O_EXCL, jamais par un serveur existant).
        if created:
            for suffix in ("-wal", "-shm", "-journal"):
                _remove_quietly(Path(str(target) + suffix))
            _remove_quietly(target)
        raise
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass

    print(
        f"Base initialisée : {target} — "
        f"{len(catalog['services'])} prestations, "
        f"{len(catalog['stylists'])} coiffeurs, "
        f"{len(catalog['opening_hours'])} plages horaires, "
        f"buffer_min={dict(catalog['settings']).get('buffer_min', '0')} min "
        "(0 RDV, 0 liste d'attente, 0 blocage).",
        flush=True,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        type=Path,
        default=ROOT / "instance" / "salon_dev.db",
        help="Base source lue en lecture seule (défaut : instance/salon_dev.db).",
    )
    parser.add_argument(
        "--target",
        type=Path,
        default=ROOT / "instance" / "salon.db",
        help="Nouvelle base de production à créer (défaut : instance/salon.db).",
    )
    args = parser.parse_args()
    try:
        init_prod_db(args.source, args.target)
    except FileExistsError as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 2
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
