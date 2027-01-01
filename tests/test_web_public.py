"""Tests des routes publiques (backend)."""
from __future__ import annotations

import re
from datetime import date

from conftest import csrf_token, extract_code


def test_post_without_csrf_is_rejected(client):
    resp = client.post("/rdv/nouveau", data={
        "service_id": "1", "stylist_id": "1", "date": "2026-12-31",
        "start_min": "600", "client_name": "Alice", "client_phone": "0600000000",
    })
    assert resp.status_code == 400


def test_create_fetch_reschedule_and_cancel_appointment(client):
    token = csrf_token(client)
    resp = client.post("/rdv/nouveau", data={
        "service_id": "1", "stylist_id": "1", "date": "2026-12-31",
        "start_min": "600", "client_name": "Alice", "client_phone": "0600000000",
        "csrf_token": token,
    })
    assert resp.status_code == 201
    code = extract_code(resp)
    assert re.fullmatch(r"[A-HJ-NP-Z2-9]{10}", code)

    detail = client.get(f"/rdv/{code}")
    assert detail.status_code == 200
    assert "Alice" in detail.get_data(as_text=True)

    # Double réservation du même créneau refusée
    dup = client.post("/rdv/nouveau", data={
        "service_id": "1", "stylist_id": "1", "date": "2026-12-31",
        "start_min": "600", "client_name": "Bob", "client_phone": "0611111111",
        "csrf_token": token,
    })
    assert dup.status_code == 409

    # Report
    moved = client.post(f"/rdv/{code}/report", data={
        "date": "2026-12-31", "start_min": "660", "csrf_token": token,
    })
    assert moved.status_code == 200
    assert "660" in moved.get_data(as_text=True)

    # Annulation
    cancelled = client.post(f"/rdv/{code}/annuler", data={"csrf_token": token})
    assert cancelled.status_code == 200
    assert "cancelled" in client.get(f"/rdv/{code}").get_data(as_text=True)


def test_slots_endpoint_excludes_lunch_break(client):
    resp = client.get("/creneaux?service_id=1&stylist_id=1&date=2026-12-31")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "540" in body  # 09:00
    assert "750" not in body  # 12:30 (pause)
    assert "840" in body  # 14:00


def test_waitlist_registration(client):
    token = csrf_token(client)
    resp = client.post("/liste-attente", data={
        "service_id": "1", "client_name": "Alice", "client_phone": "0600000000",
        "csrf_token": token,
    })
    assert resp.status_code == 201
    code = extract_code(resp)
    assert "Alice" in client.get(f"/liste-attente/{code}").get_data(as_text=True)
