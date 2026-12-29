"""OIDC-Anmeldung ohne Zusatzbibliothek: Authorization Code mit PKCE S256, state und nonce.

- Einstellung nur über die Umgebung (LOTWISE_OIDC_*), Rücksprung genau <LOTWISE_BASIS_URL>/api/anmeldung/oidc/rueckruf.
- Discovery, Token und Userinfo nur über https mit Zertifikatsprüfung (eigene CA: LOTWISE_OIDC_CA_DATEI), ohne Umleitungen.
- Issuer: eingestellt mit oder ohne Schrägstrich am Ende; verglichen wird mit dem Issuer der Discovery, im Token exakt.
- Fällt der Anbieter aus, versucht Lotwise es AUSFALL Sekunden lang nicht erneut; nur ein Abruf der Discovery zugleich und nach
  einer unbrauchbaren Antwort erst nach DISCOVERY_PAUSE Sekunden der nächste (jeder darf eine Anmeldung beginnen).
- Das ID-Token kommt direkt über diese TLS-Verbindung vom Token-Endpunkt; deshalb prüft Lotwise statt der Signatur die
  TLS-Verbindung (OIDC Core 3.1.3.7 Nr. 6) und nimmt aus dem Token nie einen Algorithmus an. Geprüft werden iss, aud,
  azp, exp, iat, nonce und sub.
- Der Vorgang (state, nonce, PKCE-Verifier, Zweck, Konto) liegt nur im signierten HttpOnly-Cookie dieses Browsers, gilt
  höchstens ABLAUF Sekunden und wird beim ersten Rücksprung gelöscht. Der Server merkt sich so lange nur, welche Vorgänge schon
  zurückgekommen sind (im Speicher): Jeder gilt einmal, auch wenn jemand das Cookie aufgehoben hat.
- Starten darf jeder, so oft er will. Damit ein langsamer Anbieter nicht alle Threads des Servers festhält, fragen höchstens ABRUFE Rücksprünge
  zugleich bei ihm nach, je Adresse höchstens ABRUFE_JE_ADRESSE; wer darüber liegt, wartet nicht, sondern fängt noch einmal an."""
import base64
import hashlib
import hmac
import http.client
import json
import logging
import secrets
import ssl
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit

from lotwise.netz import KeineUmleitung


log = logging.getLogger("lotwise.oidc")
ABLAUF = 600              # Sekunden für eine Anmeldung beim Anbieter
DISCOVERY_GILT = 3600
SPIEL = 60                # erlaubte Uhrabweichung in Sekunden
TOKEN_ALTER = 600         # iat höchstens so alt
GROESSE = 1024 * 1024
FRIST = 5                 # Sekunden je Anfrage an den Anbieter
AUSFALL = 30              # so lange nach einem Fehlschlag keine neue Verbindung (andere Anfragen bleiben frei)
VERBRAUCHT_MAX = 50_000   # so viele zurückgekommene Vorgänge merkt sich der Server (einige MB)
ABRUFE, ABRUFE_JE_ADRESSE = 8, 4
DISCOVERY_PAUSE = 5       # nach einer unbrauchbaren Discovery
AUTH = ("client_secret_basic", "client_secret_post")
RUECKRUF = "/api/anmeldung/oidc/rueckruf"


class Abgelehnt(Exception):
    """Anmeldung über SSO gescheitert; grund geht ins Log und als ?fehler= an die Seite (ohne Werte)."""
    def __init__(self, grund):
        super().__init__(grund)
        self.grund = grund


def _https(url):
    try:
        return isinstance(url, str) and urlsplit(url).scheme == "https" and bool(urlsplit(url).hostname)
    except ValueError:
        return False


def _b64(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _h(text):
    return hashlib.sha256(text.encode()).digest()


class Anbieter:
    def __init__(self, issuer, client_id, secret, auth, name, ca_datei, gruppe, basis_url):
        self.issuer, self.client_id, self.secret, self.auth = issuer, client_id, secret, auth   # issuer: nach Discovery exakt
        self._ausfall = -AUSFALL
        self.name, self.gruppe, self.rueckruf_url = name, gruppe, basis_url + RUECKRUF
        self.kontext = ssl.create_default_context(cafile=str(ca_datei) if ca_datei else None)
        self._discovery, self._geholt, self._sperre = None, 0.0, threading.Lock()
        self._gescheitert = -DISCOVERY_PAUSE
        self._sperre_verbraucht = threading.Lock()
        self._laufend, self._sperre_laufend = Counter(), threading.Lock()       # Adresse -> Rücksprünge, die gerade beim Anbieter nachfragen
        self._verbraucht = {}                      # Hash von state -> wann (monoton), älteste zuerst

    @classmethod
    def aus_umgebung(cls, env, basis_url):
        issuer = env.get("LOTWISE_OIDC_ANBIETER", "").strip()
        if not issuer:
            if any(k.startswith("LOTWISE_OIDC_") and env[k] for k in env):
                raise ValueError("LOTWISE_OIDC_ANBIETER")
            return None
        if not _https(issuer):
            raise ValueError("LOTWISE_OIDC_ANBIETER")
        client_id = env.get("LOTWISE_OIDC_CLIENT_ID", "").strip()
        if not client_id:
            raise ValueError("LOTWISE_OIDC_CLIENT_ID")
        secret, datei = env.get("LOTWISE_OIDC_SECRET", ""), env.get("LOTWISE_OIDC_SECRET_DATEI", "")
        if bool(secret) == bool(datei):
            raise ValueError("LOTWISE_OIDC_SECRET oder LOTWISE_OIDC_SECRET_DATEI")
        if datei:
            try:
                secret = Path(datei).read_text(encoding="utf-8").strip()
            except OSError:
                raise ValueError("LOTWISE_OIDC_SECRET_DATEI") from None
            if not secret:
                raise ValueError("LOTWISE_OIDC_SECRET_DATEI")
        auth = env.get("LOTWISE_OIDC_CLIENT_AUTH", "client_secret_basic")
        if auth not in AUTH:
            raise ValueError("LOTWISE_OIDC_CLIENT_AUTH")
        ca = env.get("LOTWISE_OIDC_CA_DATEI", "")
        if ca and not Path(ca).is_file():
            raise ValueError("LOTWISE_OIDC_CA_DATEI")
        if not basis_url.startswith("https://") and urlsplit(basis_url).hostname not in ("localhost", "127.0.0.1", "::1"):
            raise ValueError("LOTWISE_BASIS_URL (SSO braucht https, ohne nur auf localhost)")   # Cookie __Host- gibt es nur mit https
        try:
            return cls(issuer, client_id, secret, auth, env.get("LOTWISE_OIDC_NAME", "").strip() or "SSO", ca,
                       env.get("LOTWISE_OIDC_GRUPPE", "").strip(), basis_url)
        except (ssl.SSLError, OSError):            # CA-Datei ohne gültiges Zertifikat
            raise ValueError("LOTWISE_OIDC_CA_DATEI") from None

    # --- HTTP ---

    def _abruf(self, url, form=None, kopf=None):
        if not _https(url):
            raise Abgelehnt("kein_https")
        daten = urlencode(form).encode() if form is not None else None
        anfrage = urllib.request.Request(url, data=daten, headers={"Accept": "application/json", **(kopf or {})})
        oeffner = urllib.request.build_opener(urllib.request.HTTPSHandler(context=self.kontext), KeineUmleitung)
        if time.monotonic() - self._ausfall < AUSFALL:
            raise Abgelehnt("ausfall")
        try:
            with oeffner.open(anfrage, timeout=FRIST) as r:
                roh = r.read(GROESSE + 1)
        except urllib.error.HTTPError as e:
            raise Abgelehnt(f"http_{e.code}") from None
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:   # auch: Antwort ist kein gültiges HTTP
            self._ausfall = time.monotonic()
            log.warning("sso anbieter nicht erreichbar, neuer versuch in %d s", AUSFALL)
            raise Abgelehnt("verbindung" if not isinstance(getattr(e, "reason", None), ssl.SSLError) else "zertifikat") from None
        if len(roh) > GROESSE:
            raise Abgelehnt("zu_gross")
        try:
            antwort = json.loads(roh)
        except ValueError:
            raise Abgelehnt("kein_json") from None
        if not isinstance(antwort, dict):
            raise Abgelehnt("kein_json")
        return antwort

    def discovery(self):
        if self._discovery and time.time() - self._geholt < DISCOVERY_GILT:
            return self._discovery
        if not self._sperre.acquire(blocking=False):      # ein Abruf zugleich; die anderen warten nicht
            raise Abgelehnt("beschaeftigt")
        try:
            if time.monotonic() - self._gescheitert < DISCOVERY_PAUSE:
                raise Abgelehnt("pause")
            self._gescheitert = time.monotonic()        # gilt, bis der Abruf ganz gelungen ist
            d = self._abruf(self.issuer.rstrip("/") + "/.well-known/openid-configuration")
            if not isinstance(d.get("issuer"), str) or d["issuer"].rstrip("/") != self.issuer.rstrip("/"):
                raise Abgelehnt("issuer_discovery")
            for feld in ("authorization_endpoint", "token_endpoint"):
                if not _https(d.get(feld)):
                    raise Abgelehnt("endpunkt")
            if d.get("userinfo_endpoint") is not None and not _https(d["userinfo_endpoint"]):
                raise Abgelehnt("endpunkt")
            if "S256" not in d.get("code_challenge_methods_supported", ["S256"]):
                raise Abgelehnt("kein_pkce")
            self.issuer = d["issuer"]                   # ab jetzt exakt so (Token, Verknüpfungen)
            self._discovery, self._geholt, self._gescheitert = d, time.time(), -DISCOVERY_PAUSE
            return d
        finally:
            self._sperre.release()

    # --- Ablauf ---

    def start(self, schluessel, zweck, ziel, konto_id=None, einladung=None, sitzung=None, pw=None):
        """Neue Anmeldung beim Anbieter, ohne etwas auf dem Server zu speichern: state, nonce, PKCE-Verifier, Zweck, Konto,
        Einladung (Hash), Ziel, Ablauf und bei „verknuepfen“ die Sitzung (Hash) und die Kennung des Passworts stehen in einem
        mit HMAC signierten Cookie. Gibt (Adresse beim Anbieter, Wert des Cookies)."""
        d = self.discovery()
        state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        vorgang = {"state": state, "nonce": nonce, "verifier": verifier, "zweck": zweck, "konto": konto_id,
                   "einladung": hashlib.sha256(einladung.encode()).hexdigest() if einladung else None, "ziel": ziel,
                   "bis": time.time() + ABLAUF, "sitzung": sitzung, "pw": pw}
        inhalt = _b64(json.dumps(vorgang, separators=(",", ":")).encode())
        keks = inhalt + "." + _b64(hmac.new(schluessel, inhalt.encode(), hashlib.sha256).digest())
        scope = "openid profile" + (" groups" if self.gruppe else "")
        werte = {"response_type": "code", "client_id": self.client_id, "redirect_uri": self.rueckruf_url, "scope": scope,
                 "state": state, "nonce": nonce, "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()),
                 "code_challenge_method": "S256"}
        trenner = "&" if "?" in d["authorization_endpoint"] else "?"
        return d["authorization_endpoint"] + trenner + urlencode(werte, quote_via=quote), keks

    @staticmethod
    def vorgang(schluessel, keks, state):
        """Prüft Signatur, Ablauf und state des Cookies; gibt den Vorgang oder wirft Abgelehnt("state")."""
        if not isinstance(keks, str) or keks.count(".") != 1 or len(keks) > 4096 or not isinstance(state, str) or not state:
            raise Abgelehnt("state")
        inhalt, sig = keks.split(".")
        if not hmac.compare_digest(_b64(hmac.new(schluessel, inhalt.encode(), hashlib.sha256).digest()), sig):
            raise Abgelehnt("state")
        try:
            v = json.loads(base64.urlsafe_b64decode(inhalt + "=" * (-len(inhalt) % 4)))
        except ValueError:
            raise Abgelehnt("state") from None
        if not isinstance(v, dict) or not isinstance(v.get("bis"), (int, float)) or v["bis"] < time.time() or \
                not isinstance(v.get("state"), str) or not hmac.compare_digest(v["state"].encode(), state.encode()):
            raise Abgelehnt("state")
        return v

    def rueckruf(self, schluessel, state, code, keks, fehler=None, adresse=None):
        """Prüft den Rücksprung vollständig. Gibt (Vorgang, Ansprüche). Ein Vorgang erreicht den Anbieter höchstens einmal, gleich mit
        welchem Code; das Cookie löscht die Route."""
        v = self.vorgang(schluessel, keks, state)
        self._verbrauchen(v["state"])
        if fehler is not None:
            raise Abgelehnt("anbieter")
        if not isinstance(code, str) or not code or len(code) > 2000:
            raise Abgelehnt("code")
        with self._nachfrage(adresse):
            antwort = self._token(code, v["verifier"])
            ansprueche = self.pruefe_id_token(antwort.get("id_token"), v["nonce"])
            if self.gruppe and ("groups" not in ansprueche or "preferred_username" not in ansprueche):
                ansprueche = {**self._userinfo(antwort.get("access_token"), ansprueche["sub"]), **ansprueche}
        return v, ansprueche

    @contextmanager
    def _nachfrage(self, adresse):
        with self._sperre_laufend:
            if self._laufend.total() >= ABRUFE or self._laufend[adresse] >= ABRUFE_JE_ADRESSE:
                raise Abgelehnt("beschaeftigt")
            self._laufend[adresse] += 1
        try:
            yield
        finally:
            with self._sperre_laufend:
                self._laufend[adresse] -= 1
                if not self._laufend[adresse]:
                    del self._laufend[adresse]

    def _verbrauchen(self, state):
        jetzt, k = time.monotonic(), _h(state)
        with self._sperre_verbraucht:
            while self._verbraucht and (len(self._verbraucht) >= VERBRAUCHT_MAX or next(iter(self._verbraucht.values())) < jetzt - ABLAUF):
                del self._verbraucht[next(iter(self._verbraucht))]
            if k in self._verbraucht:
                raise Abgelehnt("state")
            self._verbraucht[k] = jetzt

    def _token(self, code, verifier):
        d = self.discovery()
        form = {"grant_type": "authorization_code", "code": code, "redirect_uri": self.rueckruf_url, "code_verifier": verifier}
        kopf = {}
        if self.auth == "client_secret_basic":     # RFC 6749 2.3.1: beide Teile form-kodiert
            paar = f"{quote(self.client_id, safe='')}:{quote(self.secret, safe='')}"
            kopf["Authorization"] = "Basic " + base64.b64encode(paar.encode()).decode()
        else:
            form.update(client_id=self.client_id, client_secret=self.secret)
        return self._abruf(d["token_endpoint"], form, kopf)

    def _userinfo(self, zugang, sub):
        url = self.discovery().get("userinfo_endpoint")
        if not url or not isinstance(zugang, str):
            return {}
        info = self._abruf(url, kopf={"Authorization": "Bearer " + zugang})
        if info.get("sub") != sub:
            raise Abgelehnt("userinfo_sub")
        return {k: info[k] for k in ("groups", "preferred_username") if k in info}

    def pruefe_id_token(self, token, nonce, jetzt=None):
        jetzt = time.time() if jetzt is None else jetzt
        if not isinstance(token, str) or token.count(".") != 2 or len(token) > 64 * 1024:
            raise Abgelehnt("id_token")
        try:
            kopf, inhalt = (json.loads(base64.urlsafe_b64decode(t + "=" * (-len(t) % 4))) for t in token.split(".")[:2])
        except ValueError:
            raise Abgelehnt("id_token") from None
        if not isinstance(kopf, dict) or not isinstance(inhalt, dict):
            raise Abgelehnt("id_token")
        c = inhalt
        if c.get("iss") != self.issuer:
            raise Abgelehnt("iss")
        aud = c.get("aud")
        aud = [aud] if isinstance(aud, str) else aud
        if not isinstance(aud, list) or self.client_id not in aud:
            raise Abgelehnt("aud")
        if ("azp" in c or len(aud) > 1) and c.get("azp") != self.client_id:
            raise Abgelehnt("azp")
        for feld in ("exp", "iat"):
            if not isinstance(c.get(feld), (int, float)) or isinstance(c.get(feld), bool):
                raise Abgelehnt(feld)
        if c["exp"] < jetzt - SPIEL:
            raise Abgelehnt("exp")
        if c["iat"] > jetzt + SPIEL or c["iat"] < jetzt - TOKEN_ALTER - SPIEL:
            raise Abgelehnt("iat")
        if not isinstance(c.get("nonce"), str) or not hmac.compare_digest(c["nonce"].encode(), nonce.encode()):
            raise Abgelehnt("nonce")
        if not isinstance(c.get("sub"), str) or not 1 <= len(c["sub"]) <= 255:
            raise Abgelehnt("sub")
        return c
