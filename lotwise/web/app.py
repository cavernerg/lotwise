"""FastAPI-App von Lotwise (Paket depot): Konfiguration, Anmeldung je Nutzer, Verbindungen, Routen-Module, statische Oberfläche.

So schließen Routen-Module an:
- Ein Modul `lotwise/web/routen_<name>.py` stellt `router = APIRouter()` bereit und steht in ROUTEN unten. Fehlt die Datei
  oder scheitert ihr Import, bricht der Start ab. Pfade wie in api_formate.md, ganz ausgeschrieben.
- Handler sind normale `def` (laufen im Thread-Pool), nie `async def` mit Datenbankzugriff.
- Jedes Konto hat seinen eigenen Ordner <LOTWISE_PFAD>/nutzer/<id>/ mit depot.sqlite und belege/. Eine Route
  kommt NUR über die Abhängigkeiten unten an Daten, nie über Pfade aus der Konfiguration:
  `nutzer_ = Depends(nutzer)` (schutz.Nutzer: id, name, verwalter, ordner), `belege(nutzer_)` für den Belegordner,
  `con = Depends(lesend)` für reine Lesezugriffe, `con = Depends(schreibend)` für alles, was schreibt (auch
  `buchen.pruefe`, es schreibt probeweise in einen SAVEPOINT). Beides öffnet die Datenbank des angemeldeten Nutzers.
  Über `schreibend` merkt jeder Schreibvorgang, der Bestände oder Stammdaten ändert, die wartenden Belege vor; nach der
  Route stößt `schreibend` den Nachlauf an (nachlauf.py). Eine Route ruft dafür nichts selbst.
- Regel für Verbindungen und Threads: eine Verbindung gehört genau einer Anfrage (bzw. einem Thread), wird nie geteilt
  und am Ende geschlossen. Schreiber desselben Nutzers laufen nacheinander (Sperre je Nutzer, wartet ohne Handler-
  Threads zu belegen), Leser parallel dazu (WAL). Hintergrundarbeiten öffnen je Nutzer ihre eigene Verbindung
  mit `oeffne(app, nutzer_)` und schreiben unter `with schreibsperre(app, nutzer_):`.
- Geschrieben wird nur über `db.schreibe(con, fn)` (direkt oder über kern.*): eine Transaktion, datenstand+1,
  Nachbewertung. Sonst stimmt das ETag von GET /api/depot nicht.
- Konfiguration: `konfig = Depends(konfiguration)` (pfad, basis_url, zeitzone, host, port, version, oberflaeche,
  entwicklung); nur für Allgemeines, nie für Nutzerdaten.
- Anmeldung: `lotwise.konten.einrichten(app)` öffnet beim Start die Konten (app.state.konten, app.state.oidc) und gibt
  `nutzer_aus_anfrage(anfrage) -> schutz.Nutzer | None` zurück, eingesetzt als app.state.nutzer_aus_anfrage. Seiten und
  API der Anmeldung liegen unter /anmeldung/ und /api/anmeldung/ (ohne Anmeldung erreichbar, schreibend weiter nur mit
  passendem Origin). Regeln in schutz.py.
- Fehler: kern.buchen.Fehler und Unterklassen werfen (Ungueltig 400, Regelverstoss 422, Konflikt 409, NichtGefunden 404);
  fehler.py formt die Antwort. Alles andere wird 500 mit Kennnummer. Selbst nie loggen, was Werte enthält.
- Anfrage-JSON: `daten: dict = Body(...)` bzw. `Body(None)` bei optionalem Inhalt; Kaputtes wird 400 `ungueltig`.
- Schutz (Anmeldung, Herkunft, Kopfzeilen, Größen) macht schutz.py vor jeder Route; Routen prüfen das nicht selbst.
  Eigene Content-Security-Policy einer Antwort (PDF: sandbox) bleibt stehen."""
import datetime as dt
import errno
import importlib
import mimetypes
import os
import re
import threading
import time
import zoneinfo
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import anyio
from fastapi import Depends, FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.staticfiles import StaticFiles

import lotwise
from lotwise import db, plaetze, vorrang
from lotwise.kern.buchen import Konflikt, NichtGefunden, Ungueltig
from lotwise.web import abbruch, eingaben, fehler, stoerungen
from lotwise.web.schutz import Nutzer, Schutz

ROUTEN = ("routen_anmeldung", "routen_status", "routen_depot", "routen_buchungen", "routen_papiere", "routen_einstellungen",
          "routen_kurse", "routen_abgleich", "routen_dokumente", "routen_pruefliste", "routen_export", "routen_import",
          "routen_depots", "routen_indizes", "routen_bewegungen", "routen_kontobuchungen", "routen_meldungen", "routen_kurse_tag",
          "routen_ki")
DATENPFAD = Path("/daten")   # Vorgabe für LOTWISE_PFAD im Container; der Entwicklungsschalter arbeitet nie darunter
UMBAU_ABSTAND, UMBAU_HOECHSTENS = 60, 3600   # Sekunden bis zum nächsten Versuch nach gescheitertem ersten Öffnen, jeweils verdoppelt
_uhr = time.monotonic
OBERFLAECHE = Path(__file__).resolve().parents[2] / "oberflaeche"
for _endung, _typ in ((".js", "text/javascript"), (".mjs", "text/javascript"), (".css", "text/css"), (".html", "text/html"),
                      (".svg", "image/svg+xml"), (".png", "image/png"), (".ico", "image/x-icon"), (".json", "application/json"),
                      (".woff2", "font/woff2"), (".webmanifest", "application/manifest+json")):
    mimetypes.add_type(_typ, _endung)   # Windows liest sonst die Registry (.js als text/plain)


class StartFehler(Exception):
    pass


@dataclass(frozen=True)
class Konfiguration:
    pfad: Path
    basis_url: str
    zeitzone: str
    host: str
    port: int
    version: str
    oberflaeche: Path
    entwicklung: bool
    quellcode: str = ""
    ki: bool = True             # LOTWISE_KI=aus: /mcp gibt es auf diesem Server nicht
    versionspruefung: bool = True   # LOTWISE_VERSIONSPRUEFUNG=aus: nie nach neuen Versionen sehen (betrieb/version.py)
    hsts: str = ""          # Wert von Strict-Transport-Security, leer = nicht senden

    @property
    def heute(self) -> str:
        """Der Tag in der Zeitzone der App; bis dahin rechnen Übersicht und Meldungen, gleich welche Uhr der Rechner zeigt."""
        return dt.datetime.now(zoneinfo.ZoneInfo(self.zeitzone)).date().isoformat()

    @property
    def musternutzer(self):
        return Nutzer("muster", "Musterdepot", True, self.pfad / "nutzer" / "muster")

    @classmethod
    def aus_umgebung(cls, env=None):
        """Nur Umgebungsvariablen; nichts setzt ein bestimmtes Netz voraus."""
        env = os.environ if env is None else env
        entwicklung = env.get("LOTWISE_ENTWICKLUNG", "0") == "1"
        host = env.get("LOTWISE_HOST", "0.0.0.0")
        try:
            port = int(env.get("LOTWISE_PORT", "8000"))
        except ValueError:
            raise StartFehler("LOTWISE_PORT ist keine Zahl") from None
        basis = _basis(env.get("LOTWISE_BASIS_URL") or (f"http://127.0.0.1:{port}" if entwicklung else ""))
        zeitzone = env.get("LOTWISE_ZEITZONE", "Europe/Berlin")
        bekannt = zoneinfo.available_timezones()   # leer, wenn das System keine Zeitzonen-Datenbank hat (Windows ohne tzdata)
        if not re.fullmatch(r"[A-Za-z_]+(/[A-Za-z0-9_+-]+)*", zeitzone) or (bekannt and zeitzone not in bekannt):
            raise StartFehler("LOTWISE_ZEITZONE unbekannt")
        ki, versionspruefung = _an_aus(env, "LOTWISE_KI"), _an_aus(env, "LOTWISE_VERSIONSPRUEFUNG")
        k = cls(pfad=Path(env.get("LOTWISE_PFAD", str(DATENPFAD))), basis_url=basis, zeitzone=zeitzone,
                host=host, port=port, version=env.get("LOTWISE_VERSION", lotwise.__version__),
                oberflaeche=Path(env.get("LOTWISE_OBERFLAECHE", str(OBERFLAECHE))), entwicklung=entwicklung,
                quellcode=_quellcode(env.get("LOTWISE_QUELLCODE_URL", "")), ki=ki, versionspruefung=versionspruefung,
                hsts=_hsts(env.get("LOTWISE_HSTS", ""), basis))
        if k.entwicklung:
            echt = DATENPFAD.resolve()
            if k.host != "127.0.0.1" or k.pfad.resolve() == echt or k.pfad.resolve().is_relative_to(echt):
                raise StartFehler("Entwicklungsschalter nur an 127.0.0.1 und nicht unter dem echten Datenpfad")
        return k


def _an_aus(env, name) -> bool:
    wert = env.get(name, "an").strip().lower() or "an"
    if wert not in ("an", "aus"):
        raise StartFehler(f"{name} ist weder an noch aus")
    return wert == "an"


def _hsts(wahl, basis):
    """Nur mit https: Browser öffnen diesen Rechnernamen ein Jahr lang nur noch mit https, gleich welchen Port."""
    werte = {"": "max-age=31536000", "an": "max-age=31536000", "unterdomains": "max-age=31536000; includeSubDomains", "aus": ""}
    if wahl not in werte:
        raise StartFehler("LOTWISE_HSTS kennt nur an, aus und unterdomains")
    return werte[wahl] if basis.startswith("https://") else ""


def _quellcode(text):
    """Adresse des Quellcodes, den Nutzer dieser Installation bekommen (AGPL Abschnitt 13); leer = nicht angegeben."""
    text = text.strip()
    if not text:
        return ""
    try:
        t = urlsplit(text)
    except ValueError:
        t = None
    if not t or t.scheme not in ("http", "https") or not t.hostname or t.username is not None or any(c in text for c in "\"'<> "):
        raise StartFehler("LOTWISE_QUELLCODE_URL muss mit http:// oder https:// beginnen")
    return text


def _basis(text):
    """Herkunft wie im Browser (Origin): Schema und Host klein, ohne Standard-Port und Schrägstrich. Unterpfad, Anmeldedaten,
    Query oder Anker gehen nicht (Cookies mit __Host- und der Origin-Vergleich brauchen die reine Herkunft)."""
    text = text.strip()
    try:
        t = urlsplit(text)
        port = t.port
    except ValueError:
        raise StartFehler("LOTWISE_BASIS_URL ist keine gueltige Adresse") from None
    if t.scheme.lower() not in ("http", "https") or not t.hostname:
        raise StartFehler("LOTWISE_BASIS_URL fehlt oder beginnt nicht mit http:// oder https:// (Adresse im Browser)")
    if t.username is not None or t.password is not None or t.query or t.fragment or "#" in text or t.path not in ("", "/"):
        raise StartFehler("LOTWISE_BASIS_URL darf nur Schema, Host und Port enthalten (kein Unterpfad, keine Anmeldedaten)")
    schema, host = t.scheme.lower(), t.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    standard = {"http": 80, "https": 443}[schema]
    return f"{schema}://{host}" + (f":{port}" if port and port != standard else "")


def nutzer(request: Request) -> Nutzer:
    n = request.scope.get("depot_nutzer")
    if n is None:          # nur auf offenen Pfaden möglich; dort gibt es keine Nutzerdaten
        raise HTTPException(401)
    return n


def belege(nutzer_: Nutzer) -> Path:
    return nutzer_.ordner / "belege"


def _sperre(app, nutzer_) -> threading.Lock:
    with app.state.sperren_sperre:
        return app.state.sperren.setdefault(nutzer_.id, threading.Lock())


def schreibsperre(app, nutzer_) -> threading.Lock:
    """Für Hintergrundarbeiten in eigenen Threads: `with schreibsperre(app, nutzer_): ...`."""
    return _sperre(app, nutzer_)


def oeffne(app, nutzer_):
    """Eigene Verbindung zur Datenbank des Nutzers. Das erste Öffnen (Schema, Migrationen) läuft unter seiner Sperre.
    Den Ordner legt nur das Anlegen des Kontos an; fehlt er (Konto gelöscht), entsteht nichts neu."""
    datei = nutzer_.ordner / "depot.sqlite"
    if not nutzer_.ordner.is_dir():
        raise NichtGefunden("Konto nicht gefunden.")
    if nutzer_.id not in app.state.geoeffnet:
        with _sperre(app, nutzer_):
            if nutzer_.id not in app.state.geoeffnet:
                _erstmals_oeffnen(app, nutzer_, datei)
    return db.oeffnen(datei)


def _erstmals_oeffnen(app, nutzer_, datei):
    """Scheitert es, folgt der nächste Versuch erst nach wachsendem Abstand: Jeder kopiert vor einem Umbau die ganze Datenbank, und
    ohne Abstand versuchte es jede Anfrage und jede Aufgabe des Zeitplans. Ein Neustart versucht es sofort."""
    versuche, nicht_vor, klasse = app.state.nicht_geoeffnet.get(nutzer_.id, (0, 0, ""))
    if versuche and _uhr() < nicht_vor:
        raise db.NichtGeoeffnet(klasse)
    try:
        c = db.oeffnen(datei)
        try:
            from lotwise.kurse import indizes
            indizes.einrichten(c)          # Vergleichsindizes einmal je Konto, ohne Netz
        finally:
            c.close()
    except db.NeuereDatenbank:
        stoerungen.merken(app, nutzer_, "geschlossen")
        raise
    except Exception as e:
        klasse = getattr(e, "sqlite_errorname", None) or type(e).__name__
        app.state.nicht_geoeffnet[nutzer_.id] = (versuche + 1, _uhr() + min(UMBAU_ABSTAND * 2**versuche, UMBAU_HOECHSTENS), klasse)
        stoerungen.merken(app, nutzer_, "geschlossen")
        raise db.NichtGeoeffnet(klasse) from e
    app.state.nicht_geoeffnet.pop(nutzer_.id, None)
    stoerungen.weg(app, nutzer_)
    app.state.geoeffnet.add(nutzer_.id)


def konfiguration(request: Request) -> Konfiguration:
    return request.app.state.konfig


def lesend(request: Request):
    """Zählt die Anfrage als laufenden Leser (vorrang): Nachlauf und Sammelwege warten vor ihrem nächsten Abschnitt."""
    n = nutzer(request)
    with vorrang.leser(n.id):
        con = oeffne(request.app, n)
        try:
            yield con
        finally:
            con.close()


async def schreibend(request: Request):
    st, n = request.app.state, nutzer(request)
    sperre = _sperre(request.app, n)
    if n.id not in st.geoeffnet:                # erstes Öffnen braucht dieselbe Sperre, also vorher
        (await run_in_threadpool(oeffne, request.app, n)).close()
    with anyio.CancelScope(shield=True):         # sonst bliebe die Sperre bei Abbruch genau nach acquire gehalten
        await anyio.to_thread.run_sync(sperre.acquire, limiter=abbruch.faeden(request.app, n.id, "schreibsperre", 1))
    weg = _unter_sperre(request.app, n, sperre)
    con = await run_in_threadpool(weg.__enter__)
    try:
        if (stand := request.query_params.get("datenstand")) is not None:
            await run_in_threadpool(stand_pruefen, con, stand)
        yield con
    finally:
        with anyio.CancelScope(shield=True):
            await run_in_threadpool(weg.__exit__, None, None, None)


@contextmanager
def schreibweg(app, n, warten=-1):
    """Derselbe Weg für eigene Threads (Werkzeuge des KI-Zugangs): Schreibsperre, Verbindung, danach der Nachlauf. warten: höchstens
    so viele Sekunden auf die Sperre, dann Konflikt `beschaeftigt`."""
    if n.id not in app.state.geoeffnet:
        oeffne(app, n).close()
    sperre = _sperre(app, n)
    if not sperre.acquire(timeout=warten):
        raise Konflikt("Lotwise arbeitet gerade an diesem Depot. Es ist nichts geschehen; versuch es gleich noch einmal.", grund="beschaeftigt")
    with _unter_sperre(app, n, sperre) as con:
        yield con


@contextmanager
def _unter_sperre(app, n, sperre):
    """Verbindung unter der schon gehaltenen Sperre; gibt sie am Ende frei und stößt den Nachlauf an, wenn Belege warten."""
    anstoss = False
    try:
        con = _oeffne_schreibend(app, n)
        try:
            yield con
        finally:
            try:
                anstoss = bool(con.vorgemerkt) and _nachlauf_noetig(con)
            finally:
                con.close()
    finally:
        sperre.release()
        if anstoss:
            from lotwise.web import nachlauf      # importiert diese Datei
            nachlauf.anstossen(app, n)


def _oeffne_schreibend(app, n):
    """Verbindung eines Schreibwegs: jeder Schreibvorgang, der Bestände oder Stammdaten ändert, merkt die wartenden Belege vor
    (annahme.beim_schreiben). So vergisst es keine Route."""
    from lotwise.einlesen import annahme
    con = oeffne(app, n)
    con.beim_schreiben = annahme.beim_schreiben
    return con


def stand_pruefen(con, stand):
    """Freiwillig an jedem Schreibweg (`?datenstand=`): nur schreiben, wenn sich seit diesem Stand nichts geändert hat. Unter der
    Schreibsperre des Kontos, also bleibt es bis zum Schreiben dabei."""
    if not str(stand).isdecimal():
        raise Ungueltig("datenstand als Zahl erwartet")
    if int(stand) != db.datenstand(con):
        raise Konflikt("Inzwischen hat sich etwas geändert; bitte neu laden.", grund="veraltet")


def _nachlauf_noetig(con) -> bool:
    """Nach der Route: hat diese Anfrage wartende Belege vorgemerkt (über einen Schreibvorgang oder ausdrücklich, z. B. eine
    Antwort in der Prüfliste) und warten sie noch? Dann einen Nachlauf anstoßen (im Hintergrund, einer je Konto). Sonst
    nichts, auch kein Lesen."""
    try:
        return bool(db.einstellung(con, "wartende_bis", None))
    except Exception:                 # die Antwort der Route geht vor; der Zeitplan holt den Lauf nach
        return False


class DepotApp(FastAPI):
    async def __call__(self, scope, receive, send):
        await fehler.fangnetz(lambda s, r, se: self.state.schutz(s, r, se, super(DepotApp, self).__call__), scope, receive, send)


async def _datentraeger(request, e: OSError):
    """Voller Datenträger (auch die Zwischenablage für Uploads): klare Antwort statt 500; alles andere wie bisher."""
    if e.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)):
        fehler.log.error("fehler klasse=OSError grund=datentraeger_voll status=507")
        return fehler.antwort(507, "speicher_voll", "Der Speicher des Servers ist voll. Bitte Platz schaffen und noch einmal versuchen.")
    return fehler.intern(e)


def _anmeldung(app):
    from lotwise import konten      # erst hier: konten importiert aus lotwise.web
    return konten.einrichten(app)   # braucht Konfiguration und Zustand der App, loggt ggf. den Einrichtungscode


def erstellen(konfig: Konfiguration | None = None) -> DepotApp:
    konfig = konfig or Konfiguration.aus_umgebung()
    app = DepotApp(docs_url=None, redoc_url=None, openapi_url=None, dependencies=[Depends(eingaben.anfrage)])
    app.state.konfig = konfig
    app.state.nutzer_aus_anfrage = _anmeldung(app)
    app.state.schutz = Schutz(konfig, app.state)
    app.state.sperren, app.state.sperren_sperre, app.state.geoeffnet = {}, threading.Lock(), set()
    app.state.faeden = {}                    # eigene Thread-Grenzen je Konto (abbruch.faeden)
    app.state.nicht_geoeffnet, app.state.stoerungen = {}, {}
    app.state.depot_json, app.state.depot_json_sperre = {}, threading.Lock()
    app.state.rueckgang, app.state.rueckgang_sperren = {}, {}      # je Konto: (ETag-Stamm, {Depotwahl: Reihe}); gerechnet unter depot_json_sperre
    # Zwischenstand der Prüfliste je Konto (routen_pruefliste._offene, _marke)
    app.state.pruefliste, app.state.pruefliste_sperren, app.state.pruefliste_waechter = {}, {}, {}
    app.state.pruefliste_sperre = threading.Lock()
    fehler.einrichten(app)
    app.add_exception_handler(OSError, _datentraeger)
    app.add_exception_handler(plaetze.Abgebrochen, abbruch.niemand_da)
    for name in ROUTEN:
        app.include_router(importlib.import_module(f"lotwise.web.{name}").router)
    from lotwise.ki import server as ki          # fängt eigene Fehler ab; vor dem Mount, der sonst jeden Pfad nimmt
    ki.einhaengen(app)
    if konfig.oberflaeche.is_dir():
        app.mount("/", _Statisch(directory=konfig.oberflaeche, html=True))
    return app


class _Statisch(StaticFiles):
    """Oberfläche: richtige MIME-Typen (oben), immer neu prüfen lassen (ETag/Last-Modified von StaticFiles). Die Seiten selbst hebt der
    Browser gar nicht auf: „Zurück“ nach dem Abmelden fragt dann den Server und landet bei der Anmeldung."""
    def file_response(self, full_path, *a, **kw):
        r = super().file_response(full_path, *a, **kw)
        r.headers["cache-control"] = "no-store" if str(full_path).endswith(".html") else "no-cache"
        return r
