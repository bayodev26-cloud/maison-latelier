"""Tests TDD des statistiques corrigées (périodes passées, occupation en minutes-coiffeur)."""
from __future__ import annotations

from datetime import date, timedelta

from conftest import csrf_token

from html_utils import parse_html


def _login(app, client, password="secret-test"):
    from salon.adapters.web.auth import hash_password

    app.config["SALON_PASSWORD_HASH"] = hash_password(password)
    token = csrf_token(client)
    resp = client.post("/salon/connexion", data={"password": password, "csrf_token": token})
    assert resp.status_code == 200
    return token


def _repo(app):
    from salon.adapters.sqlite.db import get_db
    from salon.adapters.sqlite.repositories import SQLiteRepository

    return SQLiteRepository(get_db())


def _add_appt(app, *, code, day, start_min, duration_min=60, stylist_id=1, service_id=1, status="confirmed"):
    from salon.domain.entities import Appointment

    with app.app_context():
        _repo(app).add_appointment(
            Appointment(
                code=code,
                service_id=service_id,
                stylist_id=stylist_id,
                date=day,
                start_min=start_min,
                duration_min=duration_min,
                client_name="Test Stats",
                client_phone="0600000000",
                status=status,
            )
        )


def _stats_doc(client, periode=None):
    params = {} if periode is None else {"periode": periode}
    resp = client.get("/salon/statistiques", query_string=params)
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    return body, parse_html(body)


def _text(doc, element_id):
    node = doc.by_id(element_id)
    assert node is not None, f"Élément #{element_id} absent de la page"
    return node.text()


def test_resolve_period_bornes_exactes():
    from salon.domain.stats import resolve_period

    today = date(2027, 1, 15)
    assert resolve_period("7", today) == ("7", date(2027, 1, 9), date(2027, 1, 15))
    assert resolve_period("30", today) == ("30", date(2026, 12, 17), date(2027, 1, 15))
    assert resolve_period("mois", today) == ("mois", date(2027, 1, 1), date(2027, 1, 15))
    assert resolve_period("avenir", today) == ("avenir", date(2027, 1, 15), date(2027, 1, 21))
    assert resolve_period("inconnu", today) == ("30", date(2026, 12, 17), date(2027, 1, 15))
    assert resolve_period(None, today) == ("30", date(2026, 12, 17), date(2027, 1, 15))


def test_available_minutes_for_day_union_blocs_sans_double_compte():
    from salon.domain.entities import Block, OpeningHour
    from salon.domain.stats import available_minutes_for_day

    day = date(2027, 1, 18)  # lundi (weekday=0)
    other_day = day + timedelta(days=1)
    openings = [
        OpeningHour(weekday=0, start_min=540, end_min=780),
        OpeningHour(weekday=1, start_min=540, end_min=720),
    ]
    blocks = [
        Block(id=1, stylist_id=None, date=day, start_min=660, end_min=720, reason="Salon"),
        Block(id=2, stylist_id=1, date=day, start_min=700, end_min=750, reason="Perso"),
        Block(id=3, stylist_id=1, date=other_day, start_min=540, end_min=780, reason="Autre jour"),
    ]
    assert available_minutes_for_day(day, openings, blocks, stylist_id=1) == 150
    assert available_minutes_for_day(day, openings, blocks, stylist_id=2) == 180
    sunday = date(2027, 1, 24)  # dimanche (weekday=6), fermé
    assert available_minutes_for_day(sunday, openings, [], stylist_id=1) == 0


def test_occupation_multi_coiffeurs_blocs_et_coiffeur_inactif(app, client):
    _login(app, client)
    from salon.domain.entities import Block, OpeningHour

    today = date.today()
    open_wd = today.weekday()  # dans 7 jours consécutifs, ce weekday apparaît exactement 1 fois
    with app.app_context():
        repo = _repo(app)
        repo.replace_openings([OpeningHour(weekday=open_wd, start_min=540, end_min=780)])
        repo.set_stylist_active(3, False)
        repo.add_block(Block(id=None, stylist_id=None, date=today, start_min=660, end_min=720, reason="Salon"))
        repo.add_block(Block(id=None, stylist_id=1, date=today, start_min=700, end_min=750, reason="Camille"))

    _add_appt(app, code="STAT000001", day=today, start_min=540, duration_min=120, stylist_id=1)
    _add_appt(app, code="STAT000002", day=today, start_min=540, duration_min=120, stylist_id=2)
    _add_appt(app, code="STAT000003", day=today, start_min=540, duration_min=120, stylist_id=3)

    body, doc = _stats_doc(client, "7")
    assert _text(doc, "stat-occupancy") == "72,7 %"
    assert "blocages" in body


def test_periode_7_et_30_derniers_jours_regardent_le_passe(app, client):
    _login(app, client)
    today = date.today()
    _add_appt(app, code="PAST000001", day=today - timedelta(days=10), start_min=600, stylist_id=1)
    _add_appt(app, code="PAST000002", day=today - timedelta(days=5), start_min=600, stylist_id=1)
    _add_appt(app, code="PAST000003", day=today, start_min=600, stylist_id=1)
    _add_appt(app, code="PAST000004", day=today - timedelta(days=20), start_min=600, stylist_id=1, status="cancelled")
    _add_appt(app, code="FUT0000001", day=today + timedelta(days=3), start_min=600, stylist_id=1)

    body, doc = _stats_doc(client)  # défaut = 30 derniers jours
    assert _text(doc, "stat-confirmed") == "3"
    assert _text(doc, "stat-cancelled") == "1"
    assert _text(doc, "stat-cancel-rate") == "Taux : 25,0 %"
    assert "30 derniers jours" in body

    _, doc7 = _stats_doc(client, "7")
    assert _text(doc7, "stat-confirmed") == "2"
    assert _text(doc7, "stat-cancelled") == "0"
    assert _text(doc7, "stat-cancel-rate") == "Taux : 0,0 %"


def test_periode_mois_s_arrete_a_aujourdhui_et_option_avenir(app, client):
    _login(app, client)
    from calendar import monthrange

    today = date.today()
    last_day = today.replace(day=monthrange(today.year, today.month)[1])
    _add_appt(app, code="MON0000001", day=today, start_min=600, stylist_id=1)
    if last_day > today:
        _add_appt(app, code="MON0000002", day=last_day, start_min=600, stylist_id=2)
    _add_appt(app, code="AVN0000001", day=today + timedelta(days=3), start_min=600, stylist_id=3)

    _, doc_mois = _stats_doc(client, "mois")
    assert _text(doc_mois, "stat-confirmed") == "1"
    assert doc_mois.find_one("option", value="mois", selected=True) is not None

    body_av, doc_av = _stats_doc(client, "avenir")
    end_av = today + timedelta(days=6)
    days_in_window = {today, today + timedelta(days=3)}
    if last_day > today:
        days_in_window.add(last_day)
    expected_av = sum(1 for d in days_in_window if today <= d <= end_av)
    assert _text(doc_av, "stat-confirmed") == str(expected_av)
    assert doc_av.find_one("option", value="avenir", selected=True) is not None
    assert "prochains" in body_av


def test_liste_attente_total_actuel_explicite_et_titre_graphique(app, client):
    _login(app, client)
    from salon.domain.entities import WaitlistEntry

    with app.app_context():
        repo = _repo(app)
        for code, status in (
            ("WL00000001", "waiting"),
            ("WL00000002", "waiting"),
            ("WL00000003", "converted"),
            ("WL00000004", "cancelled"),
        ):
            repo.add_waitlist_entry(
                WaitlistEntry(
                    code=code,
                    client_name="Client WL",
                    client_phone="0611111111",
                    service_id=1,
                    status=status,
                    created_at="2026-11-01T10:00:00",
                )
            )

    body, doc = _stats_doc(client, "7")
    assert _text(doc, "stat-wl-waiting") == "2"
    assert _text(doc, "stat-wl-converted") == "Converties : 1"
    assert "toutes périodes" in body.lower()
    assert "par jour de la semaine" in body.lower()


def test_barres_graphique_zero_sans_min_height_et_repartition_existante(app, client):
    _login(app, client)
    today = date.today()
    monday = today - timedelta(days=today.weekday())  # lundi de la fenêtre 7 jours
    assert today - timedelta(days=6) <= monday <= today
    _add_appt(app, code="DAY0000001", day=monday, start_min=600, duration_min=30, stylist_id=1)
    _add_appt(app, code="DAY0000002", day=monday, start_min=600, duration_min=30, stylist_id=2)

    _, doc = _stats_doc(client, "7")
    bar_mon = doc.find_one("div", data_weekday="0")
    assert bar_mon is not None
    assert "height: 100.0%" in bar_mon.attrs["style"]
    assert "min-height" in bar_mon.attrs["style"]
    assert _text(doc, "day-count-0") == "2"

    bar_tue = doc.find_one("div", data_weekday="1")
    assert bar_tue is not None
    assert "min-height" not in bar_tue.attrs["style"]
    assert "height: 0.0%" in bar_tue.attrs["style"]
    assert _text(doc, "day-count-1") == "0"

    bars = [el for el in doc.root.descendants() if "style" in el.attrs and "width" in el.attrs["style"]]
    assert bars


def test_available_minutes_for_day_blocs_disjoints():
    from salon.domain.entities import Block, OpeningHour
    from salon.domain.stats import available_minutes_for_day

    day = date(2027, 1, 18)  # lundi
    openings = [OpeningHour(weekday=0, start_min=540, end_min=780)]  # 240 min
    blocks = [
        Block(id=1, stylist_id=2, date=day, start_min=600, end_min=630, reason="B1"),
        Block(id=2, stylist_id=2, date=day, start_min=700, end_min=720, reason="B2"),
    ]
    # Deux coupures disjointes (30 + 20 = 50 min) -> 240 - 50 = 190 min
    assert available_minutes_for_day(day, openings, blocks, stylist_id=2) == 190
    # Pour le coiffeur 1 (non concerné par ces blocages individuels) : 240 min
    assert available_minutes_for_day(day, openings, blocks, stylist_id=1) == 240
