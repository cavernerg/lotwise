"""Was ohne Sitzung erreichbar ist, als feste Liste: jede registrierte Route mit jeder Methode, jede Datei der Oberfläche und
einige Fallen. Kommt eine Route oder Datei dazu, die offen ist, wird dieser Test rot, bis sie hier bewusst eingetragen ist.
Offen sind nur die Anmeldung, /healthz und die statische Hülle der Oberfläche (Skripte, Stylesheet, Symbole, Manifest); sie ist
für jeden gleich, setzt keine Cookies und trägt dieselben Sicherheits-Kopfzeilen wie jede Antwort."""
import re

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise.web.app import OBERFLAECHE
from tests.test_web_schutz import BASIS, _kopf_ok, api_routen

OFFEN = {
    # Anmeldung (web/routen_anmeldung.py)
    ("GET", "/api/anmeldung/zustand"), ("POST", "/api/anmeldung/einrichten"), ("POST", "/api/anmeldung/lokal"),
    ("POST", "/api/anmeldung/abmelden"), ("POST", "/api/anmeldung/oidc/start"), ("GET", "/api/anmeldung/oidc/rueckruf"),
    ("GET", "/anmeldung/lizenz.txt"), ("GET", "/healthz"),
    # Seiten der Anmeldung
    ("GET", "/anmeldung/"), ("HEAD", "/anmeldung/"), ("GET", "/anmeldung/*"), ("HEAD", "/anmeldung/*"),
    ("POST", "/anmeldung/*"), ("PUT", "/anmeldung/*"), ("DELETE", "/anmeldung/*"),   # nur bis zur Oberfläche: 405
    # statische Hülle der Oberfläche
    ("GET", "/js/*.js"), ("HEAD", "/js/*.js"),
    *((m, p) for m in ("GET", "HEAD") for p in ("/app.css", "/manifest.webmanifest", "/favicon.svg", "/symbol.svg", "/symbol-32.png",
                                               "/symbol-180.png", "/symbol-192.png", "/symbol-512.png")),
}
# Ohne Browser-Sitzung erreichbar, aber nicht offen: der KI-Zugang. Programme auf dem Rechner des Nutzers haben keine Sitzung,
# sie weisen sich bei jeder Anfrage mit einem Zugangsschlüssel aus (lotwise/ki/zugang.py). Ohne gültigen Schlüssel kommt für jede
# Methode 401 ohne Inhalt, nie eine Umleitung zur Anmeldung; ohne angelegten und erlaubten Schlüssel bleibt der Weg eines Kontos zu.
# Unter /mcp/datei/… gilt statt des Schlüssels eine einmalige, kurz gültige Adresse; eine unbekannte gibt es nicht (404).
EIGENER_SCHLUESSEL = {"/mcp": 401, "/mcp/datei": 401, "/mcp/datei/unbekannt": 404}
HUELLE = {p for m, p in OFFEN if not p.startswith(("/api/", "/anmeldung/", "/healthz"))}


def _schluessel(methode, pfad):
    if re.fullmatch(r"/js/[a-z0-9_/]+\.js", pfad):
        return methode, "/js/*.js"
    if pfad.startswith("/anmeldung/") and pfad != "/anmeldung/" and not pfad.startswith("/anmeldung/lizenz"):
        return methode, "/anmeldung/*"
    return methode, pfad


@pytest.fixture
def env(tmp_path):
    return ms.umgebung(tmp_path, muster=False, basis_url=BASIS)


@pytest.fixture
def client(env):
    with TestClient(ms.app(env), base_url=BASIS) as c:
        yield c


def _ziele(client):
    ziele = set()
    for r in api_routen(client.app):
        ziele |= {(m, re.sub(r"\{[^}]+\}", "1", r.path)) for m in r.methods}
    for datei in OBERFLAECHE.rglob("*"):
        if datei.is_file():
            pfad = "/" + datei.relative_to(OBERFLAECHE).as_posix()
            ziele |= {(m, pfad) for m in ("GET", "HEAD", "POST", "PUT", "DELETE")}
    ziele |= {(m, p) for m in ("GET", "HEAD") for p in (
        "/", "/index.html", "/anmeldung/", "/js/", "/js/gibt_es_nicht.js", "/js/app.js.map", "/js/App.js", "/app.css/", "/js//app.js",
        "/js/a/b/c.js", "/api/js/app.js", "/x/js/app.js", "/manifest.json", "/healthz", "/api/status", "/api/depot")}
    return ziele


def test_ohne_sitzung_offen_nur_die_feste_liste(client):
    ziele = _ziele(client)
    assert len(ziele) > 200
    offen, gesehen = set(), set()
    for methode, pfad in sorted(ziele):
        r = client.request(methode, pfad, headers={"Origin": BASIS}, follow_redirects=False)
        _kopf_ok(r, pfad.startswith("/api/"))                       # Sicherheits-Kopfzeilen auf jeder Antwort, offen oder nicht
        if r.status_code in (401, 303):
            assert r.content == b"" and (r.status_code == 401 or r.headers["location"] == "/anmeldung/"), (methode, pfad)
            continue
        offen.add((methode, pfad))
        gesehen.add(_schluessel(methode, pfad))
        if methode not in ("GET", "HEAD") and not pfad.startswith("/api/"):
            assert r.status_code == 405, (methode, pfad, r.status_code)
    assert gesehen - OFFEN == set(), sorted(gesehen - OFFEN)       # nichts offen, was nicht in der Liste steht
    assert OFFEN - gesehen == set(), sorted(OFFEN - gesehen)       # die Liste ist nicht größer als nötig
    # die Hülle: jede Datei der Oberfläche unter /js/ und die genannten Dateien, nur lesend, nie index.html
    js = {"/" + d.relative_to(OBERFLAECHE).as_posix() for d in (OBERFLAECHE / "js").rglob("*.js")}
    assert {("GET", p) for p in js} <= offen
    for m, p in offen:
        if p in js or p in HUELLE:
            assert m in ("GET", "HEAD")


def test_huelle_gleich_fuer_jeden_ohne_cookie(client, env):
    """Die Hülle ist für jeden dieselbe Datei: mit und ohne Anmeldung gleiche Bytes, kein Cookie, Neuprüfung erzwungen."""
    k = ms.kopfzeilen(env, schreibend=False)
    for pfad in sorted(HUELLE - {"/js/*.js"}) + ["/js/app.js", "/js/texte.js", "/js/ui/rahmen.js"]:
        ohne, mit = client.get(pfad), client.get(pfad, headers=k)
        assert ohne.status_code == mit.status_code == 200, pfad
        assert ohne.content == mit.content, pfad
        assert "set-cookie" not in ohne.headers, pfad
        assert ohne.headers["cache-control"] == "no-cache", pfad
        _kopf_ok(ohne, False)


@pytest.mark.parametrize("pfad", ["/", "/index.html", "/api/status", "/api/depot", "/api/dokumente", "/js/", "/js/app.js.map"])
def test_ohne_sitzung_weiter_geschlossen(client, pfad):
    r = client.get(pfad, follow_redirects=False)
    assert r.status_code in (401, 303) and r.content == b""


@pytest.mark.parametrize("pfad", sorted(EIGENER_SCHLUESSEL))
def test_ki_zugang_nur_mit_schluessel(client, env, pfad):
    """Auch eine gültige Browser-Sitzung öffnet ihn nicht."""
    for kopf in ({}, {"Origin": BASIS}, ms.kopfzeilen(env), {"Authorization": "Bearer lw_" + "a" * 52}):
        for m in ("GET", "HEAD", "POST", "PUT", "DELETE", "OPTIONS"):
            r = client.request(m, pfad, headers=kopf, follow_redirects=False)
            assert r.status_code == EIGENER_SCHLUESSEL[pfad] and r.content == b"", (m, kopf, r.status_code)
            assert r.headers["cache-control"] == "no-store" and "location" not in r.headers


def test_kein_weiterer_weg_neben_den_api_routen(client):
    """Alles, was keine API-Route ist: der KI-Zugang und die statische Oberfläche, sonst nichts."""
    from fastapi.routing import APIRoute
    andere = {r.path for r in client.app.routes if not isinstance(r, APIRoute) and not hasattr(r, "original_router")}
    assert andere == {"/mcp", "/mcp/datei", "/mcp/datei/{adresse}", ""}
