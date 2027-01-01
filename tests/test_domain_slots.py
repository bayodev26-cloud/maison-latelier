"""Tests du calcul de créneaux (adaptation Apache-2.0 django-appointment)."""
from __future__ import annotations

from datetime import date

from salon.domain.entities import Appointment, Block, OpeningHour, Service
from salon.domain.slots import available_slots


def test_slots_grid_respects_opening_and_service_duration(sample_data):
    slots = available_slots(
        sample_data["day"],
        sample_data["service"],
        sample_data["stylist"].id,
        sample_data["openings"],
        [],
        [],
    )
    assert slots[0] == 9 * 60
    assert slots[-1] == 18 * 60 + 30
    assert slots == sorted(set(slots))
    assert all((s - slots[0]) % 15 == 0 for s in slots)


def test_slots_exclude_full_duration_overlap(sample_data):
    appt = Appointment(
        code="ABCDEFGHJK",
        service_id=1,
        stylist_id=1,
        date=sample_data["day"],
        start_min=10 * 60,
        duration_min=90,
        client_name="Alice",
        client_phone="0600000000",
    )
    slots = available_slots(
        sample_data["day"],
        sample_data["service"],
        1,
        sample_data["openings"],
        [],
        [appt],
    )
    assert 9 * 60 in slots
    assert 9 * 60 + 30 in slots  # 09:30–10:00 se termine juste avant
    assert 10 * 60 not in slots
    assert 11 * 60 not in slots
    assert 11 * 60 + 30 in slots  # 11:30–12:00 après la fin 11:30


def test_slots_exclude_break_blocks_for_any_stylist(sample_data):
    midi = Block(id=1, stylist_id=None, date=sample_data["day"], start_min=12 * 60 + 30, end_min=14 * 60)
    slots = available_slots(
        sample_data["day"],
        sample_data["service"],
        1,
        sample_data["openings"],
        [midi],
        [],
    )
    assert 12 * 60 in slots  # 12:00–12:30
    assert 12 * 60 + 30 not in slots
    assert 13 * 60 + 30 not in slots
    assert 14 * 60 in slots


def test_slots_apply_buffer_minutes(sample_data):
    appt = Appointment(
        code="ABCDEFGHJK",
        service_id=1,
        stylist_id=1,
        date=sample_data["day"],
        start_min=10 * 60,
        duration_min=30,
        client_name="Alice",
        client_phone="0600000000",
    )
    slots = available_slots(
        sample_data["day"],
        sample_data["service"],
        1,
        sample_data["openings"],
        [],
        [appt],
        buffer_min=20,
    )
    assert 9 * 60 + 15 not in slots  # 09:15–09:45, seulement 15 min avant 10:00
    assert 9 * 60 in slots  # 09:00–09:30, 30 min avant
    assert 10 * 60 + 30 not in slots  # 10:30–11:00 juste après
    assert 10 * 60 + 45 not in slots  # 10:45–11:15, 15 min après
    assert 11 * 60 in slots  # 11:00–11:30, 30 min après


def test_slots_empty_on_closed_day(sample_data):
    sunday = date(2027, 1, 3)
    assert available_slots(sunday, sample_data["service"], 1, sample_data["openings"], [], []) == []


def test_slots_handle_split_openings(sample_data):
    openings = [
        OpeningHour(weekday=3, start_min=9 * 60, end_min=12 * 60),
        OpeningHour(weekday=3, start_min=14 * 60, end_min=18 * 60),
    ]
    slots = available_slots(sample_data["day"], sample_data["service"], 1, openings, [], [])
    assert 11 * 60 + 30 in slots  # 11:30–12:00 rentre juste
    assert 11 * 60 + 45 not in slots  # 11:45–12:15 dépasse 12:00
    assert 13 * 60 not in slots
    assert 14 * 60 in slots
    assert 17 * 60 + 30 in slots
