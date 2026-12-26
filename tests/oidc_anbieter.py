"""Gefälschter OIDC-Anbieter für Tests (nur 127.0.0.1, HTTPS mit eigener Test-CA). Kein Teil der App.

Gibt ID-Tokens ohne gültige Signatur aus: Lotwise prüft die Signatur nicht, weil das Token direkt über TLS vom
Token-Endpunkt kommt (OIDC Core 3.1.3.7 Nr. 6). Angriffe stellt der Test ein über `aenderung` (Ansprüche im ID-Token,
None entfernt), `discovery_aenderung`, `userinfo_aenderung` und `fehler` (error-Antwort statt Code).
Zertifikate und Schlüssel unten sind NUR für diese Tests erzeugt (gültig bis 2126) und schützen nichts."""
import base64
import hashlib
import json
import secrets
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

TEST_CA = """-----BEGIN CERTIFICATE-----
MIIBtDCCAVmgAwIBAgIUBP1XVwL+pVuj9+6tkfVa8FlCF/wwCgYIKoZIzj0EAwIw
JjEkMCIGA1UEAwwbTG90d2lzZSBUZXN0LUNBIChudXIgVGVzdHMpMCAXDTI2MTIx
NjExNTc0MFoYDzIxMjYxMTIyMTE1NzQwWjAmMSQwIgYDVQQDDBtMb3R3aXNlIFRl
c3QtQ0EgKG51ciBUZXN0cykwWTATBgcqhkjOPQIBBggqhkjOPQMBBwNCAAR2ZXtk
vzXlCVur50/fWlM4sRkU04uEqfs2mPzN3XcdEBRFXwQJbEGZVEZ85yBVnquPHg4B
5fruZmWoZd5SkKOBo2MwYTAfBgNVHSMEGDAWgBSswxR3RLJtzEjGXOAT0zYWzM6d
mDAPBgNVHRMBAf8EBTADAQH/MA4GA1UdDwEB/wQEAwIBBjAdBgNVHQ4EFgQUrMMU
d0SybcxIxlzgE9M2FszOnZgwCgYIKoZIzj0EAwIDSQAwRgIhAPe1H5fP00s5LWie
oIH33LVvyLi6qNb3KS2YanSI4Ew6AiEAj728LzJwoCLqOM1BO5A/b3e/UX4aad7G
Zrer4RH6r60=
-----END CERTIFICATE-----
"""
FREMDE_CA = """-----BEGIN CERTIFICATE-----
MIIBkDCCATWgAwIBAgIUFNvPsGkErU4XiKvXaSto2AIxfNcwCgYIKoZIzj0EAwIw
FDESMBAGA1UEAwwJRnJlbWRlIENBMCAXDTI2MTIxNjExNTc0MFoYDzIxMjYxMTIy
MTE1NzQwWjAUMRIwEAYDVQQDDAlGcmVtZGUgQ0EwWTATBgcqhkjOPQIBBggqhkjO
PQMBBwNCAARo9l48kZKhq3WAhKkIN3+apT92jc9acm0ElJDb7z14rmeTXr2yUrf8
I7SrvoPSWMi5ReNwQ3cRP4/PwJXRA1LOo2MwYTAdBgNVHQ4EFgQULXRUrTkPGzms
HfN8badzwBzG+DswHwYDVR0jBBgwFoAULXRUrTkPGzmsHfN8badzwBzG+DswDwYD
VR0TAQH/BAUwAwEB/zAOBgNVHQ8BAf8EBAMCAgQwCgYIKoZIzj0EAwIDSQAwRgIh
AKToRoOd8uXlYjDhDa21/34sAmV4c0d17gE02tb72TEFAiEAotC8QGIHPLLVnr3m
KqIzegLn/WPz+k1dsOxBjkzlEkc=
-----END CERTIFICATE-----
"""        # stellt nichts aus: damit scheitert die Zertifikatsprüfung
_ZERT = """-----BEGIN CERTIFICATE-----
MIIB0TCCAXegAwIBAgIUDrhSYfJ8Z6C7NNrT5pIISi4d1OYwCgYIKoZIzj0EAwIw
JjEkMCIGA1UEAwwbTG90d2lzZSBUZXN0LUNBIChudXIgVGVzdHMpMCAXDTI2MTIx
NjExNTc0MFoYDzIxMjYxMTIyMTE1NzQwWjAUMRIwEAYDVQQDDAkxMjcuMC4wLjEw
WTATBgcqhkjOPQIBBggqhkjOPQMBBwNCAATxupgoInlucy+ZvgxHgzXgqPTrAf35
k6MbGoIeLz53xbIRzJe9msIU81LK/U6dDPCQuVuUvEyylpUOIspjspiEo4GSMIGP
MAwGA1UdEwEB/wQCMAAwDgYDVR0PAQH/BAQDAgeAMBMGA1UdJQQMMAoGCCsGAQUF
BwMBMBoGA1UdEQQTMBGHBH8AAAGCCWxvY2FsaG9zdDAdBgNVHQ4EFgQUCzL2/tYy
DYzNZ5sv2J1uc1ZuUHYwHwYDVR0jBBgwFoAUrMMUd0SybcxIxlzgE9M2FszOnZgw
CgYIKoZIzj0EAwIDSAAwRQIhAKU+K+QzJIPwOV9eIn6+1YaCkWAX5TQx9TX7gbQf
P+ZhAiAIHEDca1w+NW/Sj6b8EuDg6QFrWvv0L1XiPMve/It9HA==
-----END CERTIFICATE-----
"""
_SCHLUESSEL = """-----BEGIN PRIVATE KEY-----
MIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQgP+vMAcdZNjHe5yNj
a8l6MCN6KxhDhmVSaVLbP23sygWhRANCAATxupgoInlucy+ZvgxHgzXgqPTrAf35
k6MbGoIeLz53xbIRzJe9msIU81LK/U6dDPCQuVuUvEyylpUOIspjspiE
-----END PRIVATE KEY-----
"""

CLIENT_ID, SECRET = "lotwise", "test-geheimnis-nur-fuer-tests"


def _b64(daten):
    return base64.urlsafe_b64encode(daten).decode().rstrip("=")


def token(kopf, ansprueche):
    """JWT mit Zufallssignatur."""
    return ".".join((_b64(json.dumps(kopf).encode()), _b64(json.dumps(ansprueche).encode()), _b64(secrets.token_bytes(32))))


class Anbieter:
    def __init__(self, tmp_path, auth="client_secret_basic", pfad=""):
        """pfad: Issuer unterhalb des Servers, z. B. "/application/o/lotwise/" wie bei Authentik (mit Schrägstrich)."""
        self.auth, self.tmp, self.pfad = auth, tmp_path, pfad
        self.nutzer = {"sub": "sub-erika-0001", "preferred_username": "erika", "email": "erika@muster.test", "groups": ["familie"]}
        self.aenderung, self.discovery_aenderung, self.userinfo_aenderung = {}, {}, {}
        self.kopf = {"alg": "RS256", "typ": "JWT", "kid": "test"}
        self.fehler = None
        self.codes, self.anfragen, self.zugaenge = {}, [], {}
        self._sperre = threading.Lock()

    # --- Betrieb ---

    def __enter__(self):
        ordner = self.tmp / "anbieter"
        ordner.mkdir(parents=True, exist_ok=True)
        (ordner / "zert.pem").write_text(_ZERT)
        (ordner / "schluessel.pem").write_text(_SCHLUESSEL)
        (ordner / "ca.pem").write_text(TEST_CA)
        (ordner / "fremde-ca.pem").write_text(FREMDE_CA)
        self.ca_datei, self.fremde_ca_datei = ordner / "ca.pem", ordner / "fremde-ca.pem"
        kontext = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        kontext.load_cert_chain(ordner / "zert.pem", ordner / "schluessel.pem")
        anbieter = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                anbieter._bearbeiten(self, "GET")

            def do_POST(self):
                anbieter._bearbeiten(self, "POST")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.socket = kontext.wrap_socket(self.server.socket, server_side=True)
        self.url = f"https://127.0.0.1:{self.server.server_port}"
        self.issuer = self.url + self.pfad
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()
        return self

    def __exit__(self, *a):
        self.server.shutdown()
        self.server.server_close()

    def umgebung(self, basis_url, **mehr):
        """LOTWISE_OIDC_* für die App (als Umgebungsvariablen zu setzen)."""
        env = {"LOTWISE_OIDC_ANBIETER": self.issuer, "LOTWISE_OIDC_CLIENT_ID": CLIENT_ID, "LOTWISE_OIDC_SECRET": SECRET,
               "LOTWISE_OIDC_CLIENT_AUTH": self.auth, "LOTWISE_OIDC_CA_DATEI": str(self.ca_datei), "LOTWISE_OIDC_NAME": "Test-SSO"}
        env.update(mehr)
        return env

    # --- Endpunkte ---

    def discovery(self):
        d = {"issuer": self.issuer, "authorization_endpoint": self.url + "/authorize", "token_endpoint": self.url + "/token",
             "userinfo_endpoint": self.url + "/userinfo", "jwks_uri": self.url + "/jwks", "response_types_supported": ["code"],
             "code_challenge_methods_supported": ["S256"], "id_token_signing_alg_values_supported": ["RS256"],
             "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post"]}
        d.update(self.discovery_aenderung)
        return {k: v for k, v in d.items() if v is not None}

    def _bearbeiten(self, h, methode):
        teile = urlsplit(h.path)
        q = {k: v[0] for k, v in parse_qs(teile.query).items()}
        laenge = int(h.headers.get("content-length") or 0)
        form = {k: v[0] for k, v in parse_qs(h.rfile.read(laenge).decode()).items()} if laenge else {}
        with self._sperre:
            self.anfragen.append({"pfad": teile.path, "methode": methode, "query": q, "form": form,
                                  "auth": h.headers.get("authorization")})
        if teile.path == self.pfad.rstrip("/") + "/.well-known/openid-configuration":
            return self._json(h, 200, self.discovery())
        if teile.path == "/authorize":
            return self._autorisieren(h, q)
        if teile.path == "/umleitung":                      # Token-Endpunkt, der umleitet: darf nie gefolgt werden
            h.send_response(307)
            h.send_header("Location", self.url + "/token")
            h.send_header("Content-Length", "0")
            return h.end_headers()
        if teile.path == "/token" and methode == "POST":
            return self._token(h, form)
        if teile.path == "/userinfo":
            zugang = (h.headers.get("authorization") or "").removeprefix("Bearer ")
            if zugang not in self.zugaenge:
                return self._json(h, 401, {"error": "invalid_token"})
            return self._json(h, 200, {**self.zugaenge[zugang], **self.userinfo_aenderung})
        self._json(h, 404, {"error": "not_found"})

    def _autorisieren(self, h, q):
        ziel = q.get("redirect_uri", "")
        if self.fehler:
            return self._weiter(h, ziel, {"error": self.fehler, "state": q.get("state", "")})
        if q.get("response_type") != "code" or q.get("client_id") != CLIENT_ID or q.get("code_challenge_method") != "S256":
            return self._json(h, 400, {"error": "invalid_request"})
        code = secrets.token_urlsafe(24)
        with self._sperre:
            self.codes[code] = {"redirect_uri": ziel, "challenge": q.get("code_challenge"), "nonce": q.get("nonce"),
                                "nutzer": dict(self.nutzer), "benutzt": False}
        self._weiter(h, ziel, {"code": code, "state": q.get("state", "")})

    def _client(self, h, form):
        kopf = h.headers.get("authorization") or ""
        if self.auth == "client_secret_basic":
            if not kopf.startswith("Basic ") or "client_secret" in form:
                return False
            cid, _, geheim = base64.b64decode(kopf[6:]).decode().partition(":")
            return unquote(cid) == CLIENT_ID and unquote(geheim) == SECRET
        return not kopf and form.get("client_id") == CLIENT_ID and form.get("client_secret") == SECRET

    def _token(self, h, form):
        if not self._client(h, form):
            return self._json(h, 401, {"error": "invalid_client"})
        with self._sperre:
            c = self.codes.get(form.get("code"))
            if c is None or c["benutzt"]:
                return self._json(h, 400, {"error": "invalid_grant"})
            c["benutzt"] = True
        verifier = form.get("code_verifier", "")
        if form.get("grant_type") != "authorization_code" or form.get("redirect_uri") != c["redirect_uri"] or \
                _b64(hashlib.sha256(verifier.encode()).digest()) != c["challenge"]:
            return self._json(h, 400, {"error": "invalid_grant"})
        jetzt = int(time.time())
        n = c["nutzer"]
        ansprueche = {"iss": self.issuer, "aud": CLIENT_ID, "sub": n["sub"], "exp": jetzt + 300, "iat": jetzt, "auth_time": jetzt,
                      "nonce": c["nonce"], "email": n.get("email")}
        ansprueche.update(self.aenderung)
        ansprueche = {k: v for k, v in ansprueche.items() if v is not None}
        zugang = secrets.token_urlsafe(24)
        self.zugaenge[zugang] = n
        self._json(h, 200, {"access_token": zugang, "token_type": "Bearer", "expires_in": 300,
                            "id_token": token(self.kopf, ansprueche)})

    @staticmethod
    def _weiter(h, ziel, werte):
        h.send_response(302)
        h.send_header("Location", ziel + ("&" if "?" in ziel else "?") + urlencode(werte))
        h.send_header("Content-Length", "0")
        h.end_headers()

    @staticmethod
    def _json(h, status, daten):
        roh = json.dumps(daten).encode()
        h.send_response(status)
        h.send_header("Content-Type", "application/json")
        h.send_header("Content-Length", str(len(roh)))
        h.end_headers()
        h.wfile.write(roh)
