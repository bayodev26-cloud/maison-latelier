"""Authentification du back-office et protection CSRF.

- Mot de passe : PBKDF2-HMAC-SHA256 (stdlib), empreinte seule dans .env,
  comparaison en temps constant (`hmac.compare_digest`).
- Session back-office : Flask-Login 0.6.3 (MIT), vérifié le 2026-12-30
  (https://github.com/maxcountryman/flask-login/blob/0.6.3/docs/index.rst).
- CSRF : adaptation MIT de litestar-org/litestar @
  8595ffa467352c02031883f39fc80792a3bdc5eb,
  litestar/middleware/_internal/csrf.py#L38-L62 et #L229-L241
  (`generate_csrf_hash`, `generate_csrf_token`, `compare_digest`), transposée en
  before_request/after_request Flask. Voir THIRD_PARTY_NOTICES.md.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets

from flask import abort, current_app, g, request
from flask_login import LoginManager, UserMixin

login_manager = LoginManager()
login_manager.login_view = "salon.connexion"

_PBKDF2_ITERATIONS = 260_000
_COOKIE_NAME = "salon_csrf"


class SalonUser(UserMixin):
    """Utilisateur unique du back-office (identifiant de session stable)."""

    def get_id(self) -> str:
        return "salon"


@login_manager.user_loader
def load_user(user_id: str) -> SalonUser | None:
    return SalonUser() if user_id == "salon" else None


def hash_password(password: str, iterations: int = _PBKDF2_ITERATIONS) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), iterations)
    return f"pbkdf2_sha256${iterations}${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iterations_s, salt, expected = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt), int(iterations_s)
        )
        return hmac.compare_digest(digest.hex(), expected)
    except (ValueError, TypeError):
        return False


def generate_csrf_hash(secret: str, token: str) -> str:
    return hmac.new(secret.encode("utf-8"), token.encode("utf-8"), hashlib.sha256).hexdigest()


def generate_csrf_token(secret: str) -> str:
    nonce = secrets.token_hex(32)
    return f"{nonce}-{generate_csrf_hash(secret, nonce)}"


def verify_csrf_token(secret: str, candidate: str) -> bool:
    if not candidate or "-" not in candidate:
        return False
    nonce, digest = candidate.rsplit("-", 1)
    if len(nonce) != 64:
        return False
    return hmac.compare_digest(generate_csrf_hash(secret, nonce), digest)


def init_security(app) -> None:
    login_manager.init_app(app)

    @app.before_request
    def _csrf_before_request():
        secret = current_app.config["SECRET_KEY"]
        g.csrf_token = request.cookies.get(_COOKIE_NAME) or generate_csrf_token(secret)
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return None
        submitted = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
        cookie = request.cookies.get(_COOKIE_NAME, "")
        if (
            not cookie
            or not hmac.compare_digest(cookie, submitted)
            or not verify_csrf_token(secret, submitted)
        ):
            abort(400, description="Jeton CSRF absent ou invalide.")
        return None

    @app.after_request
    def _csrf_after_request(response):
        if _COOKIE_NAME not in request.cookies:
            response.set_cookie(
                _COOKIE_NAME,
                g.csrf_token,
                max_age=8 * 3600,
                httponly=True,
                samesite=current_app.config["SESSION_COOKIE_SAMESITE"],
                secure=current_app.config["SESSION_COOKIE_SECURE"],
            )
        return response
