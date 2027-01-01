"""Tests domaine purs pour l'étape 5 (horaires, tarifs, prestations)."""
from __future__ import annotations

import pytest

from salon.domain.booking import (
    BookingError,
    ServiceInUseError,
    format_hhmm,
    parse_minutes,
    parse_price_eur,
    parse_window_range,
    validate_service_data,
)


def test_parse_minutes_accepts_int_hhmm_and_minutes():
    assert parse_minutes("15:00") == 900
    assert parse_minutes("15:00:00") == 900
    assert parse_minutes("9:05") == 545
    assert parse_minutes("09h30") == 570
    assert parse_minutes("900") == 900
    assert parse_minutes(900) == 900
    assert parse_minutes(0) == 0
    assert parse_minutes("1440") == 1440
    assert parse_minutes(" 14:30 ") == 870


@pytest.mark.parametrize("bad", ["", "abc", "25:00", "12:60", "-5", "1441", "-1", None, True])
def test_parse_minutes_rejects_invalid(bad):
    with pytest.raises(ValueError):
        parse_minutes(bad)


def test_format_hhmm():
    assert format_hhmm(0) == "00h00"
    assert format_hhmm(570) == "09h30"
    assert format_hhmm(750) == "12h30"


def test_parse_price_eur():
    assert parse_price_eur("35") == 3500
    assert parse_price_eur("35,50") == 3550
    assert parse_price_eur("35.50") == 3550
    assert parse_price_eur("42,5") == 4250
    assert parse_price_eur("0") == 0
    assert parse_price_eur(35) == 3500
    for bad in ("", "abc", "-1", "-0,50", "35,123", None):
        with pytest.raises(BookingError):
            parse_price_eur(bad)


def test_parse_window_range():
    assert parse_window_range("09h00 – 12h30") == (540, 750)
    assert parse_window_range("09:00 - 12:30") == (540, 750)
    assert parse_window_range("14h00-19h00") == (840, 1140)
    for bad in ("", "09h00", "12h00 – 10h00", "09h00 – 09h00", "abc - def"):
        with pytest.raises(BookingError):
            parse_window_range(bad)


def test_validate_service_data():
    assert validate_service_data("  Coupe  ", 30, 3500) == ("Coupe", 30, 3500)
    for args in [("", 30, 3500), ("   ", 30, 3500), ("Coupe", 0, 3500), ("Coupe", -5, 3500),
                 ("Coupe", 30, -1), ("Coupe", "x", 3500), ("Coupe", 30, "y")]:
        with pytest.raises(BookingError):
            validate_service_data(*args)


def test_service_in_use_is_booking_error():
    assert issubclass(ServiceInUseError, BookingError)
