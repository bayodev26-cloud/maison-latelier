"""Adaptateur primaire : espace salon protégé (Jinja + HTMX, CSRF, SQLite)."""
from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

from flask import (
    Blueprint,
    abort,
    current_app,
    g,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import login_required, login_user, logout_user

from salon.adapters.web.auth import SalonUser, verify_password
from salon.adapters.web.public import (
    get_notifier,
    get_repository,
    is_htmx,
    next_day_with_slots,
    safe_slots,
    step_min,
)
from salon.domain.booking import (
    BookingError,
    ConflictError,
    ServiceInUseError,
    cancel_appointment,
    create_appointment,
    format_hhmm,
    parse_minutes,
    parse_price_eur,
    parse_window_range,
    reschedule_appointment,
    validate_service_data,
)
from salon.domain.entities import Block, OpeningHour, Service
from salon.domain.slots import available_slots
from salon.domain.stats import compute_capacity_minutes, resolve_period

salon_bp = Blueprint("salon", __name__, url_prefix="/salon")

VALID_WAITLIST_STATUSES = {"waiting", "offered", "converted", "cancelled"}


def _active_stylists(repo):
    return [st for st in repo.list_stylists() if st.active]


def _set_waitlist_count(repo) -> None:
    g.waitlist_count = sum(1 for e in repo.list_waitlist() if e.status == "waiting")


def _maps(repo):
    services_map = {s.id: s for s in repo.list_services()}
    stylists = repo.list_stylists()
    stylists_map = {st.id: st for st in stylists}
    return services_map, stylists, stylists_map


# ---------------------------------------------------------------------------
# Authentification
# ---------------------------------------------------------------------------

@salon_bp.route("/connexion", methods=["GET", "POST"])
def connexion():
    if request.method == "GET":
        return render_template("salon/connexion.html", login_error=None)
    stored = current_app.config.get("SALON_PASSWORD_HASH", "")
    password = request.form.get("password", "")
    if not stored or not verify_password(password, stored):
        if is_htmx():
            return render_template(
                "partials/_login_error.html", login_error="Mot de passe invalide.",
            ), 401
        return render_template("salon/connexion.html", login_error="Mot de passe invalide."), 401
    login_user(SalonUser())
    if is_htmx():
        return "", 200, {"HX-Redirect": url_for("salon.agenda")}
    return _render_agenda(get_repository(), date.today(), None, 200)


@salon_bp.post("/deconnexion")
@login_required
def deconnexion():
    logout_user()
    return redirect(url_for("salon.connexion"))


# ---------------------------------------------------------------------------
# Agenda, blocages, report et annulation côté salon
# ---------------------------------------------------------------------------

def _agenda_ctx(repo, day: date, filter_sid: int | None = None, page_error: str | None = None) -> dict:
    _set_waitlist_count(repo)
    all_appointments = repo.list_appointments(day, day)
    appointments = [
        a for a in all_appointments if filter_sid is None or a.stylist_id == filter_sid
    ]
    blocks = repo.list_blocks(day, day)
    openings = repo.list_openings()
    services_map, stylists, stylists_map = _maps(repo)
    report_choices: dict[str, list[int]] = {}
    for a in appointments:
        service = services_map.get(a.service_id)
        if service is None:
            report_choices[a.code] = sorted({a.start_min})
            continue
        cand = available_slots(
            a.date, service, a.stylist_id, openings, blocks, all_appointments,
            step_min=step_min(), buffer_min=repo.buffer_min, ignore_code=a.code,
        )
        report_choices[a.code] = sorted(set(cand) | {a.start_min})

    return {
        "day": day,
        "prev_day": day - timedelta(days=1),
        "next_day": day + timedelta(days=1),
        "filter_sid": filter_sid,
        "appointments": appointments,
        "confirmed_count": sum(1 for a in appointments if a.active),
        "blocks": blocks,
        "stylists": stylists,
        "active_stylists": _active_stylists(repo),
        "services_map": services_map,
        "stylists_map": stylists_map,
        "report_choices": report_choices,
        "page_error": page_error,
    }


def _render_agenda(repo, day: date, filter_sid: int | None = None, status: int = 200, page_error: str | None = None):
    ctx = _agenda_ctx(repo, day, filter_sid, page_error)
    template = "salon/_agenda_content.html" if is_htmx() else "salon/agenda.html"
    return render_template(template, **ctx), status


@salon_bp.get("/agenda")
@login_required
def agenda():
    raw = request.args.get("date", "")
    try:
        day = date.fromisoformat(raw) if raw else date.today()
    except ValueError:
        abort(400, description="Date invalide.")
    raw_sid = request.args.get("stylist_id", "").strip()
    filter_sid = None
    if raw_sid and raw_sid != "0":
        try:
            filter_sid = int(raw_sid)
        except ValueError:
            abort(400, description="Coiffeur invalide.")
    return _render_agenda(get_repository(), day, filter_sid, 200)


@salon_bp.post("/blocages")
@login_required
def add_block():
    repo = get_repository()
    day = None
    try:
        day = date.fromisoformat(request.form.get("date", ""))
        start_min = parse_minutes(request.form.get("start_min"))
        end_min = parse_minutes(request.form.get("end_min"))
    except (ValueError, BookingError):
        return _render_agenda(repo, day or date.today(), None, 400, "Date ou horaires de blocage invalides.")
    if not (0 <= start_min < end_min <= 24 * 60):
        return _render_agenda(repo, day, None, 400, "Le début du blocage doit précéder sa fin.")

    raw_st = request.form.get("stylist_id", "").strip()
    stylist_id = None
    if raw_st and raw_st != "0":
        try:
            sid = int(raw_st)
        except ValueError:
            return _render_agenda(repo, day, None, 400, "Coiffeur invalide.")
        if repo.get_stylist(sid) is None:
            return _render_agenda(repo, day, None, 404, "Coiffeur introuvable.")
        stylist_id = sid

    reason = request.form.get("reason", "").strip()[:200]
    repo.add_block(Block(None, stylist_id, day, start_min, end_min, reason))
    return _render_agenda(repo, day, None, 201)


@salon_bp.post("/blocages/<int:block_id>/supprimer")
@login_required
def delete_block(block_id: int):
    repo = get_repository()
    block = repo.get_block(block_id)
    if block is None:
        abort(404, description="Blocage introuvable.")
    day = block.date
    repo.delete_block(block_id)
    return _render_agenda(repo, day, None, 200)


@salon_bp.post("/rdv/<code>/report")
@login_required
def report_rdv(code: str):
    repo = get_repository()
    appointment = repo.get_appointment(code)
    if appointment is None:
        abort(404, description="Rendez-vous introuvable.")
    day = appointment.date

    try:
        day = date.fromisoformat(request.form.get("date", ""))
        start_min = parse_minutes(request.form.get("start_min"))
    except (ValueError, BookingError):
        return _render_agenda(repo, day, None, 400, "Date ou horaire de report invalide.")

    if not appointment.active:
        return _render_agenda(repo, day, None, 400, "Un rendez-vous annulé ne peut pas être reporté.")

    service = repo.get_service(appointment.service_id)
    if service is None:
        return _render_agenda(repo, day, None, 404, "Prestation introuvable.")

    cand = available_slots(
        day, service, appointment.stylist_id,
        repo.list_openings(), repo.list_blocks(day, day), repo.list_appointments(day, day),
        step_min=step_min(), buffer_min=repo.buffer_min, ignore_code=appointment.code,
    )
    if start_min not in cand:
        return _render_agenda(repo, day, None, 409, "Ce créneau n'est pas disponible pour ce report.")

    try:
        moved = reschedule_appointment(
            appointment, day, start_min,
            existing=repo.list_appointments(day, day),
            buffer_min=repo.buffer_min,
        )
        repo.update_appointment(moved)
    except ConflictError as exc:
        return _render_agenda(repo, day, None, 409, str(exc))
    except BookingError as exc:
        return _render_agenda(repo, day, None, 400, str(exc))

    notifier = get_notifier()
    if notifier is not None:
        notifier.booking_rescheduled(moved)
    return _render_agenda(repo, moved.date, None, 200)


@salon_bp.post("/rdv/<code>/annuler")
@login_required
def cancel_rdv(code: str):
    repo = get_repository()
    appointment = repo.get_appointment(code)
    if appointment is None:
        abort(404, description="Rendez-vous introuvable.")
    updated = cancel_appointment(appointment)
    repo.update_appointment(updated)
    notifier = get_notifier()
    if notifier is not None:
        notifier.booking_cancelled(updated)
    return _render_agenda(repo, updated.date, None, 200)


# ---------------------------------------------------------------------------
# Liste d'attente côté salon
# ---------------------------------------------------------------------------

def _waitlist_page_ctx(repo, statut: str = "", convert_entry=None, page_error: str | None = None, convert_success=None) -> dict:
    _set_waitlist_count(repo)
    all_entries = repo.list_waitlist()
    entries = [e for e in all_entries if not statut or e.status == statut]
    services_map, stylists, stylists_map = _maps(repo)
    active_stylists = _active_stylists(repo)

    conv_date = None
    conv_slots: list[int] = []
    conv_stylist_id = None
    conv_stylists = []
    conv_service = None
    if convert_entry is not None:
        conv_service = repo.get_service(convert_entry.service_id)
        active_ids = {st.id for st in active_stylists}
        if convert_entry.stylist_id in active_ids:
            conv_stylist_id = convert_entry.stylist_id
        elif active_stylists:
            conv_stylist_id = active_stylists[0].id
        conv_stylists = sorted(
            active_stylists, key=lambda st: (st.id != conv_stylist_id, st.id),
        )
        conv_date = convert_entry.date or date.today()
        if conv_stylist_id is not None and conv_service is not None:
            conv_date, conv_slots = next_day_with_slots(
                repo, conv_date, conv_service, conv_stylist_id,
            )

    return {
        "entries": entries,
        "statut": statut,
        "services_map": services_map,
        "stylists_map": stylists_map,
        "stylists": stylists,
        "convert_entry": convert_entry,
        "conv_date": conv_date,
        "conv_slots": conv_slots,
        "conv_stylist_id": conv_stylist_id,
        "conv_stylists": conv_stylists,
        "page_error": page_error,
        "convert_success": convert_success,
    }


def _render_waitlist_salon(repo, status: int = 200, statut: str = "", convert_entry=None, page_error=None, convert_success=None, fragment_table: bool = False):
    ctx = _waitlist_page_ctx(repo, statut, convert_entry, page_error, convert_success)
    if fragment_table and is_htmx():
        return render_template("salon/_waitlist_rows.html", **ctx), status
    return render_template("salon/liste_attente.html", **ctx), status


@salon_bp.get("/liste-attente")
@login_required
def liste_attente():
    repo = get_repository()
    raw_statut = request.args.get("statut", "").strip()
    statut = raw_statut if raw_statut in VALID_WAITLIST_STATUSES else ""
    convert_entry = None
    conv_code = request.args.get("convertir", "").strip()
    if conv_code:
        convert_entry = repo.get_waitlist_entry(conv_code)
    return _render_waitlist_salon(repo, 200, statut, convert_entry)


@salon_bp.post("/liste-attente/<code>/convertir")
@login_required
def convertir_waitlist(code: str):
    repo = get_repository()
    raw_statut = request.args.get("statut", "").strip()
    statut = raw_statut if raw_statut in VALID_WAITLIST_STATUSES else ""

    date_raw = request.form.get("date", "").strip()
    start_raw = request.form.get("start_min", "").strip()
    if not date_raw or not start_raw:
        return _render_waitlist_salon(
            repo, 400, statut, page_error="Veuillez choisir une date et un créneau.",
        )
    try:
        day = date.fromisoformat(date_raw)
        start_min = parse_minutes(start_raw)
    except (ValueError, BookingError):
        return _render_waitlist_salon(
            repo, 400, statut, page_error="Date ou horaire invalide.",
        )

    entry = repo.get_waitlist_entry(code)
    if entry is None or entry.status != "waiting":
        abort(404, description="Inscription introuvable ou déjà traitée.")
    service = repo.get_service(entry.service_id)
    if service is None:
        return _render_waitlist_salon(
            repo, 404, statut, page_error="La prestation associée est introuvable.",
        )

    raw_st = request.form.get("stylist_id", "").strip()
    if raw_st and raw_st != "0":
        try:
            sid = int(raw_st)
        except ValueError:
            return _render_waitlist_salon(repo, 400, statut, page_error="Coiffeur invalide.")
        st = repo.get_stylist(sid)
        if st is None or not st.active:
            abort(404, description="Coiffeur introuvable ou inactif.")
        stylist_id = sid
    else:
        active_stylists = _active_stylists(repo)
        active_ids = {st.id for st in active_stylists}
        if entry.stylist_id in active_ids:
            stylist_id = entry.stylist_id
        elif active_stylists:
            stylist_id = active_stylists[0].id
        else:
            return _render_waitlist_salon(
                repo, 400, statut, page_error="Aucun coiffeur actif pour attribuer ce rendez-vous.",
            )

    appointments = repo.list_appointments(day, day)
    cand = available_slots(
        day, service, stylist_id,
        repo.list_openings(), repo.list_blocks(day, day), appointments,
        step_min=step_min(), buffer_min=repo.buffer_min,
    )
    if start_min not in cand:
        return _render_waitlist_salon(
            repo, 409, statut,
            convert_entry=entry if not is_htmx() else None,
            page_error="Ce créneau n'est pas disponible pour cette conversion.",
        )

    try:
        appointment = create_appointment(
            service=service,
            stylist_id=stylist_id,
            day=day,
            start_min=start_min,
            client_name=entry.client_name,
            client_phone=entry.client_phone,
            client_email=entry.client_email,
            existing=appointments,
            buffer_min=repo.buffer_min,
        )
        repo.add_appointment(appointment)
    except ConflictError as exc:
        return _render_waitlist_salon(repo, 409, statut, page_error=str(exc))
    except BookingError as exc:
        return _render_waitlist_salon(repo, 400, statut, page_error=str(exc))

    repo.update_waitlist_entry(replace(entry, status="converted"))
    notifier = get_notifier()
    if notifier is not None:
        notifier.booking_confirmed(appointment)
    stylist = repo.get_stylist(appointment.stylist_id)

    if is_htmx():
        return render_template(
            "salon/_convert_success.html", appointment=appointment, stylist=stylist,
        ), 201
    return _render_waitlist_salon(repo, 201, statut, convert_success=appointment)


@salon_bp.post("/liste-attente/<code>/annuler")
@login_required
def annuler_waitlist(code: str):
    repo = get_repository()
    entry = repo.get_waitlist_entry(code)
    if entry is None:
        abort(404, description="Inscription introuvable.")
    if entry.status != "waiting":
        return _render_waitlist_salon(
            repo, 400, page_error="Cette inscription ne peut plus être annulée.",
        )
    repo.update_waitlist_entry(replace(entry, status="cancelled"))
    return _render_waitlist_salon(repo, 200, fragment_table=True)


# ---------------------------------------------------------------------------
# Clients, statistiques, paramètres
# ---------------------------------------------------------------------------

@salon_bp.get("/clients")
@login_required
def clients():
    repo = get_repository()
    _set_waitlist_count(repo)
    phone = (request.args.get("client_phone") or request.args.get("phone") or "").strip()
    rows = repo.list_appointments_for_client(phone) if phone else []
    services_map, stylists, stylists_map = _maps(repo)
    summary = None
    if rows:
        confirmed_rows = [a for a in rows if a.active]
        ref_date_rows = confirmed_rows or rows
        summary = {
            "client_name": rows[0].client_name,
            "phone": rows[0].client_phone,
            "email": next((a.client_email for a in rows if a.client_email), ""),
            "total": len(rows),
            "cancelled": sum(1 for a in rows if not a.active),
            "last_visit": max(a.date for a in ref_date_rows),
        }
    return render_template(
        "salon/clients.html",
        phone=phone,
        rows=rows,
        summary=summary,
        services_map=services_map,
        stylists_map=stylists_map,
    )


@salon_bp.get("/statistiques")
@login_required
def statistiques():
    repo = get_repository()
    _set_waitlist_count(repo)
    periode, start, end = resolve_period(request.args.get("periode"), date.today())

    appointments = repo.list_appointments(start, end)
    confirmed = [a for a in appointments if a.active]
    cancelled = [a for a in appointments if not a.active]
    total = len(appointments)

    cancel_rate = (len(cancelled) / total * 100) if total else 0.0
    active_ids = [st.id for st in _active_stylists(repo)]
    active_set = set(active_ids)
    available_minutes = compute_capacity_minutes(
        start, end, repo.list_openings(), repo.list_blocks(start, end), active_ids
    )
    booked_minutes = sum(a.duration_min for a in confirmed if a.stylist_id in active_set)
    occupancy = (
        min(100.0, booked_minutes * 100.0 / available_minutes)
        if available_minutes
        else 0.0
    )

    services = repo.list_services()
    services_map, stylists, stylists_map = _maps(repo)
    max_service = max((sum(1 for a in confirmed if a.service_id == s.id) for s in services), default=0)
    service_rows = []
    for s in services:
        cnt = sum(1 for a in confirmed if a.service_id == s.id)
        width = (cnt / max_service * 100) if max_service else 0.0
        share = (cnt / len(confirmed) * 100) if confirmed else 0.0
        service_rows.append({
            "name": s.name, "count": cnt,
            "width": f"{width:.1f}",
            "share": f"{share:.1f}".replace(".", ","),
        })

    max_stylist = max((sum(1 for a in confirmed if a.stylist_id == st.id) for st in stylists), default=0)
    stylist_rows = []
    for st in stylists:
        cnt = sum(1 for a in confirmed if a.stylist_id == st.id)
        width = (cnt / max_stylist * 100) if max_stylist else 0.0
        share = (cnt / len(confirmed) * 100) if confirmed else 0.0
        stylist_rows.append({
            "name": st.name, "count": cnt,
            "width": f"{width:.1f}",
            "share": f"{share:.1f}".replace(".", ","),
        })

    weekday_labels = ("Lun", "Mar", "Mer", "Jeu", "Ven", "Sam")
    day_counts = []
    for wd in range(6):
        cnt = sum(1 for a in confirmed if a.date.weekday() == wd)
        day_counts.append({"weekday": wd, "label": weekday_labels[wd], "count": cnt})
    max_day = max((d["count"] for d in day_counts), default=0)
    for d in day_counts:
        d["height"] = f"{(d['count'] / max_day * 100) if max_day else 0.0:.1f}"

    wl_all = repo.list_waitlist()
    stats = {
        "confirmed_count": len(confirmed),
        "cancelled_count": len(cancelled),
        "cancel_rate": f"{cancel_rate:.1f}".replace(".", ","),
        "occupancy": f"{occupancy:.1f}".replace(".", ","),
        "wl_waiting": sum(1 for e in wl_all if e.status == "waiting"),
        "wl_converted": sum(1 for e in wl_all if e.status == "converted"),
        "start": start,
        "end": end,
    }
    return render_template(
        "salon/statistiques.html",
        periode=periode,
        stats=stats,
        service_rows=service_rows,
        stylist_rows=stylist_rows,
        day_counts=day_counts,
    )


def _hours_defaults(repo) -> tuple[str, str]:
    monday = sorted(
        (o.start_min, o.end_min) for o in repo.list_openings() if o.weekday == 0
    )
    morning = f"{format_hhmm(monday[0][0])} – {format_hhmm(monday[0][1])}" if monday else ""
    afternoon = f"{format_hhmm(monday[1][0])} – {format_hhmm(monday[1][1])}" if len(monday) >= 2 else ""
    return morning, afternoon


def _render_parametres(repo, status: int = 200, settings_error: str | None = None, add_panel_open: bool = False):
    _set_waitlist_count(repo)
    morning, afternoon = _hours_defaults(repo)
    saved = request.args.get("saved", "") if status == 200 else ""
    return render_template(
        "salon/parametres.html",
        services=repo.list_services(),
        stylists=repo.list_stylists(),
        morning=morning,
        afternoon=afternoon,
        buffer_min=repo.buffer_min,
        saved=saved,
        settings_error=settings_error,
        add_panel_open=add_panel_open,
    ), status


@salon_bp.get("/parametres")
@login_required
def parametres():
    return _render_parametres(get_repository())


@salon_bp.post("/parametres/prestations")
@login_required
def update_services():
    repo = get_repository()
    ids = request.form.getlist("service_id")
    names = request.form.getlist("name")
    durs = request.form.getlist("duration_min")
    prices = request.form.getlist("price_eur")
    if not ids or len({len(ids), len(names), len(durs), len(prices)}) != 1:
        return _render_parametres(repo, 400, "Données de prestations incomplètes.")

    validated = []
    try:
        for i, raw_id in enumerate(ids):
            sid_text = str(raw_id).strip()
            if not sid_text.isdigit():
                raise BookingError("Identifiant de prestation invalide.")
            sid = int(sid_text)
            if repo.get_service(sid) is None:
                return _render_parametres(repo, 404, "Prestation introuvable.")
            cents = parse_price_eur(prices[i])
            name, dur, cents = validate_service_data(names[i], durs[i], cents)
            validated.append(Service(sid, name, dur, cents))
    except BookingError as exc:
        return _render_parametres(repo, 400, str(exc))

    try:
        for svc in validated:
            repo.update_service(svc)
    except (BookingError, KeyError) as exc:
        return _render_parametres(repo, 400, str(exc))
    return redirect(url_for("salon.parametres", saved="services"))


@salon_bp.post("/parametres/prestations/ajouter")
@login_required
def add_service_route():
    repo = get_repository()
    try:
        cents = parse_price_eur(request.form.get("price_eur", ""))
        name, dur, cents = validate_service_data(
            request.form.get("name", ""), request.form.get("duration_min", ""), cents,
        )
    except BookingError as exc:
        return _render_parametres(repo, 400, str(exc), add_panel_open=True)
    repo.add_service(name, dur, cents)
    return redirect(url_for("salon.parametres", saved="services"))


@salon_bp.post("/parametres/prestations/<int:service_id>/supprimer")
@login_required
def delete_service(service_id: int):
    repo = get_repository()
    if repo.get_service(service_id) is None:
        return _render_parametres(repo, 404, "Prestation introuvable.")
    try:
        repo.delete_service(service_id)
    except ServiceInUseError as exc:
        return _render_parametres(repo, 400, str(exc))
    return redirect(url_for("salon.parametres", saved="services"))


@salon_bp.post("/parametres/coiffeurs")
@login_required
def update_stylists():
    repo = get_repository()
    active_ids: set[int] = set()
    for raw in request.form.getlist("active_stylist_ids"):
        text = str(raw).strip()
        if text.isdigit():
            active_ids.add(int(text))
    for st in repo.list_stylists():
        repo.set_stylist_active(st.id, st.id in active_ids)
    return redirect(url_for("salon.parametres", saved="stylists"))


@salon_bp.post("/parametres/horaires")
@login_required
def update_hours():
    repo = get_repository()
    try:
        windows = [parse_window_range(request.form.get("morning", ""))]
        afternoon_raw = request.form.get("afternoon", "")
        if afternoon_raw.strip():
            windows.append(parse_window_range(afternoon_raw))
        buf_raw = request.form.get("buffer_min", "").strip()
        if not buf_raw or not buf_raw.isdigit() or int(buf_raw) > 24 * 60:
            raise BookingError("La marge entre rendez-vous doit être un entier positif ou nul (max 1440).")
        buffer_min = int(buf_raw)
    except BookingError as exc:
        return _render_parametres(repo, 400, str(exc))

    new_openings = [
        OpeningHour(wd, start, end)
        for wd in range(6)
        for (start, end) in windows
    ]
    repo.replace_openings(new_openings)
    repo.set_setting("buffer_min", str(buffer_min))
    return redirect(url_for("salon.parametres", saved="hours"))
