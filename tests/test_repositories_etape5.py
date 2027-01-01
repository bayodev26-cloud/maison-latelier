"""Tests des méthodes d'écriture du port SalonRepository (SQLite et mémoire)."""
from __future__ import annotations

from datetime import date

import pytest

from adapters.memory.repositories import MemoryRepository
from salon.adapters.sqlite.db import get_db
from salon.adapters.sqlite.repositories import SQLiteRepository
from salon.domain.booking import ServiceInUseError
from salon.domain.entities import (
    Appointment,
    OpeningHour,
    Service,
    Stylist,
    WaitlistEntry,
)


def _sqlite_repo(app):
    return SQLiteRepository(get_db())


def _memory_repo():
    repo = MemoryRepository()
    for s in [
        Service(1, "Coupe", 30, 3500),
        Service(2, "Coupe + brushing", 60, 6000),
        Service(3, "Coloration", 90, 9000),
    ]:
        repo.services[s.id] = s
    for st in [Stylist(1, "Camille"), Stylist(2, "Inès"), Stylist(3, "Lucas")]:
        repo.stylists[st.id] = st
    repo.openings = [
        OpeningHour(d, 540, 750) for d in range(6)
    ] + [OpeningHour(d, 840, 1140) for d in range(6)]
    return repo


@pytest.fixture(params=["sqlite", "memory"])
def repo_pair(request, app):
    if request.param == "sqlite":
        with app.app_context():
            yield _sqlite_repo(app)
    else:
        yield _memory_repo()


def test_service_crud_and_in_use_protection(repo_pair):
    repo = repo_pair
    created = repo.add_service("Soin botanique", 40, 4250)
    assert created.id not in (1, 2, 3)
    assert created.name == "Soin botanique"
    assert created.duration_min == 40
    assert created.price_cents == 4250

    updated = Service(created.id, "Soin premium", 50, 5000)
    repo.update_service(updated)
    assert repo.get_service(created.id) == updated

    with pytest.raises(KeyError):
        repo.update_service(Service(99999, "Fantôme", 30, 100))

    repo.delete_service(created.id)
    assert repo.get_service(created.id) is None

    # Suppression refusée si un RDV est lié à la prestation 1
    repo.add_appointment(Appointment(
        code="ABCDEFGHJK", service_id=1, stylist_id=1, date=date(2026, 12, 31),
        start_min=600, duration_min=30, client_name="Alice", client_phone="0600000000",
    ))
    with pytest.raises(ServiceInUseError):
        repo.delete_service(1)
    assert repo.get_service(1) is not None

    # Suppression refusée si une inscription liste d'attente est liée (même annulée)
    repo.add_waitlist_entry(WaitlistEntry(
        code="WAIT123456", client_name="Bob", client_phone="0611111111", service_id=3,
    ))
    with pytest.raises(ServiceInUseError):
        repo.delete_service(3)
    assert repo.get_service(3) is not None


def test_stylist_active_toggle(repo_pair):
    repo = repo_pair
    repo.set_stylist_active(2, False)
    assert repo.get_stylist(2).active is False
    assert repo.get_stylist(1).active is True
    repo.set_stylist_active(2, True)
    assert repo.get_stylist(2).active is True
    with pytest.raises(KeyError):
        repo.set_stylist_active(999, False)


def test_replace_openings_atomic(repo_pair):
    repo = repo_pair
    repo.replace_openings([
        OpeningHour(0, 600, 780), OpeningHour(0, 900, 1080),
        OpeningHour(1, 600, 780), OpeningHour(1, 900, 1080),
    ])
    rows = repo.list_openings()
    assert len(rows) == 4
    assert all(r.weekday in (0, 1) for r in rows)
    assert all(r.weekday != 6 for r in rows)


def test_settings_and_buffer_min(repo_pair, app):
    repo = repo_pair
    assert repo.get_setting("buffer_min") is None
    assert repo.get_setting("absent", "défaut") == "défaut"
    repo.set_setting("buffer_min", "20")
    assert repo.get_setting("buffer_min") == "20"
    assert repo.buffer_min == 20

    if isinstance(repo, SQLiteRepository):
        # Nouvelle connexion indépendante : persistance SQLite réelle sur disque
        import sqlite3

        other = sqlite3.connect(app.config["DATABASE"])
        try:
            other.row_factory = sqlite3.Row
            repo2 = SQLiteRepository(other)
            assert repo2.get_setting("buffer_min") == "20"
            assert repo2.buffer_min == 20
        finally:
            other.close()
