"""Règles métier de réservation — Python pur."""
from __future__ import annotations

import re
import secrets
from datetime import date

from salon.domain.entities import Appointment, Service
from salon.domain.slots import intervals_overlap

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sans I, O, 0, 1
CODE_LENGTH = 10
_PHONE_RE = re.compile(r"^[+0-9][0-9 .()-]{5,29}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class BookingError(ValueError):
    """Erreur de validation métier."""


class ConflictError(BookingError):
    """Le créneau est déjà occupé (ou a été pris entre-temps)."""


class ServiceInUseError(BookingError):
    """La prestation est référencée par des rendez-vous ou inscriptions."""


_TIME_RE = re.compile(r"^(\d{1,2})[:h](\d{2})(?::(\d{2}))?$")
_MINUTES_RE = re.compile(r"^\d+$")
_PRICE_RE = re.compile(r"^\d+(?:[.,]\d{1,2})?$")
_WINDOW_SEP_RE = re.compile(r"\s*(?:–|—|-)\s*")


def parse_minutes(value) -> int:
    """Convertit 'HH:MM', 'HH:MM:SS', 'HHhMM' ou des minutes en minutes (0..1440)."""
    if isinstance(value, bool) or value is None:
        raise BookingError("Horaire invalide.")
    if isinstance(value, int):
        minutes = value
    elif isinstance(value, str):
        text = value.strip()
        m = _TIME_RE.fullmatch(text)
        if m:
            hours, mins = int(m.group(1)), int(m.group(2))
            secs = int(m.group(3)) if m.group(3) is not None else 0
            if mins > 59 or secs > 59:
                raise BookingError("Horaire invalide (minutes ou secondes > 59).")
            minutes = hours * 60 + mins
            if secs:
                raise BookingError("Les secondes non nulles ne sont pas gérées.")
        elif _MINUTES_RE.fullmatch(text):
            minutes = int(text)
        else:
            raise BookingError(f"Horaire invalide : {value!r}")
    else:
        raise BookingError(f"Horaire invalide : {value!r}")
    if not (0 <= minutes <= 24 * 60):
        raise BookingError("Horaire hors limites (00h00–24h00).")
    return minutes


def format_hhmm(minutes: int) -> str:
    """Formate des minutes depuis minuit en '09h30'."""
    m = parse_minutes(minutes)
    return f"{m // 60:02d}h{m % 60:02d}"


def parse_price_eur(value) -> int:
    """Convertit un prix en euros ('35,50', '35.50', 35) en centimes entiers."""
    if isinstance(value, bool) or value is None:
        raise BookingError("Tarif invalide.")
    if isinstance(value, int):
        if value < 0:
            raise BookingError("Le tarif ne peut pas être négatif.")
        return value * 100
    text = str(value).strip()
    if not _PRICE_RE.fullmatch(text):
        raise BookingError(f"Tarif invalide : {value!r} (format attendu : 35,50).")
    normalized = text.replace(",", ".")
    whole, _, frac = normalized.partition(".")
    cents = int((frac + "00")[:2]) if frac else 0
    return int(whole) * 100 + cents


def parse_window_range(text: str) -> tuple[int, int]:
    """Analyse une plage '09h00 – 12h30' (ou '09:00 - 12:30') en (début, fin)."""
    if not isinstance(text, str) or not text.strip():
        raise BookingError("Plage horaire vide.")
    parts = _WINDOW_SEP_RE.split(text.strip())
    if len(parts) != 2:
        raise BookingError(f"Plage horaire invalide : {text!r} (ex. 09h00 – 12h30).")
    try:
        start, end = parse_minutes(parts[0]), parse_minutes(parts[1])
    except BookingError as exc:
        raise BookingError(f"Plage horaire invalide : {text!r}") from exc
    if start >= end:
        raise BookingError("Le début de plage doit précéder la fin.")
    return start, end


def validate_service_data(name, duration_min, price_cents) -> tuple[str, int, int]:
    """Valide nom, durée (> 0) et prix (>= 0) d'une prestation."""
    if not isinstance(name, str) or not (1 <= len(name.strip()) <= 100):
        raise BookingError("Le nom de la prestation est obligatoire (100 caractères max).")
    if isinstance(duration_min, str) and _MINUTES_RE.fullmatch(duration_min.strip()):
        duration_min = int(duration_min.strip())
    if isinstance(duration_min, bool) or not isinstance(duration_min, int) or duration_min <= 0:
        raise BookingError("La durée doit être un nombre de minutes positif.")
    if isinstance(price_cents, str) and _MINUTES_RE.fullmatch(price_cents.strip()):
        price_cents = int(price_cents.strip())
    if isinstance(price_cents, bool) or not isinstance(price_cents, int) or price_cents < 0:
        raise BookingError("Le tarif en centimes doit être un entier positif ou nul.")
    if duration_min > 24 * 60:
        raise BookingError("La durée ne peut pas dépasser 24 heures.")
    return name.strip(), duration_min, price_cents


def generate_code() -> str:
    """Code de gestion aléatoire, non séquentiel, remis à l'écran."""
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def validate_client(name: str, phone: str, email: str = "") -> None:
    if not isinstance(name, str) or not (1 <= len(name.strip()) <= 100):
        raise BookingError("Le nom du client est obligatoire (100 caractères max).")
    if not isinstance(phone, str) or not _PHONE_RE.fullmatch(phone.strip()):
        raise BookingError("Le numéro de téléphone est invalide.")
    if email.strip() and (len(email) > 254 or not _EMAIL_RE.fullmatch(email.strip())):
        raise BookingError("L'adresse email est invalide.")


def has_conflict(
    day: date,
    start_min: int,
    duration_min: int,
    stylist_id: int,
    appointments: list[Appointment] | tuple[Appointment, ...],
    buffer_min: int = 0,
    ignore_code: str | None = None,
) -> bool:
    """Vrai si un rendez-vous confirmé du même coiffeur croise l'intervalle."""
    end_min = start_min + duration_min
    return any(
        appt.active
        and appt.code != ignore_code
        and appt.date == day
        and appt.stylist_id == stylist_id
        and intervals_overlap(start_min, end_min, appt.start_min, appt.end_min, buffer_min)
        for appt in appointments
    )


def create_appointment(
    service: Service,
    stylist_id: int,
    day: date,
    start_min: int,
    client_name: str,
    client_phone: str,
    client_email: str = "",
    existing: list[Appointment] | tuple[Appointment, ...] = (),
    buffer_min: int = 0,
    code: str | None = None,
) -> Appointment:
    validate_client(client_name, client_phone, client_email)
    if service.duration_min <= 0 or not (0 <= start_min and start_min + service.duration_min <= 24 * 60):
        raise BookingError("Horaire de rendez-vous invalide.")
    if has_conflict(day, start_min, service.duration_min, stylist_id, existing, buffer_min):
        raise ConflictError("Ce créneau vient d'être réservé.")
    return Appointment(
        code=code or generate_code(),
        service_id=service.id,
        stylist_id=stylist_id,
        date=day,
        start_min=start_min,
        duration_min=service.duration_min,
        client_name=client_name.strip(),
        client_phone=client_phone.strip(),
        client_email=client_email.strip(),
    )


def reschedule_appointment(
    appointment: Appointment,
    day: date,
    start_min: int,
    existing: list[Appointment] | tuple[Appointment, ...] = (),
    buffer_min: int = 0,
) -> Appointment:
    if not appointment.active:
        raise BookingError("Un rendez-vous annulé ne peut pas être reporté.")
    if not (0 <= start_min and start_min + appointment.duration_min <= 24 * 60):
        raise BookingError("Horaire de rendez-vous invalide.")
    if has_conflict(
        day, start_min, appointment.duration_min, appointment.stylist_id, existing, buffer_min, appointment.code
    ):
        raise ConflictError("Ce créneau vient d'être réservé.")
    return Appointment(
        code=appointment.code,
        service_id=appointment.service_id,
        stylist_id=appointment.stylist_id,
        date=day,
        start_min=start_min,
        duration_min=appointment.duration_min,
        client_name=appointment.client_name,
        client_phone=appointment.client_phone,
        client_email=appointment.client_email,
        status=appointment.status,
        created_at=appointment.created_at,
    )


def cancel_appointment(appointment: Appointment) -> Appointment:
    return Appointment(
        code=appointment.code,
        service_id=appointment.service_id,
        stylist_id=appointment.stylist_id,
        date=appointment.date,
        start_min=appointment.start_min,
        duration_min=appointment.duration_min,
        client_name=appointment.client_name,
        client_phone=appointment.client_phone,
        client_email=appointment.client_email,
        status="cancelled",
        created_at=appointment.created_at,
    )
