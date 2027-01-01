"""Entités du domaine — Python pur, sans Flask ni sqlite3.

Convention horaire : heures locales naïves du salon, exprimées en minutes
depuis minuit (0..1440) ; les dates sont des `datetime.date` locales. Une seule
convention évite les décalages de fuseau (cf. django-appointment L60).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Service:
    id: int
    name: str
    duration_min: int
    price_cents: int


@dataclass(frozen=True)
class Stylist:
    id: int
    name: str
    active: bool = True


@dataclass(frozen=True)
class OpeningHour:
    weekday: int  # 0 = lundi ... 6 = dimanche
    start_min: int
    end_min: int


@dataclass(frozen=True)
class Block:
    id: int | None  # None = nouveau blocage, id attribué par SQLite
    stylist_id: int | None  # None = blocage pour tout le salon
    date: date
    start_min: int
    end_min: int
    reason: str = ""


@dataclass(frozen=True)
class Appointment:
    code: str
    service_id: int
    stylist_id: int
    date: date
    start_min: int
    duration_min: int
    client_name: str
    client_phone: str
    client_email: str = ""
    status: str = "confirmed"  # confirmed | cancelled
    created_at: str = ""

    @property
    def end_min(self) -> int:
        return self.start_min + self.duration_min

    @property
    def active(self) -> bool:
        return self.status == "confirmed"


@dataclass(frozen=True)
class WaitlistEntry:
    code: str
    client_name: str
    client_phone: str
    service_id: int
    stylist_id: int | None = None
    date: date | None = None
    client_email: str = ""
    status: str = "waiting"  # waiting | offered | converted | cancelled
    created_at: str = ""
