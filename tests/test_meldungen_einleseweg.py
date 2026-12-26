"""Meldung „Beleg gebucht“ über den echten Einleseweg: Belege hochladen (Route, Entscheidung, Buchung), ein Verkauf wartet auf
seinen Zugang, der Nachlauf bucht ihn im Hintergrund. Gemeldet wird erst, wenn auch der letzte Beleg eingetragen ist, und dann in
einer Nachricht. Nur das Lesen der Datei ist ersetzt (Musterleser), der Bote ist eine Attrappe. Nur erfundene Daten."""
import time

import pytest
from fastapi.testclient import TestClient

from lotwise import db
from lotwise.einlesen import annahme, depots, papier_selbst, selbst
from lotwise.meldungen import db as mdb, melder
from lotwise.web import nachlauf
from lotwise.web.schutz import Nutzer
from tests import test_einlesen_muster as m
from tests.attrappen_bote import BoteAttrappe
from tests.muster import depot as muster
from tools import muster_server as ms

BASIS = "http://testserver"
NORD, WELT = m.ISIN["nord"], m.ISIN["welt"]


class Uhr:
    def __init__(self):
        self.t = time.time()                    # der Eingang der Belege kommt aus der Datenbank, also die wirkliche Zeit

    def __call__(self):
        return self.t


@pytest.fixture
def lage(tmp_path):
    env = ms.umgebung(tmp_path, basis_url=BASIS, muster=False)
    con = db.oeffnen(ms.datenbank(env))
    muster.papier(con, NORD, "Nord")
    muster.papier(con, WELT, "Welt")
    app = ms.app(env)
    n = Nutzer("muster", "muster", True, app.state.konfig.pfad / "nutzer" / "muster")
    uhr, bote = Uhr(), BoteAttrappe()
    mel = app.state.meldungen = melder.Melder(app, env={}, jetzt=uhr, bote=bote, nutzer_liste=lambda: [n], gesperrt=lambda: set(),
                                              warten=lambda *a: 0)
    mc = mdb.oeffnen(n)
    s = mel.schluessel()
    mdb.schreibe(mc, lambda c: melder.weg_anlegen(c, n.id, s, "ntfy", "ntfys://erfunden", "Weg", "prozente", mel.jetzt_text()))
    mdb.schreibe(mc, lambda c: mdb.setze_einstellung(c, "ruhe_von", mdb.VORGABEN["ruhe_bis"]))    # keine Ruhezeit
    mc.close()
    mel.regel_anlegen(n, "beleg_gebucht")
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        app.state.lesen = m.lesen
        yield c, con, mel, n, uhr, bote
    con.close()


def _hochladen(c, *extrakte):
    r = c.post("/api/dokumente", files=[("dateien", (f"b{i}.pdf", m.datei(x), "application/pdf")) for i, x in enumerate(extrakte)])
    assert r.status_code == 200, r.text


def _kauf(nr, isin=WELT, datum="2026-03-13", stueck="20"):
    return m.abrechnung(isin=isin, beleg=str(nr), datum=datum, stueck=stueck)


def _gebucht(con):
    return con.execute("SELECT count(*) FROM dokument WHERE zustand = 'gebucht'").fetchone()[0]


def _minuten(mel, uhr, anzahl):
    """So viele Takte des Zeitplans: auswerten und senden."""
    for _ in range(anzahl):
        uhr.t += 61
        assert mel.lauf() == "ok" and mel.senden_lauf() == "ok"


def test_meldung_wartet_bis_der_nachlauf_den_letzten_beleg_gebucht_hat(lage, monkeypatch):
    c, con, mel, n, uhr, bote = lage
    angestossen = []
    monkeypatch.setattr(nachlauf, "anstossen", lambda app, n, warten=False: angestossen.append(n.id) or True)
    _hochladen(c, *[_kauf(i) for i in range(21, 25)], m.abrechnung(art="verkauf", stueck="10", beleg="11", datum="2026-04-02"))
    assert _gebucht(con) == 4                                        # der Verkauf wartet auf seinen Zugang
    r = c.post("/api/buchungen", json={"buchung": {"art": "kauf", "isin": NORD, "datum": "2026-03-02", "stueck": 20, "netto": 500.0,
                                                   "depot": "eigen"}})
    assert r.status_code == 201 and angestossen == ["muster"]
    assert c.get("/api/status").json()["belege"]["wartend"] == 1
    mel.anstossen("kurse")
    _minuten(mel, uhr, 10)
    assert bote.aufrufe == 0                                         # vier sind gebucht, aber der letzte läuft noch
    nachlauf._lauf(c.app, n, {"laeuft": True, "nochmal": False, "laeufe": 0})
    assert _gebucht(con) == 5
    _minuten(mel, uhr, 10)
    assert [t.split("\n")[0] for _, _, t in bote.gesendet] == ["5 Belege eingetragen."]


def test_kurslauf_mitten_im_hochladen_teilt_die_meldung_nicht(lage):
    """Die Oberfläche lädt in Paketen hoch. Endet dazwischen der Kurslauf, wertet er seine eigenen Regeln aus; die Belege
    warten trotzdem, bis eine Minute lang nichts mehr dazukommt."""
    c, con, mel, n, uhr, bote = lage
    mel.lauf()                                                       # der erste Blick nach dem Start wertet sofort aus
    _hochladen(c, _kauf(21), _kauf(22))
    for i in range(23, 33):                                          # über fünf Minuten, länger als das Sammelfenster
        mel.anstossen("kurse")
        uhr.t += 40
        _hochladen(c, _kauf(i))
        mel.lauf()
        mel.senden_lauf()
    assert _gebucht(con) == 12 and bote.aufrufe == 0
    _minuten(mel, uhr, 10)
    assert [t.split("\n")[0] for _, _, t in bote.gesendet] == ["12 Belege eingetragen."]


def test_von_selbst_gebuchtes_ist_je_hochladen_eine_zeile(lage):
    """Zwei Kontozeilen, die Lotwise von selbst bucht: Upload-Antwort, Status und Buchung nennen es, die Meldung zählt beide in einer Zeile."""
    c, con, mel, n, uhr, bote = lage
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    con.commit()
    mel.lauf()
    z = [m.umsatz(tag, betrag, "kapitaltransaktion", isin=NORD, vorschlag={"art": "steuer", "grund": "erfunden"}) for tag, betrag in (("2026-04-14", "-3.15"), ("2026-04-21", "-4.85"))]
    r = c.post("/api/dokumente", files=[("dateien", (f"s{i}.pdf", m.datei(x), "application/pdf"))
                                        for i, x in enumerate([m.abrechnung(isin=NORD, beleg="7400611", datum="2026-03-13", stueck="20"), m.kontoauszug(z, konto="9999999 03", nummer="4")])])
    assert r.status_code == 200 and r.json()["von_selbst"] == {"kontozeile": 2}, r.text
    assert c.get("/api/status").json()["pruefliste"]["von_selbst"] == {"kontozeile": 2}
    steuern = [b for b in c.get(f"/api/buchungen?isin={NORD}").json()["buchungen"] if b["art"] == "steuer"]
    fragen = {p["id"]: p for p in c.get("/api/pruefliste?status=alle").json()["pruefpunkte"]}
    assert len(steuern) == 2 and all(fragen[b["selbst_gebucht"]]["selbst"]["buchung"] == b["id"] for b in steuern)
    _minuten(mel, uhr, 10)
    assert [t.split("\n")[0] for _, _, t in bote.gesendet] == ["2 Belege eingetragen, von selbst: 2 Buchungen aus Kontoauszügen."]
    ziele = [x["ziel"] for x in c.get("/api/meldungen/verlauf").json()["meldungen"]]
    assert ziele.count({"art": "von_selbst", "id": None}) == 1


def test_was_spaeter_von_selbst_geschieht_steht_in_einer_meldung(lage, monkeypatch):
    """Offene Fragen eines vorhandenen Bestands gehen im nächsten Nachlauf von selbst auf: Eine Meldung nennt alles zusammen, danach kommt keine mehr."""
    c, con, mel, n, uhr, bote = lage
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    con.commit()
    mel.lauf()
    z = m.umsatz("2026-04-14", "-3.15", "kapitaltransaktion", isin=NORD, vorschlag={"art": "steuer", "grund": "erfunden"})
    neu = m.abrechnung(isin="ZZ00SPAE0006", name="SPAETWERK AG", wkn="ZZS006", beleg="7400622", datum="2026-03-16", stueck="4")
    with monkeypatch.context() as mp:                                 # wie eine Fassung, die von selbst nichts davon tut
        mp.setattr(selbst, "ARTEN", {"keine": "keine"})
        mp.setattr(papier_selbst, "anlegen", lambda *a, **k: None)
        mp.setattr(papier_selbst, "offene_loesen", lambda *a: False)
        _hochladen(c, _kauf(41, NORD), m.kontoauszug([z], konto="9999999 03", nummer="4"), neu)
        _minuten(mel, uhr, 10)
    vorher = len(bote.gesendet)
    annahme.wartende(con, abschnitt="auto")
    mel.anstossen("kurse")
    _minuten(mel, uhr, 10)
    assert [t.split("\n")[0] for _, _, t in bote.gesendet[vorher:]] == ["2 Belege eingetragen, von selbst: 1 Papier, 1 Buchung aus Kontoauszügen."]
    db.schreibe(con, lambda c: None)
    mel.anstossen("kurse")
    _minuten(mel, uhr, 10)
    assert len(bote.gesendet) == vorher + 1
