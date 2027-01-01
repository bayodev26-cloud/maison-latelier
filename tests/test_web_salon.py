"""Tests de l'espace salon : authentification, CSRF et actions backend."""
from __future__ import annotations

from conftest import csrf_token


def test_salon_pages_require_login(client):
    resp = client.get("/salon/agenda")
    assert resp.status_code == 302
    assert "/salon/connexion" in resp.headers["Location"]


def test_login_csrf_and_logout(app, client):
    from salon.adapters.web.auth import hash_password

    app.config["SALON_PASSWORD_HASH"] = hash_password("secret-test")
    token = csrf_token(client)
    bad = client.post("/salon/connexion", data={"password": "mauvais", "csrf_token": token})
    assert bad.status_code == 401

    ok = client.post("/salon/connexion", data={"password": "secret-test", "csrf_token": token})
    assert ok.status_code == 200
    assert client.get("/salon/agenda").status_code == 200

    out = client.post("/salon/deconnexion", data={"csrf_token": token})
    assert out.status_code == 302
    assert client.get("/salon/agenda").status_code == 302


def test_salon_agenda_shows_appointments_and_blocks(app, client):
    from salon.adapters.web.auth import hash_password

    app.config["SALON_PASSWORD_HASH"] = hash_password("secret-test")
    token = csrf_token(client)
    client.post("/salon/connexion", data={"password": "secret-test", "csrf_token": token})

    created = client.post("/rdv/nouveau", data={
        "service_id": "1", "stylist_id": "1", "date": "2026-12-31",
        "start_min": "600", "client_name": "Alice", "client_phone": "0600000000",
        "csrf_token": token,
    })
    assert created.status_code == 201

    agenda = client.get("/salon/agenda?date=2026-12-31")
    assert agenda.status_code == 200
    assert "Alice" in agenda.get_data(as_text=True)

    blocked = client.post("/salon/blocages", data={
        "date": "2026-12-31", "start_min": "780", "end_min": "840",
        "reason": "Formation", "csrf_token": token,
    })
    assert blocked.status_code == 201
    assert "Formation" in client.get("/salon/agenda?date=2026-12-31").get_data(as_text=True)
