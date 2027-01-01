"""Tests d'intégration SQLite : schéma, persistance et anti-chevauchement."""
from __future__ import annotations

from datetime import date

import pytest

from salon.adapters.sqlite.db import get_db
from salon.adapters.sqlite.repositories import SQLiteRepository
from salon.domain.booking import ConflictError, create_appointment
from salon.domain.entities import Appointment, Block, WaitlistEntry


def test_sqlite_pragmas_and_seed_demo(tmp_path):
    from salon import create_app

    app = create_app(
        "test",
        overrides={"DATABASE": str(tmp_path / "demo.db"), "SEED_DEMO": True},
    )
    with app.app_context():
        conn = get_db()
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
        repo = SQLiteRepository(conn)
        assert len(repo.list_services()) == 5
        assert len(repo.list_stylists()) == 3
        assert all(r.start_min == 540 and r.end_min == 750 for r in repo.list_openings() if r.start_min == 540)
        assert len(repo.list_openings()) == 12


def test_repository_persists_and_rejects_conflict(app):
    with app.app_context():
        repo = SQLiteRepository(get_db())
        repo.add_appointment(
            Appointment(
                code="ABCDEFGHJK",
                service_id=1,
                stylist_id=1,
                date=date(2026, 12, 31),
                start_min=600,
                duration_min=90,
                client_name="Alice",
                client_phone="0600000000",
            )
        )
        loaded = repo.get_appointment("ABCDEFGHJK")
        assert loaded is not None
        assert loaded.client_name == "Alice"
        assert len(repo.list_appointments(date(2026, 12, 31), date(2026, 12, 31), 1)) == 1
        assert len(repo.list_appointments_for_client("0600000000")) == 1

        other = create_appointment(
            service=repo.get_service(1),
            stylist_id=1,
            day=date(2026, 12, 31),
            start_min=690,
            client_name="Bob",
            client_phone="0611111111",
            existing=repo.list_appointments(date(2026, 12, 31), date(2026, 12, 31), 1),
        )
        assert other.start_min == 690
        repo.add_appointment(other)
        with pytest.raises(ConflictError):
            repo.add_appointment(
                Appointment(**{**other.__dict__, "code": "BBBBBBBBBB", "start_min": 660})
            )

        with pytest.raises(ConflictError):
            repo.update_appointment(
                Appointment(
                    code=other.code,
                    service_id=1,
                    stylist_id=1,
                    date=date(2026, 12, 31),
                    start_min=660,
                    duration_min=30,
                    client_name="Bob",
                    client_phone="0611111111",
                )
            )


def test_repository_blocks_and_waitlist(app):
    with app.app_context():
        repo = SQLiteRepository(get_db())
        repo.add_block(Block(id=1, stylist_id=None, date=date(2026, 12, 31), start_min=780, end_min=840, reason="Pause"))
        assert len(repo.list_blocks(date(2026, 12, 31), date(2026, 12, 31))) == 1
        repo.delete_block(1)
        assert repo.list_blocks(date(2026, 12, 31), date(2026, 12, 31)) == []

        entry = WaitlistEntry(
            code="WAITLIST01",
            client_name="Alice",
            client_phone="0600000000",
            service_id=1,
        )
        repo.add_waitlist_entry(entry)
        assert repo.get_waitlist_entry("WAITLIST01") == entry
        assert len(repo.list_waitlist()) == 1
        repo.update_waitlist_entry(WaitlistEntry(**{**entry.__dict__, "status": "converted"}))
        assert repo.get_waitlist_entry("WAITLIST01").status == "converted"
