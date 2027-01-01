"""Calculs statistiques purs (périodes et capacité en minutes-coiffeur).

Sans Flask ni sqlite3 : uniquement des dates, des horaires d'ouverture et des blocages.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Iterable

from salon.domain.entities import Block, OpeningHour

PERIODS = ("7", "30", "mois", "avenir")

Interval = tuple[int, int]


def resolve_period(raw: str | None, today: date) -> tuple[str, date, date]:
    """Retourne (clé normalisée, début inclus, fin incluse).

    - ``7`` : 7 derniers jours, aujourd'hui compris (J-6 → J).
    - ``30`` (défaut) : 30 derniers jours, aujourd'hui compris (J-29 → J).
    - ``mois`` : du 1er du mois courant à aujourd'hui (1er → J).
    - ``avenir`` : 7 prochains jours, aujourd'hui compris (J → J+6).
    """
    periode = raw if raw in PERIODS else "30"
    if periode == "7":
        return periode, today - timedelta(days=6), today
    if periode == "mois":
        return periode, today.replace(day=1), today
    if periode == "avenir":
        return periode, today, today + timedelta(days=6)
    return "30", today - timedelta(days=29), today


def _merge_intervals(intervals: Iterable[Interval]) -> list[Interval]:
    ordered = sorted((s, e) for s, e in intervals if e > s)
    merged: list[Interval] = []
    for start, end in ordered:
        if merged and start <= merged[-1][1]:
            prev_start, prev_end = merged[-1]
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def _subtract_intervals(base: list[Interval], cuts: list[Interval]) -> list[Interval]:
    remaining = list(base)
    for cut_start, cut_end in cuts:
        nxt: list[Interval] = []
        for start, end in remaining:
            if cut_end <= start or cut_start >= end:
                nxt.append((start, end))
                continue
            if start < cut_start:
                nxt.append((start, cut_start))
            if cut_end < end:
                nxt.append((cut_end, end))
        remaining = nxt
    return remaining


def available_minutes_for_day(
    day: date,
    openings: Iterable[OpeningHour],
    blocks: Iterable[Block],
    stylist_id: int,
) -> int:
    """Minutes d'ouverture de ``day`` pour ``stylist_id``, hors blocages.

    Les blocages concernent le coiffeur s'ils sont à son nom ou à tout le salon
    (``stylist_id is None``). Les chevauchements de blocages ne sont retirés
    qu'une seule fois (union d'intervalles).
    """
    open_intervals = _merge_intervals(
        (o.start_min, o.end_min) for o in openings if o.weekday == day.weekday()
    )
    if not open_intervals:
        return 0
    cuts = _merge_intervals(
        (b.start_min, b.end_min)
        for b in blocks
        if b.date == day and (b.stylist_id is None or b.stylist_id == stylist_id)
    )
    remaining = _subtract_intervals(open_intervals, cuts)
    return sum(e - s for s, e in remaining)


def compute_capacity_minutes(
    start: date,
    end: date,
    openings: Iterable[OpeningHour],
    blocks: Iterable[Block],
    active_stylist_ids: Iterable[int],
) -> int:
    """Minutes-coiffeur disponibles sur ``[start, end]`` pour les coiffeurs actifs.

    Les horaires d'ouverture du salon s'appliquent à chaque coiffeur actif
    (le modèle n'a pas de planning individuel par coiffeur).
    """
    opening_list = list(openings)
    block_list = list(blocks)
    stylist_ids = list(dict.fromkeys(active_stylist_ids))
    total = 0
    cursor = start
    while cursor <= end:
        for sid in stylist_ids:
            total += available_minutes_for_day(cursor, opening_list, block_list, sid)
        cursor += timedelta(days=1)
    return total
