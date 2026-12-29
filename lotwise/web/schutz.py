"""Schutz vor jeder Anfrage, als äußerste ASGI-Schicht: gilt für Routen, statische Dateien und Fehler.

Reihenfolge, fail-closed:
1. Ohne Anmeldung erreichbar sind nur GET /healthz, alles unter OFFEN (/anmeldung/, /api/anmeldung/; web/routen_anmeldung.py)
   und lesend die statische Hülle der Oberfläche (HUELLE: Skripte unter /js/, Stylesheet, Symbole, Manifest; nie index.html,
   nie /api/). Die Liste prüft tests/test_web_offen.py gegen alle Routen.
2. Anmeldung: `app.state.nutzer_aus_anfrage(anfrage) -> Nutzer | None` (bis dahin immer None). Die Funktion ist
   synchron (läuft im Thread-Pool), liest nur Kopfzeilen und Cookies, nie den Inhalt. Eine Ausnahme (Speicher voll, Datei
   gesperrt) heißt nicht „nicht angemeldet“: 503 mit Hinweis (NICHT_LESBAR), ohne Umleitung, Cookies bleiben. Der Nutzer muss unter <LOTWISE_PFAD>/nutzer/ liegen. Ohne Nutzer: /api/* und alles außer GET/HEAD 401 ohne Inhalt,
   Seitenaufrufe 303 nach /anmeldung/. Entwicklungsschalter: Musternutzer, nur wenn Server UND Aufrufer 127.0.0.1 sind
   (die Konfiguration hat geprüft, dass an 127.0.0.1 gebunden ist und nicht unter dem echten Datenpfad gearbeitet wird).
3. Alles außer GET/HEAD, auch auf den offenen Pfaden: Origin gleich LOTWISE_BASIS_URL; ohne Origin Sec-Fetch-Site:
   same-origin; sonst 403 ohne Inhalt. Lesend unter /api/ (außer den offenen Pfaden): 403, wenn der Browser mit Sec-Fetch-Site sagt,
   dass eine andere Seite den Aufruf auslöst; ein fremder Link lädt sonst den Export des Angemeldeten herunter. Lesezeichen und
   getippte Adressen (none) und Programme ohne diese Kopfzeile gehen weiter. Mit Inhalt nur JSON oder multipart (sonst 415). Kein CORS.
4. Größe: JSON und alles andere 1 MiB, multipart 50 MiB, auch ohne Content-Length gezählt (413). Schreibend unter
   /api/anmeldung/ nur JSON bis 16 KiB, abgewiesen bevor etwas gelesen wird. Höchstens UPLOADS_JE_KONTO Uploads (multipart)
   je Konto zugleich (429), ab GROSS_AB (oder ohne Größenangabe) einer auf dem ganzen Server, Oberfläche und KI-Zugang gemeinsam:
   Zwischenspeicher und Arbeitsspeicher des Containers reichen nur dafür. Dateiteile legt die Formular-Bibliothek ab 16 KiB auf den Datenträger.
5. KI-Zugang (KI_PFAD, KI_DATEI): der einzige Weg ohne Sitzung zu Daten eines Kontos. Anmeldung nur über `Authorization: Bearer`
   mit einem Zugangsschlüssel (lotwise/ki/zugang.py), bei jeder Anfrage neu geprüft; Cookies zählen hier nie, der Schlüssel zählt
   nirgends sonst. Host gleich LOTWISE_BASIS_URL (421), ein mitgeschickter Origin auch (403); fehlen darf er, denn die Programme
   sind keine Browser. Ohne gültigen Schlüssel 401 ohne Inhalt für jede Methode; LOTWISE_KI=aus: 404. Nie im Log: der Schlüssel.
   KI_DATEI/<Einmal-Adresse> nimmt statt des Schlüssels eine kurz gültige, einmalige Adresse an.
0. Vor allem anderen: Cookies gelten nur mit genau ihrem Namen (_nur_genaue_cookies), für den Schutz und alles dahinter.
   Pfade mit `..`, Rückstrich, NUL oder kodierten Formen davon (%2e, %2f, %5c, %00) 400; ebenso ein
   Doppelpunkt (Laufwerk unter Windows), außer in Kennungen der API hinter der Anmeldung (/api/einlesen/zuordnungen/depot:…).
Jede Ablehnung schreibt eine Logzeile mit Status und Grund (ohne Pfad, der kann eine ISIN enthalten).
Der Nutzer steht danach in scope["depot_nutzer"] (Abhängigkeit app.nutzer). Jede Antwort bekommt die Kopfzeilen aus KOPF
und mit https Strict-Transport-Security (LOTWISE_HSTS);
/api/* zusätzlich Cache-Control: no-store, wenn die Route nichts setzt. Eine eigene Content-Security-Policy der Route
(PDF: sandbox) bleibt stehen."""
import asyncio
import ipaddress
import json
import logging
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from starlette.concurrency import run_in_threadpool
from starlette.formparsers import MultiPartParser
from starlette.requests import Request
from starlette.responses import JSONResponse

log = logging.getLogger("lotwise.web")
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-src 'none'; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")   # kein iframe mehr
KOPF = [(b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"same-origin"),
        (b"cross-origin-opener-policy", b"same-origin"), (b"cross-origin-resource-policy", b"same-origin"),
        (b"permissions-policy", b"camera=(), microphone=(), geolocation=()")]
GRENZE = 1024 * 1024
GRENZE_MULTIPART = 50 * 1024 * 1024
GRENZE_ANMELDUNG = 16 * 1024
MultiPartParser.spool_max_size = 16 * 1024     # größere Dateiteile liegen in der Zwischenablage auf dem Datenträger, nicht im Speicher
KOERPER_PAUSE = 15            # Sekunden ohne neue Daten im Körper einer Anfrage, dann 408
KOERPER_RATE = 100_000        # Bytes je Sekunde, mit denen die Gesamtfrist rechnet (etwas unter 1 MBit/s)


def koerper_frist(grenze):
    """Gesamtfrist für den Körper: die größte erlaubte Anfrage noch bei rund 1 MBit/s, mindestens 60 s."""
    return max(60.0, grenze / KOERPER_RATE)
UPLOADS_JE_KONTO = 2
GROSS_AB = 10 * 1024 * 1024   # Bytes: davon nur einer zugleich auf dem ganzen Server
GROSS_BELEGT = {"fehler": {"code": "bremse", "grund": "grosser_upload", "warten": 10,
                           "text": "Gerade verarbeitet Lotwise schon eine große Datei. Versuch es in einer Minute noch einmal."}}
VERBOTEN_IM_PFAD = (b"..", b"\\", b"%2e", b"%2f", b"%5c", b"%00", b"\x00")
LESEND = ("GET", "HEAD")
ERLAUBTE_TYPEN = ("application/json", "multipart/form-data")
FREMDE_SEITE = {"cross-site", "same-site"}
OFFEN = ("/anmeldung/", "/api/anmeldung/")
ANMELDESEITE = b"/anmeldung/"
KI_PFAD, KI_DATEI = "/mcp", "/mcp/datei"
COOKIE_NAME = re.compile(rb" *[!#$%&'*+.^_`|~0-9A-Za-z-]+")      # Zeichen eines Namens nach RFC 6265, davor nur das Leerzeichen hinter dem ;
BEARER = re.compile(r"[Bb]earer +([A-Za-z0-9_-]{1,200}) *")
NICHT_LESBAR = ("Lotwise kann deine Anmeldung gerade nicht prüfen; vielleicht ist der Speicher des Servers voll. "
                "Abgemeldet bist du dadurch nicht: Versuch es gleich noch einmal. Bleibt es so, sag dem Betreiber des Servers Bescheid.")
# Statische Hülle der Oberfläche, lesend auch ohne Anmeldung: Programmcode, Stylesheet, Symbole, Manifest (dieselben Dateien für
# jeden, ohne Daten eines Kontos). Sonst lädt eine aus dem Speicher wiederhergestellte Seite mit abgelaufener Sitzung ihre Skripte
# nicht (303 auf HTML) und bleibt leer, statt selbst zur Anmeldung zu gehen. index.html gehört nicht dazu (303 wie bisher).
HUELLE = frozenset(("/app.css", "/manifest.webmanifest", "/favicon.svg", "/symbol.svg", "/symbol-32.png", "/symbol-180.png",
                    "/symbol-192.png", "/symbol-512.png"))
HUELLE_JS = re.compile(r"/js/(?:[a-z]+/)?[a-z0-9_]+\.js")


def huelle(methode, pfad):
    return methode in LESEND and (pfad in HUELLE or HUELLE_JS.fullmatch(pfad) is not None)


@dataclass(frozen=True)
class Nutzer:
    id: str
    name: str
    verwalter: bool
    ordner: Path          # <LOTWISE_PFAD>/nutzer/<id>: depot.sqlite, belege/


class ZuGross(Exception):
    pass


class ZuLangsam(ZuGross):
    """Körper kam nicht rechtzeitig; fehler.py behandelt ihn wie ZuGross, der Schutz antwortet 408."""


def _kopf(scope):
    """Kopfzeilen als {name: [werte]} (Namen klein, ASGI liefert sie schon klein)."""
    aus = {}
    for n, v in scope.get("headers", []):
        aus.setdefault(n.decode("latin-1").lower(), []).append(v.decode("latin-1"))
    return aus


def _nur_genaue_cookies(headers):
    """Kopfzeilen nur mit Cookies, deren Name aus erlaubten Zeichen besteht; alles andere fällt weg, ohne die Anfrage abzuweisen.
    Steht ein Name mehrfach da, gilt der letzte."""
    return [(n, b";".join(t for t in w.split(b";") if b"=" in t and COOKIE_NAME.fullmatch(t.partition(b"=")[0]))
             if n.lower() == b"cookie" else w) for n, w in headers]


def _einer(kopf, name):
    werte = kopf.get(name, [])
    return werte[0] if len(werte) == 1 else None


def _lokal(adresse):
    try:
        return bool(adresse) and ipaddress.ip_address(adresse[0]).is_loopback
    except ValueError:
        return False


class Unlesbar(Exception):
    """Die Sitzung ließ sich nicht lesen; ob jemand angemeldet ist, ist unbekannt."""


class Schutz:
    def __init__(self, konfig, state):
        self.k, self.state = konfig, state
        self.nutzer_wurzel = (konfig.pfad / "nutzer").resolve()
        self.uploads = {}
        self.gross = threading.Semaphore(1)       # auch das Einlesen eines großen Belegs über den KI-Zugang (ki/schreiben.py)
        self.kopf = KOPF + ([(b"strict-transport-security", konfig.hsts.encode())] if konfig.hsts else [])

    async def nutzer(self, scope):
        if self.k.entwicklung and _lokal(scope.get("server")) and _lokal(scope.get("client")):
            return self.k.musternutzer
        try:
            n = await run_in_threadpool(self.state.nutzer_aus_anfrage, Request(scope))
        except Exception as e:
            log.error("anmeldung fehler klasse=%s", type(e).__name__)
            raise Unlesbar from None
        if not isinstance(n, Nutzer) or not n.id or n.ordner.resolve().parent != self.nutzer_wurzel:
            return None
        return n

    def herkunft_ok(self, kopf):
        origin = kopf.get("origin")
        if origin is not None:
            return len(origin) == 1 and origin[0] == self.k.basis_url
        return _einer(kopf, "sec-fetch-site") == "same-origin"

    async def ki_zugang(self, scope, kopf, pfad):
        """(Status, Grund, Kopfzeilen, Zugang) für den KI-Zugang; Status 0: erlaubt."""
        if not getattr(self.state, "ki_bereit", False):
            return 404, "ki_aus", (), None
        netz = urlsplit(self.k.basis_url)
        if (_einer(kopf, "host") or "").lower() not in (netz.netloc, f"{netz.netloc}:{443 if netz.scheme == 'https' else 80}"):
            return 421, "ki_host", (), None            # falsche Adresse im KI-Programm oder ein Proxy, der Host umschreibt
        if "origin" in kopf and kopf["origin"] != [self.k.basis_url]:
            return 403, "herkunft", (), None
        try:
            if pfad.startswith(KI_DATEI + "/"):
                zugang = await run_in_threadpool(self.state.ki_einmal, pfad[len(KI_DATEI) + 1:], scope["method"])
                return (0, "", (), zugang) if zugang else (404, "ki_einmal", (), None)
            m = BEARER.fullmatch(_einer(kopf, "authorization") or "")
            zugang = await run_in_threadpool(self.state.ki_pruefen, m[1]) if m else None
            if zugang is None and "authorization" in kopf:
                await run_in_threadpool(self.state.ki_fehlversuch, Request(scope))
        except Exception as e:
            if getattr(e, "code", "") == "bremse":
                return 429, "ki_bremse", [(b"retry-after", str(int(e.daten.get("warten", 1))).encode())], None
            log.error("ki-zugang fehler klasse=%s", type(e).__name__)
            return 503, "ki_unlesbar", (), None
        if zugang is None or zugang.nutzer.ordner.resolve().parent != self.nutzer_wurzel:
            return 401, "ki_schluessel", [(b"www-authenticate", b"Bearer")], None
        return 0, "", (), zugang

    async def __call__(self, scope, receive, send, app):
        if scope["type"] == "lifespan":
            return await app(scope, receive, send)
        if scope["type"] != "http":
            return await send({"type": "websocket.close", "code": 1008})
        scope["headers"] = _nur_genaue_cookies(scope.get("headers", []))      # vor allem, was Cookies liest
        ki = scope["path"] in (KI_PFAD, KI_DATEI) or scope["path"].startswith(KI_DATEI + "/")
        api = scope["path"].startswith("/api/")

        async def senden(nachricht):
            if zu_gross[0]:   # was die App nach Überlauf oder Frist antwortet (FastAPI macht daraus 400), wird 413/408 ohne Inhalt
                if nachricht["type"] == "http.response.start":
                    nachricht = {"type": "http.response.start", "status": zu_gross[0],
                                 "headers": [(b"content-length", b"0"), (b"connection", b"close")]}
                elif not nachricht.get("more_body"):
                    nachricht = {"type": "http.response.body", "body": b""}
                else:
                    return
            if nachricht["type"] == "http.response.start":
                nachricht["headers"] = self._kopfzeilen(nachricht.get("headers", []), api or ki)
                gestartet[0] = True
            await send(nachricht)
        gestartet, zu_gross = [False], [0]

        async def abweisen(status, grund, kopf_=()):
            log.info("abgewiesen status=%d grund=%s", status, grund)
            return await _leer(senden, status, kopf_)

        methode, kopf, pfad = scope["method"], _kopf(scope), scope["path"]
        roh = (scope.get("raw_path") or pfad.encode("utf-8", "surrogateescape")).lower()
        if any(t in roh for t in VERBOTEN_IM_PFAD) or "\x00" in pfad or "\\" in pfad or ".." in pfad \
                or ":" in pfad and (not api or pfad.startswith(OFFEN)):
            return await abweisen(400, "pfad")
        scope.pop("depot_nutzer", None)
        scope.pop("ki_zugang", None)
        nutzer = None
        if pfad.startswith("/.well-known/oauth-"):            # KI-Programme fragen danach; 303 zur Anmeldung wäre irreführend
            return await abweisen(404, "wellknown")
        if ki:
            status, grund, mehr, zugang = await self.ki_zugang(scope, kopf, pfad)
            if status:
                return await abweisen(status, grund, mehr)
            nutzer, scope["ki_zugang"], scope["depot_nutzer"] = zugang.nutzer, zugang, zugang.nutzer
        elif not ((methode == "GET" and pfad == "/healthz") or pfad.startswith(OFFEN) or huelle(methode, pfad)):
            try:
                nutzer = await self.nutzer(scope)
            except Unlesbar:
                log.info("abgewiesen status=503 grund=anmeldung_unlesbar")
                return await _nicht_lesbar(senden, api)
            if nutzer is None:
                if api or methode not in LESEND:
                    return await abweisen(401, "anmeldung")
                return await abweisen(303, "anmeldung", [(b"location", ANMELDESEITE)])
            scope["depot_nutzer"] = nutzer
        if not ki and methode not in LESEND and not self.herkunft_ok(kopf):
            return await abweisen(403, "herkunft")
        if api and methode in LESEND and not pfad.startswith(OFFEN) and set(kopf.get("sec-fetch-site", ())) & FREMDE_SEITE:
            return await abweisen(403, "fremde_seite")
        laenge = kopf.get("content-length")
        mit_inhalt = laenge is not None and laenge != ["0"] or "transfer-encoding" in kopf
        typ = (_einer(kopf, "content-type") or "").split(";")[0].strip().lower()
        anmeldung = pfad.startswith(OFFEN) and methode not in LESEND
        if mit_inhalt and methode not in LESEND and typ not in (
                ("application/json",) if anmeldung or pfad == KI_PFAD else ("multipart/form-data",) if ki else ERLAUBTE_TYPEN):
            return await abweisen(415, "typ")
        grenze = GRENZE_ANMELDUNG if anmeldung else GRENZE_MULTIPART if typ == "multipart/form-data" else GRENZE
        if laenge is not None:
            if len(laenge) != 1 or not laenge[0].isdigit():
                return await abweisen(400, "laenge")
            if int(laenge[0]) > grenze:
                return await abweisen(413, "groesse")
        upload = nutzer is not None and typ == "multipart/form-data" and methode not in LESEND
        if upload:
            if self.uploads.get(nutzer.id, 0) >= UPLOADS_JE_KONTO:
                return await abweisen(429, "uploads")
            gross = mit_inhalt and (laenge is None or int(laenge[0]) > GROSS_AB)
            if gross and not self.gross.acquire(blocking=False):
                log.info("abgewiesen status=429 grund=grosser_upload")
                return await JSONResponse(GROSS_BELEGT, 429, {"Retry-After": str(GROSS_BELEGT["fehler"]["warten"])})(scope, receive, senden)
            self.uploads[nutzer.id] = self.uploads.get(nutzer.id, 0) + 1
        gelesen = [0]

        ende, fertig = time.monotonic() + koerper_frist(grenze), [not mit_inhalt]

        async def empfangen():
            if fertig[0]:                             # Körper ganz da: danach wartet die App nur noch auf das Trennen
                return await receive()
            frist = min(KOERPER_PAUSE, ende - time.monotonic())
            try:
                nachricht = await asyncio.wait_for(receive(), max(frist, 0))
            except asyncio.TimeoutError:
                zu_gross[0] = 408
                raise ZuLangsam from None
            if nachricht["type"] == "http.request":
                gelesen[0] += len(nachricht.get("body", b""))
                fertig[0] = not nachricht.get("more_body", False)
                if gelesen[0] > grenze:
                    zu_gross[0] = 413
                    raise ZuGross
            return nachricht
        try:
            await app(scope, empfangen, senden)
        except ZuGross:
            status = zu_gross[0] or 413
            log.info("abgewiesen status=%d grund=%s", status, "frist" if status == 408 else "groesse")
            if not gestartet[0]:
                await _leer(senden, status, [(b"connection", b"close")])
        finally:
            if upload:
                self.uploads[nutzer.id] -= 1
                if gross:
                    self.gross.release()

    def _kopfzeilen(self, headers, api):
        eigene = {n.lower() for n, _ in headers}
        aus = [(n, v) for n, v in headers if n.lower() not in {k for k, _ in self.kopf}]
        aus += self.kopf
        if b"content-security-policy" not in eigene:
            aus.append((b"content-security-policy", CSP.encode()))
        if api and b"cache-control" not in eigene:
            aus.append((b"cache-control", b"no-store"))
        return aus


async def _nicht_lesbar(send, api):
    text = json.dumps({"fehler": {"code": "intern", "grund": "anmeldung_unlesbar", "text": NICHT_LESBAR}}) if api else NICHT_LESBAR
    typ, inhalt = b"application/json" if api else b"text/plain; charset=utf-8", text.encode()
    await send({"type": "http.response.start", "status": 503, "headers": [
        (b"content-type", typ), (b"content-length", str(len(inhalt)).encode()), (b"cache-control", b"no-store")]})
    await send({"type": "http.response.body", "body": inhalt})


async def _leer(send, status, kopf=()):
    await send({"type": "http.response.start", "status": status, "headers": [(b"content-length", b"0"), *kopf]})
    await send({"type": "http.response.body", "body": b""})
