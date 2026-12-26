"""Adapter für die Nachhandelsdateien der Deutschen Börse: Dateiliste, Minutendateien als Strom, was als Kurs zählt, erlaubte Rechner.
Alle Dateien sind erfunden und haben nur den Aufbau der echten; Netz als Attrappe."""
import datetime as dt
import gzip
import io
import json
import logging
import socket
import ssl
import threading
import time
import urllib.error

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from lotwise.kurse.tag import Abruffehler, deutsche_boerse as db_

NORD, WEST, OST = "ZZ00NORD0001", "ZZ00WEST0002", "ZZ00OSTX0003"
VON = dt.datetime(2026, 12, 16, 8, 0, tzinfo=dt.UTC)
API = "https://mfs.deutsche-boerse.com/api/"


def zeile(isin=NORD, preis=101.5, zeit="08:22:07.123456789", **mehr):
    z = {"messageId": "posttrade", "rts": 1, "tradingDateAndTime": f"2026-12-16T{zeit}Z", "publicationDateAndTime": "2026-12-16T08:22:30.000000001Z",
         "instrumentIdentificationCode": isin, "price": preis, "priceCurrency": "EUR", "priceNotation": "MONE", "quantity": 10,
         "venueOfExecution": "XGAT", "venueOfPublication": "XCEF", "transactionIdentificationCode": "erfunden", "tradingSystem": "erfunden", **mehr}
    return {k: v for k, v in z.items() if v is not None}


def datei(*zeilen):
    return gzip.compress("".join(json.dumps(z) + "\n" for z in zeilen).encode())


class Netz:
    """minuten: {"08_22": Inhalt oder Abruffehler}; zählt jede Adresse."""

    def __init__(self, minuten, kennung="DGAT-posttrade", liste=None):
        self.minuten, self.kennung, self.liste, self.adressen = minuten, kennung, liste, []

    def __call__(self, url):
        self.adressen.append(url)
        if url == API + self.kennung:
            namen = [f"{self.kennung}-2026-12-16T{m}.json.gz" for m in sorted(self.minuten, reverse=True)]
            return io.BytesIO(self.liste if self.liste is not None else json.dumps(
                {"SourcePrefix": self.kennung, "GenerationDatetime": "2026-12-16 08:36:04.048 UTC",
                 "CurrentFiles": [f"{self.kennung}-daily-2026-12-15.json.gz", *namen, "../../etc/passwd", 7]}).encode())
        inhalt = self.minuten[url.removeprefix(f"{API}download/{self.kennung}-2026-12-16T").removesuffix(".json.gz")]
        if isinstance(inhalt, Exception):
            raise inhalt
        return io.BytesIO(inhalt)

    def dateien(self):
        return [u.rsplit("T", 1)[1][:5] for u in self.adressen if "/download/" in u]


def holen(netz, isins=(NORD,), geladen=(), platz="Tradegate", von=VON):
    return db_.abrufen(platz, set(isins), set(geladen), von, netz)


@pytest.mark.parametrize("platz,kennung", [("Tradegate", "DGAT-posttrade"), ("Xetra", "DETR-posttrade"), ("Frankfurt", "DFRA-posttrade")])
def test_kurs_mit_platz_waehrung_und_handelszeit(platz, kennung):
    netz = Netz({"08_22": datei(zeile(), zeile(WEST, 7))}, kennung)
    erg = holen(netz, platz=platz)
    k = erg.kurse[NORD]
    assert erg.kurse.keys() == {NORD} and erg.fehler is None and erg.handel
    assert (k.preis, k.waehrung, k.platz, k.zeit) == (101.5, "EUR", platz, dt.datetime(2026, 12, 16, 8, 22, 7, 123456, dt.UTC))
    assert netz.adressen == [API + kennung, f"{API}download/{kennung}-2026-12-16T08_22.json.gz"]


@pytest.mark.parametrize("anders", [{"priceNotation": "PERC"}, {"quantity": 0}, {"quantity": None}, {"price": 0}, {"price": -1}, {"price": None},
                                    {"price": "101"}, {"price": True}, {"price": 10**400}, {"quantity": 10**400}, {"price": 1e12}, {"flags": "CANC"}, {"flags": "ALGO,CANC"}, {"flags": ["CANC"]}, {"priceCurrency": None},
                                    {"tradingDateAndTime": "gestern"}, {"tradingDateAndTime": "2026-12-16T09:59:00.000000000Z"}])
def test_was_nicht_als_kurs_zaehlt_wird_ueberlesen_nicht_als_fehler_gewertet(anders):
    erg = holen(Netz({"08_22": datei({**zeile(preis=99.0), **anders} if None not in anders.values() else zeile(**anders) if "price" not in anders
                                     else {k: v for k, v in zeile().items() if k != "price"})}))
    assert erg.kurse == {} and erg.fehler is None and erg.geladen == {"2026-12-16T08_22"} and not erg.handel


def test_geaenderte_zeilen_zaehlen_und_die_spaeteste_handelszeit_gewinnt():
    erg = holen(Netz({"08_22": datei(zeile(preis=103, zeit="08:22:50.000000002", flags="AMND"), zeile(preis=102, zeit="08:22:50.000000001"),
                                     zeile(preis=101, zeit="08:21:59.900000000"))}))
    assert erg.kurse[NORD].preis == 103


def test_ein_spaeterer_handel_in_dollar_verdraengt_den_kurs_in_euro_nicht():
    dollar = {"priceCurrency": "USD"}
    netz = Netz({"08_22": datei(zeile(preis=106, zeit="08:22:10.0"), zeile(preis=124, zeit="08:22:30.0", **dollar), zeile(WEST, 50, "08:22:40.0", **dollar)),
                 "08_21": datei(zeile(WEST, 45, "08:21:30.0"))}, "DETR-posttrade")
    erg = holen(netz, (NORD, WEST), platz="Xetra")
    assert {i: (k.preis, k.waehrung) for i, k in erg.kurse.items()} == {NORD: (106, "EUR"), WEST: (45, "EUR")}


def test_neueste_datei_zuerst_und_nicht_mehr_als_noetig():
    netz = Netz({f"08_{m:02}": datei(zeile(preis=m, zeit=f"08:{m:02}:10.0"), *([zeile(WEST, m, f"08:{m:02}:20.0")] if m == 20 else [])) for m in range(10, 23)})
    erg = holen(netz, (NORD, WEST))
    assert netz.dateien() == ["08_22", "08_21", "08_20"] and (erg.kurse[NORD].preis, erg.kurse[WEST].preis) == (22, 20)
    assert len(erg.geladen) == 13                            # auch die übersprungenen sind erledigt
    netz.adressen.clear()
    netz.minuten["08_23"] = datei(zeile(WEST, 5, "08:23:01.0"))
    erg = holen(netz, (NORD, WEST), erg.geladen)
    assert netz.dateien() == ["08_23"] and erg.kurse.keys() == {WEST}


def test_handel_kurz_vor_der_minute_der_datei_kann_in_der_vorigen_noch_juenger_stehen():
    netz = Netz({"08_22": datei(zeile(preis=1, zeit="08:21:10.0")), "08_21": datei(zeile(preis=2, zeit="08:21:50.0")), "08_20": datei(zeile(preis=3, zeit="08:20:50.0"))})
    assert holen(netz).kurse[NORD].preis == 2 and netz.dateien() == ["08_22", "08_21"]


def test_ohne_handel_wird_das_ganze_fenster_einmal_geladen_nie_aelteres_und_nie_die_sammeldatei():
    netz = Netz({m: datei(zeile(WEST, zeit=f"{m.replace('_', ':')}:05.0")) for m in ("07_58", "07_59", "08_00", "08_01", "08_02")})
    erg = holen(netz)
    assert netz.dateien() == ["08_02", "08_01", "08_00"] and erg.kurse == {} and erg.handel
    netz.adressen.clear()
    assert holen(netz, geladen=erg.geladen).fehler is None and netz.adressen == [API + "DGAT-posttrade"]
    assert not any("daily" in u or "passwd" in u for u in netz.adressen)


GUT = datei(zeile(), zeile(OST))


@pytest.mark.parametrize("inhalt,klasse", [
    (GUT[:-9], "format"), (b"", "format"), (b"<html>nein</html>", "format"), (gzip.compress(json.dumps(zeile()).encode() + b"\n{kaputt\n"), "format"),
    (gzip.compress(json.dumps(zeile()).encode() + b"\n[1]\n"), "format"), (gzip.compress(json.dumps(zeile()).encode() + b"\n" + b"x" * 20_000), "zu_gross"),
    (gzip.compress(json.dumps(zeile()).encode() + b"\n" + b"\n" * (db_.MAX_ENTPACKT + 1)), "zu_gross")])
def test_kaputte_abgeschnittene_oder_zu_grosse_datei_speichert_nichts_und_kommt_nie_wieder(inhalt, klasse):
    netz = Netz({"08_21": GUT, "08_22": inhalt})
    erg = holen(netz)
    assert (erg.fehler, erg.kurse, erg.geladen, netz.dateien()) == (klasse, {}, {"2026-12-16T08_22"}, ["08_22"])
    erg = holen(netz, geladen=erg.geladen)                   # der nächste Lauf macht dahinter weiter
    assert erg.fehler is None and erg.kurse[NORD].preis == 101.5


def test_gepackt_zu_gross_bricht_beim_lesen_ab(monkeypatch):
    monkeypatch.setattr(db_, "MAX_GEPACKT", 100_000)

    class Endlos(io.RawIOBase):
        gelesen = 0

        def read(self, n=-1):
            Endlos.gelesen += n
            return gzip.compress(b"", 0)[:10] if Endlos.gelesen == n else b"\x00\x05\x00\xfa\xff" + b"\n" * 5
    netz = Netz({"08_22": b""})
    strom = Endlos()
    erg = db_.abrufen("Tradegate", {NORD}, set(), VON, lambda url: strom if "/download/" in url else netz(url))
    assert erg.fehler in ("zu_gross", "format") and erg.kurse == {}


def test_was_vor_dem_fehler_gelesen_war_gilt_ein_netzfehler_wird_wieder_versucht():
    netz = Netz({"08_22": datei(zeile()), "08_21": Abruffehler("netz"), "08_20": datei(zeile(WEST, zeit="08:20:05.0"))})
    erg = holen(netz, (NORD, WEST))
    assert erg.fehler == "netz" and erg.kurse.keys() == {NORD} and erg.geladen == {"2026-12-16T08_22"}
    netz.minuten["08_21"] = datei()
    erg = holen(netz, (WEST,), erg.geladen)
    assert erg.kurse.keys() == {WEST} and erg.fehler is None


@pytest.mark.parametrize("liste", [b"", b"[]", b"{}", b'{"CurrentFiles": "x"}', b'{"CurrentFiles": ["anders-2026.gz"]}', b"x" * 3_000_000])
def test_unlesbare_dateiliste(liste):
    netz = Netz({"08_22": GUT}, liste=liste)
    erg = holen(netz)
    assert erg.fehler in ("format", "zu_gross") and netz.dateien() == []


# --- Rechner und Weiterleitungen ---
SPEICHER = "https://storage.googleapis.com/erfunden/datei.json.gz?X-Goog-Signature=erfundenegeheimeunterschrift"


class Oeffner:
    def __init__(self, *antworten):
        self.antworten, self.anfragen = list(antworten), []

    def open(self, anfrage, timeout=None):
        self.anfragen.append(anfrage)
        a = self.antworten.pop(0)
        if isinstance(a, tuple):
            raise urllib.error.HTTPError(anfrage.full_url, a[0], "x", {"Location": a[1]} if a[1] else {}, None)
        if isinstance(a, Exception):
            raise a
        return io.BytesIO(a)


def _dns(ip="142.250.0.1"):
    return lambda host, port, *a: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]


DOWNLOAD = API + "download/DGAT-posttrade-2026-12-16T08_22.json.gz"


def test_ein_sprung_zum_speicher_mit_neutraler_kennung(caplog):
    o = Oeffner((301, SPEICHER), b"inhalt")
    with caplog.at_level(logging.DEBUG):
        assert db_.oeffnen(DOWNLOAD, oeffner=o, aufloesen=_dns()).read(100) == b"inhalt"
    assert [a.full_url for a in o.anfragen] == [DOWNLOAD, SPEICHER] and "Signature" not in caplog.text
    assert all(a.get_header("User-agent") == "Lotwise" and a.get_header("Cookie") is None for a in o.anfragen)


@pytest.mark.parametrize("ziel", ["http://storage.googleapis.com/x", "https://storage.googleapis.com:8443/x", "https://storage.googleapis.com.example.org/x",
                                  SPEICHER.replace("https://", "https://a@"), "https://example.org/x", "https://mfs.deutsche-boerse.com/x", "/api/x", "https://[", ""])
def test_jede_andere_weiterleitung_wird_nicht_befolgt(ziel):
    o = Oeffner((301, ziel), b"inhalt")
    with pytest.raises(Abruffehler) as e:
        db_.oeffnen(DOWNLOAD, oeffner=o, aufloesen=_dns())
    assert e.value.klasse == "umleitung" and len(o.anfragen) == 1


def test_keine_zweite_weiterleitung_und_keine_bei_der_dateiliste():
    o = Oeffner((301, SPEICHER), (302, SPEICHER), b"inhalt")
    with pytest.raises(Abruffehler, match="umleitung"):
        db_.oeffnen(DOWNLOAD, oeffner=o, aufloesen=_dns())
    assert len(o.anfragen) == 2
    o = Oeffner((301, SPEICHER), b"inhalt")
    with pytest.raises(Abruffehler, match="umleitung"):
        db_.oeffnen(API + "DGAT-posttrade", oeffner=o, aufloesen=_dns())
    assert len(o.anfragen) == 1


@pytest.mark.parametrize("url", ["https://example.org/api/x", "http://mfs.deutsche-boerse.com/api/x", "https://storage.googleapis.com/x", "file:///etc/passwd"])
def test_fremde_adresse_geht_nicht_hinaus(url):
    o = Oeffner(b"x")
    with pytest.raises(Abruffehler, match="ziel"):
        db_.oeffnen(url, oeffner=o, aufloesen=_dns())
    assert o.anfragen == []


@pytest.mark.parametrize("ip", ["127.0.0.1", "169.254.169.254", "172.16.0.5", "0.0.0.0"])
def test_name_der_ins_eigene_netz_zeigt_wird_nicht_angefragt(ip):
    o = Oeffner(b"x")
    with pytest.raises(Abruffehler, match="ziel"):
        db_.oeffnen(DOWNLOAD, oeffner=o, aufloesen=_dns(ip))
    assert o.anfragen == []


@pytest.mark.parametrize("antwort,klasse", [((429, None), "429"), ((503, None), "netz"), ((404, None), "http"), (urllib.error.URLError("weg"), "netz"),
                                            (TimeoutError(), "netz")])
def test_fehlerklassen_ohne_adresse(antwort, klasse):
    with pytest.raises(Abruffehler) as e:
        db_.oeffnen(DOWNLOAD, oeffner=Oeffner(antwort), aufloesen=_dns())
    assert e.value.klasse == klasse and "boerse" not in str(e.value) and e.value.__cause__ is None


class Troepfler:
    """Echter lokaler Server mit TLS und erfundenem Zertifikat. Schickt je Verbindung `sofort` auf einmal und `rest` tröpfelnd,
    alle 0,1 s ein Byte und höchstens 6 s lang."""

    def __init__(self, ordner):
        schluessel = ec.generate_private_key(ec.SECP256R1())
        name, jetzt = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "erfunden")]), dt.datetime.now(dt.UTC)
        zertifikat = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(schluessel.public_key()).serial_number(1)
                      .not_valid_before(jetzt - dt.timedelta(1)).not_valid_after(jetzt + dt.timedelta(1))
                      .add_extension(x509.SubjectAlternativeName([x509.DNSName(h) for h in db_.HOSTS]), False).sign(schluessel, hashes.SHA256()))
        (ordner / "z.pem").write_bytes(zertifikat.public_bytes(serialization.Encoding.PEM) + schluessel.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        self.vertraut = ssl.create_default_context(cafile=ordner / "z.pem")
        self.kontext = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.kontext.load_cert_chain(ordner / "z.pem")
        self.antworten, self.lauscht = [], socket.create_server(("127.0.0.1", 0))
        self.port = self.lauscht.getsockname()[1]
        threading.Thread(target=self._bedienen, daemon=True).start()

    def _bedienen(self):
        while True:
            try:
                roh, _ = self.lauscht.accept()
                with self.kontext.wrap_socket(roh, server_side=True) as s:
                    s.recv(65536)
                    sofort, rest = self.antworten.pop(0)
                    s.sendall(sofort)
                    ende = time.monotonic() + 6
                    for b in rest:
                        if time.monotonic() > ende:
                            break
                        s.sendall(bytes([b]))
                        time.sleep(0.1)
            except OSError:
                if self.lauscht.fileno() < 0:
                    return


@pytest.fixture
def server(tmp_path, monkeypatch):
    t, verbinden = Troepfler(tmp_path), socket.create_connection
    monkeypatch.setattr(socket, "create_connection", lambda ziel, *a, **kw: verbinden(("127.0.0.1", t.port), *a, **kw))
    t.oeffner = db_.oeffner_bauen(t.vertraut)
    yield t
    t.lauscht.close()


GUTER_KOPF = b"HTTP/1.1 200 OK\r\nContent-Length: 500\r\n\r\n"


def test_verbindung_ueber_den_eigenen_oeffner(server):
    server.antworten = [(f"HTTP/1.1 301 x\r\nLocation: {SPEICHER}\r\nContent-Length: 0\r\n\r\n".encode(), b""), (GUTER_KOPF + b"y" * 500, b"")]
    strom, teile = db_.oeffnen(DOWNLOAD, oeffner=server.oeffner, aufloesen=_dns()), []
    while stueck := strom.read(db_.STUECK):
        teile.append(stueck)
    strom.close()
    assert b"".join(teile) == b"y" * 500


@pytest.mark.parametrize("antworten", [
    [(GUTER_KOPF, b"x" * 500)],
    [(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n1f4\r\n", b"x" * 500)],
    [(b"HTTP/1.1 200 OK\r\n", b"X-Lang: " + b"x" * 500)],
    [(b"", b"HTTP/1.1 200 OK" + b" " * 500)],
    [(b"HTTP/1.1 301 x\r\nContent-Length: 0\r\nLocation: ", SPEICHER.encode() + b"x" * 500)]],
    ids=["inhalt", "stuecke", "kopfzeilen", "statuszeile", "weiterleitung"])
@pytest.mark.messung
def test_troepfelnde_antwort_endet_mit_der_frist_der_ganzen_anfrage(server, monkeypatch, antworten):
    monkeypatch.setattr(db_, "GESAMT_S", 1)
    server.antworten = antworten
    beginn = time.monotonic()
    with pytest.raises(Abruffehler, match="netz"):
        strom = db_.oeffnen(DOWNLOAD, oeffner=server.oeffner, aufloesen=_dns())
        while strom.read(db_.STUECK):
            pass
    assert time.monotonic() - beginn < 2.5


def test_abgerissene_verbindung_ist_ein_fehler_des_netzes_nicht_der_datei(server):
    server.antworten = [(GUTER_KOPF + b"x" * 100, b"")]
    strom = db_.oeffnen(DOWNLOAD, oeffner=server.oeffner, aufloesen=_dns())
    with pytest.raises(Abruffehler, match="netz"):
        while strom.read(db_.STUECK):
            pass


@pytest.mark.messung
def test_die_frist_gilt_ueber_den_sprung_zum_speicher_hinweg(server, monkeypatch):
    monkeypatch.setattr(db_, "GESAMT_S", 2)
    kopf = f"HTTP/1.1 301 x\r\nLocation: {SPEICHER}\r\nContent-Length: 0\r\n".encode()
    server.antworten = [(kopf, b"X: abcdefgh\r\n\r\n"), (GUTER_KOPF, b"x" * 500)]      # der erste Teil dauert schon 1,5 s
    beginn = time.monotonic()
    with pytest.raises(Abruffehler, match="netz"):
        strom = db_.oeffnen(DOWNLOAD, oeffner=server.oeffner, aufloesen=_dns())
        while strom.read(db_.STUECK):
            pass
    assert 1.5 < time.monotonic() - beginn < 3
