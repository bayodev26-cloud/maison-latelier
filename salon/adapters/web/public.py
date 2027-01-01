"""Adaptateur primaire : routes publiques (templates Jinja + HTMX)."""
from __future__ import annotations

import re
from dataclasses import replace
from datetime import date, datetime, timedelta

from flask import (
    Blueprint,
    abort,
    current_app,
    redirect,
    render_template,
    request,
    url_for,
)

from salon.adapters.sqlite.db import get_db
from salon.adapters.sqlite.repositories import SQLiteRepository
from salon.domain.booking import (
    BookingError,
    ConflictError,
    cancel_appointment,
    create_appointment,
    format_hhmm,
    generate_code,
    parse_minutes,
    reschedule_appointment,
    validate_client,
)
from salon.domain.entities import Service, WaitlistEntry
from salon.domain.slots import available_slots

public_bp = Blueprint("public", __name__)

_SLOT_TARGET_RE = re.compile(r"^#[A-Za-z0-9_-]+$")

SERVICE_DESCRIPTIONS = {
    "Coupe": "Diagnostic rapide, coupe adaptée à votre morphologie et coiffage naturel.",
    "Coupe + brushing": "Shampoing soin relaxant, coupe structurée et brushing souple longue tenue.",
    "Coloration": "Couleur sur mesure douce pour la fibre, brillance et couverture homogène.",
    "Balayage": "Éclaircissement fondu sans démarcation avec patine et soin protecteur.",
    "Coiffure mariée": "Chignon bohème, attache structurée ou ondulations travaillées pour le jour J.",
}

STYLIST_SPECIALTIES = {
    "Camille": "Coupe & coiffure mariée",
    "Inès": "Coloration & balayage",
    "Lucas": "Coupe & brushing",
}


def get_repository() -> SQLiteRepository:
    return SQLiteRepository(get_db(), buffer_min=current_app.config.get("BUFFER_MINUTES", 0))


def is_htmx() -> bool:
    """True uniquement si la requête HTMX attend un fragment partiel.

    Un lien `hx-boost` envoie aussi `HX-Request: true`, mais remplace tout le
    `<body>` (avec `HX-Boosted: true`) : il doit recevoir la page complète,
    sinon la mise en page commune (menu latéral, bouton menu mobile, `<main>`)
    disparaît. Vérifié dans static/js/htmx.min.js (2.0.11) : `HX-Boosted: "true"`.
    """
    return (
        request.headers.get("HX-Request") == "true"
        and request.headers.get("HX-Boosted") != "true"
    )


def get_notifier():
    return current_app.extensions.get("notifier")


def step_min() -> int:
    return int(current_app.config.get("SLOT_STEP_MINUTES", 15))


def slots_for(
    repo: SQLiteRepository,
    day: date,
    service: Service,
    stylist_id: int,
    ignore_code: str | None = None,
) -> list[int]:
    openings = repo.list_openings()
    blocks = repo.list_blocks(day, day)
    appointments = repo.list_appointments(day, day)
    kwargs = {
        "step_min": step_min(),
        "buffer_min": repo.buffer_min,
        "ignore_code": ignore_code,
    }
    if stylist_id == 0:
        found: set[int] = set()
        for st in repo.list_stylists():
            if st.active:
                found.update(
                    available_slots(day, service, st.id, openings, blocks, appointments, **kwargs)
                )
        return sorted(found)
    return available_slots(day, service, stylist_id, openings, blocks, appointments, **kwargs)


def safe_slots(
    repo: SQLiteRepository,
    day: date | None,
    service: Service | None,
    stylist_id: int,
    ignore_code: str | None = None,
) -> list[int]:
    if day is None or service is None:
        return []
    try:
        return slots_for(repo, day, service, stylist_id, ignore_code)
    except ValueError:
        return []


def next_day_with_slots(
    repo: SQLiteRepository,
    start_day: date,
    service: Service | None,
    stylist_id: int,
    max_days: int = 14,
    ignore_code: str | None = None,
) -> tuple[date, list[int]]:
    day = start_day
    slots = safe_slots(repo, day, service, stylist_id, ignore_code)
    for _ in range(max_days):
        if slots:
            break
        day = day + timedelta(days=1)
        slots = safe_slots(repo, day, service, stylist_id, ignore_code)
    return day, slots


def _active_stylists(repo: SQLiteRepository):
    return [st for st in repo.list_stylists() if st.active]


def _public_base_ctx(repo: SQLiteRepository) -> dict:
    openings = repo.list_openings()
    monday_windows = sorted(
        (o.start_min, o.end_min) for o in openings if o.weekday == 0
    )
    monday_label = " et ".join(
        f"{format_hhmm(s)} – {format_hhmm(e)}" for s, e in monday_windows
    ) or "Fermé"
    lunch_label = (
        f"{format_hhmm(monday_windows[0][1])} – {format_hhmm(monday_windows[1][0])}"
        if len(monday_windows) >= 2
        else "Sans pause"
    )
    active = _active_stylists(repo)
    return {
        "services": repo.list_services(),
        "active_stylists": active,
        "monday_hours_label": monday_label,
        "lunch_label": lunch_label,
    }


@public_bp.get("/")
def index():
    repo = get_repository()
    ctx = _public_base_ctx(repo)
    team = [
        {"name": st.name, "specialty": STYLIST_SPECIALTIES.get(st.name, "Coiffure sur mesure")}
        for st in ctx["active_stylists"]
    ]
    descriptions = {s.id: SERVICE_DESCRIPTIONS.get(s.name, "Prestation sur mesure réalisée par notre équipe.") for s in ctx["services"]}
    return render_template(
        "public/index.html",
        service_cards=[
            {"service": s, "description": descriptions[s.id]} for s in ctx["services"]
        ],
        team=team,
        monday_hours_label=ctx["monday_hours_label"],
        lunch_label=ctx["lunch_label"],
    )


@public_bp.get("/creneaux")
def creneaux():
    raw_sid = request.args.get("service_id")
    if raw_sid is None or not raw_sid.strip().isdigit():
        abort(400, description="Paramètre service_id invalide.")
    repo = get_repository()
    service = repo.get_service(int(raw_sid))
    if service is None:
        abort(404, description="Prestation inconnue.")

    raw_stylist = request.args.get("stylist_id", "0").strip() or "0"
    try:
        stylist_id = int(raw_stylist)
    except ValueError:
        abort(400, description="Paramètre stylist_id invalide.")
    if stylist_id != 0:
        stylist = repo.get_stylist(stylist_id)
        if stylist is None or not stylist.active:
            abort(404, description="Coiffeur inconnu ou inactif.")

    try:
        day = date.fromisoformat(request.args.get("date", ""))
    except ValueError:
        abort(400, description="Date invalide.")

    slot_target = request.args.get("slot_target", "#field-start-min")
    if not _SLOT_TARGET_RE.fullmatch(slot_target):
        slot_target = "#field-start-min"

    slots = safe_slots(repo, day, service, stylist_id)
    return render_template(
        "partials/creneaux.html",
        slots=slots,
        slot_target=slot_target,
        selected_start=None,
    )


def _booking_context(
    repo: SQLiteRepository,
    service_id,
    stylist_id,
    day: date,
    form: dict,
    start_min_value: str,
    form_error: str | None = None,
    conflict_error: bool = False,
    confirmation=None,
    confirmation_stylist=None,
    hx_oob: bool = False,
) -> dict:
    services = repo.list_services()
    active_stylists = _active_stylists(repo)
    selected_service = repo.get_service(service_id) if service_id is not None else None
    if selected_service is None and services:
        selected_service = services[0]
    selected_service_id = selected_service.id if selected_service else None

    valid_stylist_ids = {0} | {st.id for st in active_stylists}
    sid_int = stylist_id if isinstance(stylist_id, int) else 0
    if sid_int not in valid_stylist_ids:
        sid_int = 0
    slots = safe_slots(repo, day, selected_service, sid_int)
    return {
        "services": services,
        "active_stylists": active_stylists,
        "selected_service_id": selected_service_id,
        "selected_service": selected_service,
        "selected_stylist_id": sid_int,
        "selected_stylist": next((st for st in active_stylists if st.id == sid_int), None),
        "selected_day": day,
        "slots": slots,
        "slot_target": "#field-start-min",
        "form": form,
        "start_min_value": start_min_value,
        "form_error": form_error,
        "conflict_error": conflict_error,
        "confirmation": confirmation,
        "confirmation_stylist": confirmation_stylist,
        "hx_oob": hx_oob,
    }


@public_bp.get("/rdv/nouveau")
def rdv_nouveau():
    repo = get_repository()
    services = repo.list_services()
    active_stylists = _active_stylists(repo)
    selected_service = services[0] if services else None
    raw_sid = request.args.get("service_id")
    if raw_sid and raw_sid.isdigit() and repo.get_service(int(raw_sid)) is not None:
        selected_service = repo.get_service(int(raw_sid))

    active_ids = {st.id for st in active_stylists}
    stylist_id = 1 if 1 in active_ids else (active_stylists[0].id if active_stylists else 0)
    raw_st = request.args.get("stylist_id")
    if raw_st is not None and raw_st.strip().lstrip("-").isdigit():
        candidate = int(raw_st)
        if candidate == 0 or candidate in active_ids:
            stylist_id = candidate

    try:
        day = date.fromisoformat(request.args.get("date", ""))
        day_explicit = True
    except ValueError:
        day = date.today()
        day_explicit = False
    if not day_explicit:
        day, _ = next_day_with_slots(repo, day, selected_service, stylist_id)

    form = {"client_name": "", "client_phone": "", "client_email": ""}
    ctx = _booking_context(
        repo, selected_service.id if selected_service else None, stylist_id, day,
        form, "",
    )
    return render_template("public/rdv_nouveau.html", **ctx)


def _booking_error(repo: SQLiteRepository, status: int, message: str, conflict: bool = False):
    form = {
        "client_name": request.form.get("client_name", ""),
        "client_phone": request.form.get("client_phone", ""),
        "client_email": request.form.get("client_email", ""),
    }
    raw_sid = request.form.get("service_id", "")
    service_id = int(raw_sid) if raw_sid.strip().lstrip("-").isdigit() else None
    raw_st = request.form.get("stylist_id", "0")
    stylist_id = int(raw_st) if raw_st.strip().lstrip("-").isdigit() else 0
    try:
        day = date.fromisoformat(request.form.get("date", ""))
    except ValueError:
        day = date.today()
    start_value = request.form.get("start_min", "")
    ctx = _booking_context(
        repo, service_id, stylist_id, day, form, start_value,
        form_error=message, conflict_error=conflict,
    )
    template = (
        "partials/_booking_form.html" if is_htmx() else "public/rdv_nouveau.html"
    )
    return render_template(template, **ctx), status


@public_bp.post("/rdv/nouveau")
def rdv_nouveau_submit():
    repo = get_repository()

    raw_sid = request.form.get("service_id", "")
    if not raw_sid.strip().isdigit():
        return _booking_error(repo, 400, "Veuillez choisir une prestation valide.")
    service = repo.get_service(int(raw_sid))
    if service is None:
        return _booking_error(repo, 404, "Cette prestation n'existe pas.")

    raw_st = request.form.get("stylist_id")
    if raw_st is None or not raw_st.strip().lstrip("-").isdigit():
        return _booking_error(repo, 400, "Veuillez choisir un coiffeur.")
    stylist_id = int(raw_st)
    if stylist_id != 0:
        st = repo.get_stylist(stylist_id)
        if st is None or not st.active:
            return _booking_error(repo, 404, "Ce coiffeur n'est pas disponible.")

    try:
        day = date.fromisoformat(request.form.get("date", ""))
    except ValueError:
        return _booking_error(repo, 400, "Veuillez indiquer une date valide.")

    try:
        start_min = parse_minutes(request.form.get("start_min"))
    except BookingError:
        return _booking_error(repo, 400, "Veuillez choisir un horaire de rendez-vous.")

    name = request.form.get("client_name", "")
    phone = request.form.get("client_phone", "")
    email = request.form.get("client_email", "")
    try:
        validate_client(name, phone, email)
    except BookingError as exc:
        return _booking_error(repo, 400, str(exc))

    active_stylists = _active_stylists(repo)
    candidates = [stylist_id] if stylist_id != 0 else [st.id for st in active_stylists]
    openings = repo.list_openings()
    blocks = repo.list_blocks(day, day)
    existing = repo.list_appointments(day, day)

    chosen_stylist_id = None
    for cid in candidates:
        cand_slots = available_slots(
            day, service, cid, openings, blocks, existing,
            step_min=step_min(), buffer_min=repo.buffer_min,
        )
        if start_min in cand_slots:
            chosen_stylist_id = cid
            break

    if chosen_stylist_id is None:
        return _booking_error(
            repo, 409,
            "Ce créneau vient d'être réservé ou n'est plus disponible. Choisissez-en un autre.",
            conflict=True,
        )

    try:
        appointment = create_appointment(
            service=service,
            stylist_id=chosen_stylist_id,
            day=day,
            start_min=start_min,
            client_name=name,
            client_phone=phone,
            client_email=email,
            existing=existing,
            buffer_min=repo.buffer_min,
        )
        repo.add_appointment(appointment)
    except ConflictError as exc:
        return _booking_error(repo, 409, str(exc), conflict=True)
    except BookingError as exc:
        return _booking_error(repo, 400, str(exc))

    notifier = get_notifier()
    if notifier is not None:
        notifier.booking_confirmed(appointment)
    conf_stylist = repo.get_stylist(appointment.stylist_id)

    if is_htmx():
        oob = render_template(
            "partials/_booking_confirmation.html",
            confirmation=appointment,
            confirmation_stylist=conf_stylist,
            hx_oob=True,
        )
        fresh_ctx = _booking_context(
            repo, service.id, stylist_id, day,
            {"client_name": "", "client_phone": "", "client_email": ""}, "",
        )
        form_html = render_template("partials/_booking_form.html", **fresh_ctx)
        return oob + form_html, 201

    filled_form = {"client_name": name.strip(), "client_phone": phone.strip(), "client_email": email.strip()}
    ctx = _booking_context(
        repo, service.id, stylist_id, day, filled_form, str(start_min),
        confirmation=appointment, confirmation_stylist=conf_stylist,
    )
    return render_template("public/rdv_nouveau.html", **ctx), 201


def _search_view():
    repo = get_repository()
    search_error = None
    code_value = ""
    if "code" in request.args:
        raw_code = request.args.get("code", "")
        code_value = raw_code
        normalized = raw_code.strip().upper()
        appointment = repo.get_appointment(normalized) if normalized else None
        if appointment is not None:
            return redirect(url_for("public.rdv_detail", code=appointment.code))
        search_error = "Aucun rendez-vous trouvé pour ce code. Vérifiez les 10 caractères."
    return render_template(
        "public/rdv_search.html", search_error=search_error, code_value=code_value,
    )


public_bp.add_url_rule("/rdv", view_func=_search_view, endpoint="rdv_search", methods=["GET"])
public_bp.add_url_rule("/rdv/rechercher", view_func=_search_view, endpoint="rdv_rechercher", methods=["GET"])


def _rdv_detail_ctx(
    repo: SQLiteRepository,
    appointment,
    form_error: str | None = None,
    reschedule_open: bool = False,
    report_day: date | None = None,
    report_selected_start: int | None = None,
) -> dict:
    service = repo.get_service(appointment.service_id) or Service(
        appointment.service_id, "Prestation", appointment.duration_min, 0,
    )
    stylist = repo.get_stylist(appointment.stylist_id)
    day = report_day or appointment.date
    report_slots = safe_slots(
        repo, day, service, appointment.stylist_id, ignore_code=appointment.code,
    )
    selected = (
        report_selected_start
        if report_selected_start is not None
        else (appointment.start_min if day == appointment.date else None)
    )
    return {
        "appointment": appointment,
        "service": service,
        "stylist": stylist,
        "form_error": form_error,
        "reschedule_open": reschedule_open,
        "report_day": day,
        "report_slots": report_slots,
        "report_selected_start": selected,
        "slot_target": "#report-start-min",
        "selected_start": selected,
    }


def _render_rdv_detail(repo, appointment, status: int = 200, **kwargs):
    ctx = _rdv_detail_ctx(repo, appointment, **kwargs)
    template = "public/_rdv_detail_content.html" if is_htmx() else "public/rdv_detail.html"
    return render_template(template, **ctx), status


@public_bp.get("/rdv/<code>")
def rdv_detail(code: str):
    repo = get_repository()
    appointment = repo.get_appointment(code)
    if appointment is None:
        abort(404, description="Rendez-vous introuvable.")
    return _render_rdv_detail(repo, appointment, 200)


@public_bp.post("/rdv/<code>/report")
def rdv_report(code: str):
    repo = get_repository()
    appointment = repo.get_appointment(code)
    if appointment is None:
        abort(404, description="Rendez-vous introuvable.")

    try:
        day = date.fromisoformat(request.form.get("date", ""))
    except ValueError:
        return _render_rdv_detail(
            repo, appointment, 400,
            form_error="Date invalide. Choisissez une date au format AAAA-MM-JJ.",
            reschedule_open=True,
        )
    try:
        start_min = parse_minutes(request.form.get("start_min"))
    except BookingError:
        return _render_rdv_detail(
            repo, appointment, 400,
            form_error="Horaire invalide. Choisissez un créneau proposé.",
            reschedule_open=True, report_day=day,
        )
    if not appointment.active:
        return _render_rdv_detail(
            repo, appointment, 400,
            form_error="Un rendez-vous annulé ne peut pas être reporté.",
            reschedule_open=False, report_day=day,
        )
    service = repo.get_service(appointment.service_id)
    if service is None:
        abort(404, description="Prestation introuvable.")

    cand_slots = slots_for(repo, day, service, appointment.stylist_id, ignore_code=appointment.code)
    if start_min not in cand_slots:
        return _render_rdv_detail(
            repo, appointment, 409,
            form_error="Ce créneau n'est pas disponible. Choisissez-en un autre.",
            reschedule_open=True, report_day=day, report_selected_start=start_min,
        )
    try:
        moved = reschedule_appointment(
            appointment, day, start_min,
            existing=repo.list_appointments(day, day),
            buffer_min=repo.buffer_min,
        )
        repo.update_appointment(moved)
    except ConflictError as exc:
        return _render_rdv_detail(
            repo, appointment, 409, form_error=str(exc),
            reschedule_open=True, report_day=day, report_selected_start=start_min,
        )
    except BookingError as exc:
        return _render_rdv_detail(
            repo, appointment, 400, form_error=str(exc),
            reschedule_open=True, report_day=day, report_selected_start=start_min,
        )
    notifier = get_notifier()
    if notifier is not None:
        notifier.booking_rescheduled(moved)
    return _render_rdv_detail(repo, moved, 200, report_day=moved.date)


@public_bp.post("/rdv/<code>/annuler")
def rdv_annuler(code: str):
    repo = get_repository()
    appointment = repo.get_appointment(code)
    if appointment is None:
        abort(404, description="Rendez-vous introuvable.")
    updated = cancel_appointment(appointment)
    repo.update_appointment(updated)
    notifier = get_notifier()
    if notifier is not None:
        notifier.booking_cancelled(updated)
    return _render_rdv_detail(repo, updated, 200)


def _waitlist_form_defaults() -> dict:
    return {"client_name": "", "client_phone": "", "client_email": "", "date": "", "service_id": "", "stylist_id": "0"}


def _render_waitlist_page(status: int = 200, **kwargs):
    repo = get_repository()
    defaults = _waitlist_form_defaults()
    defaults.update(kwargs.pop("form", {}))
    ctx = _public_base_ctx(repo)
    ctx.update(
        confirmed_entry=kwargs.pop("confirmed_entry", None),
        form_error=kwargs.pop("form_error", None),
        waitlist_search_error=kwargs.pop("waitlist_search_error", False),
        search_code=kwargs.pop("search_code", ""),
        form=defaults,
    )
    ctx.update(kwargs)
    return render_template("public/liste_attente.html", **ctx), status


def _render_waitlist_detail(entry: WaitlistEntry, status: int = 200, page_error: str | None = None):
    repo = get_repository()
    service = repo.get_service(entry.service_id)
    stylist = repo.get_stylist(entry.stylist_id) if entry.stylist_id else None
    return render_template(
        "public/waitlist_detail.html",
        entry=entry,
        service=service,
        stylist=stylist,
        page_error=page_error,
    ), status


@public_bp.get("/liste-attente")
def liste_attente():
    if "code" in request.args:
        raw = request.args.get("code", "")
        normalized = raw.strip().upper()
        repo = get_repository()
        entry = repo.get_waitlist_entry(normalized) if normalized else None
        if entry is not None:
            return _render_waitlist_detail(entry)
        return _render_waitlist_page(200, waitlist_search_error=True, search_code=raw)
    return _render_waitlist_page(200)


@public_bp.post("/liste-attente")
def liste_attente_submit():
    repo = get_repository()

    def fail(status: int, message: str):
        form = {
            "client_name": request.form.get("client_name", ""),
            "client_phone": request.form.get("client_phone", ""),
            "client_email": request.form.get("client_email", ""),
            "date": request.form.get("date", ""),
            "service_id": request.form.get("service_id", ""),
            "stylist_id": request.form.get("stylist_id", "0"),
        }
        if is_htmx():
            return render_template("partials/_waitlist_error.html", form_error=message), status
        return _render_waitlist_page(status, form_error=message, form=form)

    raw_sid = request.form.get("service_id", "")
    if not raw_sid.strip().isdigit():
        return fail(400, "Veuillez choisir une prestation valide.")
    service = repo.get_service(int(raw_sid))
    if service is None:
        return fail(404, "Cette prestation n'existe pas.")

    raw_st = request.form.get("stylist_id", "0").strip() or "0"
    stylist_id = None
    if raw_st != "0":
        if not raw_st.isdigit():
            return fail(400, "Coiffeur invalide.")
        sid = int(raw_st)
        st = repo.get_stylist(sid)
        if st is None or not st.active:
            return fail(404, "Ce coiffeur n'est pas disponible.")
        stylist_id = sid

    day = None
    date_raw = request.form.get("date", "").strip()
    if date_raw:
        try:
            day = date.fromisoformat(date_raw)
        except ValueError:
            return fail(400, "La date souhaitée est invalide.")

    name = request.form.get("client_name", "")
    phone = request.form.get("client_phone", "")
    email = request.form.get("client_email", "")
    try:
        validate_client(name, phone, email)
    except BookingError as exc:
        return fail(400, str(exc))

    entry = WaitlistEntry(
        code=generate_code(),
        client_name=name.strip(),
        client_phone=phone.strip(),
        service_id=service.id,
        stylist_id=stylist_id,
        date=day,
        client_email=email.strip(),
        status="waiting",
        created_at=datetime.now().isoformat(timespec="seconds"),
    )
    repo.add_waitlist_entry(entry)
    notifier = get_notifier()
    if notifier is not None:
        notifier.waitlist_registered(entry)

    if is_htmx():
        return render_template("partials/_waitlist_confirmation.html", confirmed_entry=entry), 201
    return _render_waitlist_page(201, confirmed_entry=entry)


@public_bp.get("/liste-attente/<code>")
def liste_attente_detail(code: str):
    entry = get_repository().get_waitlist_entry(code)
    if entry is None:
        abort(404, description="Inscription introuvable.")
    return _render_waitlist_detail(entry)


@public_bp.post("/liste-attente/<code>/annuler")
def liste_attente_annuler(code: str):
    repo = get_repository()
    entry = repo.get_waitlist_entry(code)
    if entry is None:
        abort(404, description="Inscription introuvable.")
    if entry.status != "waiting":
        return _render_waitlist_detail(
            entry, 400, page_error="Cette inscription a déjà été traitée ou annulée.",
        )
    repo.update_waitlist_entry(replace(entry, status="cancelled"))
    updated = repo.get_waitlist_entry(code) or replace(entry, status="cancelled")
    return _render_waitlist_detail(updated, 200)
