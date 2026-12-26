"""Nicht erkannte Schreiben der Bank: ohne Buchungsinhalt abgelegt nur, wenn der Dateiname eine Schriftstückart nennt UND der
Text keinen Vorgang zeigt; eine angekündigte Kapitalmaßnahme bleibt sichtbar; der Rest lässt sich gesammelt ablegen und wieder
öffnen; alte Fragen gehen mit der Neuprüfung mit. Nur erfundene Daten."""
import json

import pytest

from lotwise.einlesen import annahme, antworten, offen
from lotwise.lesen import erkennung
from tests import test_einlesen_muster as m


class Text:
    def __init__(self, *zeilen):
        self.zeilen = [(1, i, z, (0, 0, 0, 0)) for i, z in enumerate(zeilen)]


def test_merkmale_aus_dem_text():
    brief = Text("Sehr geehrte Kundin, sehr geehrter Kunde,", "wir passen unsere Bedingungen an.", "Mit freundlichen Grüßen")
    assert erkennung.schreiben_merkmale(brief) == {"vorgang": False, "massnahme": False, "isin": []}
    kauf = Text("Wertpapier ZZ00MUST0007 Muster AG", "Stück 40 Kurs 12,50 EUR")
    assert erkennung.schreiben_merkmale(kauf)["vorgang"] is True
    geld = Text("Wir haben Ihrem Konto eine Gutschrift über 12,40 EUR erteilt.")
    assert erkennung.schreiben_merkmale(geld)["vorgang"] is True
    umtausch = Text("Umtauschangebot für ZZ00MUST0007 Muster AG", "Umtausch im Verhältnis 1:1")
    assert erkennung.schreiben_merkmale(umtausch) == {"vorgang": False, "massnahme": True, "isin": ["ZZ00MUST0007"]}


def _schreiben(vorgang=False, massnahme=False, isin=()):
    return {"belegart": None, "urteil": "pruefen", "gruende": ["Belegtyp nicht erkannt"], "vorgaenge": [], "bestand": [],
            "konto_umsaetze": [], "schreiben": {"vorgang": vorgang, "massnahme": massnahme, "isin": list(isin)}}


@pytest.fixture
def con(tmp_path):
    c = m.leer(tmp_path / "x.sqlite")
    yield c
    c.close()


def _ein(con, tmp_path, name, e, salz=""):
    return annahme.einreichen(con, [(name, m.datei(e, salz=salz))], tmp_path / "b", lesen=m.lesen)["dateien"][0]


def _offen(con):
    return [dict(r) for r in con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen'")]


def test_dateiname_und_text_ohne_vorgang_werden_abgelegt(con, tmp_path):
    r = _ein(con, tmp_path, "Serienbrief_20240312.pdf", _schreiben())
    assert r["ergebnis"] == "ohne_buchungsinhalt"
    assert con.execute("SELECT belegart, zustand FROM dokument").fetchone()[:] == ("schreiben", "ignoriert")
    assert _offen(con) == [] and offen.offene_vorgaenge(con) == []


def test_der_dateiname_allein_reicht_nie(con, tmp_path):
    assert _ein(con, tmp_path, "Serienbrief_1.pdf", _schreiben(vorgang=True))["ergebnis"] == "pruefliste"
    assert _ein(con, tmp_path, "Brief_2.pdf", _schreiben(), salz="b")["ergebnis"] == "pruefliste"
    assert {(p["art"], p["unterart"]) for p in _offen(con)} == {("unbekanntes_layout", "unbekannt")}


def test_angekuendigte_kapitalmassnahme_bleibt_sichtbar(con, tmp_path):
    _ein(con, tmp_path, "Serienbrief_3.pdf", _schreiben(massnahme=True, isin=["ZZ00MUST0007"]))
    (p,) = _offen(con)
    assert (p["art"], p["unterart"]) == ("kapitalmassnahme", "ankuendigung") and json.loads(p["daten"])["isin"] == "ZZ00MUST0007"
    assert offen.offene_vorgaenge(con) == []


def test_rest_gesammelt_ablegen_und_wieder_oeffnen(con, tmp_path):
    _ein(con, tmp_path, "Brief_1.pdf", _schreiben())
    _ein(con, tmp_path, "Brief_2.pdf", _schreiben(), salz="b")
    ids = [p["id"] for p in _offen(con)]
    for i in ids:
        antworten.antworten(con, i, "ablegen")
    assert {tuple(r) for r in con.execute("SELECT zustand, grund FROM dokument")} == {("ignoriert", "abgelegt (ohne Buchungsinhalt)")}
    assert _offen(con) == [] and offen.offene_vorgaenge(con) == []
    antworten.wieder_oeffnen(con, ids[:1])
    assert [p["id"] for p in _offen(con)] == ids[:1] and offen.offene_vorgaenge(con) == []


def test_alte_fragen_gehen_mit_der_neupruefung_mit(con, tmp_path):
    from lotwise.einlesen import nachpruefung
    _ein(con, tmp_path, "Serienbrief_4.pdf", None)                     # so stand es vorher: kein Extrakt, nur die Frage
    assert [p["unterart"] for p in _offen(con)] == ["unbekannt"]
    con.execute("DELETE FROM einstellung WHERE schluessel = 'regeln_fassung'")
    con.commit()
    nachpruefung.lauf(con, ordner=tmp_path / "b", lesen=lambda daten: {**m.lesen(daten), "extrakt": _schreiben()})
    assert _offen(con) == [] and con.execute("SELECT belegart, zustand FROM dokument").fetchone()[:] == ("schreiben", "ignoriert")
    assert offen.offene_vorgaenge(con) == []


@pytest.mark.messung
def test_neupruefung_liest_ohne_schreibsperre(con, tmp_path):
    """Das erneute Lesen (Kindprozess, bei langen Briefen Sekunden) läuft außerhalb der Schreibsperre; darunter liegt nur das
    Übernehmen, das kurz bleibt. So kommen Anfragen des Nutzers dazwischen."""
    import threading
    import time
    from lotwise.einlesen import nachpruefung
    for i in range(3):
        _ein(con, tmp_path, f"Serienbrief_{i}.pdf", None, salz=str(i))
    con.execute("DELETE FROM einstellung WHERE schluessel = 'regeln_fassung'")
    con.commit()
    sperre, gehalten, unter = threading.Lock(), [], []

    def lesen(daten):
        gehalten.append(sperre.locked())
        time.sleep(0.2)                                   # langsames Lesen
        return {**m.lesen(daten), "extrakt": _schreiben()}

    class Gemessen:
        def __enter__(self):
            sperre.acquire()
            self.t = time.monotonic()

        def __exit__(self, *a):
            unter.append(time.monotonic() - self.t)
            sperre.release()
    nachpruefung.lauf(con, sperre=Gemessen, ordner=tmp_path / "b", lesen=lesen)
    assert gehalten == [False, False, False]
    assert max(unter) < 2.0
    assert {r[0] for r in con.execute("SELECT zustand FROM dokument")} == {"ignoriert"}
