"""Adaptateur secondaire SQLite du port SalonRepository."""
from __future__ import annotations

import sqlite3
from datetime import date

from salon.adapters.sqlite.db import write_transaction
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


def _row_to_service(row: sqlite3.Row) -> Service:
    return Service(row["id"], row["name"], row["duration_min"], row["price_cents"])


def _row_to_stylist(row: sqlite3.Row) -> Stylist:
    return Stylist(row["id"], row["name"], bool(row["active"]))


def _row_to_opening(row: sqlite3.Row) -> OpeningHour:
    return OpeningHour(row["weekday"], row["start_min"], row["end_min"])


def _row_to_block(row: sqlite3.Row) -> Block:
    return Block(
        row["id"], row["stylist_id"], date.fromisoformat(row["date"]),
        row["start_min"], row["end_min"], row["reason"],
    )


def _row_to_appointment(row: sqlite3.Row) -> Appointment:
    return Appointment(
        code=row["code"],
        service_id=row["service_id"],
        stylist_id=row["stylist_id"],
        date=date.fromisoformat(row["date"]),
        start_min=row["start_min"],
        duration_min=row["duration_min"],
        client_name=row["client_name"],
        client_phone=row["client_phone"],
        client_email=row["client_email"],
        status=row["status"],
        created_at=row["created_at"],
    )


def _row_to_waitlist(row: sqlite3.Row) -> WaitlistEntry:
    return WaitlistEntry(
        code=row["code"],
        client_name=row["client_name"],
        client_phone=row["client_phone"],
        client_email=row["client_email"],
        service_id=row["service_id"],
        stylist_id=row["stylist_id"],
        date=date.fromisoformat(row["date"]) if row["date"] else None,
        status=row["status"],
        created_at=row["created_at"],
    )


class SQLiteRepository:
    """Implémente SalonRepository sur une connexion SQLite (une par requête)."""

    def __init__(self, conn: sqlite3.Connection, buffer_min: int = 0):
        self.conn = conn
        self.buffer_min = buffer_min
        try:
            row = self.conn.execute(
                "SELECT value FROM settings WHERE key = 'buffer_min'"
            ).fetchone()
        except sqlite3.OperationalError:
            row = None
        if row is not None:
            try:
                self.buffer_min = max(0, int(row["value"]))
            except (ValueError, TypeError):
                pass

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = self.conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row is not None else default

    def set_setting(self, key: str, value: str) -> None:
        with write_transaction(self.conn):
            self.conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )
        if key == "buffer_min":
            self.buffer_min = max(0, int(value))

    def get_block(self, block_id: int) -> Block | None:
        row = self.conn.execute("SELECT * FROM blocks WHERE id = ?", (block_id,)).fetchone()
        return _row_to_block(row) if row else None

    # Référentiel -----------------------------------------------------------
    def list_services(self) -> list[Service]:
        rows = self.conn.execute("SELECT * FROM services ORDER BY id")
        return [_row_to_service(r) for r in rows]

    def get_service(self, service_id: int) -> Service | None:
        row = self.conn.execute("SELECT * FROM services WHERE id = ?", (service_id,)).fetchone()
        return _row_to_service(row) if row else None

    def add_service(self, name: str, duration_min: int, price_cents: int) -> Service:
        name, duration_min, price_cents = validate_service_data(name, duration_min, price_cents)
        with write_transaction(self.conn):
            cur = self.conn.execute(
                "INSERT INTO services (name, duration_min, price_cents) VALUES (?, ?, ?)",
                (name, duration_min, price_cents),
            )
            return Service(cur.lastrowid, name, duration_min, price_cents)

    def update_service(self, service: Service) -> None:
        name, duration_min, price_cents = validate_service_data(
            service.name, service.duration_min, service.price_cents
        )
        with write_transaction(self.conn):
            exists = self.conn.execute(
                "SELECT 1 FROM services WHERE id = ?", (service.id,)
            ).fetchone()
            if exists is None:
                raise KeyError(service.id)
            self.conn.execute(
                "UPDATE services SET name = ?, duration_min = ?, price_cents = ? WHERE id = ?",
                (name, duration_min, price_cents, service.id),
            )

    def delete_service(self, service_id: int) -> None:
        with write_transaction(self.conn):
            used_appt = self.conn.execute(
                "SELECT 1 FROM appointments WHERE service_id = ? LIMIT 1", (service_id,)
            ).fetchone()
            used_wait = self.conn.execute(
                "SELECT 1 FROM waitlist WHERE service_id = ? LIMIT 1", (service_id,)
            ).fetchone()
            if used_appt or used_wait:
                raise ServiceInUseError(
                    "Impossible de supprimer cette prestation : des rendez-vous ou "
                    "des inscriptions de liste d'attente y sont associés."
                )
            self.conn.execute("DELETE FROM services WHERE id = ?", (service_id,))

    def list_stylists(self) -> list[Stylist]:
        rows = self.conn.execute("SELECT * FROM stylists ORDER BY id")
        return [_row_to_stylist(r) for r in rows]

    def get_stylist(self, stylist_id: int) -> Stylist | None:
        row = self.conn.execute("SELECT * FROM stylists WHERE id = ?", (stylist_id,)).fetchone()
        return _row_to_stylist(row) if row else None

    def set_stylist_active(self, stylist_id: int, active: bool) -> None:
        with write_transaction(self.conn):
            cur = self.conn.execute(
                "UPDATE stylists SET active = ? WHERE id = ?",
                (1 if active else 0, stylist_id),
            )
            if cur.rowcount == 0:
                raise KeyError(stylist_id)

    def list_openings(self) -> list[OpeningHour]:
        rows = self.conn.execute("SELECT * FROM opening_hours ORDER BY weekday, start_min")
        return [_row_to_opening(r) for r in rows]

    def replace_openings(self, openings: list[OpeningHour]) -> None:
        rows = []
        for o in openings:
            if (
                isinstance(o.weekday, bool) or not isinstance(o.weekday, int)
                or not (0 <= o.weekday <= 6)
                or not (0 <= o.start_min < o.end_min <= 24 * 60)
            ):
                raise ValueError(f"Horaire d'ouverture invalide : {o!r}")
            rows.append((o.weekday, o.start_min, o.end_min))
        with write_transaction(self.conn):
            self.conn.execute("DELETE FROM opening_hours")
            self.conn.executemany(
                "INSERT INTO opening_hours (weekday, start_min, end_min) VALUES (?, ?, ?)",
                rows,
            )

    def list_blocks(self, start: date, end: date) -> list[Block]:
        rows = self.conn.execute(
            "SELECT * FROM blocks WHERE date BETWEEN ? AND ? ORDER BY date, start_min",
            (start.isoformat(), end.isoformat()),
        )
        return [_row_to_block(r) for r in rows]

    def add_block(self, block: Block) -> None:
        with write_transaction(self.conn):
            if block.id is None:
                self.conn.execute(
                    "INSERT INTO blocks (stylist_id, date, start_min, end_min, reason) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (block.stylist_id, block.date.isoformat(), block.start_min, block.end_min, block.reason),
                )
            else:
                self.conn.execute(
                    "INSERT INTO blocks (id, stylist_id, date, start_min, end_min, reason) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (block.id, block.stylist_id, block.date.isoformat(), block.start_min, block.end_min, block.reason),
                )

    def delete_block(self, block_id: int) -> None:
        with write_transaction(self.conn):
            self.conn.execute("DELETE FROM blocks WHERE id = ?", (block_id,))

    # Rendez-vous ------------------------------------------------------------
    def get_appointment(self, code: str) -> Appointment | None:
        row = self.conn.execute("SELECT * FROM appointments WHERE code = ?", (code,)).fetchone()
        return _row_to_appointment(row) if row else None

    def list_appointments(
        self, start: date, end: date, stylist_id: int | None = None
    ) -> list[Appointment]:
        sql = "SELECT * FROM appointments WHERE date BETWEEN ? AND ?"
        params: list = [start.isoformat(), end.isoformat()]
        if stylist_id is not None:
            sql += " AND stylist_id = ?"
            params.append(stylist_id)
        sql += " ORDER BY date, start_min"
        return [_row_to_appointment(r) for r in self.conn.execute(sql, params)]

    def list_appointments_for_client(self, phone: str) -> list[Appointment]:
        rows = self.conn.execute(
            "SELECT * FROM appointments WHERE client_phone = ? ORDER BY date DESC, start_min DESC",
            (phone,),
        )
        return [_row_to_appointment(r) for r in rows]

    def _assert_no_conflict(self, appointment: Appointment) -> None:
        existing = self.list_appointments(
            appointment.date, appointment.date, appointment.stylist_id
        )
        if appointment.active and has_conflict(
            appointment.date,
            appointment.start_min,
            appointment.duration_min,
            appointment.stylist_id,
            existing,
            self.buffer_min,
            ignore_code=appointment.code,
        ):
            raise ConflictError("Ce créneau est déjà réservé.")

    def add_appointment(self, appointment: Appointment) -> None:
        """Vérifie et insère dans une transaction BEGIN IMMEDIATE (concurrence)."""
        with write_transaction(self.conn):
            if self.get_appointment(appointment.code) is not None:
                raise ConflictError("Code de rendez-vous déjà utilisé.")
            self._assert_no_conflict(appointment)
            self.conn.execute(
                "INSERT INTO appointments (code, service_id, stylist_id, date, start_min, "
                "duration_min, client_name, client_phone, client_email, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    appointment.code, appointment.service_id, appointment.stylist_id,
                    appointment.date.isoformat(), appointment.start_min, appointment.duration_min,
                    appointment.client_name, appointment.client_phone, appointment.client_email,
                    appointment.status, appointment.created_at,
                ),
            )

    def update_appointment(self, appointment: Appointment) -> None:
        with write_transaction(self.conn):
            if self.get_appointment(appointment.code) is None:
                raise KeyError(appointment.code)
            self._assert_no_conflict(appointment)
            self.conn.execute(
                "UPDATE appointments SET service_id = ?, stylist_id = ?, date = ?, start_min = ?, "
                "duration_min = ?, client_name = ?, client_phone = ?, client_email = ?, status = ? "
                "WHERE code = ?",
                (
                    appointment.service_id, appointment.stylist_id, appointment.date.isoformat(),
                    appointment.start_min, appointment.duration_min, appointment.client_name,
                    appointment.client_phone, appointment.client_email, appointment.status,
                    appointment.code,
                ),
            )

    # Liste d'attente --------------------------------------------------------
    def get_waitlist_entry(self, code: str) -> WaitlistEntry | None:
        row = self.conn.execute("SELECT * FROM waitlist WHERE code = ?", (code,)).fetchone()
        return _row_to_waitlist(row) if row else None

    def list_waitlist(self) -> list[WaitlistEntry]:
        rows = self.conn.execute("SELECT * FROM waitlist ORDER BY created_at, code")
        return [_row_to_waitlist(r) for r in rows]

    def add_waitlist_entry(self, entry: WaitlistEntry) -> None:
        with write_transaction(self.conn):
            self.conn.execute(
                "INSERT INTO waitlist (code, client_name, client_phone, client_email, "
                "service_id, stylist_id, date, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    entry.code, entry.client_name, entry.client_phone, entry.client_email,
                    entry.service_id, entry.stylist_id,
                    entry.date.isoformat() if entry.date else None, entry.status, entry.created_at,
                ),
            )

    def update_waitlist_entry(self, entry: WaitlistEntry) -> None:
        with write_transaction(self.conn):
            self.conn.execute(
                "UPDATE waitlist SET client_name = ?, client_phone = ?, client_email = ?, "
                "service_id = ?, stylist_id = ?, date = ?, status = ? WHERE code = ?",
                (
                    entry.client_name, entry.client_phone, entry.client_email,
                    entry.service_id, entry.stylist_id,
                    entry.date.isoformat() if entry.date else None, entry.status, entry.code,
                ),
            )
