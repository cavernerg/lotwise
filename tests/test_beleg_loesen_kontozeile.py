"""Beleg von einer Handeingabe lösen, die auch ein Kontoauszug bestätigt: Die Kontozeile hängt an den Werten dieses Belegs. Sie wird mit
gelöst und sucht danach neu; niemand muss sie vorher von Hand lösen (sie wäre sofort wieder da). Nur erfundene Daten."""
import datetime as dt

import pytest

from lotwise.einlesen import annahme, antworten, depots, konto
from lotwise.kern import buchen, verknuepfen
from tests import test_einlesen_muster as m

NORD = m.ISIN["nord"]


@pytest.fixture
def con(tmp_path):
    c = m.leer(tmp_path / "depot.sqlite")
    depots.konto_zuordnen(c, "9999999 03", "eigen")
    yield c
    c.close()


def _ein(con, tmp_path, *extrakte):
    return annahme.einreichen(con, [(f"{i}.pdf", m.datei(e)) for i, e in enumerate(extrakte)], tmp_path / "b", lesen=m.lesen)["dateien"]


def _lage(con, tmp_path, netto, belegnummer="1000001"):
    hand = buchen.anlegen(con, {"art": "kauf", "isin": NORD, "datum": "2026-03-12", "stueck": 40, "netto": netto})
    beleg = _ein(con, tmp_path, m.abrechnung(konto="9999999 03"))[0]
    if beleg["ergebnis"] == "pruefliste":
        antworten.antworten(con, beleg["pruefpunkte"][0]["id"], "gleich", {"buchung_ids": [hand]})
    auszug = _ein(con, tmp_path, m.kontoauszug([m.umsatz("2026-03-13", "-1029.90", "kauf", isin=NORD, stueck="40", belegnummer=belegnummer)]))[0]
    assert _bezuege(con) == {(hand, beleg["dokument_id"], "haupt"), (hand, auszug["dokument_id"], "bestaetigung")}
    return hand, beleg["dokument_id"], auszug["dokument_id"]


def _bezuege(con):
    return {tuple(r) for r in con.execute("SELECT buchung_id, dokument_id, rolle FROM beleg_bezug")}


def _frage(con, dok):
    [p] = con.execute("SELECT id FROM pruefpunkt WHERE dokument_id = ? AND status = 'offen' AND unterart = 'geloest'", (dok,)).fetchall()
    return p[0]


@pytest.mark.parametrize("belegnummer", ["1000001", None])
@pytest.mark.parametrize("netto", [1030, 900])
def test_beleg_laesst_sich_loesen(con, tmp_path, netto, belegnummer):
    hand, beleg, auszug = _lage(con, tmp_path, netto, belegnummer)
    verknuepfen.loesen(con, hand, beleg)
    b = buchen.als_api(con, hand)
    assert (b["netto"], b["datum"]) == (netto, "2026-03-12")                      # die eigenen Werte gelten wieder
    assert beleg not in {d for _, d, _ in _bezuege(con)} and _frage(con, beleg)
    # die Kontozeile passt weiter zur Handeingabe (1030) oder sucht ihren Beleg (900); verloren geht sie nie
    assert _bezuege(con) == ({(hand, auszug, "bestaetigung")} if netto == 1030 else set())
    antworten.antworten(con, _frage(con, beleg), "gleich", {"buchung_ids": [hand]})  # doch derselbe Kauf: alles wie zuvor
    assert _bezuege(con) == {(hand, beleg, "haupt"), (hand, auszug, "bestaetigung")} and buchen.als_api(con, hand)["netto"] == 1029.9
    assert not con.execute("SELECT 1 FROM pruefpunkt WHERE status = 'offen'").fetchone()


@pytest.mark.parametrize("belegnummer", ["1000001", None])
@pytest.mark.parametrize("netto", [1030, 900])
def test_danach_ein_weiterer_vorgang(con, tmp_path, netto, belegnummer):
    """Es waren zwei Käufe: Der Beleg bucht seinen eigenen, und die Kontozeile mit seinem Betrag gehört zu ihm."""
    hand, beleg, auszug = _lage(con, tmp_path, netto, belegnummer)
    verknuepfen.loesen(con, hand, beleg)
    vorher, frage = _bezuege(con), _frage(con, beleg)
    r = antworten.antworten(con, frage, "weiterer")
    [neu] = r["buchungen"]
    assert neu != hand and _bezuege(con) == {(neu, beleg, "haupt"), (neu, auszug, "bestaetigung")}
    antworten.rueckgaengig(con, frage, r["neu"], r["korrekturen"], r["verbunden"])                # doch nicht: Stand davor, die Kontozeile sucht wieder
    assert _bezuege(con) == vorher and _frage(con, beleg) == frage


def test_beantwortete_kontozeile_bleibt_eine_eigene_entscheidung(con, tmp_path):
    """Hat der Mensch die Kontozeile selbst zugeordnet, löst Lotwise sie nicht mit, sondern sagt, was zuerst zu tun ist; danach geht es."""
    hand, beleg, auszug = _lage(con, tmp_path, 1030)
    con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, dokument_id, text, daten, status, loesung)
                   VALUES ('beleg_fehlt', 'kauf', ?, ?, 'Erfunden', '{"position": 1}', 'erledigt', 'gehoert_zu')""", (f"beleg_fehlt:dok:{auszug}:1", auszug))
    with pytest.raises(buchen.Konflikt) as f:
        verknuepfen.loesen(con, hand, beleg)
    assert f.value.grund == "bestaetigt_durch" and len(_bezuege(con)) == 2
    verknuepfen.loesen(con, hand, auszug)
    verknuepfen.loesen(con, hand, beleg)
    assert _bezuege(con) == set()


def test_nach_der_frist_fragt_die_kontozeile_nach_ihrem_beleg(con, tmp_path, monkeypatch):
    hand, beleg, auszug = _lage(con, tmp_path, 900)
    monkeypatch.setattr(konto, "heute", lambda: dt.date.today() + dt.timedelta(15))
    verknuepfen.loesen(con, hand, beleg)
    assert [r[0] for r in con.execute("SELECT art FROM pruefpunkt WHERE status = 'offen' AND dokument_id = ?", (auszug,))] == ["beleg_fehlt"]
