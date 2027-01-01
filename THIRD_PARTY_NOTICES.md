# Mentions de tiers — Application de rendez-vous salon de coiffure

Licences vérifiées le **2026-12-30** (et htmx / Tailwind revérifiés le **2027-01-01**) sur les fichiers `LICENSE` officiels épinglés aux versions indiquées.
Règle validée (Option A + A1) : licences permissives autorisées pour l'infrastructure (BSD-2/3-Clause, 0BSD, domaine public SQLite, PSF-2.0 stdlib) ; **filtre strict MIT ou Apache-2.0 pour les extraits de code repris et les dépendances optionnelles** ; `requests`/`certifi` exclus du runtime.

---

## 1. Licence MIT — texte intégral

> The MIT License (MIT)
>
> Permission is hereby granted, free of charge, to any person obtaining a copy
> of this software and associated documentation files (the "Software"), to deal
> in the Software without restriction, including without limitation the rights
> to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
> copies of the Software, and to permit persons to whom the Software is
> furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in all
> copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
> IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
> FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
> AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
> LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
> OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
> SOFTWARE.

| Composant | Version | Copyright | Source `LICENSE` |
|---|---|---|---|
| Blinker | 1.9.0 | `Copyright 2010 Jason Kirtland` | `https://raw.githubusercontent.com/pallets-eco/blinker/1.9.0/LICENSE.txt` |
| Tailwind CSS (`tailwindcss` + `@tailwindcss/node`, CSS compilé localement) | 4.0.14 | `Copyright (c) Tailwind Labs, Inc.` | `https://github.com/tailwindlabs/tailwindcss/blob/v4.0.14/LICENSE` (texte intégral dans `LICENSES/Tailwind-MIT.txt`) |
| Flask-Login | 0.6.3 | `Copyright (c) 2011 Matthew Frazier` | `https://raw.githubusercontent.com/maxcountryman/flask-login/0.6.3/LICENSE` |
| pytest (dev/test) | 9.2.0 | `Copyright (c) 2004 Holger Krekel and others` | `https://raw.githubusercontent.com/pytest-dev/pytest/9.2.0/LICENSE` |
| iniconfig (transitive pytest) | 2.3.1 | `Copyright (c) 2010 - 2023 Holger Krekel and others` | `https://raw.githubusercontent.com/pytest-dev/iniconfig/v2.3.1/LICENSE` |
| pluggy (transitive pytest) | 1.7.0 | `Copyright (c) 2015 holger krekel (rather uses bitbucket/hpk42)` | `https://raw.githubusercontent.com/pytest-dev/pluggy/1.7.0/LICENSE` |
| **Extrait 3 — `opengeos/GeoLibre`** (`token_digest`, `secrets.token_urlsafe(32)`) | commit `395a3ba3858aaaa34e9902f33ea39eafeac5f43e` | `Copyright (c) 2026 Qiusheng Wu` | `https://raw.githubusercontent.com/opengeos/GeoLibre/395a3ba3858aaaa34e9902f33ea39eafeac5f43e/LICENSE` |
| **Extrait 4 — `litestar-org/litestar`** (`generate_csrf_hash`, `generate_csrf_token`, `compare_digest`) | commit `8595ffa467352c02031883f39fc80792a3bdc5eb` | `Copyright (c) 2021, 2022, 2023, 2024, 2025, 2026 Litestar Org.` | `https://raw.githubusercontent.com/litestar-org/litestar/8595ffa467352c02031883f39fc80792a3bdc5eb/LICENSE` |

**Adaptation des extraits (exigence MIT de conservation de la notice)** :
- Extrait 3 : `backend/geolibre_server_api/geolibre_server_api/auth.py`, fonctions `token_digest` (L156–158) et émission `secrets.token_urlsafe(32)` (L882–895) → adapté en fonctions pures du domaine (`salon/domain`), sans SQLAlchemy. Modifié le 2026-12-30.
- Extrait 4 : `litestar/middleware/_internal/csrf.py`, fonctions `generate_csrf_hash` / `generate_csrf_token` (L38–62) et vérification `compare_digest` (L229–241) → fonctions pures reprises, vérification réécrite dans un `before_request`/`after_request` Flask, sans middleware ASGI Litestar. Modifié le 2026-12-30.

---

## 2. Licence Apache-2.0

Texte intégral : `https://www.apache.org/licenses/LICENSE-2.0` ; fichiers `LICENSE` vérifiés aux URL ci-dessous. À joindre intégralement en cas de distribution à des tiers.

| Composant | Version / commit | Attribution | Source `LICENSE` |
|---|---|---|---|
| **Extraits 1 et 2 — `adamspd/django-appointment`** (`exclude_unavailable_slots` L395–422, `calculate_slots` L48–72, `calculate_staff_slots` L95–104) | commit `6b8af421eaba51256016fe796af95ac6eb2f5fa9` | `Copyright 2023 Adams PIERRE DAVID` ; auteur du fichier : `Author: Adams Pierre David` | `https://raw.githubusercontent.com/adamspd/django-appointment/6b8af421eaba51256016fe796af95ac6eb2f5fa9/LICENSE` |
| `packaging` (transitive pytest, **branche Apache-2.0 choisie**) | 26.4 | `This software is made available under the terms of *either* of the licenses found in LICENSE.APACHE or LICENSE.BSD.` | `https://raw.githubusercontent.com/pypa/packaging/26.4/LICENSE` et `.../LICENSE.APACHE` |

**Exigence Apache-2.0 art. 4(b) — modifications déclarées** : `appointment/utils/db_helpers.py` (nom exact : `appointment/utils/db_helpers.py`) est **modifié le 2026-12-30** : retrait des dépendances Django ORM (`Appointment`, `WorkingHours`, `StaffMember`), adaptation de l'arithmétique à des objets de domaine Python purs et à SQLite, ajout d'une transaction `BEGIN IMMEDIATE` côté adaptateur pour la concurrence, convention horaire unique. Liens exacts du code source :
- `https://github.com/adamspd/django-appointment/blob/6b8af421eaba51256016fe796af95ac6eb2f5fa9/appointment/utils/db_helpers.py#L395-L422`
- `https://github.com/adamspd/django-appointment/blob/6b8af421eaba51256016fe796af95ac6eb2f5fa9/appointment/utils/db_helpers.py#L48-L72`
- `https://github.com/adamspd/django-appointment/blob/6b8af421eaba51256016fe796af95ac6eb2f5fa9/appointment/utils/db_helpers.py#L95-L104`

Fichier `NOTICE` absent vérifié au SHA (HTTP 404). `packaging 26.4` est distribué sous `Apache-2.0 OR BSD-2-Clause` et **utilisé ici sous les termes de la licence Apache-2.0**.

---

## 3. Licence BSD-3-Clause — texte des clauses

> Redistribution and use in source and binary forms, with or without
> modification, are permitted provided that the following conditions are
> met:
>
> 1.  Redistributions of source code must retain the above copyright
>     notice, this list of conditions and the following disclaimer.
>
> 2.  Redistributions in binary form must reproduce the above copyright
>     notice, this list of conditions and the following disclaimer in the
>     documentation and/or other materials provided with the distribution.
>
> 3.  Neither the name of the copyright holder nor the names of its
>     contributors may be used to endorse or promote products derived from
>     this software without specific prior written permission.
>
> THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
> "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
> LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A
> PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
> HOLDER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
> SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED
> TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR
> PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF
> LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING
> NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
> SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

| Composant | Version | Copyright | Source `LICENSE` |
|---|---|---|---|
| Flask | 3.1.3 | `Copyright 2010 Pallets` | `https://raw.githubusercontent.com/pallets/flask/3.1.3/LICENSE.txt` |
| Jinja2 | 3.1.6 | `Copyright 2007 Pallets` | `https://raw.githubusercontent.com/pallets/jinja/3.1.6/LICENSE.txt` |
| Werkzeug | 3.1.9 | `Copyright 2007 Pallets` | `https://raw.githubusercontent.com/pallets/werkzeug/3.1.9/LICENSE.txt` |
| Click | 8.5.1 | `Copyright 2014 Pallets` | `https://raw.githubusercontent.com/pallets/click/8.5.1/LICENSE.txt` |
| itsdangerous | 2.2.0 | `Copyright 2011 Pallets` | `https://raw.githubusercontent.com/pallets/itsdangerous/2.2.0/LICENSE.txt` |
| MarkupSafe | 3.0.4 | `Copyright 2010 Pallets` | `https://raw.githubusercontent.com/pallets/markupsafe/3.0.4/LICENSE.txt` |

*Ne pas copier les icônes du debugger Werkzeug (`ICON_LICENSE.md`, CC-BY-2.5/3.0) ; debugger désactivé en production (`debug=False`).*

## 4. Licence BSD-2-Clause (dev/test)

`Pygments 2.21.0` — `Copyright (c) 2006-2022 by the respective authors (see AUTHORS file).` — 2 clauses de redistribution (conservation du copyright/disclaimer en source et binaire) : `https://raw.githubusercontent.com/pygments/pygments/2.21.0/LICENSE` ; liste `AUTHORS` : `https://github.com/pygments/pygments/tree/2.21.0/AUTHORS`.

## 5. 0BSD — htmx 2.0.11

`htmx 2.0.11` — « Zero-Clause BSD », aucune mention légalement obligatoire : `https://raw.githubusercontent.com/bigskysoftware/htmx/v2.0.11/LICENSE`. Crédit volontaire : `htmx 2.0.11 — 0BSD — https://github.com/bigskysoftware/htmx`. Fichier déposé localement dans `static/js/htmx.min.js` (tarball npm `htmx.org-2.0.11.tgz`, empreinte `sha512-Thx/WtpeOQqSrqBCw/A1cwGJGg4UrVa3+sW0GmrM3p4gJgO89ecH4qtbnyzDDWFvBTqjnIMCgELTNt636dtamA==`). Texte `LICENSE` et champ `"license": "0BSD"` de `package.json` revérifiés le **2027-01-01** (`https://raw.githubusercontent.com/bigskysoftware/htmx/v2.0.11/package.json`) ; copie locale dans `LICENSES/HTMX-0BSD.txt`. `htmx.min.js` est chargé localement via `<script src="/static/js/htmx.min.js">`, jamais depuis un CDN.

## 5 bis. MIT — Tailwind CSS 4.0.14 (CSS compilé localement)

`Tailwind CSS 4.0.14` (`@tailwindcss/node@4.0.14`) — licence **MIT**, `Copyright (c) Tailwind Labs, Inc.`, texte intégral en section 1 et dans `LICENSES/Tailwind-MIT.txt` (`https://raw.githubusercontent.com/tailwindlabs/tailwindcss/v4.0.14/packages/tailwindcss/package.json`). Compilation 100 % locale via `scripts/build_css.mjs` → `static/css/style.css` (aucun `cdn.tailwindcss.com`, aucun appel réseau à l'exécution).

## 6. Domaine public — SQLite 3.55.0

« SQLite is in the public domain and does not require a license. » — `https://www.sqlite.org/copyright.html` (aucune mention obligatoire ; crédit conseillé : `SQLite (domaine public) — https://www.sqlite.org/copyright.html`).

## 7. PSF-2.0 — Python et bibliothèque standard

`secrets`, `hashlib`, `hmac`, `sqlite3`, `zoneinfo` relèvent de la Python Software Foundation License Version 2 : `Copyright © 2001 Python Software Foundation; All Rights Reserved` — `https://docs.python.org/3/license.html`.

## 8. Exclus du runtime par l'Option A1

`requests 2.34.2` (Apache-2.0), `certifi 2026.11.20` (MPL-2.0), `idna 3.22` (BSD-3-Clause) ne sont pas utilisés par l'application ; aucun appel HTTP sortant en V1.

## 9. Serveur WSGI de production — Gunicorn 27.0.1 (installé avec accord le 2027-01-01)

`gunicorn 27.0.1` — licence **MIT** (`license_expression: "MIT"` sur PyPI), wheel pur Python `py3-none-any` (263 696 octets, aucune dépendance runtime hors extras) — copyrights repris du fichier `LICENSE` installé (`gunicorn-27.0.1.dist-info/licenses/LICENSE`) : `2009-2026 (c) Benoît Chesneau <benoitc@gunicorn.org>`, `2009-2015 (c) Paul J. Davis <paul.joseph.davis@gmail.com>`.
- Sources : `https://pypi.org/pypi/gunicorn/27.0.1/json` (publié le 2026-11-12, revérifié le 2027-01-01), `https://raw.githubusercontent.com/benoitc/gunicorn/27.0.1/LICENSE` (tag `27.0.1`, commit `e143c8d07f5744f0b6a0cd01afbfd6e40c8b937c`), `https://gunicorn.org/reference/settings/`, `https://gunicorn.org/configure/`, `https://gunicorn.org/signals/`, `https://flask.palletsprojects.com/en/stable/deploying/gunicorn/` (consultés le 2027-01-01).
- Texte de licence : intégral en section 1 et copie locale dans `LICENSES/Gunicorn-MIT.txt`.
- Installation validée par l'utilisateur (Option A) : `python3 -m pip install gunicorn==27.0.1`. Lancement via `scripts/prod.sh` (`gunicorn.conf.py`), workers réglés par `SALON_WORKERS` (défaut 2, adapté à la RAM limitée du téléphone), `preload_app=False`.
