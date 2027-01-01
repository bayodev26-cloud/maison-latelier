"""Tests TDD de la mise en production Gunicorn (Option A validée le 2027-01-01).

Isolés : tmp_path + monkeypatch, aucun accès en écriture à .env ni à instance/.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

from salon import create_app
from salon.adapters.web.auth import hash_password

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def prod_env(tmp_path, monkeypatch):
    """Prépare un environnement prod isolé (secrets de test rapides, base tmp)."""
    monkeypatch.setenv("SALON_SECRET_KEY", "secret-prod-test-isole")
    monkeypatch.setenv(
        "SALON_PASSWORD_HASH", hash_password("mot-de-passe-prod-test", iterations=1000)
    )
    monkeypatch.setenv("SALON_DATABASE", str(tmp_path / "salon_prod_test.db"))
    monkeypatch.delenv("SALON_COOKIE_SECURE", raising=False)
    return tmp_path


def _csrf_cookie_headers(resp) -> list[str]:
    return [
        h for h in resp.headers.getlist("Set-Cookie") if h.startswith("salon_csrf=")
    ]


def test_prod_session_cookie_secure_reste_true_par_defaut(prod_env):
    app = create_app("prod")
    assert app.config["SESSION_COOKIE_SECURE"] is True
    assert app.config["SEED_DEMO"] is False
    assert app.config["DEBUG"] is False

    client = app.test_client()
    resp = client.get("/salon/connexion")
    csrf_headers = _csrf_cookie_headers(resp)
    assert csrf_headers and "Secure" in csrf_headers[0]


@pytest.mark.parametrize("valeur", ["false", "0", "False", "OFF"])
def test_prod_cookie_secure_false_permet_login_complet_en_http(prod_env, monkeypatch, valeur):
    monkeypatch.setenv("SALON_COOKIE_SECURE", valeur)
    app = create_app("prod")
    assert app.config["SESSION_COOKIE_SECURE"] is False

    client = app.test_client()
    r_get = client.get("/salon/connexion")
    assert r_get.status_code == 200
    csrf_headers = _csrf_cookie_headers(r_get)
    assert csrf_headers and "Secure" not in csrf_headers[0]
    token = client.get_cookie("salon_csrf").value

    r_login = client.post(
        "/salon/connexion",
        data={"password": "mot-de-passe-prod-test", "csrf_token": token},
    )
    assert r_login.status_code == 200
    session_cookies = [
        h for h in r_login.headers.getlist("Set-Cookie") if h.startswith("session=")
    ]
    assert session_cookies and all("Secure" not in h for h in session_cookies)

    # Session réutilisable sur une requête suivante (preuve que le cookie n'est pas perdu).
    r_agenda = client.get("/salon/agenda")
    assert r_agenda.status_code == 200
    assert b"<aside" in r_agenda.data


@pytest.mark.parametrize("valeur", ["true", "1", "yes"])
def test_prod_cookie_secure_true_explicite(prod_env, monkeypatch, valeur):
    monkeypatch.setenv("SALON_COOKIE_SECURE", valeur)
    app = create_app("prod")
    assert app.config["SESSION_COOKIE_SECURE"] is True


@pytest.mark.parametrize("valeur", ["", "peut-etre", "non_defini"])
def test_prod_cookie_secure_valeur_ambigue_reste_secure(prod_env, monkeypatch, valeur):
    """Sécurité : seule une valeur explicitement fausse désactive Secure."""
    monkeypatch.setenv("SALON_COOKIE_SECURE", valeur)
    app = create_app("prod")
    assert app.config["SESSION_COOKIE_SECURE"] is True


def test_prod_exige_password_hash_meme_sans_cookie_secure(prod_env, monkeypatch):
    monkeypatch.setenv("SALON_COOKIE_SECURE", "false")
    monkeypatch.setenv("SALON_PASSWORD_HASH", "")
    with pytest.raises(ValueError, match="SALON_PASSWORD_HASH"):
        create_app("prod")


def test_salon_cookie_secure_ne_change_pas_dev_ni_test(monkeypatch, tmp_path):
    monkeypatch.setenv("SALON_COOKIE_SECURE", "true")
    monkeypatch.setenv("SALON_DATABASE", str(tmp_path / "dev_test.db"))
    app_dev = create_app("dev")
    app_test = create_app("test")
    assert app_dev.config["SESSION_COOKIE_SECURE"] is False
    assert app_test.config["SESSION_COOKIE_SECURE"] is False


def _load_gunicorn_conf():
    path = ROOT / "gunicorn.conf.py"
    assert path.is_file(), "gunicorn.conf.py absent à la racine du projet"
    spec = importlib.util.spec_from_file_location("gunicorn_conf_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_gunicorn_conf_valeurs_par_defaut(monkeypatch):
    for key in ("SALON_WORKERS", "SALON_BIND", "SALON_HOST", "SALON_PORT", "PORT", "SALON_GUNICORN_PIDFILE"):
        monkeypatch.delenv(key, raising=False)
    conf = _load_gunicorn_conf()
    assert conf.bind == "0.0.0.0:8000"
    assert conf.workers == 2
    assert conf.worker_class == "sync"
    assert conf.threads == 1
    assert conf.preload_app is False
    assert conf.timeout == 30
    assert conf.graceful_timeout == 30
    assert conf.max_requests == 500
    assert conf.max_requests_jitter == 50
    assert conf.accesslog == "-"
    assert conf.errorlog == "-"
    assert conf.pidfile.endswith("gunicorn.pid")


def test_gunicorn_conf_workers_et_bind_via_env(monkeypatch):
    monkeypatch.setenv("SALON_WORKERS", "3")
    monkeypatch.setenv("SALON_BIND", "127.0.0.1:8010")
    conf = _load_gunicorn_conf()
    assert conf.workers == 3
    assert conf.bind == "127.0.0.1:8010"


def test_script_prod_sh_present_executable_et_syntaxe_valide():
    script = ROOT / "scripts" / "prod.sh"
    assert script.is_file(), "scripts/prod.sh absent"
    assert os.access(script, os.X_OK), "scripts/prod.sh n'est pas exécutable"
    subprocess.run(["bash", "-n", str(script)], check=True, timeout=10)
    text = script.read_text(encoding="utf-8")
    assert "SALON_ENV=prod" in text
    assert "instance/salon.db" in text
    assert "SALON_COOKIE_SECURE" in text
    assert "gunicorn.conf.py" in text
    assert "HUP" in text and "TERM" in text


def test_requirements_txt_epingle_gunicorn_27_0_1():
    req = ROOT / "requirements.txt"
    assert req.is_file(), "requirements.txt absent"
    lignes = [
        l.strip()
        for l in req.read_text(encoding="utf-8").splitlines()
        if l.strip() and not l.strip().startswith("#")
    ]
    assert "gunicorn==27.0.1" in lignes


def _creer_source_catalogue(path: Path) -> str:
    import hashlib
    import sqlite3

    schema = (ROOT / "salon" / "adapters" / "sqlite" / "schema.sql").read_text(
        encoding="utf-8"
    )
    conn = sqlite3.connect(path)
    conn.executescript(schema)
    conn.executemany(
        "INSERT INTO services (id, name, duration_min, price_cents) VALUES (?, ?, ?, ?)",
        [(1, "Coupe", 30, 3500), (6, "Coupe parisien", 60, 5000)],
    )
    conn.executemany(
        "INSERT INTO stylists (id, name, active) VALUES (?, ?, ?)",
        [(1, "Camille", 1), (2, "Ancienne", 0)],
    )
    conn.executemany(
        "INSERT INTO opening_hours (weekday, start_min, end_min) VALUES (?, ?, ?)",
        [(0, 540, 750), (5, 840, 1140)],
    )
    conn.execute("INSERT INTO settings (key, value) VALUES ('buffer_min', '15')")
    conn.execute("INSERT INTO settings (key, value) VALUES ('autre_cle', 'ignoree')")
    conn.execute(
        "INSERT INTO blocks (stylist_id, date, start_min, end_min, reason) "
        "VALUES (1, '2027-01-01', 540, 690, 'Test dev')"
    )
    conn.execute(
        "INSERT INTO appointments (code, service_id, stylist_id, date, start_min, "
        "duration_min, client_name, client_phone) "
        "VALUES ('TESTCODE01', 1, 1, '2007-12-25', 600, 30, 'Client Test', '0600000000')"
    )
    conn.execute(
        "INSERT INTO waitlist (code, client_name, client_phone, service_id) "
        "VALUES ('WAITCODE01', 'Attente Test', '0600000001', 1)"
    )
    conn.commit()
    conn.close()
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_init_prod_db_copie_catalogue_sans_donnees_dev(tmp_path):
    import hashlib
    import sqlite3
    import stat

    src = tmp_path / "source_dev.db"
    dst = tmp_path / "prod" / "salon.db"
    src_hash = _creer_source_catalogue(src)

    res = subprocess.run(
        [
            "python3",
            str(ROOT / "scripts" / "init_prod_db.py"),
            "--source",
            str(src),
            "--target",
            str(dst),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        cwd=ROOT,
    )
    assert res.returncode == 0, res.stderr
    assert dst.is_file()
    assert stat.S_IMODE(dst.stat().st_mode) == 0o600

    conn = sqlite3.connect(dst)
    try:
        assert conn.execute(
            "SELECT id, name, duration_min, price_cents FROM services ORDER BY id"
        ).fetchall() == [(1, "Coupe", 30, 3500), (6, "Coupe parisien", 60, 5000)]
        assert conn.execute(
            "SELECT id, name, active FROM stylists ORDER BY id"
        ).fetchall() == [(1, "Camille", 1), (2, "Ancienne", 0)]
        assert conn.execute(
            "SELECT weekday, start_min, end_min FROM opening_hours ORDER BY weekday"
        ).fetchall() == [(0, 540, 750), (5, 840, 1140)]
        assert conn.execute(
            "SELECT value FROM settings WHERE key = 'buffer_min'"
        ).fetchone()[0] == "15"
        # Aucune donnée d'exploitation de dev reprise, aucune autre clé parasite.
        for table in ("appointments", "waitlist", "blocks"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
        assert conn.execute(
            "SELECT COUNT(*) FROM settings WHERE key != 'buffer_min'"
        ).fetchone()[0] == 0
    finally:
        conn.close()

    # La source reste strictement en lecture seule.
    assert hashlib.sha256(src.read_bytes()).hexdigest() == src_hash

    # Second appel : refuse d'écraser la base existante, contenu préservé.
    dst_hash = hashlib.sha256(dst.read_bytes()).hexdigest()
    res2 = subprocess.run(
        [
            "python3",
            str(ROOT / "scripts" / "init_prod_db.py"),
            "--source",
            str(src),
            "--target",
            str(dst),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        cwd=ROOT,
    )
    assert res2.returncode != 0
    assert hashlib.sha256(dst.read_bytes()).hexdigest() == dst_hash


def test_init_prod_db_refuse_source_absente_sans_creer_cible(tmp_path):
    script = ROOT / "scripts" / "init_prod_db.py"
    assert script.is_file(), "scripts/init_prod_db.py absent"
    src = tmp_path / "absente.db"
    dst = tmp_path / "cible.db"
    res = subprocess.run(
        [
            "python3",
            str(script),
            "--source",
            str(src),
            "--target",
            str(dst),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        cwd=ROOT,
    )
    assert res.returncode != 0
    assert not dst.exists()
    message = (res.stderr + res.stdout).lower()
    assert "introuvable" in message or "source" in message


def test_init_prod_db_source_corrompue_message_propre_sans_traceback(tmp_path):
    script = ROOT / "scripts" / "init_prod_db.py"
    assert script.is_file()
    src = tmp_path / "corrompue.db"
    src.write_bytes(b"ceci n'est pas une base SQLite valide du tout\x00\xff")
    dst = tmp_path / "cible_corrompue.db"
    res = subprocess.run(
        ["python3", str(script), "--source", str(src), "--target", str(dst)],
        capture_output=True,
        text=True,
        timeout=30,
        cwd=ROOT,
    )
    assert res.returncode == 2, res.stderr
    assert "Erreur" in res.stderr
    assert "Traceback" not in res.stderr
    assert not dst.exists()


def _sandbox_prod_sh(tmp_path, monkeypatch, port: int) -> Path:
    """Construit un projet minimal isolé dans tmp_path pour tester prod.sh en vrai."""
    import shutil

    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    for rel in ("scripts/prod.sh", "scripts/init_prod_db.py", "gunicorn.conf.py", "wsgi.py"):
        shutil.copy2(ROOT / rel, tmp_path / rel)
    (tmp_path / "instance").mkdir(exist_ok=True)

    poison = tmp_path / "dev_poison.db"
    env_text = (
        "SALON_ENV=dev\n"
        f"SALON_DATABASE={poison}\n"
        "SALON_COOKIE_SECURE=true\n"
        "SALON_SECRET_KEY=secret-bac-a-sable-isole\n"
        f"SALON_PASSWORD_HASH={hash_password('secret-bac-a-sable', iterations=1000)}\n"
    )
    (tmp_path / ".env").write_text(env_text, encoding="utf-8")

    # Base prod pré-créée avec catalogue uniquement via le script du vrai projet
    # (le bac à sable ne contient pas le paquet salon/ ni schema.sql).
    src = tmp_path / "catalogue_src.db"
    _creer_source_catalogue(src)
    init_res = subprocess.run(
        [
            "python3",
            str(ROOT / "scripts" / "init_prod_db.py"),
            "--source",
            str(src),
            "--target",
            str(tmp_path / "instance" / "salon.db"),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert init_res.returncode == 0, init_res.stderr

    # Purge des variables héritées (dont celles chargées dans os.environ par load_dotenv()
    # lors des tests précédents du même processus pytest) : monkeypatch les restaurera
    # automatiquement après le test. Ainsi seul le .env du bac à sable fournit les secrets.
    for var in (
        "SALON_ENV",
        "SALON_DATABASE",
        "SALON_PROD_DATABASE",
        "SALON_SECRET_KEY",
        "SALON_PASSWORD_HASH",
        "SALON_COOKIE_SECURE",
        "SALON_BIND",
        "SALON_HOST",
        "SALON_PORT",
        "PORT",
        "SALON_WORKERS",
        "SALON_GUNICORN_PIDFILE",
        "SALON_START_MAX_LOOPS",
        "SALON_LOG_LEVEL",
        "FORWARDED_ALLOW_IPS",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    monkeypatch.setenv("SALON_BIND", f"127.0.0.1:{port}")
    return tmp_path


def _free_loopback_port() -> int:
    import socket

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def test_prod_sh_protege_un_pid_qui_n_est_pas_gunicorn(tmp_path, monkeypatch):
    import shutil

    monkeypatch.delenv("SALON_GUNICORN_PIDFILE", raising=False)

    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    shutil.copy2(ROOT / "scripts" / "prod.sh", scripts_dir / "prod.sh")
    (tmp_path / "instance").mkdir()

    innocent = subprocess.Popen(["sleep", "30"])
    try:
        pidfile = tmp_path / "instance" / "gunicorn.pid"
        pidfile.write_text(str(innocent.pid), encoding="utf-8")
        script = str(scripts_dir / "prod.sh")

        r_stop = subprocess.run(["bash", script, "stop"], capture_output=True, text=True, timeout=30)
        assert r_stop.returncode == 0
        assert innocent.poll() is None, "stop a tué un processus qui n'est pas Gunicorn !"
        assert not pidfile.exists()

        pidfile.write_text(str(innocent.pid), encoding="utf-8")
        r_reload = subprocess.run(["bash", script, "reload"], capture_output=True, text=True, timeout=30)
        assert r_reload.returncode != 0
        assert innocent.poll() is None

        r_status = subprocess.run(["bash", script, "status"], capture_output=True, text=True, timeout=30)
        assert r_status.returncode == 1
        assert innocent.poll() is None
    finally:
        innocent.terminate()
        innocent.wait(timeout=5)


def test_prod_sh_cycle_complet_isole_ignore_env_dev_et_stop_propre(tmp_path, monkeypatch):
    import signal
    import urllib.error
    import urllib.parse
    import urllib.request

    port = _free_loopback_port()
    sandbox = _sandbox_prod_sh(tmp_path, monkeypatch, port)
    script = str(sandbox / "scripts" / "prod.sh")
    base_url = f"http://127.0.0.1:{port}"

    r_start = subprocess.run(
        ["bash", script, "start"], capture_output=True, text=True, timeout=60, cwd=ROOT
    )
    master_pid = None
    try:
        assert r_start.returncode == 0, f"{r_start.stdout}\n{r_start.stderr}"
        assert "No such file or directory" not in r_start.stderr
        assert (sandbox / "instance" / "gunicorn.log").is_file()

        pidfile = sandbox / "instance" / "gunicorn.pid"
        master_pid = int(pidfile.read_text().strip())
        cmdline = Path(f"/proc/{master_pid}/cmdline").read_bytes().decode(errors="replace")
        assert "gunicorn" in cmdline

        # Le .env piégé (SALON_DATABASE=dev_poison.db, SALON_COOKIE_SECURE=true, SALON_ENV=dev)
        # ne doit pas l'emporter sur les exports prod du script.
        assert not (sandbox / "dev_poison.db").exists()

        # Cookie CSRF sans Secure (prod.sh a forcé SALON_COOKIE_SECURE=false).
        r_login_page = urllib.request.urlopen(f"{base_url}/salon/connexion", timeout=5)
        assert r_login_page.status == 200
        cookies = r_login_page.headers.get_all("Set-Cookie") or []
        csrf_cookies = [c for c in cookies if c.startswith("salon_csrf=")]
        assert csrf_cookies and all("Secure" not in c for c in csrf_cookies)
        csrf_value = csrf_cookies[0].split(";", 1)[0].split("=", 1)[1]

        # Login complet avec le hash présent uniquement dans le .env du bac à sable.
        body = urllib.parse.urlencode(
            {"password": "secret-bac-a-sable", "csrf_token": csrf_value}
        ).encode()
        req = urllib.request.Request(
            f"{base_url}/salon/connexion",
            data=body,
            headers={"Cookie": f"salon_csrf={csrf_value}"},
        )
        r_login = urllib.request.urlopen(req, timeout=5)
        assert r_login.status == 200
        session_cookies = [
            c for c in (r_login.headers.get_all("Set-Cookie") or []) if c.startswith("session=")
        ]
        assert session_cookies and all("Secure" not in c for c in session_cookies)

        r_status = subprocess.run(["bash", script, "status"], capture_output=True, text=True, timeout=30)
        assert r_status.returncode == 0, r_status.stdout + r_status.stderr
        assert str(sandbox / "instance" / "salon.db") in r_status.stdout
        assert "dev_poison.db" not in r_status.stdout

        r_stop = subprocess.run(["bash", script, "stop"], capture_output=True, text=True, timeout=60)
        assert r_stop.returncode == 0, r_stop.stdout + r_stop.stderr
        assert not pidfile.exists()
        proc_dir = Path(f"/proc/{master_pid}")
        if proc_dir.exists():
            stat = subprocess.run(
                ["ps", "-o", "stat=", "-p", str(master_pid)], capture_output=True, text=True
            ).stdout.strip()
            assert stat.startswith("Z"), f"Master {master_pid} encore vivant ({stat})"
        with pytest.raises(urllib.error.URLError):
            urllib.request.urlopen(f"{base_url}/", timeout=2)
        master_pid = None
    finally:
        subprocess.run(["bash", script, "stop"], capture_output=True, timeout=60)
        if master_pid is not None and Path(f"/proc/{master_pid}").exists():
            try:
                os.kill(master_pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def test_prod_sh_timeout_demarrage_nettoie_le_processus_lance(tmp_path, monkeypatch):
    """Si le lancé ne répond jamais HTTP, start doit échouer ET tuer le processus qu'il a créé."""
    import shutil
    import uuid

    marker = f"gunicorn-faux-bloque-{uuid.uuid4().hex[:8]}"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    shutil.copy2(ROOT / "scripts" / "prod.sh", scripts_dir / "prod.sh")
    shutil.copy2(ROOT / "gunicorn.conf.py", tmp_path / "gunicorn.conf.py")
    shutil.copy2(ROOT / "wsgi.py", tmp_path / "wsgi.py")
    (tmp_path / "instance").mkdir()
    (tmp_path / ".env").write_text(
        "SALON_SECRET_KEY=dummy\nSALON_PASSWORD_HASH=dummy\n", encoding="utf-8"
    )
    src = tmp_path / "src.db"
    _creer_source_catalogue(src)
    subprocess.run(
        [
            "python3",
            str(ROOT / "scripts" / "init_prod_db.py"),
            "--source",
            str(src),
            "--target",
            str(tmp_path / "instance" / "salon.db"),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )

    # Faux serveur Python : nom de script contenant "gunicorn" et le marqueur unique,
    # cmdline Python réel (pas d'exec -a qui casse le multicall coreutils sous Termux).
    fake_server_py = tmp_path / f"faux_{marker}.py"
    fake_server_py.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
    real_python3 = shutil.which("python3")
    fake_py = bin_dir / "python3"
    fake_py.write_text(
        "#!/usr/bin/env bash\n"
        'if [[ "$*" == *"--check-config"* ]]; then exit 0; fi\n'
        f'if [[ "$*" == *"-m gunicorn"* ]]; then exec "{real_python3}" "{fake_server_py}"; fi\n'
        f'exec "{real_python3}" "$@"\n',
        encoding="utf-8",
    )
    fake_py.chmod(0o755)

    port = _free_loopback_port()
    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    env["SALON_BIND"] = f"127.0.0.1:{port}"
    env["SALON_START_MAX_LOOPS"] = "4"  # 4 × 0,5 s = 2 s de timeout au lieu de 15 s
    env.pop("SALON_COOKIE_SECURE", None)

    def _marker_procs() -> list[int]:
        found = []
        for proc_dir in Path("/proc").iterdir():
            if not proc_dir.name.isdigit():
                continue
            try:
                raw = (proc_dir / "cmdline").read_bytes()
            except OSError:
                continue
            if marker.encode() in raw and b"python3" in raw.split(b"\0")[0]:
                found.append(int(proc_dir.name))
        return found

    try:
        res = subprocess.run(
            ["bash", str(tmp_path / "scripts" / "prod.sh"), "start"],
            capture_output=True,
            text=True,
            timeout=40,
            cwd=tmp_path,
            env=env,
        )
        assert res.returncode != 0
        assert "n'a pas répondu 200" in res.stderr, f"{res.stdout}\n{res.stderr}"
        leaked = _marker_procs()
        assert not leaked, f"Processus orphelins laissés après timeout de start : {leaked}"
    finally:
        for pid in _marker_procs():
            try:
                os.kill(pid, 9)
            except ProcessLookupError:
                pass


def _write_prod_functions_only(tmp_path: Path) -> Path:
    """Extrait uniquement les définitions/fonctions de prod.sh (sans la ligne `case` finale)."""
    text = (ROOT / "scripts" / "prod.sh").read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    cut = next(
        (i for i, line in enumerate(lines) if line.startswith("case ")),
        len(lines),
    )
    out = tmp_path / "prod_functions.sh"
    out.write_text("".join(lines[:cut]), encoding="utf-8")
    return out


def test_prod_sh_http_code_renvoie_000_exact_quand_port_ferme(tmp_path):
    fn_file = _write_prod_functions_only(tmp_path)
    port = _free_loopback_port()  # rien ne doit écouter dessus
    cmd = f'source "{fn_file}"; cd "{tmp_path}"; HEALTH_URL="http://127.0.0.1:{port}/"; http_code'
    res = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=15)
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip() == "000", f"http_code a renvoyé {res.stdout.strip()!r} au lieu de '000'"


def test_prod_sh_read_pid_rejette_contenu_invalide_et_accepte_entier_propre(tmp_path):
    fn_file = _write_prod_functions_only(tmp_path)
    pidfile = tmp_path / "test.pid"

    pidfile.write_text("12\n34\n", encoding="utf-8")
    cmd = f'source "{fn_file}"; cd "{tmp_path}"; PIDFILE="{pidfile}"; read_pid || true'
    res = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=15)
    assert res.stdout.strip() == "", f"read_pid a fusionné les chiffres : {res.stdout.strip()!r}"

    pidfile.write_text("  4242  \n", encoding="utf-8")
    cmd2 = f'source "{fn_file}"; cd "{tmp_path}"; PIDFILE="{pidfile}"; read_pid'
    res2 = subprocess.run(["bash", "-c", cmd2], capture_output=True, text=True, timeout=15)
    assert res2.returncode == 0, res2.stderr
    assert res2.stdout.strip() == "4242"


def _proc_stat_info(pid: int) -> tuple[str, int] | None:
    try:
        raw = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except OSError:
        return None
    rest = raw.rsplit(")", 1)[1].split()
    return rest[0], int(rest[1])


def _proc_cmdline_args(pid: int) -> list[str]:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return []
    return [a.decode("utf-8", errors="replace") for a in raw.split(b"\0") if a]


def _is_real_gunicorn_proc(pid: int) -> bool:
    info = _proc_stat_info(pid)
    if info is None or info[0] == "Z":
        return False
    args = _proc_cmdline_args(pid)
    return ("-m" in args and "gunicorn" in args) or (
        bool(args) and Path(args[0]).name == "gunicorn"
    )


def _children_gunicorn_pids(master_pid: int) -> list[int]:
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        info = _proc_stat_info(pid)
        if info is None or info[0] == "Z" or info[1] != master_pid:
            continue
        if _is_real_gunicorn_proc(pid):
            found.append(pid)
    return sorted(found)


def _wait_for_workers(master_pid: int, expected: int = 2, timeout_s: float = 10.0) -> list[int]:
    import time

    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        kids = _children_gunicorn_pids(master_pid)
        if len(kids) >= expected:
            return kids
        time.sleep(0.2)
    return _children_gunicorn_pids(master_pid)


def test_prod_sh_ne_tue_jamais_un_worker_ni_un_pid_non_gunicorn(tmp_path, monkeypatch):
    port = _free_loopback_port()
    sandbox = _sandbox_prod_sh(tmp_path, monkeypatch, port)
    script = str(sandbox / "scripts" / "prod.sh")
    fn_file = _write_prod_functions_only(tmp_path)
    pidfile = sandbox / "instance" / "gunicorn.pid"
    master_pid = None

    # Processus non-Gunicorn qui contient le mot « gunicorn » dans ses arguments.
    fake_named = subprocess.Popen(
        ["python3", "-c", "import time; time.sleep(30)", "gunicorn"]
    )
    try:
        r_start = subprocess.run(
            ["bash", script, "start"], capture_output=True, text=True, timeout=60, cwd=ROOT
        )
        assert r_start.returncode == 0, f"{r_start.stdout}\n{r_start.stderr}"
        master_pid = int(pidfile.read_text().strip())
        workers = _wait_for_workers(master_pid)
        assert workers, "Aucun worker Gunicorn trouvé dans le bac à sable"
        worker_pid = workers[0]

        # 1) is_gunicorn_master ne doit reconnaître que le master, pas le leurre ni le worker.
        cmd = (
            f'source "{fn_file}"; cd "{sandbox}"; '
            f'is_gunicorn_master "$1"'
        )
        assert subprocess.run(["bash", "-c", cmd, "_", str(master_pid)], timeout=10).returncode == 0
        r_fake = subprocess.run(["bash", "-c", cmd, "_", str(fake_named.pid)], capture_output=True, timeout=10)
        assert r_fake.returncode != 0, "is_gunicorn_master a accepté un python -c non-Gunicorn"
        r_worker = subprocess.run(["bash", "-c", cmd, "_", str(worker_pid)], capture_output=True, timeout=10)
        assert r_worker.returncode != 0, "is_gunicorn_master a accepté un PID de worker"

        # 2) stop avec un PIDFILE contenant le PID d'un worker ne doit tuer NI le worker NI laisser
        #    le master vivant en prétendant que tout est arrêté : il doit refuser (code != 0).
        pidfile.write_text(str(worker_pid), encoding="utf-8")
        r_stop = subprocess.run(["bash", script, "stop"], capture_output=True, text=True, timeout=30)
        assert r_stop.returncode != 0, f"stop a accepté un PID de worker : {r_stop.stdout}"
        assert _proc_stat_info(worker_pid) is not None and _proc_stat_info(worker_pid)[0] != "Z", (
            "Le worker a été tué alors que stop visait un PID de worker (le master le remplacerait) !"
        )
        assert _proc_stat_info(master_pid) is not None and _proc_stat_info(master_pid)[0] != "Z"

        # 3) stop avec le vrai PID du master arrête bien le master et ses workers.
        pidfile.write_text(str(master_pid), encoding="utf-8")
        r_stop_ok = subprocess.run(["bash", script, "stop"], capture_output=True, text=True, timeout=60)
        assert r_stop_ok.returncode == 0, r_stop_ok.stdout + r_stop_ok.stderr
        info_after = _proc_stat_info(master_pid)
        assert info_after is None or info_after[0] == "Z", f"Master encore vivant : {info_after}"
        for wp in workers:
            w_info = _proc_stat_info(wp)
            assert w_info is None or w_info[0] == "Z", f"Worker {wp} resté vivant après stop : {w_info}"
        master_pid = None
    finally:
        if fake_named.poll() is None:
            fake_named.terminate()
            try:
                fake_named.wait(timeout=5)
            except subprocess.TimeoutExpired:
                fake_named.kill()
        subprocess.run(["bash", script, "stop"], capture_output=True, timeout=60)
        # Secours anti-fuite dans le bac à sable uniquement.
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            try:
                raw = (entry / "cmdline").read_bytes()
            except OSError:
                continue
            if str(sandbox).encode() in raw and b"gunicorn" in raw and b"-m" in raw:
                try:
                    os.kill(pid, 9)
                except ProcessLookupError:
                    pass


def test_prod_sh_reload_reussit_avec_loglevel_warning_et_remplace_workers(tmp_path, monkeypatch):
    import urllib.request

    port = _free_loopback_port()
    sandbox = _sandbox_prod_sh(tmp_path, monkeypatch, port)
    monkeypatch.setenv("SALON_LOG_LEVEL", "warning")
    script = str(sandbox / "scripts" / "prod.sh")
    pidfile = sandbox / "instance" / "gunicorn.pid"
    master_pid = None

    try:
        r_start = subprocess.run(
            ["bash", script, "start"], capture_output=True, text=True, timeout=60, cwd=ROOT
        )
        assert r_start.returncode == 0, f"{r_start.stdout}\n{r_start.stderr}"
        master_pid = int(pidfile.read_text().strip())
        workers_before = _wait_for_workers(master_pid)
        assert workers_before

        log_text = (sandbox / "instance" / "gunicorn.log").read_text(encoding="utf-8", errors="replace")
        assert "Booting worker with pid" not in log_text, (
            "Le log devrait être en niveau warning sans ligne INFO 'Booting worker with pid' "
            "pour que ce test prouve que reload ne dépend pas de ce log."
        )

        r_reload = subprocess.run(["bash", script, "reload"], capture_output=True, text=True, timeout=45)
        assert r_reload.returncode == 0, f"{r_reload.stdout}\n{r_reload.stderr}"

        import time

        deadline = time.monotonic() + 8
        workers_after = []
        while time.monotonic() < deadline:
            workers_after = _children_gunicorn_pids(master_pid)
            if workers_after and set(workers_after).isdisjoint(set(workers_before)):
                break
            time.sleep(0.2)
        assert workers_after, "Aucun worker après reload"
        assert set(workers_after).isdisjoint(set(workers_before)), (
            f"Les workers n'ont pas été remplacés : avant={workers_before}, après={workers_after}"
        )
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as resp:
            assert resp.status == 200

        r_stop = subprocess.run(["bash", script, "stop"], capture_output=True, text=True, timeout=60)
        assert r_stop.returncode == 0, r_stop.stdout + r_stop.stderr
        master_pid = None
    finally:
        subprocess.run(["bash", script, "stop"], capture_output=True, timeout=60)
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            try:
                raw = (entry / "cmdline").read_bytes()
            except OSError:
                continue
            if str(sandbox).encode() in raw and b"gunicorn" in raw and b"-m" in raw:
                try:
                    os.kill(pid, 9)
                except ProcessLookupError:
                    pass


def test_init_prod_db_chemin_avec_caracteres_speciaux_uri(tmp_path):
    src = tmp_path / "catalogue ?prod#1.db"
    _creer_source_catalogue(src)
    dst = tmp_path / "cible_speciale.db"

    res = subprocess.run(
        ["python3", str(ROOT / "scripts" / "init_prod_db.py"), "--source", str(src), "--target", str(dst)],
        capture_output=True,
        text=True,
        timeout=30,
        cwd=ROOT,
    )
    assert res.returncode == 0, res.stderr
    import sqlite3

    conn = sqlite3.connect(str(dst))
    names = [r[0] for r in conn.execute("SELECT name FROM services ORDER BY id").fetchall()]
    conn.close()
    assert names == ["Coupe", "Coupe parisien"]


def _load_init_prod_db_module():
    spec = importlib.util.spec_from_file_location(
        "init_prod_db_test_mod", ROOT / "scripts" / "init_prod_db.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_init_prod_db_rollback_nettoyage_complet_si_erreur_insertion(tmp_path, monkeypatch):
    import sqlite3

    src = tmp_path / "source_ok.db"
    dst = tmp_path / "sous_dossier" / "cible.db"
    _creer_source_catalogue(src)
    mod = _load_init_prod_db_module()

    real_read = mod.read_catalog

    def read_then_corrupt_catalog(source):
        cat = real_read(source)
        # Viole CHECK (active IN (0, 1)) APRÈS l'insertion réussie des services.
        cat["stylists"] = [(1, "Styliste invalide", 99)]
        return cat

    monkeypatch.setattr(mod, "read_catalog", read_then_corrupt_catalog)
    with pytest.raises(sqlite3.DatabaseError):
        mod.init_prod_db(src, dst)

    assert not dst.exists(), "La base cible partielle n'a pas été supprimée après l'erreur"
    for suffix in ("-journal", "-wal", "-shm"):
        assert not Path(str(dst) + suffix).exists(), f"Fichier annexe résiduel : {dst}{suffix}"


def test_init_prod_db_erreur_os_message_propre_sans_traceback(tmp_path):
    src = tmp_path / "source_ok.db"
    _creer_source_catalogue(src)
    locked_dir = tmp_path / "verrouille"
    locked_dir.mkdir()
    locked_dir.chmod(0o555)
    dst = locked_dir / "impossible.db"
    try:
        res = subprocess.run(
            ["python3", str(ROOT / "scripts" / "init_prod_db.py"), "--source", str(src), "--target", str(dst)],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=ROOT,
        )
        assert res.returncode == 2, f"Attendu code 2, reçu {res.returncode} : {res.stderr}"
        assert "Erreur" in res.stderr
        assert "Traceback" not in res.stderr
        assert not dst.exists()
    finally:
        locked_dir.chmod(0o755)
