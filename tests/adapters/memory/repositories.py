"""Dépôt en mémoire pour les tests d'usage (ports, sans SQLite)."""
from __future__ import annotations

from datetime import date

from salon.domain.booking import (
    ConflictError,
    ServiceInUseError,
    has_conflict,
    validate_service_data,
)
from salon.domain.entities import (
    Appointment,
    Block,
    OpeningHour,
    Service,
    Stylist,
    WaitlistEntry,
)


class MemoryRepository:
    def __init__(self, buffer_min: int = 0):
        self.buffer_min = buffer_min
        self.services: dict[int, Service] = {}
        self.stylists: dict[int, Stylist] = {}
        self.openings: list[OpeningHour] = []
        self.blocks: dict[int, Block] = {}
        self.appointments: dict[str, Appointment] = {}
        self.waitlist: dict[str, WaitlistEntry] = {}
        self.settings: dict[str, str] = {}
        self._next_service_id = 1
        self._next_block_id = 1

    def _sync_sequences(self) -> None:
        if self.services:
            self._next_service_id = max(self._next_service_id, max(self.services) + 1)
        if self.blocks:
            ids = [k for k in self.blocks if k is not None]
            if ids:
                self._next_block_id = max(self._next_block_id, max(ids) + 1)

    # Référentiel
    def list_services(self) -> list[Service]:
        return sorted(self.services.values(), key=lambda s: s.id)

    def get_service(self, service_id: int) -> Service | None:
        return self.services.get(service_id)

    def add_service(self, name: str, duration_min: int, price_cents: int) -> Service:
        self._sync_sequences()
        name, duration_min, price_cents = validate_service_data(name, duration_min, price_cents)
        service = Service(self._next_service_id, name, duration_min, price_cents)
        self._next_service_id += 1
        self.services[service.id] = service
        return service

    def update_service(self, service: Service) -> None:
        if service.id not in self.services:
            raise KeyError(service.id)
        name, duration_min, price_cents = validate_service_data(
            service.name, service.duration_min, service.price_cents
        )
        self.services[service.id] = Service(service.id, name, duration_min, price_cents)

    def delete_service(self, service_id: int) -> None:
        if service_id not in self.services:
            return
        used_appt = any(a.service_id == service_id for a in self.appointments.values())
        used_wait = any(w.service_id == service_id for w in self.waitlist.values())
        if used_appt or used_wait:
            raise ServiceInUseError(
                "Impossible de supprimer cette prestation : des rendez-vous ou inscriptions y sont associés."
            )
        del self.services[service_id]

    def list_stylists(self) -> list[Stylist]:
        return sorted(self.stylists.values(), key=lambda s: s.id)

    def get_stylist(self, stylist_id: int) -> Stylist | None:
        return self.stylists.get(stylist_id)

    def set_stylist_active(self, stylist_id: int, active: bool) -> None:
        current = self.stylists.get(stylist_id)
        if current is None:
            raise KeyError(stylist_id)
        self.stylists[stylist_id] = Stylist(current.id, current.name, bool(active))

    def list_openings(self) -> list[OpeningHour]:
        return sorted(self.openings, key=lambda o: (o.weekday, o.start_min))

    def replace_openings(self, openings: list[OpeningHour]) -> None:
        self.openings = sorted(openings, key=lambda o: (o.weekday, o.start_min))

    def list_blocks(self, start: date, end: date) -> list[Block]:
        rows = [b for b in self.blocks.values() if start <= b.date <= end]
        return sorted(rows, key=lambda b: (b.date, b.start_min, b.id or 0))

    def add_block(self, block: Block) -> None:
        self._sync_sequences()
        block_id = block.id
        if block_id is None:
            block_id = self._next_block_id
            self._next_block_id += 1
        self.blocks[block_id] = Block(
            id=block_id, stylist_id=block.stylist_id, date=block.date,
            start_min=block.start_min, end_min=block.end_min, reason=block.reason,
        )

    def get_block(self, block_id: int) -> Block | None:
        return self.blocks.get(block_id)

    def delete_block(self, block_id: int) -> None:
        self.blocks.pop(block_id, None)

    # Rendez-vous
    def get_appointment(self, code: str) -> Appointment | None:
        return self.appointments.get(code)

    def list_appointments(
        self, start: date, end: date, stylist_id: int | None = None
    ) -> list[Appointment]:
        rows = [
            a for a in self.appointments.values()
            if start <= a.date <= end and (stylist_id is None or a.stylist_id == stylist_id)
        ]
        return sorted(rows, key=lambda a: (a.date, a.start_min))

    def list_appointments_for_client(self, phone: str) -> list[Appointment]:
        rows = [a for a in self.appointments.values() if a.client_phone == phone]
        return sorted(rows, key=lambda a: (a.date, a.start_min), reverse=True)

    def add_appointment(self, appointment: Appointment) -> None:
        if appointment.code in self.appointments:
            raise ConflictError("Code de rendez-vous déjà utilisé.")
        if has_conflict(
            appointment.date,
            appointment.start_min,
            appointment.duration_min,
            appointment.stylist_id,
            list(self.appointments.values()),
            self.buffer_min,
        ):
            raise ConflictError("Ce créneau est déjà réservé.")
        self.appointments[appointment.code] = appointment

    def update_appointment(self, appointment: Appointment) -> None:
        if appointment.code not in self.appointments:
            raise KeyError(appointment.code)
        if appointment.active and has_conflict(
            appointment.date,
            appointment.start_min,
            appointment.duration_min,
            appointment.stylist_id,
            list(self.appointments.values()),
            self.buffer_min,
            ignore_code=appointment.code,
        ):
            raise ConflictError("Ce créneau est déjà réservé.")
        self.appointments[appointment.code] = appointment

    # Liste d'attente
    def get_waitlist_entry(self, code: str) -> WaitlistEntry | None:
        return self.waitlist.get(code)

    def list_waitlist(self) -> list[WaitlistEntry]:
        rows = list(self.waitlist.values())
        return sorted(rows, key=lambda w: (w.created_at, w.code))

    def add_waitlist_entry(self, entry: WaitlistEntry) -> None:
        if entry.code in self.waitlist:
            raise ConflictError("Code déjà utilisé.")
        self.waitlist[entry.code] = entry

    def update_waitlist_entry(self, entry: WaitlistEntry) -> None:
        if entry.code not in self.waitlist:
            raise KeyError(entry.code)
        self.waitlist[entry.code] = entry

    # Paramètres
    def get_setting(self, key: str, default: str | None = None) -> str | None:
        return self.settings.get(key, default)

    def set_setting(self, key: str, value: str) -> None:
        self.settings[key] = str(value)
        if key == "buffer_min":
            try:
                self.buffer_min = max(0, int(value))
            except ValueError:
                pass
