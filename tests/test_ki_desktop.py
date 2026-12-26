"""Erweiterung für die Desktop-App (lotwise/ki/desktop): Paket mit vorbelegter Adresse und ohne Schlüssel; die Brücke spricht über
stdio mit dem Programm und über HTTP mit dem echten Server. Braucht node, sonst übersprungen; ohne Netz nach außen."""
import datetime as dt
import http.server
import io
import ipaddress
import json
import os
import queue
import shutil
import ssl
import subprocess
import threading
import zipfile

import pytest

from lotwise.ki import desktop
from tests import ki_hilfe as h
from tests import test_einlesen_muster as m

NODE = shutil.which("node")
mit_node = pytest.mark.skipif(not NODE, reason="ohne node")
MODERN = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientInfo": {"name": "t", "version": "1"},
          "io.modelcontextprotocol/clientCapabilities": {}}


class Bruecke:
    """Die Brücke aus dem Paket, so gestartet, wie es das Manifest sagt."""
    def __init__(self, ordner, adresse, schluessel="", /, **werte):
        paket = ordner / "paket"
        with zipfile.ZipFile(io.BytesIO(desktop.paket(adresse, "1.2.3"))) as z:
            z.extractall(paket)
            k = json.loads(z.read("manifest.json"))["server"]["mcp_config"]
        werte = {"adresse": adresse, "schluessel": schluessel, **werte}
        env = dict(os.environ)
        for n, w in k["env"].items():                                           # nicht ausgefüllte Felder bleiben als Platzhalter stehen
            env[n] = w if (f := w[len("${user_config."):-1]) not in werte else str(werte[f])
        self.p = subprocess.Popen([NODE, *(a.replace("${__dirname}", str(paket)) for a in k["args"])], env=env, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.zeilen, self.n = queue.Queue(), 0
        threading.Thread(target=lambda: [self.zeilen.put(z) for z in self.p.stdout], daemon=True).start()

    def sende(self, **nachricht):
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", **nachricht}, ensure_ascii=False).encode() + b"\n")
        self.p.stdin.flush()

    def __call__(self, method, **params):
        self.n += 1
        self.sende(id=self.n, method=method, params=params)
        r = json.loads(self.zeilen.get(timeout=60))
        assert r["jsonrpc"] == "2.0" and r["id"] == self.n
        return r

    def anfangen(self):
        r = self("initialize", protocolVersion="2025-11-25", capabilities={}, clientInfo={"name": "t", "version": "1"})["result"]
        self.sende(method="notifications/initialized")
        return r

    def werkzeug(self, name, **werte):
        r = self("tools/call", name=name, arguments=werte)["result"]
        return bool(r.get("isError")), json.loads(r["content"][0]["text"])

    def zu(self):
        self.p.stdin.close()
        assert self.p.wait(20) == 0
        return self.p.stderr.read().decode()


@pytest.fixture
def lauf(tmp_path, monkeypatch):
    with h.laufend(tmp_path, monkeypatch) as (basis, app):
        app.state.lesen = m.lesen
        offen = []

        def bruecke(schluessel, **werte):
            (ordner := tmp_path / f"b{len(offen)}").mkdir()
            offen.append(Bruecke(ordner, basis, schluessel, **werte))
            return offen[-1]
        yield app, bruecke
        for b in offen:
            b.p.kill()
            b.p.wait()


def test_paket_mit_adresse_ohne_schluessel(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    app = h.bauen(tmp_path, monkeypatch)
    geheim = h.schluessel(app)
    with TestClient(app, base_url=h.BASIS) as c:
        assert c.get("/api/ki/lotwise.mcpb").status_code == 401
        c.post("/api/anmeldung/lokal", json={"name": "erika", "passwort": h.PW}, headers={"Origin": h.BASIS})
        r = c.get("/api/ki/lotwise.mcpb")
    assert r.status_code == 200 and 'filename="lotwise.mcpb"' in r.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert sorted(z.namelist()) == ["manifest.json", "server/bruecke.js", "symbol.png"]
        k, alles = json.loads(z.read("manifest.json")), b"".join(z.read(n) for n in z.namelist())
    assert geheim.encode() not in alles and b"erika" not in alles
    assert k["manifest_version"] == "0.3" and k["name"] == "lotwise" and k["server"]["type"] == "node"
    assert k["server"]["entry_point"] == "server/bruecke.js" and k["icon"] == "symbol.png"
    felder = k["user_config"]
    assert felder["adresse"]["default"] == h.BASIS + "/mcp"
    assert felder["schluessel"]["sensitive"] is True and felder["schluessel"]["required"] is True and "default" not in felder["schluessel"]
    assert felder["ordner"]["type"] == "directory" and felder["zertifikat"]["type"] == "file"
    assert all(w in {f"${{user_config.{f}}}" for f in felder} for w in k["server"]["mcp_config"]["env"].values())
    assert "user_config" not in json.dumps(k["server"]["mcp_config"]["args"])     # der Schlüssel nie in der Befehlszeile


@pytest.mark.parametrize("version,erwartet", [("1.2.3", "1.2.3"), ("1.2.3-rc.1", "1.2.3-rc.1"), ("test", "0.0.0"), ("v0.2", "0.0.0")])
def test_versionsangabe_ist_immer_gueltig(version, erwartet):
    with zipfile.ZipFile(io.BytesIO(desktop.paket(h.BASIS, version))) as z:
        assert json.loads(z.read("manifest.json"))["version"] == erwartet


@mit_node
def test_beide_protokollstaende(lauf):
    app, bruecke = lauf
    b = bruecke(h.schluessel(app))
    assert b.anfangen()["serverInfo"]["name"] == "lotwise"
    namen = {w["name"] for w in b("tools/list")["result"]["tools"]}
    assert "zustand" in namen and "datei_uebertragen" not in namen                # nur lesen: nichts zu übertragen
    fehler, r = b.werkzeug("zustand")
    assert not fehler and r["zugang"]["recht"] == "lesen"
    # neuer Stand: jede Nachricht steht für sich, mit passenden Köpfen
    r = b("tools/call", name="papiere", arguments={"suche": "Müller"}, _meta=MODERN)
    assert "result" in r and not r["result"].get("isError"), r
    assert "result" in b("tools/list", _meta=MODERN)
    assert b("prompts/get", name="grundlagen", _meta=MODERN)["result"]["messages"]
    assert "lw_" not in b.zu() and b.zeilen.empty()                               # auf die Benachrichtigung kam nichts


@mit_node
def test_datei_uebertragen_nur_aus_dem_ordner(lauf, tmp_path):
    app, bruecke = lauf
    ordner = tmp_path / "Belege für Lotwise"
    (ordner / "neu").mkdir(parents=True)
    (ordner / "neu" / "Käufe.csv").write_text("Datum;Art;ISIN;Stück;Betrag\n2026-03-02;kauf;ZZ00NORD0002;7;543,21\n", encoding="utf-8")
    (ordner / "b.pdf").write_bytes(m.datei(m.abrechnung(beleg="7000009", datum="2026-06-02")))
    (ordner / "geheim.txt").write_text("x")
    (tmp_path / "fremd.pdf").write_bytes(b"%PDF-fremd")
    b = bruecke(h.schluessel(app, "schreiben"), ordner=ordner)
    b.anfangen()
    w = {w["name"]: w for w in b("tools/list")["result"]["tools"]}["datei_uebertragen"]
    assert w["inputSchema"]["additionalProperties"] is False and w["inputSchema"]["required"] == ["pfad"]
    fehler, r = b.werkzeug("datei_uebertragen", pfad="neu/Käufe.csv")
    assert not fehler, r
    assert b.werkzeug("import_vorschau", datei_id=r["datei_id"])[1]["zeilen"]
    fehler, r = b.werkzeug("datei_uebertragen", pfad=str(ordner / "b.pdf"))
    assert not fehler and not b.werkzeug("beleg_hochladen", datei_id=r["datei_id"], probe=True)[0]
    for pfad in (str(tmp_path / "fremd.pdf"), "../fremd.pdf", "geheim.txt", "fehlt.pdf", "neu", ""):
        fehler, r = b.werkzeug("datei_uebertragen", pfad=pfad)
        assert fehler and r["fehler"]["text"], pfad
    assert b.werkzeug("datei_uebertragen", pfad="b.pdf", probe=True)[0]            # unbekannte Angaben werden abgewiesen
    try:
        os.symlink(tmp_path / "fremd.pdf", ordner / "link.pdf")
    except OSError:
        pass                                                                      # ohne Recht für Verknüpfungen (Windows)
    else:
        assert b.werkzeug("datei_uebertragen", pfad="link.pdf")[0]
    ohne = bruecke(h.schluessel(app, "schreiben"))
    ohne.anfangen()
    fehler, r = ohne.werkzeug("datei_uebertragen", pfad=str(ordner / "b.pdf"))
    assert fehler and "Ordner" in r["fehler"]["text"]


@mit_node
def test_fehler_sind_verstaendlich_und_ohne_schluessel(lauf, tmp_path):
    app, bruecke = lauf
    falsch = "lw_" + "a" * 52
    b = bruecke(falsch)
    r = b("initialize", protocolVersion="2025-11-25", capabilities={}, clientInfo={"name": "t", "version": "1"})
    assert "Zugangsschlüssel" in r["error"]["message"]
    b.p.stdin.write(b"kein json\n")
    b.p.stdin.flush()
    assert json.loads(b.zeilen.get(timeout=20))["error"]["code"] == -32700
    assert falsch not in b.zu()
    (tmp_path / "weg").mkdir()
    weg = Bruecke(tmp_path / "weg", "http://127.0.0.1:1", falsch)                  # dort lauscht nichts
    assert "erreich" in weg("ping")["error"]["message"]
    weg.zu()


def _zertifikat(ordner):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    s, name = ec.generate_private_key(ec.SECP256R1()), x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "test")])
    jetzt = dt.datetime.now(dt.timezone.utc)
    z = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(s.public_key()).serial_number(1)
         .not_valid_before(jetzt - dt.timedelta(days=1)).not_valid_after(jetzt + dt.timedelta(days=1))
         .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False)
         .add_extension(x509.BasicConstraints(ca=True, path_length=None), True).sign(s, hashes.SHA256()))
    (ordner / "ca.pem").write_bytes(z.public_bytes(serialization.Encoding.PEM))
    (ordner / "s.pem").write_bytes(s.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return ordner / "ca.pem", ordner / "s.pem"


@mit_node
def test_eigenes_zertifikat_nur_mit_datei_und_keine_umleitung(tmp_path):
    gesehen = []

    class Antwort(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            gesehen.append((self.path, self.headers["Authorization"]))
            daten = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            um = daten["method"] == "umleiten"
            aus = b"" if um else json.dumps({"jsonrpc": "2.0", "id": daten["id"], "result": {}}).encode()
            self.send_response(307 if um else 200)
            self.send_header("Location", "/anderswo") if um else self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(aus)))
            self.end_headers()
            self.wfile.write(aus)

        def log_message(self, *a):
            pass
    ca, s = _zertifikat(tmp_path)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Antwort)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(ca, s)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    adresse, k = f"https://127.0.0.1:{server.server_port}", "lw_" + "b" * 52
    try:
        (tmp_path / "ohne").mkdir()
        (tmp_path / "mit").mkdir()
        ohne = Bruecke(tmp_path / "ohne", adresse, k)
        assert "Zertifikat" in ohne("ping")["error"]["message"] and gesehen == []  # der Schlüssel ging nicht hinaus
        ohne.zu()
        mit = Bruecke(tmp_path / "mit", adresse, k, zertifikat=ca)
        assert mit("ping")["result"] == {} and gesehen == [("/mcp", "Bearer " + k)]
        assert "leitet" in mit("umleiten")["error"]["message"] and len(gesehen) == 2
        mit.zu()
    finally:
        server.shutdown()
        server.server_close()


def test_pruefung_des_zertifikats_wird_nie_abgeschaltet():
    text = (desktop.ORDNER / "bruecke.js").read_text(encoding="utf-8")
    assert "rejectUnauthorized" not in text and "NODE_TLS_REJECT_UNAUTHORIZED" not in text and "require('node:" in text


ABFANGEN = r"""
const fs = require('node:fs'), { PassThrough } = require('node:stream'), ein = new PassThrough();
Object.defineProperty(process, 'stdin', { value: ein });
for (const n of ['realpathSync', 'statSync', 'lstatSync', 'readFileSync', 'openSync']) {
  const echt = fs[n];
  fs[n] = (p, ...r) => { if (/fremd/.test(String(p))) { process.stderr.write('ZUGRIFF ' + p + '\n'); throw new Error('abgefangen'); } return echt(p, ...r); };
}
require(process.argv[1]);
ein.write(JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: 'datei_uebertragen', arguments: { pfad: process.argv[2] } } }) + '\n');
setTimeout(() => process.exit(0), 700);
"""


@mit_node
@pytest.mark.parametrize("pfad", [r"\\fremd.example\freigabe\a.pdf", "//fremd.example/freigabe/a.pdf", r"\\?\UNC\fremd.example\f\a.pdf",
                                  "../fremd/a.pdf", "/fremd/a.pdf"])
def test_pfade_ausserhalb_werden_nie_angefasst(tmp_path, pfad):
    """Schon das Nachsehen auf einer Netzfreigabe meldete den Rechner dort an: außerhalb des Ordners darf kein Dateizugriff geschehen."""
    if os.name != "nt" and "\\" in pfad:
        pytest.skip("nur unter Windows eine Netzfreigabe")
    (tmp_path / "belege").mkdir()
    env = {**os.environ, "LOTWISE_ADRESSE": "http://127.0.0.1:9/mcp", "LOTWISE_SCHLUESSEL": "x", "LOTWISE_ORDNER": str(tmp_path / "belege")}
    skript = os.path.join(os.path.dirname(desktop.__file__), "desktop", "bruecke.js")
    if not os.path.exists(skript):
        skript = os.path.join(os.path.dirname(desktop.__file__), "bruecke.js")
    r = subprocess.run([NODE, "-e", ABFANGEN, skript, pfad], env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert "Andere Ordner sind gesperrt" in r.stdout and "ZUGRIFF" not in r.stderr, r.stderr


@mit_node
@pytest.mark.parametrize("adresse", ["http://lotwise.example.org/mcp", "http://127.0.0.1.example.org/mcp", "http://localhost.example.org/mcp"])
def test_ohne_verschluesselung_nur_auf_dem_eigenen_rechner(tmp_path, adresse):
    """Sonst ginge der Schlüssel lesbar durchs Netz. Nichts wird gesendet: die Antwort nennt die Adresse, nicht das Netz."""
    b = Bruecke(tmp_path, adresse, "lw_" + "a" * 52)
    try:
        text = b("initialize", protocolVersion="2025-11-25", capabilities={}, clientInfo={"name": "t", "version": "1"})["error"]["message"]
        assert "https://" in text and "eigenen Rechner" in text and "erreichbar" not in text
    finally:
        b.p.kill()
        b.p.wait()


@mit_node
@pytest.mark.parametrize("adresse", ["http://localhost:1/mcp", "http://127.0.0.1:1/mcp", "http://[::1]:1/mcp"])
def test_eigener_rechner_ohne_verschluesselung(tmp_path, adresse):
    b = Bruecke(tmp_path, adresse, "lw_" + "a" * 52)
    try:
        text = b("initialize", protocolVersion="2025-11-25", capabilities={}, clientInfo={"name": "t", "version": "1"})["error"]["message"]
        assert "nicht erreichbar" in text                                         # gesendet, nur lauscht dort niemand
    finally:
        b.p.kill()
        b.p.wait()
