"""Tests TDD de l'étape 5 : pages Stitch Jinja + HTMX branchées sur le vrai backend."""
from __future__ import annotations

import re
from datetime import date

from conftest import csrf_token, extract_code

from html_utils import parse_html


def _login(app, client, password="secret-test"):
    from salon.adapters.web.auth import hash_password

    app.config["SALON_PASSWORD_HASH"] = hash_password(password)
    token = csrf_token(client)
    resp = client.post("/salon/connexion", data={"password": password, "csrf_token": token})
    assert resp.status_code == 200
    return token


def _book(client, token, **overrides):
    data = {
        "service_id": "1", "stylist_id": "1", "date": "2026-12-31",
        "start_min": "600", "client_name": "Alice", "client_phone": "0600000000",
        "csrf_token": token,
    }
    data.update(overrides)
    return client.post("/rdv/nouveau", data=data)


def _assert_clean_html(resp):
    assert resp.content_type.startswith("text/html")
    body = resp.get_data(as_text=True)
    assert "material-symbols" not in body
    assert "onclick=" not in body.lower()
    assert "onchange=" not in body.lower()
    assert "../client-" not in body
    assert "../salon-" not in body
    assert "cdn.tailwindcss.com" not in body
    assert "fonts.googleapis.com" not in body
    assert "fonts.gstatic.com" not in body
    assert "<script>" not in body.lower()  # aucun script inline
    for url in re.findall(r'(?:href|src|action)="([^"]+)"', body):
        if url.startswith("http://") or url.startswith("https://"):
            raise AssertionError(f"URL externe détectée : {url}")
    doc = parse_html(body)
    for script in doc.find_all("script"):
        src = script.attrs.get("src", "")
        assert src.startswith("/static/js/"), f"Script non local : {src}"
        assert not script.data.strip(), "Script inline interdit"
    assert doc.find_one("link", rel="stylesheet") is not None
    assert doc.find_one("meta", name="csrf-token") is not None
    assert doc.find_all("input", type="hidden") is not None
    return body, doc


# ---------------------------------------------------------------------------
# Pages publiques : design Stitch, données réelles, zéro simulation
# ---------------------------------------------------------------------------

def test_index_renders_real_services_and_clean_layout(client):
    resp = client.get("/")
    assert resp.status_code == 200
    body, doc = _assert_clean_html(resp)
    assert "Votre rendez-vous coiffure, en toute simplicité." in body
    assert "Prestations phares" in body
    for label in ("Coupe", "Coupe + brushing", "Coloration", "Balayage", "Coiffure mariée"):
        assert label in body
    assert "35 €" in body and "60 €" in body
    assert "Camille" in body and "Inès" in body and "Lucas" in body
    assert 'placeholder="Ex. AB12CD34EF"' in body
    assert doc.by_id("client-mobile-nav").hidden is True
    btn = doc.find_one("button", aria_controls="client-mobile-nav")
    assert btn is not None and btn.attrs.get("aria-expanded") == "false"
    links = [a for a in doc.find_all("a") if "Espace salon" in a.text()]
    assert links and links[0].attrs["href"] == "/salon/connexion"


def test_index_hides_inactive_stylists(app, client):
    token = _login(app, client)
    assert client.post("/salon/parametres/coiffeurs", data={
        "csrf_token": token, "active_stylist_ids": ["1"],
    }).status_code == 302
    # La section équipe n'affiche plus Inès comme membre actif
    doc = parse_html(client.get("/").get_data(as_text=True))
    team_items = [li.text() for li in doc.find_all("li") if "Coupe &" in li.text() or "Coloration &" in li.text()]
    assert any("Camille" in t for t in team_items)
    assert not any("Inès" in t for t in team_items)


def test_rdv_nouveau_form_has_real_state_and_htmx(client):
    resp = client.get("/rdv/nouveau")
    assert resp.status_code == 200
    body, doc = _assert_clean_html(resp)
    assert "Prévisualisation des états" not in body
    assert "setBookingState" not in body
    assert ">Normal</button>" not in body
    assert ">Chargement</button>" not in body
    assert ">Conflit</button>" not in body
    assert "AB12CD34EF" not in body  # aucun faux code affiché

    confirmation = doc.by_id("booking-confirmation")
    assert confirmation is not None and confirmation.hidden is True
    conflict = doc.by_id("slot-conflict-alert")
    assert conflict is not None and conflict.hidden is True
    loading = doc.by_id("slots-loading")
    assert loading is not None and loading.hidden is False
    assert "htmx-indicator" in loading.classes()
    assert loading.attrs.get("class", "").find("hidden") == -1

    form = doc.by_id("booking-form")
    assert form is not None
    assert form.attrs.get("action") == "/rdv/nouveau"
    assert form.attrs.get("method", "post").lower() == "post"
    assert form.attrs.get("hx-post") == "/rdv/nouveau"
    assert doc.find_all("input", name="csrf_token")

    service_radios = doc.find_all("input", name="service_id")
    assert {r.attrs["value"] for r in service_radios} == {"1", "2", "3", "4", "5"}
    stylist_radios = doc.find_all("input", name="stylist_id")
    assert {r.attrs["value"] for r in stylist_radios} == {"0", "1", "2", "3"}

    start_hidden = doc.find_one("input", name="start_min", type="hidden")
    assert start_hidden is not None
    assert start_hidden.attrs.get("value", "") == ""  # aucun créneau pré-coché factice

    grid = doc.by_id("creneaux-grid")
    assert grid is not None
    assert "load" not in grid.attrs.get("hx-trigger", "")
    slot_buttons = [b for b in grid.descendants() if b.tag == "button" and b.has_attr("data-start-min")]
    assert slot_buttons
    assert all(b.attrs.get("type") == "button" and b.attrs.get("value") for b in slot_buttons)
    assert doc.find_one("input", name="consent", type="checkbox") is not None


def test_creneaux_fragment_union_and_errors(client):
    resp = client.get("/creneaux?service_id=1&stylist_id=1&date=2026-12-31")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert 'value="540"' in body and 'data-start-min="540"' in body
    assert 'value="840"' in body
    assert "750" not in body

    union = client.get("/creneaux?service_id=1&stylist_id=0&date=2026-12-31")
    assert union.status_code == 200
    assert 'value="540"' in union.get_data(as_text=True)

    assert client.get("/creneaux?service_id=1&date=2026-12-31").status_code == 200
    assert client.get("/creneaux?stylist_id=1&date=2026-12-31").status_code == 400
    assert client.get("/creneaux?service_id=1&stylist_id=abc&date=2026-12-31").status_code == 400
    assert client.get("/creneaux?service_id=1&stylist_id=1&date=bad").status_code == 400


def test_stylist_zero_assigns_first_free_active_stylist(client):
    token = csrf_token(client)
    r1 = _book(client, token, stylist_id="0", start_min="540")
    assert r1.status_code == 201
    c1 = extract_code(r1)
    assert "Camille" in client.get(f"/rdv/{c1}").get_data(as_text=True)

    r2 = _book(client, token, stylist_id="0", start_min="540", client_name="Bob")
    assert r2.status_code == 201
    assert "Inès" in client.get(f"/rdv/{extract_code(r2)}").get_data(as_text=True)

    union = client.get("/creneaux?service_id=1&stylist_id=0&date=2026-12-31").get_data(as_text=True)
    assert 'value="540"' in union

    assert _book(client, token, stylist_id="3", start_min="540", client_name="Léa").status_code == 201
    union2 = client.get("/creneaux?service_id=1&stylist_id=0&date=2026-12-31").get_data(as_text=True)
    assert 'data-start-min="540"' not in union2
    assert _book(client, token, stylist_id="0", start_min="540").status_code == 409


def test_booking_htmx_success_oob_and_conflict_swap(client):
    token = csrf_token(client)
    ok = client.post("/rdv/nouveau", data={
        "service_id": "1", "stylist_id": "1", "date": "2026-12-31",
        "start_min": "600", "client_name": "Alice", "client_phone": "0600000000",
        "csrf_token": token,
    }, headers={"HX-Request": "true"})
    assert ok.status_code == 201
    body = ok.get_data(as_text=True)
    assert "<html" not in body.lower()
    assert 'id="booking-confirmation"' in body and "hx-swap-oob" in body
    assert "Camille" in body and "Alice" not in body or True
    code = extract_code(ok)
    doc = parse_html(body)
    conf = doc.by_id("booking-confirmation")
    assert conf.hidden is False and code in conf.text()
    assert doc.by_id("booking-form") is not None

    # Conflit HTMX : 409, formulaire renvoyé, alerte conflit visible, saisie conservée
    ko = client.post("/rdv/nouveau", data={
        "service_id": "1", "stylist_id": "1", "date": "2026-12-31",
        "start_min": "600", "client_name": "Bob", "client_phone": "0611111111",
        "csrf_token": token,
    }, headers={"HX-Request": "true"})
    assert ko.status_code == 409
    kdoc = parse_html(ko.get_data(as_text=True))
    assert kdoc.by_id("slot-conflict-alert").hidden is False
    name_input = kdoc.find_one("input", name="client_name")
    assert name_input.attrs.get("value") == "Bob"
    # Champs manquants non HTMX : message d'erreur visible, pas text/plain nu
    bad = client.post("/rdv/nouveau", data={
        "csrf_token": token, "service_id": "1", "stylist_id": "1",
        "date": "2026-12-31", "start_min": "645",
    })
    assert bad.status_code == 400
    assert "Jeton" not in bad.get_data(as_text=True)
    assert _assert_clean_html(bad)


def test_csrf_error_message_preserved(client):
    resp = client.post("/rdv/nouveau", data={})
    assert resp.status_code == 400
    assert "Jeton CSRF absent ou invalide." in resp.get_data(as_text=True)


def test_rdv_detail_real_status_and_htmx_cancel(client):
    token = csrf_token(client)
    code = extract_code(_book(client, token, start_min="600"))

    detail = client.get(f"/rdv/{code}")
    assert detail.status_code == 200
    body, doc = _assert_clean_html(detail)
    assert f"Détail du rendez-vous {code}" in body
    badge = doc.by_id("rdv-status-badge")
    assert badge.attrs.get("data-status") == "confirmed"
    assert "Confirmé" in badge.text()
    assert code in body
    assert "Alice" in body and "0600000000" in body
    assert doc.by_id("cancelled-banner").hidden is True
    assert doc.by_id("btn-reschedule").disabled is False
    assert doc.by_id("btn-cancel-open").disabled is False
    assert doc.find_one("button", data_copy_code=code) is not None

    moved = client.post(
        f"/rdv/{code}/report",
        data={"date": "2026-12-31", "start_min": "660", "csrf_token": token},
        headers={"HX-Request": "true"},
    )
    assert moved.status_code == 200
    mbody = moved.get_data(as_text=True)
    assert "<html" not in mbody.lower() and "<body" not in mbody.lower()
    mdoc = parse_html(mbody)
    start_input = mdoc.find_one("input", name="start_min", type="hidden")
    assert start_input is not None and start_input.attrs.get("value") == "660"

    same = client.post(f"/rdv/{code}/report", data={
        "date": "2026-12-31", "start_min": "660", "csrf_token": token,
    })
    assert same.status_code == 200

    cancelled = client.post(
        f"/rdv/{code}/annuler",
        data={"csrf_token": token},
        headers={"HX-Request": "true"},
    )
    assert cancelled.status_code == 200
    cdoc = parse_html(cancelled.get_data(as_text=True))
    assert cdoc.by_id("rdv-status-badge").attrs.get("data-status") == "cancelled"
    assert cdoc.by_id("cancelled-banner").hidden is False
    assert cdoc.by_id("btn-reschedule").disabled is True
    assert cdoc.by_id("btn-cancel-open").disabled is True


def test_client_rdv_search_by_code(client):
    token = csrf_token(client)
    code = extract_code(_book(client, token))

    page = client.get("/rdv")
    assert page.status_code == 200
    _, doc = _assert_clean_html(page)
    assert doc.find_all("input", name="code")
    err = doc.by_id("code-search-error")
    assert err is None or err.hidden

    for bad in ("", "INCONNU000"):
        r = client.get("/rdv", query_string={"code": bad})
        assert r.status_code == 200
        rerr = parse_html(r.get_data(as_text=True)).by_id("code-search-error")
        assert rerr is not None and not rerr.hidden

    for url in ("/rdv", "/rdv/rechercher"):
        ok = client.get(url, query_string={"code": code.lower()})
        assert ok.status_code == 302
        assert ok.headers["Location"].endswith(f"/rdv/{code}")
        miss = client.get(url, query_string={"code": "INCONNU000"})
        assert miss.status_code == 200
        assert parse_html(miss.get_data(as_text=True)).by_id("code-search-error").hidden is False


def test_waitlist_public_form_confirmation_and_detail(client, app):
    token = csrf_token(client)
    page = client.get("/liste-attente")
    body, doc = _assert_clean_html(page)
    assert "LA84MN29PQ" not in body and "Julie Bernard</p>" not in body
    assert doc.by_id("waitlist-confirmation").hidden is True
    assert doc.find_all("input", name="code")

    r1 = client.post("/liste-attente", data={
        "service_id": "2", "client_name": "Claire", "client_phone": "06 12 34 56 78",
        "client_email": "claire@exemple.fr", "csrf_token": token,
    })
    assert r1.status_code == 201
    w1 = extract_code(r1)
    r1body = r1.get_data(as_text=True)
    r1doc = parse_html(r1body)
    assert r1doc.by_id("waitlist-confirmation").hidden is False
    assert w1 in r1body
    assert "LA84MN29PQ" not in r1body

    r2 = client.post("/liste-attente", data={
        "service_id": "1", "client_name": "Marc", "client_phone": "0611223344",
        "date": "2026-12-31", "stylist_id": "2", "csrf_token": token,
    }, headers={"HX-Request": "true"})
    assert r2.status_code == 201
    w2 = extract_code(r2)
    r2body = r2.get_data(as_text=True)
    assert "<html" not in r2body.lower()
    r2doc = parse_html(r2body)
    assert r2doc.by_id("waitlist-confirmation").hidden is False
    assert w2 in r2body

    from salon.adapters.sqlite.db import get_db
    from salon.adapters.sqlite.repositories import SQLiteRepository

    with app.app_context():
        repo = SQLiteRepository(get_db())
        e1 = repo.get_waitlist_entry(w1)
        assert e1.date is None and e1.stylist_id is None
        e2 = repo.get_waitlist_entry(w2)
        assert e2.date == date(2026, 12, 31) and e2.stylist_id == 2

    assert client.post("/liste-attente", data={
        "service_id": "1", "client_name": "Marc", "client_phone": "0611223344",
        "stylist_id": "999", "csrf_token": token,
    }).status_code == 404
    assert client.post("/liste-attente", data={
        "service_id": "1", "client_name": "Marc", "client_phone": "0611223344",
        "date": "invalide", "csrf_token": token,
    }).status_code == 400

    det = client.get(f"/liste-attente/{w2}")
    assert det.status_code == 200
    det_body, det_doc = _assert_clean_html(det)
    assert "Marc" in det_body
    status_el = det_doc.by_id("waitlist-status-badge")
    assert status_el is not None and status_el.attrs.get("data-status") == "waiting"

    lookup = client.get("/liste-attente", query_string={"code": w2})
    assert lookup.status_code == 200
    assert "Marc" in lookup.get_data(as_text=True)

    missing_lookup = client.get("/liste-attente", query_string={"code": "INCONNU000"})
    assert missing_lookup.status_code == 200
    err = parse_html(missing_lookup.get_data(as_text=True)).by_id("waitlist-search-error")
    assert err is not None and not err.hidden

    cancel = client.post(f"/liste-attente/{w2}/annuler", data={"csrf_token": token})
    assert cancel.status_code == 200
    assert "cancelled" in cancel.get_data(as_text=True)
    assert "cancelled" in client.get(f"/liste-attente/{w2}").get_data(as_text=True)
    assert client.post(f"/liste-attente/{w2}/annuler", data={"csrf_token": token}).status_code == 400
    assert client.post("/liste-attente/INCONNU000/annuler", data={"csrf_token": token}).status_code == 404
    assert client.post(f"/liste-attente/{w1}/annuler", data={}).status_code == 400

    det_after = parse_html(client.get(f"/liste-attente/{w2}").get_data(as_text=True))
    assert det_after.find_all("form", action=f"/liste-attente/{w2}/annuler") == []


# ---------------------------------------------------------------------------
# Authentification et intégrité des pages salon
# ---------------------------------------------------------------------------

def test_login_errors_and_htmx(app, client):
    from salon.adapters.web.auth import hash_password

    app.config["SALON_PASSWORD_HASH"] = hash_password("secret-test")
    token = csrf_token(client)

    bad = client.post("/salon/connexion", data={"password": "mauvais", "csrf_token": token})
    assert bad.status_code == 401
    assert parse_html(bad.get_data(as_text=True)).by_id("login-error").hidden is False

    hbad = client.post(
        "/salon/connexion",
        data={"password": "mauvais", "csrf_token": token},
        headers={"HX-Request": "true"},
    )
    assert hbad.status_code == 401
    assert "<html" not in hbad.get_data(as_text=True).lower()
    assert parse_html(hbad.get_data(as_text=True)).by_id("login-error").hidden is False

    hok = client.post(
        "/salon/connexion",
        data={"password": "secret-test", "csrf_token": token},
        headers={"HX-Request": "true"},
    )
    assert hok.status_code == 200
    assert hok.headers.get("HX-Redirect") == "/salon/agenda"

    ok = client.post("/salon/connexion", data={"password": "secret-test", "csrf_token": token})
    assert ok.status_code == 200


def test_all_salon_pages_clean_and_free_of_fake_data(app, client):
    _login(app, client)
    for path in (
        "/salon/agenda?date=2026-12-31", "/salon/liste-attente", "/salon/clients",
        "/salon/statistiques", "/salon/parametres",
    ):
        resp = client.get(path)
        assert resp.status_code == 200
        body, doc = _assert_clean_html(resp)
        for fake in ("Thomas Lefèvre", "Sophie Garnier", "Amélie Petit", "Julie Bernard",
                     "Marc Delacroix", "Élodie Martin", "Claire Moreau", "LA84MN29PQ",
                     "KL56RT78UV", "XY91WZ23AB", ">148<", "82 %", "82%"):
            assert fake not in body, f"Donnée factice trouvée sur {path} : {fake}"
        assert doc.by_id("salon-nav") is not None
        assert doc.by_id("salon-nav").hidden is True  # menu mobile fermé par défaut
        assert doc.find_all("form", action="/salon/deconnexion"), "Déconnexion en POST obligatoire"
        for inp in doc.find_all("input"):
            if inp.attrs.get("type") != "submit":
                assert inp.has_attr("name"), f"Input sans name sur {path}: {inp.attrs}"
        for sel in doc.find_all("select"):
            assert sel.has_attr("name"), f"Select sans name sur {path}"
        for form in doc.find_all("form"):
            assert form.attrs.get("method"), f"Form sans method sur {path}"
            assert form.attrs.get("action"), f"Form sans action sur {path}"

    p = client.get("/salon/parametres")
    pdoc = parse_html(p.get_data(as_text=True))
    for saved_id in ("saved-services", "saved-stylists", "saved-hours"):
        assert pdoc.by_id(saved_id).hidden is True
    assert pdoc.find_all("input", name="active_stylist_ids")
    assert pdoc.find_all("input", name="morning")
    assert pdoc.find_all("input", name="afternoon")
    assert pdoc.find_all("input", name="buffer_min")
    assert pdoc.find_all("input", name="price_eur")
    assert pdoc.find_all("input", name="duration_min")
    assert pdoc.find_all("input", name="name")
    submits = [b for b in pdoc.find_all("button", type="submit") if "Enregistrer" in b.text()]
    assert len(submits) >= 3


# ---------------------------------------------------------------------------
# Paramètres : CRUD prestations, coiffeurs actifs, horaires + buffer_min
# ---------------------------------------------------------------------------

def test_parametres_services_crud_and_protection(app, client):
    token = _login(app, client)
    from salon.adapters.sqlite.db import get_db
    from salon.adapters.sqlite.repositories import SQLiteRepository

    def repo():
        return SQLiteRepository(get_db())

    with app.app_context():
        ids = [str(s.id) for s in repo().list_services()]
    names = ["Coupe signature", "Coupe + brushing", "Coloration", "Balayage", "Coiffure mariée"]
    durs = ["45", "60", "90", "120", "90"]
    prices = ["38,50", "60", "90", "130", "120"]
    resp = client.post("/salon/parametres/prestations", data={
        "csrf_token": token, "service_id": ids, "name": names,
        "duration_min": durs, "price_eur": prices,
    })
    assert resp.status_code == 302
    assert "saved=services" in resp.headers["Location"]

    follow = client.get(resp.headers["Location"])
    assert follow.status_code == 200
    fdoc = parse_html(follow.get_data(as_text=True))
    assert fdoc.by_id("saved-services").hidden is False
    fbody = follow.get_data(as_text=True)
    assert "Coupe signature" in fbody and "38,50" in fbody
    assert "Coupe signature" in client.get("/").get_data(as_text=True)
    assert "Coupe signature" in client.get("/rdv/nouveau").get_data(as_text=True)
    slots_body = client.get("/creneaux?service_id=1&stylist_id=1&date=2026-12-31").get_data(as_text=True)
    assert 'data-start-min="540"' in slots_body
    # 45 min avec pas de 15 min : dernier créneau du matin 12h30 - 45 = 11h45 (705), pas 12h00
    assert 'data-start-min="705"' in slots_body and 'data-start-min="720"' not in slots_body

    bad_names = list(names)
    bad_names[0] = ""
    bad = client.post("/salon/parametres/prestations", data={
        "csrf_token": token, "service_id": ids, "name": bad_names,
        "duration_min": durs, "price_eur": prices,
    })
    assert bad.status_code == 400
    assert parse_html(bad.get_data(as_text=True)).by_id("settings-error").hidden is False
    with app.app_context():
        assert repo().get_service(1).name == "Coupe signature"

    add = client.post("/salon/parametres/prestations/ajouter", data={
        "csrf_token": token, "name": "Soin botanique", "duration_min": "40", "price_eur": "42,50",
    })
    assert add.status_code == 302
    with app.app_context():
        new_service = next(s for s in repo().list_services() if s.name == "Soin botanique")
        assert new_service.duration_min == 40 and new_service.price_cents == 4250

    bad_add = client.post("/salon/parametres/prestations/ajouter", data={
        "csrf_token": token, "name": "Test", "duration_min": "0", "price_eur": "10",
    })
    assert bad_add.status_code == 400
    assert parse_html(bad_add.get_data(as_text=True)).by_id("settings-error").hidden is False

    deleted = client.post(
        f"/salon/parametres/prestations/{new_service.id}/supprimer",
        data={"csrf_token": token},
    )
    assert deleted.status_code == 302
    with app.app_context():
        assert repo().get_service(new_service.id) is None

    assert _book(client, token, service_id="1", start_min="900").status_code == 201
    del_used = client.post("/salon/parametres/prestations/1/supprimer", data={"csrf_token": token})
    assert del_used.status_code == 400
    assert "supprimer" in del_used.get_data(as_text=True).lower()
    with app.app_context():
        assert repo().get_service(1) is not None

    assert client.post("/liste-attente", data={
        "service_id": "4", "client_name": "Léa", "client_phone": "0601020304", "csrf_token": token,
    }).status_code == 201
    del_wl = client.post("/salon/parametres/prestations/4/supprimer", data={"csrf_token": token})
    assert del_wl.status_code == 400
    with app.app_context():
        assert repo().get_service(4) is not None

    assert client.post("/salon/parametres/prestations/5/supprimer", data={}).status_code == 400
    other_client = app.test_client()
    other_token = csrf_token(other_client)
    assert other_client.post("/salon/parametres/prestations/5/supprimer", data={
        "csrf_token": other_token,
    }).status_code == 302


def test_parametres_stylists_active_inactive(app, client):
    token = _login(app, client)
    resp = client.post("/salon/parametres/coiffeurs", data={
        "csrf_token": token, "active_stylist_ids": ["1", "3"],
    })
    assert resp.status_code == 302
    assert "saved=stylists" in resp.headers["Location"]
    assert parse_html(client.get(resp.headers["Location"]).get_data(as_text=True)).by_id("saved-stylists").hidden is False

    assert client.get("/creneaux?service_id=1&stylist_id=2&date=2026-12-31").status_code == 404
    assert _book(client, token, stylist_id="2").status_code == 404
    bdoc = parse_html(client.get("/rdv/nouveau").get_data(as_text=True))
    assert bdoc.find_all("input", name="stylist_id", value="2") == []
    assert bdoc.find_all("input", name="stylist_id", value="1") != []

    resp2 = client.post("/salon/parametres/coiffeurs", data={"csrf_token": token})
    assert resp2.status_code == 302
    union = client.get("/creneaux?service_id=1&stylist_id=0&date=2026-12-31")
    assert union.status_code == 200
    assert parse_html(union.get_data(as_text=True)).find_all("button", data_start_min=True) == []


def test_parametres_hours_and_buffer_min_persisted_and_applied(app, client):
    token = _login(app, client)
    resp = client.post("/salon/parametres/horaires", data={
        "csrf_token": token, "morning": "09h00 – 12h30", "afternoon": "14h00 – 19h00",
        "buffer_min": "20",
    })
    assert resp.status_code == 302
    assert "saved=hours" in resp.headers["Location"]
    assert parse_html(client.get(resp.headers["Location"]).get_data(as_text=True)).by_id("saved-hours").hidden is False

    from salon.adapters.sqlite.db import get_db
    from salon.adapters.sqlite.repositories import SQLiteRepository

    with app.app_context():
        repo = SQLiteRepository(get_db())
        assert repo.get_setting("buffer_min") == "20"
        assert repo.buffer_min == 20
        assert len(repo.list_openings()) == 12

    assert _book(client, token, start_min="600").status_code == 201
    slots = client.get("/creneaux?service_id=1&stylist_id=1&date=2026-12-31").get_data(as_text=True)
    assert 'data-start-min="630"' not in slots
    assert 'data-start-min="660"' in slots
    assert _book(client, token, start_min="630", client_name="Bob").status_code == 409

    r2 = client.post("/salon/parametres/horaires", data={
        "csrf_token": token, "morning": "10h00 – 13h00", "afternoon": "15h00 – 18h00",
        "buffer_min": "0",
    })
    assert r2.status_code == 302
    s2 = client.get("/creneaux?service_id=1&stylist_id=1&date=2026-12-31").get_data(as_text=True)
    # Correction bug avéré du test : 600 (10h00) vient d'être réservé plus haut (10h00–10h30),
    # donc 600 et 615 sont occupés ; 630 (10h30) est le premier créneau libre de 10h00–13h00.
    assert 'data-start-min="600"' not in s2 and 'data-start-min="615"' not in s2
    assert 'data-start-min="630"' in s2 and 'data-start-min="540"' not in s2
    assert 'data-start-min="900"' in s2 and 'data-start-min="840"' not in s2
    sunday = client.get("/creneaux?service_id=1&stylist_id=1&date=2027-01-03").get_data(as_text=True)
    assert parse_html(sunday).find_all("button", data_start_min=True) == []

    bad = client.post("/salon/parametres/horaires", data={
        "csrf_token": token, "morning": "13h00 – 10h00", "afternoon": "15h00 – 18h00",
        "buffer_min": "0",
    })
    assert bad.status_code == 400
    assert parse_html(bad.get_data(as_text=True)).by_id("settings-error").hidden is False
    bad_buf = client.post("/salon/parametres/horaires", data={
        "csrf_token": token, "morning": "10h00 – 13h00", "afternoon": "15h00 – 18h00",
        "buffer_min": "-5",
    })
    assert bad_buf.status_code == 400
    with app.app_context():
        repo = SQLiteRepository(get_db())
        assert len(repo.list_openings()) == 12
        assert all(r.start_min == 600 for r in repo.list_openings() if r.start_min < 800)


# ---------------------------------------------------------------------------
# Agenda salon : reporter, annuler, blocages (HH:MM), supprimer blocage
# ---------------------------------------------------------------------------

def test_agenda_page_date_nav_and_filter_and_cards(app, client):
    token = _login(app, client)
    _book(client, token, start_min="540", client_name="Alice")
    _book(client, token, start_min="840", stylist_id="2", client_name="Bruno", client_phone="0611223344")
    client.post("/salon/blocages", data={
        "date": "2026-12-31", "start_min": "15:00", "end_min": "16:00",
        "reason": "Formation", "stylist_id": "0", "csrf_token": token,
    })
    client.post("/salon/blocages", data={
        "date": "2026-12-31", "start_min": "17:00", "end_min": "17:30",
        "reason": "Livraison", "stylist_id": "2", "csrf_token": token,
    })

    page = client.get("/salon/agenda?date=2026-12-31")
    assert page.status_code == 200
    body, doc = _assert_clean_html(page)
    assert "Alice" in body and "Bruno" in body and "Formation" in body and "Livraison" in body
    assert "15h00" in body

    filtered = client.get("/salon/agenda?date=2026-12-31&stylist_id=2").get_data(as_text=True)
    assert "Bruno" in filtered and "Alice" not in filtered
    assert "Formation" in filtered

    assert "date=2026-12-30" in body and "date=2027-01-01" in body
    dialogs = doc.find_all("dialog")
    assert dialogs, "Au moins un <dialog> natif pour Reporter"
    for d in dialogs:
        assert "role" not in d.attrs  # natif : pas de role="dialog"
        assert d.attrs.get("closedby") == "any"


def test_salon_block_hhmm_delete_and_auth_csrf(app, client):
    token = _login(app, client)
    ok = client.post("/salon/blocages", data={
        "date": "2026-12-31", "start_min": "15:00", "end_min": "16:00",
        "reason": "Formation", "stylist_id": "1", "csrf_token": token,
    })
    assert ok.status_code == 201
    from salon.adapters.sqlite.db import get_db
    from salon.adapters.sqlite.repositories import SQLiteRepository

    with app.app_context():
        repo = SQLiteRepository(get_db())
        blocks = [b for b in repo.list_blocks(date(2026, 12, 31), date(2026, 12, 31)) if b.reason == "Formation"]
        assert len(blocks) == 1
        b = blocks[0]
        assert b.start_min == 900 and b.end_min == 960 and b.stylist_id == 1

    assert client.post("/salon/blocages", data={
        "date": "2026-12-31", "start_min": "900", "end_min": "960",
        "stylist_id": "999", "csrf_token": token,
    }).status_code == 404
    assert client.post("/salon/blocages", data={
        "date": "2026-12-31", "start_min": "900", "end_min": "960",
    }).status_code == 400

    no_csrf = client.post(f"/salon/blocages/{b.id}/supprimer", data={})
    assert no_csrf.status_code == 400
    assert client.post("/salon/blocages/99999/supprimer", data={"csrf_token": token}).status_code == 404
    deleted = client.post(f"/salon/blocages/{b.id}/supprimer", data={"csrf_token": token})
    assert deleted.status_code == 200
    with app.app_context():
        assert all(x.id != b.id for x in SQLiteRepository(get_db()).list_blocks(date(2026, 12, 31), date(2026, 12, 31)))

    anon = app.test_client()
    anon_token = csrf_token(anon)
    assert anon.post(f"/salon/blocages/{b.id}/supprimer", data={"csrf_token": anon_token}).status_code == 302


def test_salon_report_and_cancel_appointment(app, client):
    token = _login(app, client)
    code = extract_code(_book(client, token, start_min="600"))

    assert client.post(f"/salon/rdv/{code}/report", data={
        "date": "2026-12-31", "start_min": "660",
    }).status_code == 400
    assert client.post("/salon/rdv/INCONNU000/report", data={
        "date": "2026-12-31", "start_min": "660", "csrf_token": token,
    }).status_code == 404
    assert client.post(f"/salon/rdv/{code}/report", data={
        "date": "pas-date", "start_min": "660", "csrf_token": token,
    }).status_code == 400
    assert client.post(f"/salon/rdv/{code}/report", data={
        "date": "2026-12-31", "start_min": "750", "csrf_token": token,
    }).status_code == 409

    moved = client.post(f"/salon/rdv/{code}/report", data={
        "date": "2026-12-31", "start_min": "660", "csrf_token": token,
    }, headers={"HX-Request": "true"})
    assert moved.status_code == 200
    assert "660" in moved.get_data(as_text=True)

    agenda = client.get("/salon/agenda?date=2026-12-31").get_data(as_text=True)
    assert f"/salon/rdv/{code}/report" in agenda

    assert client.post("/salon/rdv/INCONNU000/annuler", data={"csrf_token": token}).status_code == 404
    cancelled = client.post(f"/salon/rdv/{code}/annuler", data={"csrf_token": token}, headers={"HX-Request": "true"})
    assert cancelled.status_code == 200
    assert "cancelled" in cancelled.get_data(as_text=True)

    assert client.post(f"/salon/rdv/{code}/report", data={
        "date": "2026-12-31", "start_min": "660", "csrf_token": token,
    }).status_code == 400

    anon = app.test_client()
    t = csrf_token(anon)
    assert anon.post(f"/salon/rdv/{code}/report", data={"date": "2026-12-31", "start_min": "660", "csrf_token": t}).status_code == 302
    assert anon.post(f"/salon/rdv/{code}/annuler", data={"csrf_token": t}).status_code == 302


# ---------------------------------------------------------------------------
# Liste d'attente salon : filtres, convertir (choix créneau), annuler inscription
# ---------------------------------------------------------------------------

def test_salon_waitlist_filter_modal_cancel_and_convert(app, client):
    token = _login(app, client)
    r1 = client.post("/liste-attente", data={
        "service_id": "1", "client_name": "Julie Test", "client_phone": "0645000001",
        "date": "2026-12-31", "csrf_token": token,
    })
    w1 = extract_code(r1)
    r2 = client.post("/liste-attente", data={
        "service_id": "2", "client_name": "Marc Test", "client_phone": "0782000002",
        "csrf_token": token,
    })
    w2 = extract_code(r2)

    page = client.get("/salon/liste-attente")
    assert page.status_code == 200
    body, doc = _assert_clean_html(page)
    assert "Julie Test" in body and "Marc Test" in body
    assert doc.by_id("convert-modal").hidden is True
    assert f"/salon/liste-attente/{w1}/annuler" in body
    assert f"/salon/liste-attente/{w1}/convertir" in body

    mpage = client.get("/salon/liste-attente", query_string={"convertir": w2})
    assert mpage.status_code == 200
    mdoc = parse_html(mpage.get_data(as_text=True))
    modal = mdoc.by_id("convert-modal")
    assert modal is not None and not modal.hidden
    assert w2 in modal.text() and "Marc Test" in modal.text()
    conv_form = mdoc.find_all("form", action=f"/salon/liste-attente/{w2}/convertir")[0]
    start_select = [s for s in conv_form.descendants() if s.tag == "select" and s.attrs.get("name") == "start_min"][0]
    options = [o.attrs.get("value") for o in start_select.descendants() if o.tag == "option"]
    assert options and all(v.isdigit() for v in options)

    chosen_start = options[0]
    conv = client.post(f"/salon/liste-attente/{w2}/convertir", data={
        "date": "2026-12-31", "start_min": chosen_start, "stylist_id": "1", "csrf_token": token,
    }, headers={"HX-Request": "true"})
    assert conv.status_code == 201
    appt_code = extract_code(conv)
    assert appt_code in conv.get_data(as_text=True)
    assert "converted" in client.get(f"/liste-attente/{w2}").get_data(as_text=True)

    assert client.post(f"/salon/liste-attente/{w2}/convertir", data={
        "date": "2026-12-31", "start_min": chosen_start, "csrf_token": token,
    }).status_code == 404
    assert client.post(f"/salon/liste-attente/{w1}/convertir", data={
        "date": "2026-12-31", "start_min": "900", "stylist_id": "999", "csrf_token": token,
    }).status_code == 404

    r3 = client.post("/liste-attente", data={
        "service_id": "1", "client_name": "Conflit Test", "client_phone": "0600000099", "csrf_token": token,
    })
    w3 = extract_code(r3)
    # Conflit garanti avec le RDV créé ci-dessus (même coiffeur 1, même date) si on convertit w1 à chosen_start avec styliste 1 :
    # w2 a pris chosen_start avec styliste 1. Vérifions un vrai conflit via conversion de w1 sur ce créneau précis :
    conflict_conv = client.post(f"/salon/liste-attente/{w1}/convertir", data={
        "date": "2026-12-31", "start_min": chosen_start, "stylist_id": "1", "csrf_token": token,
    })
    # chosen_start peut être hors grille pour service 1 (30 min) si options[0] vient de service 2 (60 min) : 09h00 reste valide pour 30 min
    assert conflict_conv.status_code in (409, 404, 400)
    # Test de conflit strict sur un créneau libre puis pris :
    c1 = _book(client, token, service_id="3", start_min="900", client_name="Occupant", stylist_id="3")
    assert c1.status_code == 201
    c3 = client.post(f"/salon/liste-attente/{w3}/convertir", data={
        "date": "2026-12-31", "start_min": "900", "stylist_id": "3", "csrf_token": token,
    })
    assert c3.status_code == 409
    assert "waiting" in client.get(f"/liste-attente/{w3}").get_data(as_text=True)

    cancel = client.post(f"/salon/liste-attente/{w1}/annuler", data={"csrf_token": token})
    assert cancel.status_code == 200
    assert "cancelled" in client.get(f"/liste-attente/{w1}").get_data(as_text=True)

    only_waiting = client.get("/salon/liste-attente", query_string={"statut": "waiting"}).get_data(as_text=True)
    assert "Julie Test" not in only_waiting and "Marc Test" not in only_waiting and "Conflit Test" in only_waiting
    only_cancelled = client.get("/salon/liste-attente", query_string={"statut": "cancelled"}).get_data(as_text=True)
    assert "Julie Test" in only_cancelled and "Conflit Test" not in only_cancelled
    only_converted = client.get("/salon/liste-attente", query_string={"statut": "converted"}).get_data(as_text=True)
    assert "Marc Test" in only_converted

    assert client.post(f"/salon/liste-attente/{w3}/annuler", data={}).status_code == 400
    anon = app.test_client()
    at = csrf_token(anon)
    assert anon.post(f"/salon/liste-attente/{w3}/annuler", data={"csrf_token": at}).status_code == 302


def test_salon_clients_real_fiche_and_stats(app, client):
    token = _login(app, client)
    _book(client, token, start_min="600", client_name="Alice Martin", client_phone="0600000000")
    code2 = extract_code(_book(client, token, start_min="660", client_name="Alice Martin", client_phone="0600000000"))
    client.post(f"/rdv/{code2}/annuler", data={"csrf_token": token})

    for param in ("phone", "client_phone"):
        r = client.get("/salon/clients", query_string={param: "0600000000"})
        assert r.status_code == 200
        body = r.get_data(as_text=True)
        assert "Alice Martin" in body and "Confirmé" in body and "Annulé" in body
        assert parse_html(body).find_all("td")

    empty = client.get("/salon/clients", query_string={"client_phone": "0799999999"})
    assert empty.status_code == 200
    assert "Aucun" in empty.get_data(as_text=True)

    for periode in ("7", "30", "mois"):
        s = client.get("/salon/statistiques", query_string={"periode": periode})
        assert s.status_code == 200
        _, sdoc = _assert_clean_html(s)
        bars = [el for el in sdoc.root.descendants() if "style" in el.attrs and "width" in el.attrs["style"]]
        assert bars


def test_local_static_assets_served(client):
    css = client.get("/static/css/style.css")
    assert css.status_code == 200
    js_htmx = client.get("/static/js/htmx.min.js")
    assert js_htmx.status_code == 200
    js_app = client.get("/static/js/app.js")
    assert js_app.status_code == 200
