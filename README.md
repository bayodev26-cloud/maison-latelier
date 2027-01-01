# Maison L'Atelier

Application de prise de rendez-vous en ligne et espace d'administration pour le salon de coiffure **Maison L'Atelier**.

Conçue pour fonctionner légèrement sur un téléphone **Android / Termux** (serveur WSGI **Gunicorn** + **SQLite en mode WAL**, sans base externe).

## Fonctionnalités

- **Côté client** :
  - consultation du catalogue de prestations et des coiffeurs ;
  - prise de rendez-vous en ligne avec choix du créneau, vérification de disponibilité et code de suivi ;
  - consultation / annulation d'un rendez-vous par code ;
  - liste d'attente en cas de créneau complet.
- **Espace salon (back-office authentifié)** :
  - agenda et gestion des rendez-vous (confirmation, annulation) ;
  - gestion de la liste d'attente, des clients et des blocages de planning ;
  - paramètres du salon (prestations, coiffeurs, horaires d'ouverture, marge entre rendez-vous) ;
  - statistiques (remplissage par période, occupation sur capacité réelle hors blocages, liste d'attente).

## Stack technique

- **Backend** : Python 3.14, Flask 3.1.3, Flask-Login 0.6.3 (authentification session + protection CSRF par cookie de jeton).
- **Base de données** : SQLite (`journal_mode=WAL`), transactions explicites, requêtes paramétrées.
- **Frontend** : templates Jinja2 + HTMX 2.0.11 (fichier servi localement, aucune CDN requise) + Tailwind CSS compilé localement en `static/css/style.css`.
- **Production** : Gunicorn 27.0.1 (workers `sync`, `preload_app=False`), script de gestion `scripts/prod.sh`.

## Structure du projet

```text
salon/                  # Code applicatif (architecture en couches)
  domain/               # Logique métier pure (réservation, créneaux, statistiques, entités)
  adapters/             # Adaptateurs SQLite (db.py, repositories.py, schema.sql) et Web (Flask)
  ports/                # Protocoles / interfaces (repositories, notifier)
  config.py             # Configurations test / dev / prod et chargement .env
templates/              # Templates Jinja2 (public, salon, partials HTMX)
static/                 # CSS compilé, HTMX local, icônes
scripts/
  prod.sh               # Gestion du serveur Gunicorn (start/stop/reload/restart/status)
  init_prod_db.py       # Création initiale non destructive de la base prod (catalogue seul)
  build_css.mjs         # Compilation locale de Tailwind CSS
tests/                  # Suite de tests pytest (unitaires, routes, intégration, prod Gunicorn)
gunicorn.conf.py        # Configuration Gunicorn (bind, workers, pidfile, timeouts, worker_tmp_dir)
wsgi.py                 # Point d'entrée WSGI (`wsgi:app`)
requirements.txt        # Dépendances runtime épinglées
THIRD_PARTY_NOTICES.md  # Licences des composants tiers (voir aussi LICENSES/)
```

## Installation et lancement en développement

1. Installer les dépendances Python :

   ```bash
   python3 -m pip install -r requirements.txt
   ```

2. Créer le fichier `.env` à partir du modèle (jamais publié dans git) :

   ```bash
   cp .env.example .env
   chmod 600 .env
   ```

   Dans `.env`, renseigner au minimum :
   - `SALON_SECRET_KEY` : une longue chaîne aléatoire (ex. `python3 -c "import secrets; print(secrets.token_hex(32))"`) ;
   - `SALON_PASSWORD_HASH` : empreinte du mot de passe de l'espace salon, générée avec :
     ```bash
     python3 -c "from salon.adapters.web.auth import hash_password; print(hash_password('votre-mot-de-passe'))"
     ```
   - `SALON_DATABASE=instance/salon_dev.db` et `SALON_ENV=dev`.

3. Lancer le serveur de développement Flask (le schéma et le catalogue de démonstration sont créés automatiquement au premier lancement en `dev`) :

   ```bash
   python3 -m flask --app wsgi:app run --host 0.0.0.0 --port 5000
   ```

   Accueil : `http://127.0.0.1:5000/` — Espace salon : `http://127.0.0.1:5000/salon/connexion`.

## Tests

La suite de tests utilise `pytest` et `pytest-cov` (outils de développement, non requis en production) :

```bash
python3 -m pip install pytest pytest-cov
python -m pytest -q --cov=salon --cov-report=term-missing
```

## Lancement en production sur Termux (Gunicorn)

Prérequis : `.env` renseigné avec `SALON_SECRET_KEY` et `SALON_PASSWORD_HASH` (toujours obligatoires en production, même en HTTP local).

```bash
bash scripts/prod.sh start     # démarre Gunicorn (crée instance/salon.db au premier lancement)
bash scripts/prod.sh status    # état du maître, des workers et sonde HTTP
bash scripts/prod.sh reload    # recharge le code Python sans coupure (SIGHUP)
bash scripts/prod.sh restart   # redémarre complètement (obligatoire après changement de .env, port ou workers)
bash scripts/prod.sh stop      # arrêt gracieux (SIGTERM)
```

Points importants :

- **Base de production isolée** : `scripts/prod.sh` force `SALON_ENV=prod` et `SALON_DATABASE=instance/salon.db`. Au premier `start`, `scripts/init_prod_db.py` copie uniquement le catalogue (prestations, coiffeurs, horaires, marge `buffer_min`) depuis la base de dev lue en lecture seule, sans aucun rendez-vous, blocage ou liste d'attente. Une base existante n'est jamais écrasée.
- **HTTP et cookies `Secure`** : `production_config()` exige `SESSION_COOKIE_SECURE=True` par défaut (HTTPS). Pour un usage en **HTTP simple sur Wi-Fi privé de confiance**, `prod.sh` exporte `SALON_COOKIE_SECURE=false` (surchargeable). **Ne jamais exposer ce port HTTP directement sur Internet** sans HTTPS (reverse proxy avec `SALON_COOKIE_SECURE=true`).
- **Bind par défaut** : `0.0.0.0:8000` (réglable via `SALON_BIND`), `SALON_WORKERS=2` par défaut.
- **Après un redémarrage du téléphone Android** : relancer manuellement `bash scripts/prod.sh start` (`termux-wake-lock` est activé au démarrage pour limiter la mise en veille).

## Licences

- Code tiers et notices détaillées : `THIRD_PARTY_NOTICES.md` et dossier `LICENSES/` (Gunicorn MIT, HTMX 0BSD, Tailwind MIT, Apache-2.0).
