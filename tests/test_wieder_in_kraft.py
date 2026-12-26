"""Was Lotwise von selbst gebucht hat und zurückgenommen ist, gilt nur wieder, wenn der Nutzer inzwischen nichts anderes dazu entschieden hat: sonst
stünde es doppelt oder gegen seine Antwort da. Für den Menschen und für das KI-Programm. Nur erfundene Daten."""
import time
from types import SimpleNamespace

import pytest

from lotwise import db
from lotwise.ausgabe import export_gesamt
from lotwise.einlesen import antworten, datei_gesamt, depots, zuordnung
from lotwise.kern import buchen
from lotwise.kern.buchen import Konflikt
from lotwise.web import nachlauf
from tests import test_einlesen_muster as m
from tests import test_kurse_splits_selbst as sp
from tests.test_einlesen_selbst import KRAN, ein, kauf
from tests.test_ki_von_selbst import FAELLE, STEUER, bauen, hochladen  # noqa: F401
from tests.test_kontozeile_zuordnung import aendern, bild, neu, ruhig  # noqa: F401
from tests.test_zuordnung_von_hand import EINS, antworte

WER = pytest.mark.parametrize("wer", ["mensch", "schluessel"])


def _split(con):
    con.execute("DELETE FROM papier WHERE id = 1")
    sp.bestand(con)
    sp.meldung(con)
    sp.lauf(con)


@pytest.fixture
def lage(bauen, monkeypatch, request):  # noqa: F811
    """(Art, wer) → Verbindung, zurueck(Korrektur), abgelehnt(Korrektur), die Frage, die von selbst gebuchte Buchung und die Korrektur, die sie zurücknahm"""
    def machen(art, wer):
        if art == "split":
            ohne, _, con, app = bauen(_split)
        else:
            ohne, _, con, app = bauen(*FAELLE["kontozeile"][:2])
            hochladen(ohne, STEUER)
        bid = con.execute("SELECT max(id) FROM buchung WHERE art = ? AND aktiv = 1", ("split" if art == "split" else "steuer",)).fetchone()[0]
        frage = con.execute("SELECT id FROM pruefpunkt WHERE json_extract(daten, '$.selbst.buchung') = ?", (bid,)).fetchone()[0]

        def ruhig():
            """Was die App nach einem Aufruf im Hintergrund nachholt, ist fertig: Der Test schreibt an ihrer Schreibsperre vorbei."""
            ende = time.monotonic() + 20
            while nachlauf.laeuft(app, SimpleNamespace(id="1")):
                assert time.monotonic() < ende
                time.sleep(0.01)

        def zurueck(k):
            if wer == "mensch":
                buchen.ruecknehmen(con, k, "doch")
            else:
                ohne("korrektur_zuruecknehmen", korrektur_id=k, grund="doch")
            ruhig()

        def abgelehnt(k):
            vorher = list(con.iterdump())
            if wer == "schluessel":
                f = ohne.fehler("korrektur_zuruecknehmen", korrektur_id=k, grund="doch")
            else:
                with pytest.raises(Konflikt) as e:
                    buchen.ruecknehmen(con, k, "doch")
                f = {"grund": e.value.grund, "text": str(e.value), **e.value.daten}
            assert list(con.iterdump()) == vorher
            return f
        k, = buchen.ausser_kraft(con, bid, "stimmt nicht") if wer == "mensch" else [z["eingaben"]["korrektur_id"] for z in ohne(
            "buchung_ausser_kraft", buchung_id=bid, grund="stimmt nicht", bestaetigt=True)["zuruecknehmen"]]
        ruhig()
        assert con.execute("SELECT status FROM pruefpunkt WHERE id = ?", (frage,)).fetchone()[0] == "offen"
        return con, zurueck, abgelehnt, frage, bid, k
    return machen


def _stand(con):
    return bild(con), [tuple(r) for r in con.execute("SELECT id, aktiv FROM buchung")], [tuple(r) for r in con.execute("SELECT id, status, loesung FROM pruefpunkt")]


@WER
@pytest.mark.parametrize("art", ["kontozeile", "split"])
def test_ohne_andere_entscheidung_gilt_sie_wieder(lage, art, wer):
    con, zurueck, _, frage, bid, k = lage(art, wer)
    zurueck(k)
    assert con.execute("SELECT aktiv FROM buchung WHERE id = ?", (bid,)).fetchone()[0] == 1
    assert con.execute("SELECT status FROM pruefpunkt WHERE id = ?", (frage,)).fetchone()[0] == "erledigt"


@WER
@pytest.mark.parametrize("art", ["kontozeile", "split"])
def test_selbst_gebucht_wird_nicht_doppelt(lage, art, wer):
    con, zurueck, abgelehnt, frage, bid, k = lage(art, wer)
    antworten.antworten(con, frage, "wie_vorschlag")
    neu = con.execute("SELECT max(id) FROM buchung").fetchone()[0]
    assert neu != bid
    f = abgelehnt(k)
    assert f["grund"] == "anders_gebucht" and f["buchung_id"] == neu and f"Buchung {neu} " in f["text"]
    # der genannte Schritt: die eigene Buchung zurücknehmen, dann gilt die von selbst gebuchte wieder, wie vor der ersten Rücknahme
    buchen.ausser_kraft(con, neu, "doch nicht")
    if (art, wer) == ("kontozeile", "schluessel"):        # die Zeile von der Buchung des Nutzers zu lösen, ist ein Schritt ohne Rückweg
        assert abgelehnt(k)["grund"] == "nur_oberflaeche"
        buchen.ruecknehmen(con, k, "doch")
    else:
        zurueck(k)
    assert [r[0] for r in con.execute("SELECT id FROM buchung WHERE aktiv = 1 AND art IN ('steuer', 'split')")] == [bid]
    assert tuple(con.execute("SELECT status, json_extract(daten, '$.selbst.buchung') FROM pruefpunkt WHERE id = ?", (frage,)).fetchone()) == ("erledigt", bid)
    if art == "kontozeile":
        assert [r[0] for r in con.execute("SELECT buchung_id FROM beleg_bezug WHERE position IS NOT NULL")] == [bid]


@WER
@pytest.mark.parametrize("art", ["kontozeile", "split"])
def test_ignoriertes_gilt_nicht_trotzdem(lage, art, wer):
    con, zurueck, abgelehnt, frage, bid, k = lage(art, wer)
    antworten.antworten(con, frage, "ignorieren")
    f = abgelehnt(k)
    assert f["grund"] == "frage_beantwortet" and f["frage_id"] == frage and f"Frage {frage} " in f["text"]
    antworten.wieder_oeffnen(con, [frage])
    assert con.execute("SELECT status FROM pruefpunkt WHERE id = ?", (frage,)).fetchone()[0] == "offen"
    zurueck(k)
    assert con.execute("SELECT aktiv FROM buchung WHERE id = ?", (bid,)).fetchone()[0] == 1
    assert con.execute("SELECT status FROM pruefpunkt WHERE id = ?", (frage,)).fetchone()[0] == "erledigt"


@WER
def test_split_mit_anderem_tag_gebucht(lage, wer):
    con, _, abgelehnt, frage, _, k = lage("split", wer)
    neu = buchen.anlegen(con, {"art": "split", "depot": sp.eigen(con), "isin": sp.ISIN, "datum": "2026-05-12", "verh_z": 4, "verh_n": 1, "quelle": "hand"})
    f = abgelehnt(k)
    assert f["grund"] == "anders_gebucht" and f["buchung_id"] == neu


@WER
def test_zeile_einer_anderen_buchung_zugeordnet(lage, wer):
    """Die Zeile bestätigt inzwischen eine Steuer von Hand."""
    con, _, abgelehnt, frage, _, k = lage("kontozeile", wer)
    p = con.execute("SELECT * FROM pruefpunkt WHERE id = ?", (frage,)).fetchone()
    hand = buchen.anlegen(con, {"art": "steuer", "depot": "eigen", "isin": con.execute("SELECT isin FROM papier WHERE id = ?", (p["papier_id"],)).fetchone()[0],
                                "datum": "2026-03-17", "netto": "-5.35", "quelle": "hand"},
                          [{"dokument_id": p["dokument_id"], "position": con.execute("SELECT json_extract(daten, '$.position') FROM pruefpunkt WHERE id = ?", (frage,)).fetchone()[0],
                            "rolle": "bestaetigung"}])
    f = abgelehnt(k)
    assert f["grund"] == "anders_gebucht" and f["buchung_id"] == hand


@WER
def test_was_lotwise_selbst_ersetzt_hat_gilt_nicht_daneben(lage, wer):
    """Mit einer anderen Zuordnung ist der Beleg neu gebucht; seine alte Buchung wieder in Kraft stünde doppelt da."""
    con, zurueck, abgelehnt, _, _, k = lage("kontozeile", wer)
    zurueck(k)
    n = depots.nummer("9999999 03")
    zuordnung.aendern(con, depots._kennung("konto", n), zuordnung.FREI)
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    from lotwise.einlesen import annahme
    annahme.wartende(con, abschnitt="auto")
    alt = con.execute("SELECT id FROM korrektur WHERE feld = 'aktiv' AND grund = ? ORDER BY id DESC LIMIT 1", (zuordnung.GRUND,)).fetchone()[0]
    assert abgelehnt(alt)["grund"] == "neu_entschieden"


def test_ueber_die_oberflaeche_409(tmp_path):
    import muster_server as ms
    from fastapi.testclient import TestClient
    env = ms.umgebung(tmp_path, basis_url="http://testserver", muster=False)
    with TestClient(ms.app(env), base_url="http://testserver", headers=ms.kopfzeilen(env)) as c:
        con = db.oeffnen(ms.datenbank(env))
        sp.bestand(con)
        frage = sp.meldung(con)
        sp.lauf(con)
        k, = buchen.ausser_kraft(con, con.execute("SELECT max(id) FROM buchung").fetchone()[0], "kein Split")
        antworten.antworten(con, frage, "ignorieren")
        r = c.post(f"/api/korrekturen/{k}/ruecknahme", json={"grund": "doch"})
        assert r.status_code == 409 and r.json()["fehler"]["grund"] == "frage_beantwortet" and r.json()["fehler"]["frage_id"] == frage
        con.close()


def test_kauf_nach_geaenderter_zuordnung_nur_einmal(neu):  # noqa: F811
    """Der Nutzer nimmt einen Kauf zurück und ändert die Zuordnung zweimal: Der Beleg trägt inzwischen eine andere Buchung, nur sie gilt wieder."""
    con = neu("a", "eigen")
    ein(con, kauf(), kauf(beleg="7400503", stueck="4", datum="2026-02-10"))
    buchen.korrigieren(con, 2, {"notiz": "geprüft"})
    buchen.ausser_kraft(con, 2, "doppelt erfasst")
    for ziel in ("zwei", "eigen"):
        aendern(con, ziel, EINS, "depot")
    alle = [tuple(r) for r in con.execute("""SELECT k.id, k.buchung_id FROM korrektur k JOIN buchung b ON b.id = k.buchung_id AND b.aktiv = 0
                                             WHERE k.feld = 'aktiv' AND k.grund = 'doppelt erfasst' ORDER BY k.id""")]
    assert len(alle) == 3
    (letzte, neue), frueher = alle[-1], alle[:-1]

    def abgelehnt():
        for k, _ in frueher:
            vorher = list(con.iterdump())
            with pytest.raises(Konflikt) as e:
                buchen.ruecknehmen(con, k, "doch")
            assert (e.value.grund, e.value.daten["buchung_id"]) == ("anders_gebucht", neue) and f"Buchung {neue} " in str(e.value)
            assert list(con.iterdump()) == vorher
    abgelehnt()
    buchen.ruecknehmen(con, letzte, "doch")
    abgelehnt()
    assert sum(1 for x in ruhig(con)["buchungen"] if x[3] == 4 * 10**6) == 1


@pytest.mark.parametrize("bezug", [True, False])
def test_gleicher_kauf_aus_einem_anderen_beleg_haelt_nichts_auf(neu, bezug):  # noqa: F811
    """Zwei gleiche Käufe am selben Tag: Der zurückgenommene gilt wieder, ob er noch an seinem Beleg hängt oder nicht."""
    con = neu("a", "eigen")
    ein(con, kauf(), kauf(beleg="7400503"))
    antworten.antworten(con, con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen'").fetchone()[0], "weiterer") if con.execute(
        "SELECT 1 FROM pruefpunkt WHERE status = 'offen'").fetchone() else None
    k, = buchen.ausser_kraft(con, 2, "doppelt erfasst")
    if not bezug:
        db.schreibe(con, lambda c: c.execute("DELETE FROM beleg_bezug WHERE buchung_id = 2"))
    buchen.ruecknehmen(con, k, "doch")
    assert len(ruhig(con)["buchungen"]) == 2


@pytest.mark.parametrize("export", [False, True])
def test_split_nach_geaenderter_zuordnung_nur_einmal(neu, tmp_path, export):  # noqa: F811
    """Freigegeben und wieder zugeordnet ist der Split neu gebucht; die Frage nennt nur noch die neue Buchung."""
    con = neu("a", "eigen", zwei=False)
    con.execute("UPDATE papier SET kursquelle = 'yahoo', symbol = 'KRAN.DE' WHERE isin = ?", (KRAN,))
    pid = con.execute("SELECT id FROM papier WHERE isin = ?", (KRAN,)).fetchone()[0]
    ein(con, kauf(stueck="10"), m.bestandsbericht([m.position(KRAN, "10")], "2026-03-31"), m.bestandsbericht([m.position(KRAN, "40")], "2026-06-30"))
    sp.meldung(con, pid=pid)
    sp.lauf(con)
    assert sp.gebucht(con) == [(sp.TAG, 4, 1)]
    aendern(con, zuordnung.FREI, EINS, "depot")
    assert sp.gebucht(con) == []
    antworte(con, "neues_depot", "depot_zu", {"depot": "eigen"})
    ruhig(con)
    assert sp.gebucht(con) == [(sp.TAG, 4, 1)] and sp.gebucht(con, 0) == [(sp.TAG, 4, 1)]
    if export:
        ziel = db.oeffnen(tmp_path / "ziel.sqlite")
        datei_gesamt.einspielen(ziel, b"".join(export_gesamt.strom(con)))
        con = ziel
    gilt, = [i for (i,) in con.execute("SELECT id FROM buchung WHERE art = 'split' AND aktiv = 1")]
    k, = [i for (i,) in con.execute("SELECT k.id FROM korrektur k JOIN buchung b ON b.id = k.buchung_id AND b.art = 'split' AND b.aktiv = 0 WHERE k.feld = 'aktiv'")]
    with pytest.raises(Konflikt) as e:
        buchen.ruecknehmen(con, k, "doch")
    assert (e.value.grund, e.value.daten["buchung_id"]) == ("anders_gebucht", gilt) and sp.gebucht(con) == [(sp.TAG, 4, 1)]
    # der genannte Schritt: jene zurücknehmen, dann gilt die frühere wieder, einmal
    buchen.ausser_kraft(con, gilt, "die andere")
    buchen.ruecknehmen(con, k, "doch")
    db.schreibe(con, lambda c: None)
    assert sp.gebucht(con) == [(sp.TAG, 4, 1)] and not con.execute("SELECT 1 FROM pruefpunkt WHERE status = 'offen'").fetchone()
