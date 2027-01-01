#!/usr/bin/env bash
# Gestion du serveur de production Gunicorn — Maison L'Atelier (Termux / Android).
# Usage : bash scripts/prod.sh {start|stop|reload|restart|status}
# Prérequis présents sur l'appareil (vérifiés) : bash, python3, curl, setsid, nohup.
#
# Option A validée le 2027-01-01 :
# - SALON_ENV=prod et SALON_DATABASE=instance/salon.db fixés explicitement pour
#   ne jamais retomber sur SALON_ENV=dev ou salon_dev.db du fichier .env.
# - SALON_COOKIE_SECURE=false par défaut pour l'accès HTTP en Wi-Fi privé de
#   confiance (ne pas exposer ce port sur Internet sans HTTPS).
# - Secrets (SALON_SECRET_KEY, SALON_PASSWORD_HASH) lus depuis .env par l'app
#   (salon.config.load_dotenv), jamais écrits en dur ici ni passés en argument.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

export SALON_ENV=prod
export SALON_DATABASE="${SALON_PROD_DATABASE:-$ROOT_DIR/instance/salon.db}"
export SALON_COOKIE_SECURE="${SALON_COOKIE_SECURE:-false}"
export SALON_WORKERS="${SALON_WORKERS:-2}"

CONF_FILE="$ROOT_DIR/gunicorn.conf.py"
PIDFILE="${SALON_GUNICORN_PIDFILE:-$ROOT_DIR/instance/gunicorn.pid}"
export SALON_GUNICORN_PIDFILE="$PIDFILE"
LOGFILE="$ROOT_DIR/instance/gunicorn.log"

# Nombre de pas de 0,5 s d'attente du démarrage HTTP (défaut 30 = 15 s).
START_MAX_LOOPS="${SALON_START_MAX_LOOPS:-30}"

# URL de santé HTTP alignée sur le même parsing d'adresse que Gunicorn
# (gunicorn.util.parse_address : IPv4, IPv6 [::1]:port, unix:, tcp://...).
HEALTH_URL="$(python3 - <<'PY'
import os
from gunicorn.util import parse_address

explicit = os.environ.get("SALON_HEALTH_URL", "").strip()
if explicit:
    print(explicit)
    raise SystemExit(0)

raw = os.environ.get("SALON_BIND") or ""
if not raw:
    host = os.environ.get("SALON_HOST", "0.0.0.0")
    port = os.environ.get("SALON_PORT") or os.environ.get("PORT") or "8000"
    raw = f"{host}:{port}"

try:
    addr = parse_address(raw)
except Exception:
    print("")
    raise SystemExit(0)

if isinstance(addr, str) or isinstance(addr, int):
    # Socket unix ou fd : nécessite SALON_HEALTH_URL explicite pour une sonde HTTP.
    print("")
    raise SystemExit(0)

host, port = addr
host = host or "0.0.0.0"
if host in ("0.0.0.0", "*"):
    host = "127.0.0.1"
elif host == "::":
    host = "::1"
if ":" in host and not host.startswith("["):
    host = f"[{host}]"
print(f"http://{host}:{port}/")
PY
)"

# Requêtes processus via /proc (pas de ps, pas de /proc/net/tcp bloqué sous Android,
# pas de task/<pid>/children absent sur ce noyau — vérifié sur Termux).
_proc_query() {
    python3 - "$@" <<'PY'
import sys
from pathlib import Path


def read_stat(pid):
    try:
        raw = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        rest = raw.rsplit(")", 1)[1].split()
        # après ')': state (champ 3), ppid (4), pgrp (5), session / sid (6)
        return rest[0], int(rest[1]), int(rest[2]), int(rest[3])
    except (OSError, ValueError, IndexError):
        return None


def read_args(pid):
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return []
    return [a.decode("utf-8", errors="replace") for a in raw.split(b"\0") if a]


def is_gunicorn_argv(args):
    if not args:
        return False
    for i in range(len(args) - 1):
        if args[i] == "-m" and args[i + 1] == "gunicorn":
            return True
    return Path(args[0]).name == "gunicorn"


def is_master_pid(pid):
    info = read_stat(pid)
    if info is None or info[0] == "Z":
        return False
    if not is_gunicorn_argv(read_args(pid)):
        return False
    # Un worker Gunicorn a son master Gunicorn comme parent direct (PPID) :
    # on le refuse comme master. Le master lancé via setsid a pour parent
    # le shell appelant (pendant start) puis init (PPID 1) : pas un Gunicorn.
    parent_args = read_args(info[1]) if info[1] > 0 else []
    return not is_gunicorn_argv(parent_args)


mode = sys.argv[1]
if mode == "is_master":
    pid = int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].isdigit() else -1
    raise SystemExit(0 if (pid > 0 and is_master_pid(pid)) else 1)
elif mode == "is_gunicorn":
    pid = int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].isdigit() else -1
    info = read_stat(pid) if pid > 0 else None
    ok = bool(info and info[0] != "Z" and is_gunicorn_argv(read_args(pid)))
    raise SystemExit(0 if ok else 1)
elif mode == "is_alive":
    for a in sys.argv[2:]:
        if a.isdigit():
            info = read_stat(int(a))
            if info is not None and info[0] != "Z":
                raise SystemExit(0)
    raise SystemExit(1)
elif mode == "in_session":
    pid = int(sys.argv[2]) if sys.argv[2].isdigit() else -1
    sid = int(sys.argv[3])
    info = read_stat(pid) if pid > 0 else None
    ok = bool(info and info[0] != "Z" and info[3] == sid)
    raise SystemExit(0 if ok else 1)
elif mode == "session_members":
    sid = int(sys.argv[2])
    out = []
    for p in Path("/proc").iterdir():
        if not p.name.isdigit():
            continue
        pid = int(p.name)
        info = read_stat(pid)
        if info and info[0] != "Z" and info[3] == sid:
            out.append(pid)
    print(" ".join(str(x) for x in sorted(out)))
elif mode == "workers_of":
    mpid = int(sys.argv[2])
    out = []
    for p in Path("/proc").iterdir():
        if not p.name.isdigit():
            continue
        pid = int(p.name)
        info = read_stat(pid)
        if info and info[0] != "Z" and info[1] == mpid and is_gunicorn_argv(read_args(pid)):
            out.append(pid)
    print(" ".join(str(x) for x in sorted(out)))
elif mode == "db_of":
    try:
        data = Path(f"/proc/{int(sys.argv[2])}/environ").read_bytes().split(b"\0")
    except OSError:
        raise SystemExit(1)
    for item in data:
        if item.startswith(b"SALON_DATABASE="):
            print(item[len(b"SALON_DATABASE="):].decode("utf-8", errors="replace"))
            raise SystemExit(0)
    raise SystemExit(1)
PY
}

read_pid() {
    # Ne lit que si le fichier contient exactement un entier positif.
    # Retourne toujours le code 0 (chaîne vide sinon) pour ne pas dépendre de set -e.
    python3 - "$PIDFILE" <<'PY'
import sys
from pathlib import Path

try:
    txt = Path(sys.argv[1]).read_text(encoding="utf-8").strip()
except OSError:
    sys.exit(0)
if txt.isdigit() and int(txt) > 0:
    print(txt)
PY
}

is_gunicorn_master() {
    [ -n "${1:-}" ] || return 1
    _proc_query is_master "$1"
}

is_gunicorn_proc() {
    [ -n "${1:-}" ] || return 1
    _proc_query is_gunicorn "$1"
}

# Vrai si le PID appartient à la session setsid créée par notre lancement
# (en POSIX, seuls les descendants de ce setsid peuvent rejoindre cette session).
in_launch_session() {
    { [ -n "${1:-}" ] && [ -n "${LAUNCH_SID:-}" ]; } || return 1
    _proc_query in_session "$1" "$LAUNCH_SID"
}

session_members_of_launch() {
    [ -n "${LAUNCH_SID:-}" ] || return 0
    _proc_query session_members "$LAUNCH_SID"
}

workers_of() {
    _proc_query workers_of "${1:-0}"
}

log_size() {
    python3 - "$LOGFILE" <<'PY'
import sys
from pathlib import Path

p = Path(sys.argv[1])
print(p.stat().st_size if p.is_file() else 0)
PY
}

# Cherche dans les NOUVEAUX octets du log des erreurs de démarrage / fatales
# loguées en niveau ERROR ou écrites directement sur stderr (visibles même avec
# SALON_LOG_LEVEL=warning). Retourne 0 si un problème est trouvé, 1 sinon.
log_has_startup_failure() {
    local offset="${1:-0}"
    python3 - "$LOGFILE" "$offset" <<'PY'
import sys
from pathlib import Path

log = Path(sys.argv[1])
offset = int(sys.argv[2])
try:
    data = log.read_bytes()[offset:].decode("utf-8", errors="replace")
except OSError:
    data = ""
needles = (
    "signal 31",
    "SIGSYS",
    "terminated due to signal",
    "Traceback (most recent call last)",
    "Connection in use:",
    "Can't connect to",
)
raise SystemExit(0 if any(n in data for n in needles) else 1)
PY
}

http_code() {
    if [ -z "$HEALTH_URL" ]; then
        printf "000"
        return 0
    fi
    local out
    # curl écrit déjà "000" en cas d'échec : ne pas ajouter un second "000".
    out="$(curl -s -o /dev/null -w "%{http_code}" --max-time 3 "$HEALTH_URL" 2>/dev/null || true)"
    out="${out:0:3}"
    [ -n "$out" ] || out="000"
    printf "%s" "$out"
}

check_secrets() {
    python3 - <<'PY'
import os
from pathlib import Path

vals = {}
env_file = Path(".env")
if env_file.is_file():
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            vals[key.strip()] = value.strip().strip('"').strip("'")
missing = [
    k for k in ("SALON_SECRET_KEY", "SALON_PASSWORD_HASH")
    if not (os.environ.get(k) or vals.get(k))
]
if missing:
    raise SystemExit(
        "Erreur : variables manquantes dans .env : " + ", ".join(missing)
    )
PY
}

# Vérifie qu'une base existante est bien une base SQLite initialisée avec le schéma
# (et pas juste un fichier vide résiduel laissé par un kill -9).
prod_db_ready() {
    python3 - "$SALON_DATABASE" <<'PY'
import sqlite3
import sys
from pathlib import Path

p = Path(sys.argv[1])
if not p.is_file():
    raise SystemExit(1)
try:
    conn = sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
    rows = {
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name IN ('services', 'stylists', 'opening_hours', 'settings')"
        )
    }
    conn.close()
except sqlite3.Error:
    raise SystemExit(1)
raise SystemExit(0 if len(rows) == 4 else 1)
PY
}

# Sonde alignée sur l'hôte et le port réellement configurés (même parse_address
# que Gunicorn). SO_REUSEADDR évite le blocage TIME_WAIT après un restart sans
# jamais autoriser deux listeners actifs sur la même adresse:port sous Linux.
check_port_free() {
    python3 - <<'PY'
import os
import socket
from gunicorn.util import parse_address

raw = os.environ.get("SALON_BIND") or (
    f"{os.environ.get('SALON_HOST', '0.0.0.0')}:"
    f"{os.environ.get('SALON_PORT') or os.environ.get('PORT') or '8000'}"
)
try:
    addr = parse_address(raw)
except Exception as exc:
    raise SystemExit(f"Erreur : adresse de bind invalide ({raw}) : {exc}")

if isinstance(addr, str):
    # Socket unix : pas de test de port TCP.
    raise SystemExit(0)
if isinstance(addr, int):
    # fd:// hérité : pas de test de bind.
    raise SystemExit(0)

host, port = addr
bind_host = host or "0.0.0.0"
try:
    infos = socket.getaddrinfo(
        bind_host, port, type=socket.SOCK_STREAM, flags=socket.AI_PASSIVE
    )
except OSError as exc:
    raise SystemExit(f"Erreur : hôte de bind introuvable ({bind_host}) : {exc}")

last_err = None
for family, socktype, proto, _, sockaddr in infos:
    s = socket.socket(family, socktype, proto)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(sockaddr)
    except OSError as exc:
        last_err = exc
        s.close()
        continue
    s.close()
    raise SystemExit(0)

raise SystemExit(
    f"Erreur : l'adresse {bind_host}:{port} est déjà occupée ({last_err})."
)
PY
}

# Nettoie UNIQUEMENT les processus de la session setsid lancée par CE cmd_start.
# Ne vise jamais un processus hors de cette session (même si PIDFILE diffère) et
# n'efface PIDFILE que s'il ne pointe pas vers un autre master Gunicorn vivant.
cleanup_failed_start() {
    local launch_pid="${1:-}"
    case "$launch_pid" in
        ''|*[!0-9]*) return 0 ;;
    esac
    LAUNCH_SID="$launch_pid"

    local members p
    members="$(session_members_of_launch || true)"
    if [ -n "$members" ]; then
        for p in $members; do
            kill -TERM "$p" 2>/dev/null || true
        done
    fi

    local i still
    for i in $(seq 1 24); do
        still="$(session_members_of_launch || true)"
        [ -z "$still" ] && break
        # Récolter notre enfant direct s'il est devenu zombie (évite un zombie local).
        if [ "$i" -eq 2 ] || [ "$i" -eq 8 ] || [ "$i" -eq 16 ]; then
            wait "$launch_pid" 2>/dev/null || true
        fi
        sleep 0.5
    done

    still="$(session_members_of_launch || true)"
    if [ -n "$still" ]; then
        for p in $still; do
            kill -KILL "$p" 2>/dev/null || true
        done
        for i in $(seq 1 10); do
            still="$(session_members_of_launch || true)"
            [ -z "$still" ] && break
            sleep 0.2
        done
    fi
    wait "$launch_pid" 2>/dev/null || true

    local file_pid
    file_pid="$(read_pid)"
    if [ -z "$file_pid" ] || [ "$file_pid" = "$launch_pid" ] || ! is_gunicorn_master "$file_pid"; then
        rm -f "$PIDFILE" 2>/dev/null || true
    fi
}

cmd_start() {
    mkdir -p "$ROOT_DIR/instance"
    local existing_pid
    existing_pid="$(read_pid)"
    if is_gunicorn_master "$existing_pid"; then
        echo "Gunicorn tourne déjà (master PID $existing_pid). Commandes : $0 status | reload | stop"
        return 0
    fi
    rm -f "$PIDFILE" 2>/dev/null || true

    if ! check_secrets; then
        return 1
    fi

    if prod_db_ready; then
        :
    elif [ -e "$SALON_DATABASE" ]; then
        echo "Erreur : la base $SALON_DATABASE existe mais est vide, corrompue ou incomplète." >&2
        echo "Aucune écrasement automatique d'un fichier existant. Vérifiez ce fichier ; s'il s'agit" >&2
        echo "d'un résidu d'arrêt brutal, supprimez-le manuellement puis relancez $0 start." >&2
        return 1
    else
        echo "Initialisation de la base de production ($SALON_DATABASE) depuis le catalogue de dev..."
        if ! python3 "$ROOT_DIR/scripts/init_prod_db.py" \
            --source "$ROOT_DIR/instance/salon_dev.db" \
            --target "$SALON_DATABASE"; then
            echo "Erreur : l'initialisation de la base de production a échoué." >&2
            return 1
        fi
    fi

    if ! python3 -m gunicorn --check-config -c "$CONF_FILE" wsgi:app; then
        echo "Erreur : configuration Gunicorn invalide (--check-config)." >&2
        return 1
    fi
    if ! check_port_free; then
        return 1
    fi

    if [ -z "$HEALTH_URL" ]; then
        echo "Erreur : bind non-TCP (socket unix / fd) sans SALON_HEALTH_URL explicite ; impossible de sonder HTTP." >&2
        return 1
    fi

    local offset
    offset="$(log_size)"

    if command -v termux-wake-lock >/dev/null 2>&1; then
        termux-wake-lock || true
    fi

    echo "Démarrage de Gunicorn (SALON_ENV=prod, workers=$SALON_WORKERS, base=$SALON_DATABASE)..."
    # setsid exec direct le binaire Python : $! est le vrai PID du master Gunicorn.
    setsid nohup python3 -m gunicorn -c "$CONF_FILE" wsgi:app </dev/null >>"$LOGFILE" 2>&1 &
    local launch_pid=$!
    LAUNCH_SID="$launch_pid"

    local i
    for i in $(seq 1 "$START_MAX_LOOPS"); do
        sleep 0.5
        if log_has_startup_failure "$offset"; then
            echo "Erreur : erreur de démarrage ou signal fatal détecté dans les logs Gunicorn :" >&2
            tail -n 40 "$LOGFILE" >&2 || true
            cleanup_failed_start "$launch_pid"
            return 1
        fi
        if { is_gunicorn_master "$launch_pid" || in_launch_session "$launch_pid"; } \
            && [ "$(http_code)" = "200" ]; then
            # Confirmation après 1 s supplémentaire : le master lancé est toujours
            # vivant, toujours HTTP 200 et sans erreur de bind dans les nouveaux logs.
            sleep 1
            if ! log_has_startup_failure "$offset" \
                && { is_gunicorn_master "$launch_pid" || in_launch_session "$launch_pid"; } \
                && [ "$(http_code)" = "200" ]; then
                if [ "$(read_pid)" != "$launch_pid" ]; then
                    printf '%s\n' "$launch_pid" > "$PIDFILE"
                fi
                echo "OK — Gunicorn démarré (master PID $launch_pid, HTTP 200)."
                echo "  Accueil local : $HEALTH_URL"
                echo "  Espace salon  : ${HEALTH_URL%/}/salon/connexion"
                echo "  Logs          : $LOGFILE"
                return 0
            fi
        fi
    done

    echo "Erreur : Gunicorn n'a pas répondu 200 à temps sur $HEALTH_URL" >&2
    tail -n 40 "$LOGFILE" >&2 || true
    cleanup_failed_start "$launch_pid"
    return 1
}

# cmd_stop est volontairement 100 % indépendant de 'set -e' (chaque étape est testée
# explicitement) : son comportement est identique en appel direct et via restart.
cmd_stop() {
    local pid
    pid="$(read_pid)"
    if ! is_gunicorn_master "$pid"; then
        if is_gunicorn_proc "$pid"; then
            # C'est un worker Gunicorn vivant (pas un master) : on refuse de le tuer
            # et on ne supprime pas le PIDFILE en prétendant que tout est arrêté.
            echo "Erreur : le PID $pid dans $PIDFILE appartient à un processus Gunicorn mais n'est pas un master (worker ?)." >&2
            echo "Arrêt refusé pour ne pas tuer un worker seul (son master le remplacerait). Aucun signal envoyé." >&2
            return 1
        fi
        # PID vide, mort, zombie ou processus non-Gunicorn : nettoyer un PIDFILE invalide
        # SANS jamais envoyer de signal à ce processus.
        if [ -n "$pid" ]; then
            echo "PIDFILE invalide retiré (PID $pid n'est pas un master Gunicorn ; aucun signal envoyé à ce processus)."
        else
            echo "Gunicorn n'est pas en cours d'exécution."
        fi
        rm -f "$PIDFILE" 2>/dev/null || true
        return 0
    fi

    local workers_before
    workers_before="$(workers_of "$pid" || true)"
    echo "Arrêt gracieux de Gunicorn (master PID $pid, signal TERM)..."
    if ! kill -TERM "$pid" 2>/dev/null; then
        if is_gunicorn_master "$pid"; then
            echo "Erreur : impossible d'envoyer SIGTERM au master $pid." >&2
            return 1
        fi
    fi

    local i watch_list
    for i in $(seq 1 80); do
        # shellcheck disable=SC2086
        if ! _proc_query is_alive $pid $workers_before 2>/dev/null; then
            rm -f "$PIDFILE" 2>/dev/null || true
            echo "Gunicorn arrêté proprement (master et workers arrêtés)."
            return 0
        fi
        sleep 0.5
    done
    echo "Attention : le master $pid ou certains de ses workers sont encore actifs après 40 s (PIDFILE conservé)." >&2
    return 1
}

cmd_reload() {
    local pid
    pid="$(read_pid)"
    if ! is_gunicorn_master "$pid"; then
        echo "Gunicorn n'est pas en cours d'exécution ou PID invalide (utiliser start)." >&2
        return 1
    fi
    echo "Note : reload (HUP / SIGHUP) recharge le code Python et gunicorn.conf.py avec l'environnement"
    echo "initial du master. Pour changer SALON_WORKERS, SALON_BIND ou SALON_DATABASE, utiliser restart."
    echo "Rechargement gracieux (SIGHUP : HUP) du master PID $pid (preload_app=False)..."

    local workers_before workers_after new_workers
    workers_before="$(workers_of "$pid" || true)"

    if ! kill -HUP "$pid" 2>/dev/null; then
        echo "Erreur : impossible d'envoyer SIGHUP au master $pid." >&2
        return 1
    fi

    # Preuve du rechargement par les NOUVEAUX PID de workers réellement lancés
    # (indépendant du niveau de log SALON_LOG_LEVEL, y compris warning).
    # Gunicorn spawn les nouveaux workers AVANT d'arrêter les anciens : les nouveaux
    # PID ne peuvent pas être identiques aux anciens PIDs encore vivants.
    local i
    for i in $(seq 1 24); do
        sleep 0.5
        if ! is_gunicorn_master "$pid"; then
            echo "Erreur : le master Gunicorn n'est plus vivant après HUP ; vérifier $LOGFILE" >&2
            return 1
        fi
        workers_after="$(workers_of "$pid" || true)"
        new_workers="$(python3 -c '
import sys
before = set(sys.argv[1].split())
after = set(sys.argv[2].split())
new = sorted(after - before, key=int)
print(" ".join(new))
' "$workers_before" "$workers_after")"
        if [ -n "$new_workers" ] && [ "$(http_code)" = "200" ]; then
            echo "Rechargement OK (nouveaux workers actifs : $new_workers, HTTP 200)."
            return 0
        fi
    done
    echo "Attention : HUP envoyé mais nouveaux workers ou HTTP 200 non confirmés ; vérifier $LOGFILE" >&2
    return 1
}

cmd_status() {
    local pid workers code real_db
    pid="$(read_pid)"
    if is_gunicorn_master "$pid"; then
        workers="$(workers_of "$pid" || true)"
        workers="$(printf '%s' "$workers" | tr -s ' ' | sed 's/^ //; s/ $//')"
        code="$(http_code)"
        real_db="$(_proc_query db_of "$pid" 2>/dev/null || true)"
        echo "Gunicorn en cours d'exécution : master PID $pid"
        echo "  Workers actifs : ${workers:-aucun détecté}"
        echo "  Base (au lancement) : ${real_db:-inconnue (environnement /proc illisible)}"
        echo "  Santé HTTP     : ${HEALTH_URL:-non configurée} -> ${code}"
        [ "$code" = "200" ]
    else
        echo "Gunicorn n'est pas en cours d'exécution (arrêté ou PIDFILE absent/invalide)."
        return 1
    fi
}

cmd_restart() {
    if ! cmd_stop; then
        echo "Erreur : l'arrêt du serveur existant a échoué ; nouveau démarrage annulé." >&2
        return 1
    fi
    cmd_start
}

case "${1:-}" in
    start) cmd_start ;;
    stop) cmd_stop ;;
    reload) cmd_reload ;;
    restart) cmd_restart ;;
    status) cmd_status ;;
    *)
        echo "Usage : $0 {start|stop|reload|restart|status}" >&2
        exit 2
        ;;
esac
