"""Tests des cas limites et erreurs (validation, CSRF, notifications)."""
from __future__ import annotations

from conftest import csrf_token, extract_code


def _login(app, client):
    from salon.adapters.web.auth import hash_password

    app.config["SALON_PASSWORD_HASH"] = hash_password("secret-test")
    token = csrf_token(client)
    assert client.post("/salon/connexion", data={"password": "secret-test", "csrf_token": token}).status_code == 200
    return token


def test_tampered_csrf_token_rejected(client):
    token = csrf_token(client)
    bad = token[:-1] + ("0" if token[-1] != "0" else "1")
    resp = client.post(
        "/rdv/nouveau",
        data={
            "service_id": "1", "stylist_id": "1", "date": "2026-12-31",
            "start_min": "600", "client_name": "Alice", "client_phone": "0600000000",
            "csrf_token": bad,
        },
    )
    assert resp.status_code == 400


def test_public_invalid_parameters_and_unknown_codes(client):
    assert client.get("/creneaux?service_id=x&stylist_id=1&date=2026-12-31").status_code == 400
    assert client.get("/creneaux?service_id=999&stylist_id=1&date=2026-12-31").status_code == 404
    assert client.get("/creneaux?service_id=1&stylist_id=999&date=2026-12-31").status_code == 404
    assert client.get("/rdv/INCONNU000").status_code == 404
    assert client.get("/liste-attente/INCONNU000").status_code == 404

    token = csrf_token(client)
    assert client.post("/rdv/nouveau", data={"csrf_token": token}).status_code == 400
    assert client.post("/rdv/nouveau", data={
        "service_id": "999", "stylist_id": "1", "date": "2026-12-31",
        "start_min": "600", "client_name": "Alice", "client_phone": "0600000000",
        "csrf_token": token,
    }).status_code == 404
    assert client.post("/rdv/nouveau", data={
        "service_id": "1", "stylist_id": "1", "date": "2026-12-31",
        "start_min": "750", "client_name": "Alice", "client_phone": "0600000000",
        "csrf_token": token,
    }).status_code == 409
    assert client.post("/rdv/nouveau", data={
        "service_id": "1", "stylist_id": "1", "date": "2026-12-31",
        "start_min": "600", "client_name": "", "client_phone": "0600000000",
        "csrf_token": token,
    }).status_code == 400


def test_reschedule_conflict_and_cancelled_rules(client):
    token = csrf_token(client)
    base = {
        "service_id": "1", "stylist_id": "1", "date": "2026-12-31",
        "start_min": "600", "client_name": "Alice", "client_phone": "0600000000",
        "csrf_token": token,
    }
    code = extract_code(client.post("/rdv/nouveau", data=base))
    assert client.post(f"/rdv/{code}/report", data={"date": "pas-une-date", "start_min": "660", "csrf_token": token}).status_code == 400
    assert client.post(f"/rdv/{code}/report", data={"date": "2026-12-31", "start_min": "750", "csrf_token": token}).status_code == 409
    assert client.post("/rdv/INCONNU000/report", data={"date": "2026-12-31", "start_min": "660", "csrf_token": token}).status_code == 404
    assert client.post("/rdv/INCONNU000/annuler", data={"csrf_token": token}).status_code == 404
    assert client.post(f"/rdv/{code}/annuler", data={"csrf_token": token}).status_code == 200
    assert client.post(f"/rdv/{code}/report", data={"date": "2026-12-31", "start_min": "660", "csrf_token": token}).status_code == 400


def test_salon_pages_and_waitlist_conversion(app, client):
    token = _login(app, client)
    assert client.get("/salon/agenda?date=invalide").status_code == 400
    for page in ("/salon/liste-attente", "/salon/clients?phone=0600000000", "/salon/statistiques", "/salon/parametres"):
        assert client.get(page).status_code == 200
    assert client.post("/salon/blocages", data={
        "date": "2026-12-31", "start_min": "900", "end_min": "800", "csrf_token": token,
    }).status_code == 400
    assert client.post("/salon/blocages", data={"csrf_token": token}).status_code == 400

    code = extract_code(client.post("/liste-attente", data={
        "service_id": "1", "client_name": "Alice", "client_phone": "0600000000",
        "csrf_token": token,
    }))
    assert client.post("/liste-attente", data={"csrf_token": token}).status_code == 400
    assert client.post("/liste-attente", data={
        "service_id": "999", "client_name": "Alice", "client_phone": "0600000000",
        "csrf_token": token,
    }).status_code == 404
    assert client.post("/liste-attente", data={
        "service_id": "1", "client_name": "Alice", "client_phone": "x", "csrf_token": token,
    }).status_code == 400
    assert "Alice" in client.get("/salon/liste-attente").get_data(as_text=True)

    assert client.post(f"/salon/liste-attente/{code}/convertir", data={"csrf_token": token}).status_code == 400
    assert client.post("/salon/liste-attente/INCONNU000/convertir", data={
        "date": "2026-12-31", "start_min": "600", "csrf_token": token,
    }).status_code == 404
    converted = client.post(f"/salon/liste-attente/{code}/convertir", data={
        "date": "2026-12-31", "start_min": "600", "csrf_token": token,
    })
    assert converted.status_code == 201
    assert "converted" in client.get(f"/liste-attente/{code}").get_data(as_text=True)
    assert "Alice" in client.get("/salon/clients?phone=0600000000").get_data(as_text=True)


def test_crypto_helpers_and_null_notifier():
    from salon.adapters.notifier.none import NullNotifier
    from salon.adapters.web.auth import (
        generate_csrf_token, hash_password, verify_csrf_token, verify_password,
    )
    from salon.config import load_dotenv

    secret = "secret-de-test"
    token = generate_csrf_token(secret)
    assert verify_csrf_token(secret, token) is True
    assert verify_csrf_token(secret, "abc") is False
    assert verify_csrf_token(secret, "") is False
    assert verify_password("bonjour", hash_password("bonjour")) is True
    assert verify_password("faux", hash_password("bonjour")) is False
    assert verify_password("bonjour", "format-invalide") is False
    assert load_dotenv("/fichier/inexistant/.env") is None

    notifier = NullNotifier()
    assert notifier.booking_confirmed(None) is None
    assert notifier.booking_rescheduled(None) is None
    assert notifier.booking_cancelled(None) is None
    assert notifier.waitlist_registered(None) is None


def test_unknown_environment_rejected():
    import pytest
    from salon import create_app

    with pytest.raises(ValueError, match="Environnement inconnu"):
        create_app("inconnu")
