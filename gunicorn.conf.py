"""Configuration Gunicorn 27.0.1 — Maison L'Atelier (production Termux).

Auto-chargé par Gunicorn depuis le répertoire courant (ou via -c gunicorn.conf.py).
Source officielle des réglages : https://gunicorn.org/reference/settings/ (v27.0.1, consultée le 2027-01-01).
Aucune importation de `salon` ici : ce fichier reste rapide et sans effet de bord.

Termux :
- /dev/shm est absent : heartbeat placé explicitement dans TMPDIR ($PREFIX/tmp,
  inscriptible). Vérifié dans gunicorn/workers/workertmp.py (v27.0.1) : WorkerTmp
  appelle tempfile.mkstemp(..., dir=cfg.worker_tmp_dir) ; quand worker_tmp_dir
  est None, tempfile.gettempdir() est utilisé (donc déjà TMPDIR sur Termux).
- Ne pas définir user/group autres que l'utilisateur courant (seccomp Android).
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent

bind = os.environ.get("SALON_BIND") or (
    f"{os.environ.get('SALON_HOST', '0.0.0.0')}:"
    f"{os.environ.get('SALON_PORT') or os.environ.get('PORT') or '8000'}"
)
workers = max(1, int(os.environ.get("SALON_WORKERS", "2")))
worker_class = "sync"
threads = 1

# Pas de préchargement : chaque worker ouvre ses propres connexions SQLite après
# le fork, et `kill -HUP` recharge le code Python sans redémarrer le master.
preload_app = False

timeout = 30
graceful_timeout = 30
max_requests = 500
max_requests_jitter = 50

accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("SALON_LOG_LEVEL", "info")
pidfile = os.environ.get(
    "SALON_GUNICORN_PIDFILE", str(ROOT / "instance" / "gunicorn.pid")
)

# Reverse proxy : n'accepter X-Forwarded-* que depuis la boucle locale par défaut.
forwarded_allow_ips = os.environ.get("FORWARDED_ALLOW_IPS", "127.0.0.1,::1")

# Répertoire des fichiers heartbeat des workers : TMPDIR (jamais /dev/shm absent).
_tmpdir = os.environ.get("TMPDIR")
worker_tmp_dir = (
    _tmpdir
    if _tmpdir and os.path.isdir(_tmpdir) and os.access(_tmpdir, os.W_OK)
    else None
)

# Lancement détaché géré par scripts/prod.sh (setsid nohup), pas de --daemon.
daemon = False
