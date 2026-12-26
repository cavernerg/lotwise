"""Bote und Zielprüfung: Adressen aus den Formularen, nur erlaubte Ziele (kein Weg ins eigene Netz), Prüfung direkt vor
dem Versand, trockener Lauf, ein echter Apprise-Versand an einen lokalen Test-Server. DNS nur über eine Attrappe;
alle Tokens, Themen und Hosts erfunden."""
import datetime as dt
import http.server
import json
import socket
import ssl
import threading

import pytest

from lotwise.kern.buchen import Ungueltig
from lotwise.meldungen import bote, dienste, transport
from lotwise.meldungen.bote import Bote, ZielNichtErlaubt, pruefen

TOKEN = "zzErfundenerToken0815qqabcdefg"         # 30 Zeichen: Pushover verlangt genau so viele
NUTZER = "uErfundenerNutzer0123456789abc"
POVER = f"pover://{NUTZER}@{TOKEN}"
BOT = "123456789%3A" + "a" * 35
OEFFENTLICH = "93.184.215.14"


def dns(*antworten):
    """Attrappe für getaddrinfo: je Aufruf die nächste Antwort (Liste von IPs), die letzte bleibt; zählt Aufrufe."""
    folge = list(antworten)

    def aufloesen(host, port, *a):
        aufloesen.aufrufe.append(host)
        ips = folge.pop(0) if len(folge) > 1 else folge[0]
        return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in ips]
    aufloesen.aufrufe = []
    return aufloesen


# --- Adressen aus Feldern ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("dienst, felder, adresse", [
    ("pushover", {"nutzer": "uNutzer1", "token": TOKEN}, f"pover://uNutzer1@{TOKEN}"),
    ("ntfy", {"thema": "erfunden_thema"}, "ntfys://erfunden_thema"),
    ("ntfy", {"thema": "t1", "server": "https://ntfy.example.org", "token": "tk_x"}, "ntfys://ntfy.example.org/t1?token=tk_x"),
    ("ntfy", {"thema": "t1", "server": "http://ntfy.example.org:8080"}, "ntfy://ntfy.example.org:8080/t1"),
    ("gotify", {"server": "gotify.example.org", "token": TOKEN}, f"gotifys://gotify.example.org/{TOKEN}"),
    ("telegram", {"bot_token": f"123:{TOKEN}", "chat_id": "-100123"}, f"tgram://123%3A{TOKEN}/-100123"),
    ("mail", {"server": "mail.example.org", "benutzer": "a@example.org", "passwort": "p w!", "von": "a@example.org",
              "an": "b@example.org"},
     "mailtos://a%40example.org:p%20w%21@mail.example.org:587?smtp=mail.example.org&from=a%40example.org&to=b%40example.org"),
    ("apprise", {"adresse": "discord://1/abc"}, "discord://1/abc"),
])
def test_adresse_aus_feldern(dienst, felder, adresse):
    assert dienste.adresse_bauen(dienst, felder) == adresse


@pytest.mark.parametrize("dienst, felder, feld", [
    ("pushover", {"nutzer": "u"}, "token"),
    ("ntfy", {"thema": "mit leerzeichen"}, "thema"),
    ("ntfy", {"thema": "t", "server": "ftp://x"}, "server"),
    ("telegram", {"bot_token": "1:a", "chat_id": "abc def"}, "chat_id"),
    ("mail", {"server": "m.example.org", "benutzer": "u", "passwort": "p", "von": "kein", "an": "b@example.org"}, "von"),
    ("gibtsnicht", {}, "dienst"),
])
def test_fehlende_oder_kaputte_felder(dienst, felder, feld):
    with pytest.raises(Ungueltig) as e:
        dienste.adresse_bauen(dienst, felder)
    assert feld in e.value.felder


def test_liste_der_dienste_ohne_texte():
    l = dienste.liste()
    assert [d["dienst"] for d in l] == ["pushover", "ntfy", "gotify", "telegram", "mail", "apprise"]
    assert all(set(f) == {"name", "pflicht", "geheim", "art"} for d in l for f in d["felder"])


# --- Zielprüfung ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("adresse, liste, grund", [
    ("http://10.20.30.1/x", [], "schema"),
    ("file:///etc/passwd", [], "schema"),
    ("json://10.20.30.1/x", [], "server"),
    ("json://127.0.0.1:8080/x", [], "server"),
    ("json://169.254.169.254/latest/meta-data", [], "server"),
    ("jsons://hook.example.org/x", [], "server"),
    ("jsons://hook.example.org:2222/x", ["hook.example.org"], "port"),
    ("jsons://hook.example.org:8443/x", ["hook.example.org:443"], "port"),
    ("jsons://hook.example.org:8443/x", ["hook.example.org"], "port"),            # ohne Angabe nur 443
    ("json://hook.example.org/x", ["hook.example.org"], "port"),
    ("jsons://hook.example.org/x", ["hook.example.org:443 ntfy"], "server"),      # für einen anderen Dienst erlaubt
    (f"{POVER}:22", [], "port"),
    ("json://a.example.org\\@10.20.30.1/", ["a.example.org"], "form"),
    ("json://a.example.org/ json://10.20.30.1/", ["a.example.org"], "form"),
    ("json://a.example.org/,json://10.20.30.1/", ["a.example.org"], "form"),
    ("mailtos://u:p@m.example.org?smtp=10.20.30.1&to=b%40example.org", ["m.example.org"], "server"),
    ("ntfys://ntfy.sh:8080/thema", [], "server"),
])
def test_nicht_erlaubt_ohne_jede_anfrage(adresse, liste, grund):
    aufloesen = dns([OEFFENTLICH])
    with pytest.raises(ZielNichtErlaubt) as e:
        pruefen(adresse, liste, aufloesen, verwalter=True)
    assert e.value.grund == grund and aufloesen.aufrufe == []


@pytest.mark.parametrize("ips", [["127.0.0.1"], ["10.1.2.3"], ["10.20.30.1"], ["169.254.169.254"], ["fe80::1"], ["::1"],
                                 ["::ffff:10.20.30.1"], ["64:ff9b::a14:1e01"], ["2002:a14:1e01::1"], ["100.64.0.1"], [OEFFENTLICH, "10.20.30.1"]])
def test_fester_host_der_privat_aufloest(ips):
    with pytest.raises(ZielNichtErlaubt) as e:
        pruefen(POVER, [], dns(ips))
    assert e.value.grund == "adresse"


def test_fester_host_oeffentlich_geht():
    aufloesen = dns([OEFFENTLICH])
    z = pruefen(POVER, [], aufloesen)
    assert (z.host, z.port, z.frei) == ("api.pushover.net", 443, False) and aufloesen.aufrufe == ["api.pushover.net"]
    assert pruefen("ntfys://erfunden_thema", [], dns([OEFFENTLICH])).host == "ntfy.sh"


def test_eigener_server_auf_der_liste_darf_im_eigenen_netz_liegen():
    z = pruefen("ntfys://ntfy.example.org/t1", ["ntfy.example.org"], dns(["172.16.1.20"]), dienst="ntfy")
    assert (z.host, z.port, z.frei) == ("ntfy.example.org", 443, True)
    assert pruefen("ntfy://ntfy.example.org:8080/t1", ["NTFY.example.org:8080 ntfy ohne-tls"], dns(["172.16.1.20"]), dienst="ntfy").port == 8080
    assert pruefen("json://127.0.0.1:9999/x", ["127.0.0.1:9999 ohne-tls"], dns(["127.0.0.1"]), verwalter=True).port == 9999
    assert pruefen("mailtos://u:p@x.example.org?smtp=m.example.org&to=b%40example.org", ["m.example.org:587 mail"], dns([OEFFENTLICH]),
                   dienst="mail").port == 587


@pytest.mark.parametrize("adresse", ["json://nas.example.org/x", "jsons://nas.example.org/x?method=PUT", "forms://nas.example.org/x?+X-A=1",
                                     "ntfys://nas.example.org/t", "matrixs://t@nas.example.org/raum"])
def test_freie_adresse_auf_eigenen_server_nur_fuer_verwalter(adresse, hinaus):
    liste = ["nas.example.org:443", "nas.example.org:80 ohne-tls"]
    aufloesen = dns(["10.0.0.5"])
    with pytest.raises(ZielNichtErlaubt) as e:
        pruefen(adresse, liste, aufloesen, dienst="apprise")
    assert e.value.grund == "verwalter" and aufloesen.aufrufe == []
    assert pruefen(adresse, liste, aufloesen, dienst="apprise", verwalter=True).host == "nas.example.org"
    e = Bote(erlaubte=lambda: liste, aufloesen=aufloesen).senden(adresse, "t", "x", dienst="apprise")
    assert e.fehlerklasse == "ZielNichtErlaubt" and hinaus == []       # auch beim Versand: wer kein Verwalter mehr ist


def test_fester_dienst_ueber_die_freie_adresse_fuer_jedes_konto():
    assert not pruefen("discord://" + "1" * 18 + "/" + "a" * 68, [], dns([OEFFENTLICH]), dienst="apprise").frei


def test_nicht_aufloesbar():
    def kaputt(*a):
        raise socket.gaierror("x")
    with pytest.raises(ZielNichtErlaubt) as e:
        pruefen(POVER, [], kaputt)
    assert e.value.grund == "aufloesen"


def test_dienst_passt_zum_schema():
    with pytest.raises(ZielNichtErlaubt):
        pruefen(POVER, [], dns([OEFFENTLICH]), dienst="ntfy")
    pruefen(POVER, [], dns([OEFFENTLICH]), dienst="apprise")


def test_server_liste_aus_der_umgebung():
    assert bote.server_liste(" ntfy.example.org, Gotify.example.org:8443 gotify ,,kaputt url, https://x.example.org/pfad?a=b, "
                             "http://10.0.0.5, http://10.0.0.5:8080/ ntfy, [::1]:81, 2130706433, 0177.0.0.1:80, u:p@y.example.org, "
                             "https://u:p@y.example.org, z.example.org:0") == \
        ["ntfy.example.org:443", "gotify.example.org:8443 gotify", "x.example.org:443", "10.0.0.5:80", "10.0.0.5:8080 ntfy", "[::1]:81"]


# --- Bote ----------------------------------------------------------------------------------------------------------------

@pytest.fixture
def hinaus(monkeypatch):
    """Jeder Verbindungsaufbau (requests/urllib3 und smtplib), unterhalb von allem, was Lotwise oder Apprise zerlegen:
    [(Host, Port)]; jeder scheitert."""
    versuche = []

    def verbinden(adresse, *a, **kw):
        versuche.append((transport.host_form(adresse[0]), adresse[1]))
        raise ConnectionRefusedError("Test")
    monkeypatch.setattr("urllib3.util.connection.create_connection", verbinden)
    monkeypatch.setattr("socket.create_connection", verbinden)
    return versuche


def test_trocken_sendet_nicht_und_loest_nichts_auf(hinaus):
    aufloesen = dns([OEFFENTLICH])
    b = Bote(trocken=True, aufloesen=aufloesen)
    assert b.senden(POVER, "t", "x") == bote.Ergebnis(True, "trocken")
    assert aufloesen.aufrufe == [] and hinaus == []
    assert not b.senden("json://10.20.30.1/x", "t", "x").ok          # die Liste gilt auch trocken


def test_zweite_aufloesung_privat_wird_vor_dem_versand_abgelehnt(hinaus):
    """Erst öffentlich (beim Anlegen), beim Versand privat: der Bote prüft erneut und sendet nicht."""
    aufloesen = dns([OEFFENTLICH], ["10.20.30.1"])
    pruefen(POVER, [], aufloesen)
    b = Bote(aufloesen=aufloesen)
    assert b.senden(POVER, "t", "x") == bote.Ergebnis(False, "ZielNichtErlaubt")
    assert hinaus == [] and len(aufloesen.aufrufe) == 2


def test_nicht_erlaubtes_ziel_wird_nie_gesendet(hinaus):
    assert not Bote(aufloesen=dns(["10.20.30.1"])).senden("json://10.20.30.1/x", "t", "x").ok and hinaus == []


# --- was Lotwise als Ziel nennt, ist das, wohin Apprise sendet -----------------------------------------------------------

_ANBIETER = "gmail.com"
_AN = "from=a%40example.org&to=b%40example.org"
_SLACK = "T1JJ3T3L2/A1BRTD4JD/TIiajkdnlazkcOXrIdevi7FQ"
_SIGNAL = "491700000001/491700000002"
ANGENOMMEN = [                                       # (Adresse, Host, Port)
    (POVER, "api.pushover.net", 443), (POVER.replace("pover", "POVER"), "api.pushover.net", 443),
    (POVER + "?priority=high&sound=bike", "api.pushover.net", 443),
    (f"tgram://{BOT}/-100123", "api.telegram.org", 443), (f"tgram://{BOT.replace('%3A', ':')}/-100123?silent=yes", "api.telegram.org", 443),
    ("discord://" + "1" * 18 + "/" + "a" * 68, "discord.com", 443),
    ("slack://" + _SLACK, "hooks.slack.com", 443), ("slack://xoxb-1234-1234-abc124/raum", "slack.com", 443),
    ("ntfy://thema", "ntfy.sh", 443), ("ntfys://thema?token=tk_x", "ntfy.sh", 443), ("ntfys://ntfy.sh/thema", "ntfy.sh", 443),
    ("ntfys://10.0.0.5", None, None),                # ohne Pfad ein Thema, und als Thema ungültig
    ("ntfy://ntfy.sh/thema", "ntfy.sh", 80),         # unverschlüsselt: gilt als eigener Server
    ("ntfy://u:p@10.0.0.5/t", "10.0.0.5", 80), ("NTFY://10.0.0.5:8080/t", "10.0.0.5", 8080), ("ntfys://10.0.0.5/t", "10.0.0.5", 443),
    ("ntfys://api.pushover.net@10.0.0.5/t", "10.0.0.5", 443),
    ("gotify://nas.example.org:8080/" + TOKEN, "nas.example.org", 8080), ("gotifys://nas.example.org/pfad/" + TOKEN, "nas.example.org", 443),
    ("json://nas.example.org", "nas.example.org", 80), ("jsons://nas.example.org./x", "nas.example.org", 443),
    ("jsons://nas%2eexample%2eorg/x", None, None),
    ("json://[::1]:81/x", "::1", 81), ("json://[0:0:0:0:0:0:0:1]/x", "::1", 80), ("json://[::ffff:10.0.0.5]/x", "::ffff:10.0.0.5", 80),
    ("json://2130706433/x", "2130706433", 80), ("json://0x7f000001/x", "0x7f000001", 80), ("json://0177.0.0.1/x", None, None),
    ("jsons://ntfy.sh%2Fx%3F@10.0.0.5/", "10.0.0.5", 443), ("jsons://nas.example.org:0/x", "nas.example.org", 443),
    ("json://nas.example.org/x?method=PUT&+X-Probe=1", "nas.example.org", 80),
    ("form://nas.example.org/x", "nas.example.org", 80), ("forms://nas.example.org:8443/x?method=PUT", "nas.example.org", 8443),
    ("matrix://u:p@matrix.example.org/%23raum", "matrix.example.org", 80), ("matrixs://syt_token@matrix.example.org/%23raum", "matrix.example.org", 443),
    ("matrixs://" + "a" * 64, "webhooks.t2bot.io", 443),              # kein fester Host auf unserer Liste: eigener Server
    ("signal://signal.example.org:8080/" + _SIGNAL, "signal.example.org", 8080), ("signals://signal.example.org/" + _SIGNAL, "signal.example.org", 443),
    (f"mailtos://u:p@mail.example.org:587?smtp=mail.example.org&{_AN}", "mail.example.org", 587),
    (f"mailtos://u:p@mail.example.org?smtp=10.0.0.5&mode=ssl&{_AN}", "10.0.0.5", 465),
    (f"mailto://u:p@mail.example.org?{_AN}", "mail.example.org", 25),
    (f"mailtos://u:p@{_ANBIETER}", f"smtp.{_ANBIETER}", 587),           # Apprise kennt den Server des Anbieters
]


def test_jedes_angenommene_schema_kommt_in_den_proben_vor():
    assert {a.split("://")[0].lower() for a, *_ in ANGENOMMEN} == set(dienste.SCHEMATA)


@pytest.mark.parametrize("adresse, host, port", ANGENOMMEN)
def test_genanntes_ziel_ist_das_wohin_apprise_sendet(adresse, host, port, hinaus):
    if host is None:                                 # Lotwise bestimmt kein Ziel: abgelehnt, nichts geht hinaus
        with pytest.raises(ZielNichtErlaubt):
            bote.ziel(adresse)
        return
    _, z = bote.ziel(adresse)
    assert (z.host, z.port) == (host, port) and hinaus == []          # der Probelauf verbindet nie
    eintrag = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    offen = z.schema in ("http", "smtp")
    e = Bote(erlaubte=lambda: [eintrag + (" ohne-tls" if offen else "")],
             aufloesen=dns(["10.0.0.5" if offen else OEFFENTLICH])).senden(adresse, "t", "x", verwalter=True)
    if dienste.eintrag(eintrag) is None:             # Zahl statt Adresse: kommt gar nicht erst auf die Liste
        assert e.fehlerklasse == "ZielNichtErlaubt" and hinaus == []
        return
    assert not e.ok and e.fehlerklasse != "ZielNichtErlaubt"
    assert set(hinaus) == {(host, port)}


@pytest.mark.parametrize("adresse", [
    "ntfy://10.0.0.5?mode=private&to=x", "ntfy://u:p@10.0.0.5?to=x", "ntfys://169.254.169.254?mode=private&to=latest",
    "ntfys://thema?to=zweites", "ntfys://thema?token=a&token=b", "ntfys://thema?Mode=private", "ntfys://thema?%6dode=private",
    "ntfys://thema?token=a;mode=private", "ntfys://thema?token=a?mode=private", "ntfys://thema?attach=http://10.0.0.5/",
    "ntfys://thema?email=x%40example.org", "ntfys://thema?click=x", "ntfys://thema?auth=basic",
    "jsons://nas.example.org/x?+Host=intern", "jsons://nas.example.org/x?method=DELETE", "jsons://nas.example.org/x?:message=x",
    "jsons://nas.example.org/x?-x=1", "gotifys://nas.example.org/t?+X=1", "matrixs://t@matrix.example.org/x?mode=slack",
    "matrixs://t@matrix.example.org/x?path=/x", f"mailtos://u:p@mail.example.org?{_AN}&mode=insecure",
    f"mailtos://u:p@mail.example.org?{_AN}%2Cc%40example.org", f"mailtos://u:p@mail.example.org?{_AN}&bcc=c%40example.org",
    f"mailtos://u:p@mail.example.org?{_AN}&pgppub=/etc/passwd", "slack://" + _SLACK + "?mode=gov", f"tgram://{BOT}/1?template=/etc/passwd",
])
def test_nicht_erlaubter_parameter_wird_abgelehnt(adresse, hinaus):
    aufloesen = dns([OEFFENTLICH])
    with pytest.raises(ZielNichtErlaubt) as e:
        pruefen(adresse, ["nas.example.org", "mail.example.org", "matrix.example.org", "10.0.0.5"], aufloesen, verwalter=True)
    assert e.value.grund == "parameter" and aufloesen.aufrufe == [] and hinaus == []


@pytest.mark.parametrize("name", ["redirect", "rto", "cto", "verify", "retry", "wait", "optional", "store", "tag", "overflow", "format", "tz"])
@pytest.mark.parametrize("schema", sorted(dienste.SCHEMATA))
def test_allgemeine_parameter_von_apprise_sind_nirgends_erlaubt(schema, name):
    adresse = next(a for a, h, _ in ANGENOMMEN if h and a.startswith(schema + "://"))
    with pytest.raises(ZielNichtErlaubt) as e:
        pruefen(f"{adresse}{'&' if '?' in adresse else '?'}{name}=yes", [], dns([OEFFENTLICH]))
    assert e.value.grund == "parameter"


@pytest.mark.parametrize("adresse", ["ntfys://nas.example.org/a/b", "ntfys://a%0d%0ab.example.org/x", "json://a.example.org#x",
                                     "json://", "json", "ntfys://ntfy.sh:8080", "json://ä.example.org/", None])
def test_mehrere_empfaenger_oder_unbestimmbar_wird_abgelehnt(adresse, hinaus):
    with pytest.raises(ZielNichtErlaubt) as e:
        pruefen(adresse, ["nas.example.org", "a.example.org"], dns([OEFFENTLICH]), verwalter=True)
    assert e.value.grund == "form" and hinaus == []


def test_fremder_ort_im_versand_wird_angehalten(hinaus):
    """Wiche ein Dienst-Modul beim Versand vom geprüften Ort ab, ginge nichts hinaus."""
    ok, lauf = transport.senden("ntfys://nas.example.org/t", transport.Ort("https", "ntfy.sh", 443), "t", "x")
    assert not ok and lauf.verletzt and hinaus == []


def test_ohne_laufenden_versand_geht_nichts_hinaus(hinaus):
    apprise = transport.einrichten()
    a = apprise.Apprise(asset=apprise.AppriseAsset(async_mode=False))
    assert a.add("json://nas.example.org/x") and not a.notify(title="t", body="x") and hinaus == []


@pytest.fixture
def empfaenger():
    erhalten = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            erhalten.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass
    s = http.server.HTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=s.serve_forever, daemon=True)
    t.start()
    yield s.server_port, erhalten
    s.shutdown()
    s.server_close()


def test_echter_versand_an_lokalen_test_server(empfaenger):
    port, erhalten = empfaenger
    b = Bote(erlaubte=lambda: [f"127.0.0.1:{port} ohne-tls"])
    assert b.senden(f"json://127.0.0.1:{port}/{TOKEN}", "Lotwise", "Testmeldung von Lotwise.", verwalter=True) == bote.Ergebnis(True, None)
    assert [(x["title"], x["message"]) for x in erhalten] == [("Lotwise", "Testmeldung von Lotwise.")]


def test_echter_versand_ohne_eintrag_geht_nicht_hinaus(empfaenger):
    port, erhalten = empfaenger
    assert Bote().senden(f"json://127.0.0.1:{port}/x", "t", "x", verwalter=True) == bote.Ergebnis(False, "ZielNichtErlaubt")
    assert erhalten == []


def test_echter_versand_scheitert_mit_fehlerklasse():
    with socket.socket() as x:
        x.bind(("127.0.0.1", 0))
        port = x.getsockname()[1]
    e = Bote(erlaubte=lambda: [f"127.0.0.1:{port} ohne-tls"]).senden(f"json://127.0.0.1:{port}/x", "t", "x", verwalter=True)
    assert e == bote.Ergebnis(False, "NichtErreichbar")


# --- Antworten des Servers -----------------------------------------------------------------------------------------------

@pytest.fixture
def server():
    """server(antworten) -> (Port, erhaltene Pfade): lokaler Empfänger; antworten(handler) schreibt die Antwort."""
    offen = []

    def starten(antworten, tls=None):
        erhalten = []

        class H(http.server.BaseHTTPRequestHandler):
            def _alle(self):
                self.rfile.read(int(self.headers.get("content-length") or 0))
                erhalten.append((self.command, self.path))
                antworten(self)
            do_GET = do_POST = do_PUT = _alle

            def log_message(self, *a):
                pass
        s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        s.daemon_threads = True
        s.handle_error = lambda *a: None             # abgebrochener TLS-Aufbau
        if tls:
            s.socket = tls.wrap_socket(s.socket, server_side=True)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        offen.append(s)
        return s.server_port, erhalten
    yield starten
    for s in offen:
        s.shutdown()
        s.server_close()


def mit_status(code, **kopf):
    def antworten(h):
        h.send_response(code)
        for k, v in kopf.items():
            h.send_header(k, v)
        h.send_header("Content-Length", "0")
        h.end_headers()
    return antworten


@pytest.mark.parametrize("code", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("schema", ["json", "ntfy", "gotify"])
def test_weiterleitung_wird_nicht_befolgt(server, code, schema):
    ziel_port, beim_zweiten = server(mit_status(200))
    port, beim_ersten = server(mit_status(code, Location=f"http://127.0.0.1:{ziel_port}/intern"))
    e = Bote(erlaubte=lambda: [f"127.0.0.1:{port} ohne-tls"]).senden(f"{schema}://127.0.0.1:{port}/{TOKEN[:15]}", "t", "x", verwalter=True)
    assert e == bote.Ergebnis(False, "Umgeleitet")
    assert len(beim_ersten) == 1 and beim_zweiten == []


# --- Zeitgrenzen ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("adresse", ["jsons://nas.example.org/x", f"mailtos://u:p@mail.example.org?{_AN}"])
def test_zeitgrenzen_sind_fest(adresse, monkeypatch):
    """Was Apprise oder ein Dienst-Modul vorgibt, zählt nicht: es gelten die Grenzen von Lotwise."""
    gesehen = []

    def verbinden(ziel, timeout=None, *a, **kw):
        gesehen.append(timeout)
        raise ConnectionRefusedError("Test")
    monkeypatch.setattr("urllib3.util.connection.create_connection", verbinden)
    monkeypatch.setattr("socket.create_connection", verbinden)
    monkeypatch.setattr("apprise.url.URLBase.request_timeout", property(lambda self: (9999.0, 9999.0)))
    monkeypatch.setattr("apprise.plugins.email.base.NotifyEmail.socket_connect_timeout", 9999.0)
    _, z = bote.ziel(adresse)
    transport.senden(adresse, transport.Ort(z.schema, z.host, z.port), "t", "x")
    assert gesehen and max(gesehen) <= max(transport.VERBINDEN_S, transport.LESEN_S)


@pytest.mark.parametrize("beginn", [b"HTTP/1.1 200 OK\r\nX-Lang: ", b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n",
                                    b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: 99999\r\n\r\n"])
def test_server_der_tropfenweise_antwortet_haelt_den_versand_nicht_auf(server, monkeypatch, beginn):
    """Jedes Byte käme vor der Lesegrenze; die Gesamtgrenze trennt die Verbindung, auch wenn erst der Inhalt tropft."""
    monkeypatch.setattr(transport, "GESAMT_S", 1)
    getrennt = threading.Event()

    def tropfen(h):
        try:
            h.wfile.write(beginn)
            while not getrennt.wait(0.1):
                h.wfile.write(b"a")
                h.wfile.flush()
        except OSError:
            getrennt.set()
    port, _ = server(tropfen)
    e = Bote(erlaubte=lambda: [f"127.0.0.1:{port} ohne-tls"]).senden(f"json://127.0.0.1:{port}/x", "t", "x", verwalter=True)
    assert getrennt.wait(4) and e in (bote.Ergebnis(False, "Unklar"), bote.Ergebnis(True, None))   # ok: die 200 kam an, der Rest zählt nicht


# --- sicher nicht angekommen oder unklar ---------------------------------------------------------------------------------

def _senden(port, schema="json", **kw):
    return Bote(erlaubte=lambda: [f"127.0.0.1:{port} ohne-tls"], **kw).senden(f"{schema}://127.0.0.1:{port}/{TOKEN[:15]}", "t", "x", verwalter=True)


def _abbruch(h):
    h.connection.shutdown(socket.SHUT_RDWR)
    h.close_connection = True


@pytest.mark.parametrize("schema", ["json", "form", "ntfy", "gotify"])
def test_keine_antwort_nach_dem_senden_ist_unklar(server, schema, monkeypatch):
    monkeypatch.setattr(transport, "LESEN_S", 0.3)
    ende = threading.Event()
    port, erhalten = server(lambda h: ende.wait(30))
    assert _senden(port, schema) == bote.Ergebnis(False, "Unklar") and len(erhalten) == 1
    ende.set()
    port, erhalten = server(_abbruch)
    assert _senden(port, schema) == bote.Ergebnis(False, "Unklar") and len(erhalten) == 1


@pytest.mark.parametrize("code, klasse", [(400, "DienstFehler"), (401, "ZugangAbgelehnt"), (403, "ZugangAbgelehnt"), (404, "DienstFehler"),
                                          (429, "DienstFehler"), (503, "DienstFehler"), (500, "Unklar"), (502, "Unklar"), (504, "Unklar")])
def test_status_der_ablehnung(server, code, klasse):
    """Ein klares Nein ist ein Fehlschlag; bei 500, 502 und 504 kann die Nachricht schon verarbeitet sein."""
    port, _ = server(mit_status(code))
    assert _senden(port) == bote.Ergebnis(False, klasse)


def test_verbindung_gescheitert_oder_falsches_tls_ist_sicher_nicht_angekommen(server, monkeypatch):
    port, erhalten = server(mit_status(200))
    assert _senden(port, "jsons") == bote.Ergebnis(False, "NichtErreichbar") and erhalten == []      # TLS an einen Server ohne TLS

    def zeit(*a, **kw):
        raise TimeoutError("Test")
    monkeypatch.setattr("urllib3.util.connection.create_connection", zeit)
    assert _senden(port) == bote.Ergebnis(False, "NichtErreichbar")


class _Smtp(threading.Thread):
    """Kleiner SMTP-Server ohne TLS; nach_daten: Antwort nach der Nachricht, None trennt ohne Antwort."""

    def __init__(self, nach_daten, rcpt="250 ok", auth="235 ok", mail="250 ok", gruss="220 test", tls=None):
        super().__init__(daemon=True)
        self.nach_daten, self.rcpt, self.auth, self.nachrichten = nach_daten, rcpt, auth, 0
        self.mail, self.gruss, self.tls = mail, gruss, tls
        self.s = socket.create_server(("127.0.0.1", 0))
        self.port = self.s.getsockname()[1]
        self.start()

    def run(self):
        c, _ = self.s.accept()
        if self.tls:
            try:
                c = self.tls.wrap_socket(c, server_side=True)
            except OSError:                         # der Client nimmt das Zertifikat nicht an
                return
        with c, c.makefile("rwb") as f:
            def sagen(t):
                f.write(t.encode() + b"\r\n")
                f.flush()
            sagen(self.gruss)
            while zeile := f.readline().decode().strip().upper():
                if zeile.startswith("EHLO"):
                    sagen("250-test\r\n250 AUTH PLAIN")
                elif zeile.startswith("AUTH"):
                    sagen(self.auth)
                elif zeile.startswith("MAIL"):
                    sagen(self.mail)
                elif zeile.startswith("RCPT"):
                    sagen(self.rcpt)
                elif zeile == "DATA":
                    sagen("354 los")
                    while f.readline() != b".\r\n":
                        pass
                    self.nachrichten += 1
                    if self.nach_daten is None:
                        return
                    sagen(self.nach_daten)
                elif zeile == "QUIT":
                    sagen("221 bye")
                    return
                else:
                    sagen("250 ok")
        self.s.close()


@pytest.mark.parametrize("kw, erg, nachrichten", [
    ({"nach_daten": "250 ok"}, bote.Ergebnis(True, None), 1),
    ({"nach_daten": None}, bote.Ergebnis(False, "Unklar"), 1),
    ({"nach_daten": "554 nein"}, bote.Ergebnis(False, "DienstFehler"), 1),
    ({"nach_daten": "250 ok", "rcpt": "550 nein"}, bote.Ergebnis(False, "DienstFehler"), 0),
    ({"nach_daten": "250 ok", "mail": "553 nein"}, bote.Ergebnis(False, "DienstFehler"), 0),       # Absender abgelehnt
    ({"nach_daten": "250 ok", "gruss": "554 nein"}, bote.Ergebnis(False, "DienstFehler"), 0),      # schon die Begrüßung
    ({"nach_daten": "250 ok", "auth": "535 nein"}, bote.Ergebnis(False, "ZugangAbgelehnt"), 0),
])
def test_mail_unklar_nur_nach_der_nachricht(kw, erg, nachrichten):
    s = _Smtp(**kw)
    adresse = f"mailto://u:p@127.0.0.1:{s.port}?{_AN}"
    assert Bote(erlaubte=lambda: [f"127.0.0.1:{s.port} ohne-tls"]).senden(adresse, "t", "x", verwalter=True) == erg
    assert s.nachrichten == nachrichten


# --- ohne TLS, selbst signiertes Zertifikat ------------------------------------------------------------------------------

@pytest.mark.parametrize("adresse", ["ntfy://nas.example.org:8080/t", "gotify://nas.example.org:8080/" + TOKEN, "json://nas.example.org:8080/x",
                                     f"mailto://u:p@nas.example.org:8080?{_AN}"])
def test_ohne_tls_nur_mit_der_angabe_und_nur_im_eigenen_netz(adresse, hinaus):
    aufloesen = dns(["10.0.0.5"])
    with pytest.raises(ZielNichtErlaubt) as e:
        pruefen(adresse, ["nas.example.org:8080"], aufloesen, verwalter=True)
    assert e.value.grund == "tls" and e.value.ziel.offen and aufloesen.aufrufe == []
    erlaubt = ["nas.example.org:8080 ohne-tls"]
    assert pruefen(adresse, erlaubt, aufloesen, verwalter=True).offen
    for ips in ([OEFFENTLICH], ["10.0.0.5", OEFFENTLICH]):
        with pytest.raises(ZielNichtErlaubt) as e:
            pruefen(adresse, erlaubt, dns(ips), verwalter=True)
        assert e.value.grund == "tls_netz"
        assert Bote(erlaubte=lambda: erlaubt, aufloesen=dns(ips)).senden(adresse, "t", "x", verwalter=True).fehlerklasse == "ZielNichtErlaubt"
    assert hinaus == []


@pytest.mark.parametrize("adresse", [f"mailtos://u:p@nas.example.org:587?{_AN}", f"mailto://u:p@nas.example.org:587?mode=starttls&{_AN}",
                                     "jsons://nas.example.org:587/x"])
def test_mit_tls_braucht_es_die_angabe_nicht(adresse):
    assert not pruefen(adresse, ["nas.example.org:587"], dns([OEFFENTLICH]), verwalter=True).offen


@pytest.mark.parametrize("adresse", ["jsons://nas.example.org/x?verify=no", "ntfys://nas.example.org/t?verify=no", f"mailtos://u:p@nas.example.org?verify=no&{_AN}",
                                     f"mailto://u:p@nas.example.org?mode=insecure&{_AN}"])
@pytest.mark.parametrize("verwalter", [True, False])
def test_ueber_die_adresse_ist_beides_nicht_zu_erreichen(adresse, verwalter):
    with pytest.raises(ZielNichtErlaubt) as e:
        pruefen(adresse, ["nas.example.org:443 ohne-tls zertifikat-ungeprueft"], dns(["10.0.0.5"]), verwalter=verwalter)
    assert e.value.grund == "parameter"


def test_angaben_eines_eintrags_lesen():
    assert bote.server_liste("nas.example.org:8080 ntfy OHNE-TLS, a.example.org zertifikat-ungeprueft ohne-tls, b.example.org ohne-tls ntfy, "
                             "c.example.org ntfy gotify, d.example.org ohne-tls ohne-tls") == \
        ["nas.example.org:8080 ntfy ohne-tls", "a.example.org:443 ohne-tls zertifikat-ungeprueft", "b.example.org:443 ntfy ohne-tls"]


def test_die_angabe_gilt_nur_fuer_den_dienst_des_eintrags_und_nie_fuer_feste_dienste():
    liste = ["nas.example.org:443 gotify zertifikat-ungeprueft", "nas.example.org:443", "api.pushover.net:443 zertifikat-ungeprueft"]
    assert not pruefen("ntfys://nas.example.org/t", liste, dns(["10.0.0.5"]), dienst="ntfy").ungeprueft
    assert pruefen("gotifys://nas.example.org/" + TOKEN, liste, dns(["10.0.0.5"]), dienst="gotify").ungeprueft
    assert not pruefen(POVER, liste, dns([OEFFENTLICH])).ungeprueft


@pytest.fixture(scope="module")
def tls(tmp_path_factory):
    """Selbst signiertes Zertifikat für einen anderen Namen, wie es viele Heimserver haben."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    k = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "nas.example.org")])
    jetzt = dt.datetime.now(dt.UTC)
    z = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key()).serial_number(1)
         .not_valid_before(jetzt - dt.timedelta(days=1)).not_valid_after(jetzt + dt.timedelta(days=1)).sign(k, hashes.SHA256()))
    datei = tmp_path_factory.mktemp("tls") / "z.pem"
    datei.write_bytes(z.public_bytes(serialization.Encoding.PEM) + k.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    c.load_cert_chain(datei)
    return c


def test_selbst_signiertes_zertifikat_nur_mit_der_angabe(server, tls, recwarn):
    port, erhalten = server(mit_status(200), tls)
    adresse = f"jsons://127.0.0.1:{port}/x"
    assert Bote(erlaubte=lambda: [f"127.0.0.1:{port}"]).senden(adresse, "t", "x", verwalter=True) == bote.Ergebnis(False, "Zertifikat")
    assert erhalten == []
    b = Bote(erlaubte=lambda: [f"127.0.0.1:{port} zertifikat-ungeprueft"])
    assert b.senden(adresse, "t", "x", verwalter=True) == bote.Ergebnis(True, None) and len(erhalten) == 1
    assert not [w for w in recwarn if "127.0.0.1" in str(w.message)]                     # keine Warnung mit dem Namen des Servers
    assert Bote(erlaubte=lambda: [f"127.0.0.1:{port}"]).senden(adresse, "t", "x", verwalter=True).fehlerklasse == "Zertifikat"   # wirkt nicht nach


def test_mail_mit_selbst_signiertem_zertifikat_nur_mit_der_angabe(tls):
    for angabe, erg in (("", bote.Ergebnis(False, "Zertifikat")), (" zertifikat-ungeprueft", bote.Ergebnis(True, None))):
        s = _Smtp("250 ok", tls=tls)
        adresse = f"mailtos://u:p@127.0.0.1:{s.port}?mode=ssl&{_AN}"
        assert Bote(erlaubte=lambda: [f"127.0.0.1:{s.port}{angabe}"]).senden(adresse, "t", "x", verwalter=True) == erg   # noqa: B023
        assert s.nachrichten == (1 if erg.ok else 0)
