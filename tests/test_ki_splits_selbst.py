"""Von selbst gebuchte Splits im KI-Zugang: Lösung und Papier nennen sie, zurück geht es über die Buchung, und danach steht die Frage wieder
da. Eine Frage zu öffnen nimmt keine Buchung weg. Nur erfundene Daten."""
import pytest
from fastapi.testclient import TestClient

from lotwise import db
from lotwise.kurse import splits
from tests import ki_hilfe as h
from tests import test_kurse_splits_selbst as sp


def _fuellen(datei):
    con = db.oeffnen(datei)
    con.execute("INSERT OR IGNORE INTO depot(id, name) VALUES ('eigen', 'Eigenes')")
    sp.bestand(con)
    sp.meldung(con)
    sp.lauf(con)
    con.close()


@pytest.fixture
def ki(tmp_path, monkeypatch):
    app = h.bauen(tmp_path, monkeypatch, muster=(_fuellen, _fuellen))
    app.state.netz = lambda *a, **k: None
    with TestClient(app, base_url=h.BASIS) as c:
        k = h.Ki(c, h.schluessel(app, "schreiben"))
        k.con = db.oeffnen(app.state.konten.nutzer_ordner(1) / "depot.sqlite")
        yield k
        k.con.close()


def test_erkennbar_und_ueber_die_buchung_zurueck(ki):
    (s,) = ki("papier", papier=sp.ISIN)["splits"]
    nr = s["von_selbst"]["frage_id"]
    assert (s["von_selbst"]["davor"], s["von_selbst"]["danach"]) == (sp.VOR, sp.NACH)
    f = ki("frage", frage_id=nr)["frage"]
    assert (f["status"], f["loesung"]) == ("erledigt", splits.SELBST)
    bid = f["selbst"]["buchung"]
    assert f["selbst"] == {"art": "split", "buchung": bid, "rueckweg": {"werkzeug": "buchung_ausser_kraft", "eingaben": {"buchung_id": bid}, "fehlt": ["grund"]}}
    fehler = ki.fehler("frage_wieder_oeffnen", frage_ids=[nr])
    assert fehler["grund"] == "gebucht" and f"Buchung {bid}." in fehler["text"] and sp.gebucht(ki.con) == [(sp.TAG, 4, 1)]
    ki("buchung_ausser_kraft", buchung_id=bid, grund="kein Split", bestaetigt=True)
    assert sp.gebucht(ki.con) == [] and sp.offen(ki.con) == sp.SPLITFRAGE
    assert ki("frage", frage_id=nr)["frage"]["status"] == "offen"
    r = ki("splits_buchen", frage_ids=[nr])
    assert r["ergebnisse"][0]["ok"] and sp.gebucht(ki.con) == [(sp.TAG, 4, 1)]


def test_schreiben_das_einen_split_von_selbst_bucht_nennt_die_buchung_als_rueckweg(ki):
    """Die Antwort auf eine Währungsfrage gibt den Split frei: Das Ergebnis zeigt die Buchung und einen Rückweg, der geht."""
    sp.papier(ki.con, "ZZ00SELB0002", pid=2, kursquelle="yahoo", symbol="SELC.DE", art="Aktie", name="Zweitwerk AG")
    sp.kauf(ki.con, pid=2, nr=701)
    for nr, tag, stueck in ((901, sp.VOR, 10), (902, sp.NACH, 40)):
        sp.auszug(ki.con, nr, tag, stueck, pid=2, isin="ZZ00SELB0002")
    sp.meldung(ki.con, pid=2)
    ki.con.commit()
    r = ki("papier_aendern", papier="ZZ00SELB0002", aenderungen={"branche": "Energie"}, grund="Nachtrag")
    assert len(sp.gebucht(ki.con)) == 2
    bid = ki.con.execute("SELECT max(id) FROM buchung WHERE art = 'split'").fetchone()[0]
    assert bid in [b["id"] for b in r["buchungen"]]
    assert "frage_wieder_oeffnen" not in [z["werkzeug"] for z in r["zuruecknehmen"]]
    assert {"buchung_id": bid} in [z["eingaben"] for z in r["zuruecknehmen"] if z["werkzeug"] == "buchung_ausser_kraft"]
