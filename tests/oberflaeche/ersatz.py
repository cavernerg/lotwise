"""Kleiner Ersatzserver nur für das, was sich mit dem Musterserver echt nicht herstellen lässt: Konten im Entwicklungsmodus
(der Entwicklungsschalter meldet ohne Konto an; die echten Konten prüft test_konto_echt.py). Formate wie lotwise/api_formate.md
Abschnitt 15. Alles andere geht an den echten Musterserver. Eingehängt über Playwright (page.route) und noch einmal am Server
(am_server): Einzelne Anfragen des Browsers kommen am Abfangen vorbei, und ohne Konto wäre die Antwort dort 404."""
import gzip
import json
import re
import urllib.request
from types import SimpleNamespace

WEGE = re.compile(r".*/api/(ki|konto|konten|anmeldung/zustand|anmeldung/oidc/start|anmeldung/abmelden)(/.*)?$")


class Ersatz:
    def __init__(self, basis):
        self.basis = basis
        self.konto = {"id": 1, "name": "erika", "verwalter": True, "gesperrt": False, "lokal": True, "sso": False, "einladung_offen": False,
                      "angelegt": "2026-12-01T08:00:00Z", "zuletzt": "2026-12-16T09:00:00Z"}
        self.konten = [self.konto, {"id": 2, "name": "lena", "verwalter": False, "gesperrt": False, "lokal": True, "sso": True,
                                    "einladung_offen": False, "angelegt": "2026-12-02T08:00:00Z", "zuletzt": "2026-12-15T18:30:00Z"}]
        self.sitzungen = [{"id": 1, "art": "passwort", "geraet": "Chrome unter Windows", "angelegt": "2026-12-16T08:00:00Z", "zuletzt": "2026-12-16T09:00:00Z", "aktuell": True},
                          {"id": 2, "art": "sso", "geraet": "Safari auf iPhone", "angelegt": "2026-12-10T19:00:00Z", "zuletzt": "2026-12-15T21:10:00Z", "aktuell": False}]
        self.verknuepfungen = []
        self.anfragen = []   # (methode, pfad, inhalt) zum Nachprüfen im Test

    def echt(self, pfad, daten=None, methode=None):
        kopf = {"Origin": self.basis, "Accept": "application/json", "Accept-Encoding": "gzip"}
        body = None
        if daten is not None:
            kopf["Content-Type"] = "application/json"
            body = json.dumps(daten).encode()
        r = urllib.request.urlopen(urllib.request.Request(self.basis + pfad, data=body, headers=kopf, method=methode or ("POST" if body else "GET")))
        roh = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            roh = gzip.decompress(roh)
        return json.loads(roh) if roh else {}

    # --- Einhängen ----------------------------------------------------------------------------------------------
    def einhaengen(self, page):
        page.route(WEGE, self._route)

    def _json(self, route, daten, status=200):
        route.fulfill(status=status, content_type="application/json", body=json.dumps(daten))

    def _route(self, route):
        r = route.request
        pfad, m = r.url.split(self.basis, 1)[-1], r.method
        self.anfragen.append((m, pfad, r.post_data if m != "GET" else None))
        if pfad == "/api/anmeldung/zustand":
            return self._json(route, {"einrichtung": False, "lokal": True, "sso": {"name": "Authelia"}, "https": False, "angemeldet": True})
        if pfad == "/api/anmeldung/oidc/start":
            return self._json(route, {"weiter": self.basis + "/#/konto"})
        if pfad == "/api/anmeldung/abmelden":
            return self._json(route, {"abgemeldet": True})
        if pfad == "/api/konto":
            return self._json(route, {"konto": self.konto, "verknuepfungen": self.verknuepfungen, "hinweise": [], "sitzungen": self.sitzungen, "lokal_aus": False})
        if pfad == "/api/ki":
            k = {"anfang": "lw_abcd", "angelegt": "2026-12-01T08:00:00Z", "bis": "2027-05-30T08:00:00Z", "zuletzt": None, "widerrufen": None, "gueltig": True, "nutzung": []}
            return self._json(route, {"erlaubt": True, "geheim": ["Musterweg 1"], "adresse": self.basis + "/mcp", "server_aus": False, "https": True,
                                      "schluessel": [{**k, "id": 2, "name": "Laptop", "recht": "schreiben", "betraege": "sichtbar"},
                                                     {**k, "id": 1, "name": "Alt", "recht": "lesen", "betraege": "verborgen", "gueltig": False, "widerrufen": "2026-12-02T08:00:00Z"}],
                                      "anleitungen": [{"name": "lotwise-grundlagen", "titel": "Grundlagen"}], "tage_vorgabe": 180, "tage_max": 730})
        if pfad.startswith("/api/ki/protokoll"):
            z = {"zeit": "2026-12-15T21:10:00Z", "zugang": "Laptop", "zugang_id": 2}
            return self._json(route, {"vorgaenge": [
                {**z, "id": 2, "werkzeug": "buchung_anlegen", "titel": "Buchung anlegen", "umfang": {"buchungen_neu": 1}, "ziele": [{"art": "buchung", "id": 3, "isin": "ZZ00POLA0004", "kauf": True, "was": "kauf", "datum": "2026-03-10", "name": "Polarstern Software Inc."}]},
                {**z, "id": 1, "werkzeug": "beleg_hochladen", "titel": "Beleg hochladen", "umfang": {"belege_neu": 2, "fragen_offen": 1},
                 "ziele": [{"art": "dokument", "id": 5, "dateiname": "Kauf Polarstern.pdf"}, {"art": "frage", "id": 1, "offen": True}, {"art": "buchung", "id": 8, "isin": None, "kauf": False, "was": "gebuehr", "datum": "2026-03-11", "name": None}, {"art": "buchung", "id": 9, "weg": True}, {"art": "kontobuchung", "id": 4}]}],
                "gesamt": 2, "ab": 0, "weiter": None})
        if pfad == "/api/konto/passwort":
            d = json.loads(r.post_data)
            if d.get("alt") != "erika-altes-passwort":
                return self._json(route, {"fehler": {"code": "anmeldung", "text": "Name oder Passwort falsch."}}, 401)
            return self._json(route, {"konto": self.konto})
        if pfad == "/api/konto/sitzungen":
            self.sitzungen = [s for s in self.sitzungen if s["aktuell"]]
            return self._json(route, {"sitzungen": self.sitzungen})
        if pfad.startswith("/api/konto/sitzungen/"):
            i = int(pfad.rsplit("/", 1)[1])
            self.sitzungen = [s for s in self.sitzungen if s["id"] != i]
            return self._json(route, {"sitzungen": self.sitzungen})
        if pfad == "/api/konto/sso":
            self.konto["sso"] = False
            return self._json(route, {"konto": self.konto})
        if pfad == "/api/konten" and m == "GET":
            return self._json(route, {"konten": self.konten, "anzahl": len(self.konten), "lokal_aus": False})
        if pfad == "/api/konten" and m == "POST":
            d = json.loads(r.post_data)
            k = {"id": len(self.konten) + 1, "name": d["name"], "verwalter": bool(d.get("verwalter")), "gesperrt": False, "lokal": True, "sso": False,
                 "einladung_offen": False, "angelegt": "2026-12-16T12:00:00Z", "zuletzt": None}
            self.konten.append(k)
            return self._json(route, {"konto": k})
        if pfad == "/api/konten/einstellungen":
            return self._json(route, {"lokal_aus": json.loads(r.post_data)["lokal_aus"]})
        mk = re.match(r"/api/konten/(\d+)(/einladung)?$", pfad)
        if mk:
            k = next(x for x in self.konten if x["id"] == int(mk.group(1)))
            if mk.group(2):
                return self._json(route, {"einladung": {"link": self.basis + "/anmeldung/?einladung=abc", "gueltig_tage": 7}})
            if m == "DELETE":
                if json.loads(r.post_data or "{}").get("bestaetigung") != k["name"]:
                    return self._json(route, {"fehler": {"code": "regel", "text": "Zum Löschen den Namen des Kontos eintippen.", "felder": {"bestaetigung": "stimmt nicht"}}}, 422)
                self.konten.remove(k)
                return self._json(route, {"geloescht": k["id"]})
            d = json.loads(r.post_data)
            if k["id"] == self.konto["id"] and (d.get("gesperrt") or d.get("verwalter") is False):
                return self._json(route, {"fehler": {"code": "konflikt", "grund": "selbst", "text": "Dich selbst kannst du nicht sperren oder zurückstufen."}}, 409)
            k.update({x: d[x] for x in ("gesperrt", "verwalter") if x in d})
            return self._json(route, {"konto": k})
        return route.fulfill(status=404, content_type="application/json", body=json.dumps({"fehler": {"code": "nicht_gefunden", "text": "Nicht gefunden."}}))


def am_server(app):
    """Hülle um den Musterserver: Was der Browser an Kontenwegen schickt, beantwortet der Ersatz der zuletzt geöffneten Seite. Anfragen des
    Tests selbst (Ersatz.echt, ohne Sec-Fetch-Mode) gehen an den Server."""
    async def huelle(scope, receive, send):
        kopf = dict(scope.get("headers") or [])
        basis = "http://" + kopf.get(b"host", b"").decode()
        ersatz = am_server.fuer.get(basis)
        adresse = basis + scope.get("path", "") + ("?" + scope["query_string"].decode() if scope.get("query_string") else "")
        if scope["type"] != "http" or ersatz is None or b"sec-fetch-mode" not in kopf or not WEGE.match(adresse):
            return await app(scope, receive, send)
        inhalt, mehr = b"", True
        while mehr:
            teil = await receive()
            inhalt, mehr = inhalt + teil.get("body", b""), teil.get("more_body", False)
        aus = {}
        ersatz._route(SimpleNamespace(request=SimpleNamespace(url=adresse, method=scope["method"], post_data=inhalt.decode() or None), fulfill=aus.update))
        await send({"type": "http.response.start", "status": aus["status"], "headers": [(b"content-type", aus["content_type"].encode())]})
        await send({"type": "http.response.body", "body": aus["body"].encode()})
    return huelle


am_server.fuer = {}                    # {Adresse des Musterservers: Ersatz}
