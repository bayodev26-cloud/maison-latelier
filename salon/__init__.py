"""Composition root de l'application (architecture hexagonale)."""
from __future__ import annotations

import os
from datetime import date, datetime
from pathlib import Path

from flask import Flask, g, render_template

from salon.config import CONFIGS, load_dotenv, validate_config
from salon.domain.booking import format_hhmm, parse_minutes

ROOT = Path(__file__).resolve().parent.parent

_DAYS_FR = (
    "lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche",
)
_MONTHS_FR = (
    "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
)


def _as_date(value) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def format_date_fr(value) -> str:
    d = _as_date(value)
    if d is None:
        return "—"
    return f"{_DAYS_FR[d.weekday()]} {d.day} {_MONTHS_FR[d.month - 1]} {d.year}"


def format_date_fr_cap(value) -> str:
    text = format_date_fr(value)
    return text[:1].upper() + text[1:] if text != "—" else text


def format_date_num(value) -> str:
    d = _as_date(value)
    return f"{d.day:02d}/{d.month:02d}/{d.year}" if d else "—"


def format_euros(cents) -> str:
    try:
        value = int(cents)
    except (TypeError, ValueError):
        return "—"
    euros, rest = divmod(value, 100)
    if rest == 0:
        return f"{euros} €"
    return f"{euros},{rest:02d} €"


def format_price_input(cents) -> str:
    try:
        value = int(cents)
    except (TypeError, ValueError):
        return ""
    euros, rest = divmod(value, 100)
    return f"{euros},{rest:02d}"


def safe_hhmm(value) -> str:
    try:
        return format_hhmm(parse_minutes(value))
    except Exception:
        return str(value or "—")


def create_app(config_name: str | None = None, overrides: dict | None = None) -> Flask:
    load_dotenv()
    name = (config_name or os.environ.get("SALON_ENV") or "dev").lower()
    if name not in CONFIGS:
        raise ValueError(f"Environnement inconnu : {name!r} (attendu : {', '.join(CONFIGS)})")

    app = Flask(
        __name__,
        instance_relative_config=True,
        template_folder=str(ROOT / "templates"),
        static_folder=str(ROOT / "static"),
    )
    app.config.from_mapping(CONFIGS[name]())
    if overrides:
        app.config.update(overrides)
    validate_config(app.config)

    db_path = app.config["DATABASE"]
    if db_path != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    from salon.adapters.notifier.none import NullNotifier
    from salon.adapters.sqlite.db import close_db, init_db
    from salon.adapters.web.auth import init_security
    from salon.adapters.web.icons import icon_svg
    from salon.adapters.web.public import public_bp
    from salon.adapters.web.salon import salon_bp

    app.extensions["notifier"] = app.config.get("NOTIFIER") or NullNotifier()
    app.teardown_appcontext(close_db)
    init_db(app)
    init_security(app)

    app.add_template_filter(safe_hhmm, "hhmm")
    app.add_template_filter(format_euros, "euros")
    app.add_template_filter(format_price_input, "price_input")
    app.add_template_filter(format_date_fr, "date_fr")
    app.add_template_filter(format_date_fr_cap, "date_fr_cap")
    app.add_template_filter(format_date_num, "date_num")
    app.add_template_global(icon_svg, name="icon")

    @app.context_processor
    def _inject_common():
        return {
            "csrf_token": getattr(g, "csrf_token", ""),
            "waitlist_count": getattr(g, "waitlist_count", 0),
        }

    app.register_blueprint(public_bp)
    app.register_blueprint(salon_bp)

    def _render_error(error, status: int):
        description = getattr(error, "description", None) or {
            400: "La requête est invalide.",
            404: "La page demandée est introuvable.",
            409: "La ressource est en conflit avec l'état actuel.",
            500: "Une erreur interne est survenue.",
        }.get(status, "Une erreur est survenue.")
        return render_template("error.html", status_code=status, message=description), status

    app.register_error_handler(400, lambda e: _render_error(e, 400))
    app.register_error_handler(404, lambda e: _render_error(e, 404))
    app.register_error_handler(409, lambda e: _render_error(e, 409))
    app.register_error_handler(500, lambda e: _render_error(e, 500))
    return app
