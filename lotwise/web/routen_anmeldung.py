"""Anmeldung und Konten (api_formate.md 15). Offen (ohne Sitzung): /api/anmeldung/*. Mit Sitzung: /api/konto
(eigenes Konto) und /api/konten (nur Verwalter). Logik in lotwise/konten.py und web/oidc.py; hier nur Ein- und Ausgabe,
Cookies und Rechte. Fachliche Fehler gehen als kern.buchen.Fehler hinaus (fehler.py).
Alles, was scrypt rechnet, läuft über `K.im_rechner` (eigener Ausführer, begrenzte Warteschlange): diese Routen sind async
und belegen den gemeinsamen Thread-Pool nicht."""
import hashlib
import hmac
import logging
import re
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from lotwise import konten as K
from lotwise.kern.buchen import Konflikt, NichtGefunden, Regelverstoss, Ungueltig
from lotwise.web.app import nutzer
from lotwise.web.eingaben import Nummer
from lotwise.web.oidc import ABLAUF, Abgelehnt

router = APIRouter()
LIZENZ = Path(__file__).resolve().parents[2] / "LICENSE"   # im Image /app/LICENSE
log = logging.getLogger("lotwise.web.anmeldung")
GERAET_TAGE = 400
OBERFLAECHE = ("/", "/index.html")


def _k(request) -> K.Konten:
    return request.app.state.konten


def _cookie(request, art=""):
    return _k(request).einst.cookie + art


def _setzen(antwort, request, art, wert, sekunden):
    antwort.set_cookie(_cookie(request, art), wert, max_age=int(sekunden), path="/", secure=_k(request).einst.https,
                       httponly=True, samesite="lax")


def _loeschen(antwort, request, art=""):
    antwort.delete_cookie(_cookie(request, art), path="/", secure=_k(request).einst.https, httponly=True, samesite="lax")


def _anmelden(request, antwort, konto_id, art):
    """Neue Sitzungskennung (eine mitgebrachte alte wird beendet) und Cookie."""
    k = _k(request)
    t = k.sitzung_anlegen(konto_id, art, request.headers.get("user-agent", ""), alt=request.cookies.get(_cookie(request)))
    _setzen(antwort, request, "", t, k.einst.absolut)
    return antwort


def lokales_ziel(ziel):
    """Nach der Anmeldung nur zur Oberfläche, sonst zur Startseite (kein offener Weiterleiter). Die Oberfläche ist eine einzige Seite, ihre
    Ansichten stehen hinter dem #. Verglichen wird deshalb mit einer Liste: Jede andere Schreibweise eines Pfads (.., %-Zeichen) fällt durch."""
    if not isinstance(ziel, str) or not ziel.startswith("/") or ziel.startswith("//") or len(ziel) > 500 or "\\" in ziel \
            or any(ord(z) < 33 or ord(z) == 127 for z in ziel):
        return "/"
    return ziel if re.split("[?#]", ziel, maxsplit=1)[0] in OBERFLAECHE else "/"


def _text(daten, feld):
    wert = daten.get(feld)
    if wert is not None and not isinstance(wert, str):
        raise Ungueltig(f"{feld} als Text erwartet")
    return wert


VORGANG_PFAD = "/"


def _vorgang_name(request):
    """Cookie des SSO-Vorgangs: bei https __Host- (Path=/, ohne Domain), damit keine Subdomain es unterschieben kann.
    Ohne https gibt es diesen Schutz nicht; SSO läuft dann nur auf localhost (oidc.Anbieter.aus_umgebung)."""
    return "__Host-lotwise-oidc" if _k(request).einst.https else "lotwise-oidc"


def _adresse(request):
    k = _k(request)
    if _proxy_fehlt(request) and not getattr(k, "xff_gewarnt", False):
        k.xff_gewarnt = True
        log.warning("anfragen tragen X-Forwarded-For, aber LOTWISE_PROXY nennt ihren absender nicht: alle Nutzer zaehlen als eine Adresse")
    return K.adresse(request.client.host if request.client else None, request.headers.getlist("x-forwarded-for"),
                     _k(request).einst.proxy)


def _proxy_fehlt(request):
    """Kommt diese Anfrage über einen Proxy, den LOTWISE_PROXY nicht nennt? Dann zählen für die Bremse alle als eine Adresse."""
    client = request.client.host if request.client else None
    return "x-forwarded-for" in request.headers and K.adresse(client, None, _k(request).einst.proxy) is not None


# --- offen ---

@router.get("/anmeldung/lizenz.txt")
def lizenz():
    """Wortlaut der AGPL für jeden, auch ohne Anmeldung."""
    if not LIZENZ.is_file():
        raise NichtGefunden("Lizenz")
    return FileResponse(LIZENZ, media_type="text/plain; charset=utf-8")


@router.get("/api/anmeldung/zustand")
def zustand(request: Request):
    k, o = _k(request), request.app.state.oidc
    eingerichtet = bool(k.anzahl())
    return {"einrichtung": k.code is not None and not eingerichtet, "lokal": k.lokal_aktiv() if eingerichtet else True,
            "sso": {"name": o.name} if o and eingerichtet else None, "https": k.einst.https,
            "angemeldet": k.nutzer(request.cookies.get(_cookie(request))) is not None,
            "quellcode": request.app.state.konfig.quellcode or None}


@router.post("/api/anmeldung/einrichten")
async def einrichten(request: Request, daten: dict = Body(...)):
    return await K.im_rechner(_einrichten, request, daten)


def _einrichten(request, daten):
    k = _k(request)
    i = k.einrichten(_text(daten, "code"), _text(daten, "name"), _text(daten, "passwort"))
    antwort = JSONResponse({"konto": k.konto(i), "ziel": "/"})
    _setzen(antwort, request, "-geraet", k.geraet_anlegen(i), GERAET_TAGE * K.TAG)
    return _anmelden(request, antwort, i, "einrichtung")


@router.post("/api/anmeldung/lokal")
async def lokal(request: Request, daten: dict = Body(...)):
    return await K.im_rechner(_lokal, request, daten)


def _lokal(request, daten):
    k = _k(request)
    geraet = request.cookies.get(_cookie(request, "-geraet"))
    i, t = k.anmelden(_text(daten, "name"), _text(daten, "passwort"), _adresse(request), geraet,
                      sitzung={"geraet": request.headers.get("user-agent", ""), "alt": request.cookies.get(_cookie(request))})
    antwort = JSONResponse({"ziel": lokales_ziel(daten.get("ziel"))})
    _setzen(antwort, request, "-geraet", k.geraet_anlegen(i, geraet), GERAET_TAGE * K.TAG)
    _setzen(antwort, request, "", t, k.einst.absolut)
    return antwort


@router.post("/api/anmeldung/abmelden")
def abmelden(request: Request):
    _k(request).sitzung_beenden(request.cookies.get(_cookie(request)))
    antwort = JSONResponse({"abgemeldet": True})
    _loeschen(antwort, request)
    return antwort


@router.post("/api/anmeldung/oidc/start")
async def oidc_start(request: Request, daten: dict = Body(None)):
    """Rechnet nur beim Verknüpfen scrypt (Passwort); sonst wartet ein Start nicht auf Anmeldungen mit Passwort und umgekehrt."""
    if (daten or {}).get("verknuepfen"):
        return await K.im_rechner(_oidc_start, request, daten)
    return await run_in_threadpool(_oidc_start, request, daten)


def _oidc_start(request, daten):
    k, o, daten = _k(request), request.app.state.oidc, daten or {}
    if o is None:
        raise NichtGefunden("SSO ist nicht eingerichtet.")
    if not k.anzahl():
        raise Konflikt("Zuerst Lotwise einrichten.", grund="nicht_eingerichtet")
    ziel, konto_id, einladung = lokales_ziel(daten.get("ziel")), None, _text(daten, "einladung")
    if daten.get("verknuepfen"):
        n = k.nutzer(request.cookies.get(_cookie(request)))
        if n is None or not n.id.isdigit():
            raise K.Abgewiesen("Bitte zuerst anmelden.")
        zweck, konto_id = "verknuepfen", int(n.id)
        _aendern_erlaubt(request, konto_id, daten)
    elif einladung:
        konto_id = k.einladung_konto(einladung)        # nur Konten ohne jeden Zugang
        if konto_id is None:
            raise NichtGefunden("Einladung ungültig oder abgelaufen.")
        zweck = "einladung"
    else:
        zweck = "anmelden"
    sitzung = pw = None
    if zweck == "verknuepfen":                 # gilt nur für genau diese Sitzung und dieses Passwort
        sitzung = hashlib.sha256(request.cookies.get(_cookie(request)).encode()).hexdigest()
        pw = k.pw_kennung(konto_id)
    try:
        url, keks = o.start(k.geheimnis(), zweck, ziel, konto_id, einladung, sitzung, pw)
    except Abgelehnt as e:
        log.warning("sso start abgelehnt grund=%s", e.grund)
        raise Konflikt("Der SSO-Anbieter ist gerade nicht erreichbar.", grund="sso_nicht_erreichbar") from None
    antwort = JSONResponse({"weiter": url})
    antwort.set_cookie(_vorgang_name(request), keks, max_age=ABLAUF, path=VORGANG_PFAD, secure=k.einst.https, httponly=True,
                       samesite="lax")
    return antwort


@router.get("/api/anmeldung/oidc/rueckruf")
def oidc_rueckruf(request: Request):
    k, o, q = _k(request), request.app.state.oidc, request.query_params
    if o is None:
        raise NichtGefunden("SSO ist nicht eingerichtet.")
    try:
        ablauf, c = o.rueckruf(k.geheimnis(), q.get("state"), q.get("code"), request.cookies.get(_vorgang_name(request)),
                               q.get("error"), _adresse(request))
        antwort = _sso_ergebnis(request, o, ablauf, c)
    except Abgelehnt as e:
        log.warning("sso abgewiesen grund=%s", e.grund)
        antwort = RedirectResponse("/anmeldung/?fehler=" + quote(e.grund if e.grund in SEITE else "sso"), 303)
    antwort.delete_cookie(_vorgang_name(request), path=VORGANG_PFAD, secure=k.einst.https, httponly=True, samesite="lax")
    return antwort


SEITE = ("kein_konto", "gesperrt", "sso_vergeben", "state", "browser", "anbieter", "einladung", "abgemeldet", "beschaeftigt")


def _aendern_erlaubt(request, konto_id, daten):
    """SSO verbinden oder lösen: mit Passwort, falls das Konto eines hat, sonst nur mit frischer SSO-Anmeldung."""
    k = _k(request)
    if k.konto(konto_id)["lokal"]:
        k.bestaetigen(konto_id, _text(daten or {}, "passwort"))
    else:
        k.verlange_frisch(request.cookies.get(_cookie(request)), konto_id)


def _sso_ergebnis(request, o, ablauf, c):
    k, iss, sub = _k(request), o.issuer, c["sub"]
    if not k.anzahl():
        raise Abgelehnt("kein_konto")
    konto_id, gesperrt = k.sso_konto(iss, sub)
    if ablauf["zweck"] == "verknuepfen":
        t = request.cookies.get(_cookie(request))
        n = k.nutzer(t)
        if n is None or int(n.id) != ablauf["konto"] or \
                not hmac.compare_digest(hashlib.sha256(t.encode()).hexdigest(), ablauf["sitzung"] or "") or \
                k.pw_kennung(ablauf["konto"]) != ablauf["pw"]:
            raise Abgelehnt("abgemeldet")
        _verknuepfen(k, ablauf["konto"], iss, sub, t)
        return RedirectResponse(ablauf["ziel"], 303)
    if ablauf["zweck"] == "einladung":
        try:
            ok = ablauf["einladung"] is not None and \
                k.einladung_einloesen(bytes.fromhex(ablauf["einladung"]), ablauf["konto"], iss, sub)
        except Konflikt:
            raise Abgelehnt("sso_vergeben") from None
        if not ok:
            raise Abgelehnt("einladung")
        konto_id, gesperrt = ablauf["konto"], False
    elif konto_id is None:
        gruppen = c.get("groups")
        if not (o.gruppe and isinstance(gruppen, list) and o.gruppe in gruppen) or k.sso_geloescht(iss, sub):
            raise Abgelehnt("kein_konto")
        konto_id = k.sso_anlegen(c.get("preferred_username") if isinstance(c.get("preferred_username"), str) else "", iss, sub)
    if gesperrt:
        raise Abgelehnt("gesperrt")
    try:                                       # prüft die Sperre erneut
        antwort = _anmelden(request, RedirectResponse(ablauf["ziel"], 303), konto_id, "sso")
    except K.Abgewiesen:
        raise Abgelehnt("gesperrt") from None
    log.info("anmeldung ok konto=%d art=sso", konto_id)
    return antwort


def _verknuepfen(k, konto_id, iss, sub, token):
    try:
        k.sso_verknuepfen(konto_id, iss, sub, token_aktuell=token)
    except Konflikt:
        raise Abgelehnt("sso_vergeben") from None


# --- eigenes Konto ---

def _konto_id(n):
    if not n.id.isdigit():                  # Musternutzer des Entwicklungsschalters hat kein Konto
        raise NichtGefunden("Kein Konto.")
    return int(n.id)


@router.get("/api/konto")
def mein_konto(request: Request, n=Depends(nutzer)):
    k, i = _k(request), _konto_id(n)
    return {"konto": k.konto(i), "verknuepfungen": k.verknuepfungen(i), "hinweise": k.hinweise(i), "verlauf": k.verlauf(i),
            "sitzungen": k.sitzungen(i, request.cookies.get(_cookie(request))), "lokal_aus": not k.lokal_aktiv()}


@router.delete("/api/konto/hinweise")
def hinweise_gelesen(request: Request, n=Depends(nutzer)):
    k, i = _k(request), _konto_id(n)
    k.hinweise_loeschen(i)
    return {"hinweise": k.hinweise(i)}


@router.put("/api/konto/passwort")
async def passwort(request: Request, daten: dict = Body(...), n=Depends(nutzer)):
    return await K.im_rechner(_passwort, request, daten, n)


def _passwort(request, daten, n):
    k, i = _k(request), _konto_id(n)
    k.passwort_aendern(i, _text(daten, "alt"), _text(daten, "neu"), request.cookies.get(_cookie(request)))
    from lotwise.ki import zugang                      # Schlüssel für KI-Programme gelten weiter: die Seite fragt danach
    return {"konto": k.konto(i), "ki_schluessel": zugang.gueltige(k, i)}


@router.delete("/api/konto/sitzungen")
def andere_abmelden(request: Request, n=Depends(nutzer)):
    k, i = _k(request), _konto_id(n)
    k.andere_beenden(i, request.cookies.get(_cookie(request)))
    return {"sitzungen": k.sitzungen(i, request.cookies.get(_cookie(request)))}


@router.delete("/api/konto/sitzungen/{sitzung_id}")
def sitzung_beenden(request: Request, sitzung_id: Nummer, n=Depends(nutzer)):
    k, i = _k(request), _konto_id(n)
    k.sitzung_beenden_id(i, sitzung_id)
    return {"sitzungen": k.sitzungen(i, request.cookies.get(_cookie(request)))}


@router.delete("/api/konto/sso/{verknuepfung_id}")
async def sso_loesen(request: Request, verknuepfung_id: Nummer, daten: dict = Body(None), n=Depends(nutzer)):
    return await K.im_rechner(_sso_loesen, request, verknuepfung_id, daten, n)


def _sso_loesen(request, verknuepfung_id, daten, n):
    k, i = _k(request), _konto_id(n)
    if verknuepfung_id not in [v["id"] for v in k.verknuepfungen(i)]:
        raise NichtGefunden("Verknüpfung nicht gefunden.")
    _aendern_erlaubt(request, i, daten)
    if k.ist_verwalter(i) and not k.lokal_aktiv() and len(k.verknuepfungen(i)) == 1 and \
            not k.aktive_verwalter(ausser=i, mit_sso=True):
        raise Konflikt("Die Anmeldung mit Passwort ist abgeschaltet; ohne dein SSO käme kein Verwalter mehr hinein.",
                       grund="letzter_zugang")
    k.sso_loesen(i, verknuepfung_id, request.cookies.get(_cookie(request)))
    return {"konto": k.konto(i), "verknuepfungen": k.verknuepfungen(i)}


# --- Verwaltung ---

def verwalter(request: Request, n=Depends(nutzer)):
    i = _konto_id(n)
    if not _k(request).ist_verwalter(i):
        raise K.Verboten("Nur für Verwalter.")
    return i


def _bool(daten, feld):
    wert = daten.get(feld)
    if wert is not None and not isinstance(wert, bool):
        raise Ungueltig(f"{feld} als true oder false erwartet")
    return wert


@router.get("/api/konten")
def konten_liste(request: Request, ich=Depends(verwalter)):
    liste = _k(request).liste()
    return {"konten": liste, "anzahl": len(liste), "lokal_aus": not _k(request).lokal_aktiv(),
            "proxy_fehlt": _proxy_fehlt(request)}


@router.post("/api/konten")
async def konto_anlegen(request: Request, daten: dict = Body(...), ich=Depends(verwalter)):
    return await K.im_rechner(_konto_anlegen, request, daten)


def _konto_anlegen(request, daten):
    k = _k(request)
    i = k.anlegen(_text(daten, "name"), _text(daten, "passwort"), bool(_bool(daten, "verwalter")))
    return {"konto": k.konto(i)}


@router.put("/api/konten/einstellungen")
def einstellungen(request: Request, daten: dict = Body(...), ich=Depends(verwalter)):
    k, aus = _k(request), _bool(daten, "lokal_aus")
    if aus is None:
        raise Ungueltig("lokal_aus fehlt")
    k.lokal_setzen(not aus)
    return {"lokal_aus": not k.lokal_aktiv()}


@router.put("/api/konten/{konto_id}")
async def konto_aendern(request: Request, konto_id: Nummer, daten: dict = Body(...), ich=Depends(verwalter)):
    return await K.im_rechner(_konto_aendern, request, konto_id, daten, ich)


def _konto_aendern(request, konto_id, daten, ich):
    k = _k(request)
    k.konto(konto_id)
    gesperrt, rolle, pw = _bool(daten, "gesperrt"), _bool(daten, "verwalter"), _text(daten, "passwort")
    if konto_id == ich and (gesperrt or rolle is False):
        raise Konflikt("Dich selbst kannst du nicht sperren oder zurückstufen.", grund="selbst")
    if konto_id == ich and pw is not None:           # sonst ginge es ohne das bisherige Passwort
        raise Konflikt("Dein eigenes Passwort änderst du unter „Mein Konto“.", grund="selbst")
    if pw is not None:
        k.passwort_setzen(konto_id, pw)
    k.setzen(konto_id, verwalter=rolle, gesperrt=gesperrt)
    return {"konto": k.konto(konto_id)}


@router.post("/api/konten/{konto_id}/einladung")
def einladung(request: Request, konto_id: Nummer, ich=Depends(verwalter)):
    k = _k(request)
    if request.app.state.oidc is None:
        raise Konflikt("SSO ist nicht eingerichtet.", grund="kein_sso")
    t = k.einladung_anlegen(konto_id)            # hinter dem #: Der Browser schickt ihn nicht mit, also steht er in keinem Log eines Proxys
    return {"einladung": {"link": f"{request.app.state.konfig.basis_url}/anmeldung/#einladung={t}", "gueltig_tage": 7}}


@router.delete("/api/konten/{konto_id}")
def konto_loeschen(request: Request, konto_id: Nummer, daten: dict = Body(None), ich=Depends(verwalter)):
    k, daten = _k(request), daten or {}
    konto = k.konto(konto_id)
    if konto_id == ich:
        raise Konflikt("Dein eigenes Konto kannst du nicht löschen.", grund="selbst")
    if daten.get("bestaetigung") != konto["name"]:
        raise Regelverstoss("Zum Löschen den Namen des Kontos eintippen.", {"bestaetigung": "stimmt nicht"})
    k.loeschen(konto_id)
    return {"geloescht": konto_id}
