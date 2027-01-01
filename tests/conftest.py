"""Fixtures partagées pour les tests du salon."""
from __future__ import annotations

import re
from datetime import date

import pytest

from salon import create_app
from salon.domain.entities import OpeningHour, Service, Stylist


@pytest.fixture
def app(tmp_path):
    application = create_app(
        "test",
        overrides={
            "DATABASE": str(tmp_path / "salon_test.db"),
            "SEED_DEMO": True,
        },
    )
    with application.app_context():
        from salon.adapters.sqlite.db import init_db

        init_db(application)
    return application


@pytest.fixture
def client(app):
    return app.test_client()


def csrf_token(client) -> str:
    """Récupère le jeton CSRF posé par un GET (double submit)."""
    client.get("/salon/connexion")
    cookie = client.get_cookie("salon_csrf")
    assert cookie is not None
    return cookie.value


def extract_code(resp) -> str:
    """Extrait le vrai code métier (10 caractères) d'une réponse HTML."""
    html = resp.get_data(as_text=True)
    m = re.search(
        r'data-(?:appointment|entry|waitlist)-code="([A-HJ-NP-Z2-9]{10})"', html
    )
    if m:
        return m.group(1)
    m = re.search(r"\b[A-HJ-NP-Z2-9]{10}\b", html)
    assert m, f"Aucun code à 10 caractères trouvé dans la réponse ({resp.status_code})"
    return m.group(0)


@pytest.fixture
def sample_data():
    return {
        "service": Service(id=1, name="Coupe", duration_min=30, price_cents=3500),
        "stylist": Stylist(id=1, name="Camille"),
        "openings": [
            OpeningHour(weekday=d, start_min=9 * 60, end_min=19 * 60)
            for d in range(5)
        ],
        "day": date(2026, 12, 31),  # jeudi
    }
