"""Adaptateur Notifier sans envoi (V1 : aucun email ni SMS sans accord)."""
from __future__ import annotations

from salon.domain.entities import Appointment, WaitlistEntry


class NullNotifier:
    def booking_confirmed(self, appointment: Appointment) -> None:
        return None

    def booking_rescheduled(self, appointment: Appointment) -> None:
        return None

    def booking_cancelled(self, appointment: Appointment) -> None:
        return None

    def waitlist_registered(self, entry: WaitlistEntry) -> None:
        return None
