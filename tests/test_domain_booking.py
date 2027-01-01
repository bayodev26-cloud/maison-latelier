"""Tests de la logique de réservation (domaine pur)."""
from __future__ import annotations

import re
from datetime import date

import pytest

from salon.domain.booking import (
    BookingError,
    ConflictError,
    cancel_appointment,
    create_appointment,
    generate_code,
    has_conflict,
    reschedule_appointment,
    validate_client,
)
from salon.domain.entities import Appointment, Service


def test_generate_code_is_random_url_safe_and_no_ambiguous_chars():
    codes = {generate_code() for _ in range(200)}
    assert len(codes) == 200
    assert all(re.fullmatch(r"[A-HJ-NP-Z2-9]{10}", c) for c in codes)


def test_validate_client_rejects_empty_or_invalid():
    with pytest.raises(BookingError):
        validate_client("", "0600000000")
    with pytest.raises(BookingError):
        validate_client("Alice", "abc")
    with pytest.raises(BookingError):
        validate_client("Alice", "0600000000", "pas-un-email")
    assert validate_client("Alice", "+33 6 00 00 00 00", "alice@example.com") is None


def test_has_conflict_includes_full_service_duration(sample_data):
    existing = Appointment(
        code="ABCDEFGHJK",
        service_id=1,
        stylist_id=1,
        date=sample_data["day"],
        start_min=10 * 60,
        duration_min=90,
        client_name="Alice",
        client_phone="0600000000",
    )
    assert has_conflict(sample_data["day"], 10 * 60, 30, 1, [existing])
    assert has_conflict(sample_data["day"], 11 * 60, 30, 1, [existing])
    assert not has_conflict(sample_data["day"], 11 * 60 + 30, 30, 1, [existing])
    assert not has_conflict(sample_data["day"], 10 * 60, 30, 2, [existing])
    assert not has_conflict(date(2027, 1, 1), 10 * 60, 30, 1, [existing])


def test_create_appointment_checks_conflicts_and_returns_code(sample_data):
    existing = Appointment(
        code="ABCDEFGHJK",
        service_id=1,
        stylist_id=1,
        date=sample_data["day"],
        start_min=10 * 60,
        duration_min=30,
        client_name="Alice",
        client_phone="0600000000",
    )
    created = create_appointment(
        service=sample_data["service"],
        stylist_id=1,
        day=sample_data["day"],
        start_min=11 * 60,
        client_name="Bob",
        client_phone="0611111111",
        existing=[existing],
    )
    assert created.duration_min == 30
    assert created.status == "confirmed"
    assert re.fullmatch(r"[A-HJ-NP-Z2-9]{10}", created.code)

    with pytest.raises(ConflictError):
        create_appointment(
            service=sample_data["service"],
            stylist_id=1,
            day=sample_data["day"],
            start_min=10 * 60,
            client_name="Bob",
            client_phone="0611111111",
            existing=[existing],
        )


def test_reschedule_and_cancel(sample_data):
    appt = create_appointment(
        service=sample_data["service"],
        stylist_id=1,
        day=sample_data["day"],
        start_min=10 * 60,
        client_name="Bob",
        client_phone="0611111111",
    )
    moved = reschedule_appointment(appt, sample_data["day"], 14 * 60)
    assert moved.start_min == 14 * 60
    assert moved.code == appt.code
    cancelled = cancel_appointment(appt)
    assert cancelled.status == "cancelled"
    with pytest.raises(BookingError):
        reschedule_appointment(cancelled, sample_data["day"], 15 * 60)
