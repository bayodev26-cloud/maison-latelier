"""Point d'entrée WSGI pour le serveur de production (Gunicorn 27.0.1).

Lancement recommandé (script validé, Option A) :
    bash scripts/prod.sh start

Commande directe équivalente (depuis la racine du projet) :
    SALON_ENV=prod SALON_COOKIE_SECURE=false SALON_DATABASE=instance/salon.db \
        SALON_WORKERS=2 python3 -m gunicorn -c gunicorn.conf.py wsgi:app

Les sessions sont des cookies signés côté client (stateless) et l'état métier
réside dans SQLite (WAL) : aucun état en mémoire d'un worker.
"""
from salon import create_app

app = create_app()
