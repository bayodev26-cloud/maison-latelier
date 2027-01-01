"""Calcul de créneaux — adaptation Python pur (Apache-2.0, django-appointment).

Références vérifiées le 2026-12-30 :
- adamspd/django-appointment @ 6b8af421eaba51256016fe796af95ac6eb2f5fa9
  appointment/utils/db_helpers.py#L48-L72 (`calculate_slots` : grille, ne pas
  dépasser la fermeture, union triée des créneaux), #L95-L104
  (`calculate_staff_slots`), #L395-L422 (`exclude_unavailable_slots` :
  prédicat de chevauchement et `check_duration = max(slot_duration,
  service_duration)`).
Voir THIRD_PARTY_NOTICES.md (art. 4(b) : modifications déclarées).
"""
from __future__ import annotations

from datetime import date

from salon.domain.entities import Appointment, Block, OpeningHour, Service


def intervals_overlap(
    start_min: int, end_min: int, other_start: int, other_end: int, buffer_min: int = 0
) -> bool:
    """Chevauchement avec marge éventuelle, sur la durée réelle de la prestation."""
    return (
        start_min - buffer_min < other_end
        and end_min + buffer_min > other_start
    )


def _windows_for(day: date, openings: list[OpeningHour]) -> list[tuple[int, int]]:
    return [
        (rule.start_min, rule.end_min)
        for rule in openings
        if rule.weekday == day.weekday() and rule.start_min < rule.end_min
    ]


def available_slots(
    day: date,
    service: Service,
    stylist_id: int,
    openings: list[OpeningHour],
    blocks: list[Block],
    appointments: list[Appointment],
    step_min: int = 15,
    buffer_min: int = 0,
    ignore_code: str | None = None,
) -> list[int]:
    """Heures de début disponibles (minutes depuis minuit), triées et uniques.

    Un créneau est exclu si sa durée réelle (`check_duration`) déborde de
    l'ouverture, ou s'il croise un blocage ou un rendez-vous confirmé du
    coiffeur, marge `buffer_min` incluse.
    """
    if step_min <= 0 or service.duration_min <= 0:
        raise ValueError("step_min et service.duration_min doivent être positifs")

    check_duration = max(step_min, service.duration_min)
    candidates: set[int] = set()
    for window_start, window_end in _windows_for(day, openings):
        start = window_start
        while start + check_duration <= window_end:
            candidates.add(start)
            start += step_min

    busy: list[tuple[int, int]] = [
        (block.start_min, block.end_min)
        for block in blocks
        if block.date == day and (block.stylist_id is None or block.stylist_id == stylist_id)
    ]
    busy.extend(
        (appt.start_min, appt.end_min)
        for appt in appointments
        if appt.active and appt.code != ignore_code and appt.date == day and appt.stylist_id == stylist_id
    )

    return sorted(
        start
        for start in candidates
        if not any(
            intervals_overlap(start, start + check_duration, b_start, b_end, buffer_min)
            for b_start, b_end in busy
        )
    )
