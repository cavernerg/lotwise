"""Auslöser der Gruppe Kurs: Marke, Tagesveränderung, Abstand zum höchsten Schlusskurs seit dem Kauf. Auch über den ganzen Weg
(Kurslauf, Auswertung, Versand an die Attrappe): Ein Kurs, der um die Marke pendelt, ergibt eine Meldung. Alles erfunden."""
import datetime as dt

import pytest

from lotwise.kern.buchen import Ungueltig
from lotwise.meldungen import db as mdb, texte
from tests.muster import depot as muster
from tests.test_meldungen_daten import _ausgang, _weg, lage  # noqa: F401

NORD, WEST = "ZZ00NORD0001", "ZZ00WEST0002"
MIO = 1_000_000


def _tag(n):
    """n Tage nach dem Beginn der Tests (16.12.2026, ein Mittwoch)."""
    return (dt.date(2026, 12, 16) + dt.timedelta(n)).isoformat()


def _kurs(c, pid, n, wert, waehrung="EUR"):
    c.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?,?, 'yahoo', ?, ?, 'ok')", (pid, _tag(n), wert, waehrung))


@pytest.fixture
def papier(lage):  # noqa: F811
    m, nutzer, uhr, bote, dcon = lage
    n, c = nutzer[0], dcon["muster"]
    pid = muster.papier(c, NORD, "Erfundene Nord AG", kursquelle="yahoo", symbol="NORD.X")
    muster.roh(c, "kauf", _tag(-30), pid, stueck_e6=10 * MIO, netto_ct=100000)
    _kurs(c, pid, -1, 100.0)
    _weg(m, n)
    return m, n, uhr, bote, c, pid


def _abend(m, n, uhr, tage=1):
    """Ein Kurslauf und alles, was danach im Zeitplan läuft, bis nach Ruhezeit und Sammelfenster."""
    uhr.t += tage * 86400
    m.anstossen("kurse")
    assert m.lauf() == "ok"
    uhr.t += 600
    assert m.senden_lauf() == "ok"


def _regel(n, rid):
    con = mdb.oeffnen(n)
    try:
        return dict(con.execute("SELECT * FROM regel WHERE id = ?", (rid,)).fetchone())
    finally:
        con.close()


def test_kurs_pendelt_um_die_marke_eine_meldung_ueber_den_ganzen_weg(papier):
    m, n, uhr, bote, c, pid = papier
    rid = m.regel_anlegen(n, "kurs_marke", ziel="papier", ziel_id=NORD, parameter={"marke": 105, "richtung": "ueber"})
    folge = [(104.9, 0), (105.0, 1), (104.8, 1), (105.3, 1), (103.0, 1), (105.4, 1),      # 102,90 ist die Grenze zum Zurücksetzen
             (102.8, 1), (104.0, 1), (106.0, 2), (106.5, 2)]
    for i, (wert, gesendet) in enumerate(folge, 1):
        _kurs(c, pid, i, wert)
        _abend(m, n, uhr)
        _abend(m, n, uhr, 0)                               # derselbe Stand noch einmal ausgewertet: nichts Neues
        assert bote.aufrufe == gesendet, (i, wert)
    assert _regel(n, rid)["ausloesungen"] == 2
    assert [a for a, *_ in _ausgang(n)] == ["marke:1", "marke:2"]
    assert "Erfundene Nord AG über deiner Marke 105,00 €: Schlusskurs 105,00 € am 18.12.2026." in bote.gesendet[0][2]


def test_der_kurs_beim_anlegen_meldet_nicht_erst_der_naechste(papier):
    m, n, uhr, bote, c, pid = papier
    m.regel_anlegen(n, "kurs_marke", ziel="papier", ziel_id=NORD, parameter={"richtung": "ueber"})      # Vorgabe: der letzte Kurs
    assert m.auswerten(n) == 0
    _kurs(c, pid, 1, 100.5)
    assert m.auswerten(n) == 1


def test_unter_der_marke_einmalig_und_eigener_abstand(papier):
    m, n, uhr, bote, c, pid = papier
    rid = m.regel_anlegen(n, "kurs_marke", ziel="papier", ziel_id=NORD, parameter={"marke": 90, "richtung": "unter", "abstand": 0}, einmalig=True)
    _kurs(c, pid, 1, 89.0)
    assert m.auswerten(n) == 1 and _regel(n, rid)["zustand"] == "erledigt"
    zwei = m.regel_anlegen(n, "kurs_marke", ziel="papier", ziel_id=NORD, parameter={"marke": 88, "richtung": "unter", "abstand": 0})
    for i, (wert, neu) in enumerate([(87.0, 1), (88.1, 0), (87.9, 1)], 2):
        _kurs(c, pid, i, wert)
        assert m.auswerten(n) == neu
    assert _regel(n, zwei)["zustand"] == "ausgeloest"


def test_marke_in_handelswaehrung_und_in_euro(papier):
    m, n, uhr, bote, c, _ = papier
    pid = muster.papier(c, WEST, "Erfundene West Inc.", waehrung="USD", kursquelle="yahoo", symbol="WEST")
    muster.roh(c, "kauf", _tag(-30), pid, stueck_e6=MIO, netto_ct=10000)
    c.execute("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle, status) VALUES ('USD', ?, 0.5, 'ezb', 'ok')", (_tag(-3),))
    _kurs(c, pid, -1, 100.0, "USD")
    usd = m.regel_anlegen(n, "kurs_marke", ziel="papier", ziel_id=WEST, parameter={"marke": 110})
    eur = m.regel_anlegen(n, "kurs_marke", ziel="papier", ziel_id=WEST, parameter={"marke": 60, "einheit": "eur"})
    _kurs(c, pid, 1, 112.0, "USD")                          # 56 €
    assert m.auswerten(n) == 1
    assert (_regel(n, usd)["zustand"], _regel(n, eur)["zustand"]) == ("ausgeloest", "scharf")
    fakten = _ausgang(n)[0][2]
    assert "110,00 USD: Schlusskurs 112,00 USD" in texte.text("kurs_marke", fakten, "prozente", "x")[1]
    _kurs(c, pid, 2, 121.0, "USD")                          # 60,50 €
    assert m.auswerten(n) == 1 and _regel(n, eur)["zustand"] == "ausgeloest"


def test_marke_wird_nach_einem_split_umgerechnet(papier):
    m, n, uhr, bote, c, pid = papier
    rid = m.regel_anlegen(n, "kurs_marke", ziel="papier", ziel_id=NORD, parameter={"marke": 80, "richtung": "unter"})
    muster.roh(c, "split", _tag(1), pid, verh_z=4, verh_n=1)
    _kurs(c, pid, 1, 25.0)                                  # so viel wert wie vorher 100
    assert m.auswerten(n) == 0 and _regel(n, rid)["zustand"] == "scharf"
    _kurs(c, pid, 2, 19.0)
    assert m.auswerten(n) == 1
    assert _ausgang(n)[0][2]["marke"] == 20.0


def test_offene_frage_zu_einem_split_haelt_die_kursregeln_an(papier):
    m, n, uhr, bote, c, pid = papier
    m.regel_anlegen(n, "kurs_tag", ziel="papier", ziel_id=NORD, parameter={"prozent": 5})
    c.execute("INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text) VALUES ('kapitalmassnahme', 'split', 'k:1', ?, 'Split buchen?')", (pid,))
    _kurs(c, pid, 0, 25.0)
    assert m.auswerten(n) == 0


def test_tagesveraenderung_je_handelstag_ein_anlass(papier):
    m, n, uhr, bote, c, pid = papier
    m.regel_anlegen(n, "kurs_tag", ziel="papier", ziel_id=NORD, parameter={"prozent": 5})
    for i, (wert, neu) in enumerate([(105.0, 1), (99.0, 1), (100.0, 0)]):
        uhr.t += 86400 if i else 0
        _kurs(c, pid, i, wert)
        assert m.auswerten(n) == neu and m.auswerten(n) == 0
    assert [(a, f["prozent"]) for a, _, f in _ausgang(n)] == [("tag:2026-12-16", 5.0), ("tag:2026-12-17", pytest.approx(-5.714, abs=.001))]


def test_tagesveraenderung_nur_zwischen_nahen_tagen(papier):
    m, n, uhr, bote, c, pid = papier
    m.regel_anlegen(n, "kurs_tag", ziel="papier", ziel_id=NORD, parameter={"prozent": 5})
    uhr.t += 30 * 86400
    _kurs(c, pid, 30, 150.0)                                # Bankkurs einmal im Monat: keine Tagesveränderung
    assert m.auswerten(n) == 0


def test_abstand_zum_hoechststand_mit_split_dazwischen(papier):
    m, n, uhr, bote, c, pid = papier
    _kurs(c, pid, -40, 500.0)                               # vor dem Kauf: zählt nicht
    _kurs(c, pid, -10, 200.0)                               # Höchststand seit dem Kauf; nach dem Split 50
    muster.roh(c, "split", _tag(-5), pid, verh_z=4, verh_n=1)
    c.execute("UPDATE kurs SET kurs = 46 WHERE papier_id = ? AND datum = ?", (pid, _tag(-1)))
    rid = m.regel_anlegen(n, "kurs_hoch_abstand", ziel="papier", ziel_id=NORD, parameter={"prozent": 10})
    for i, (wert, neu) in enumerate([(45.5, 0), (45.0, 1), (45.4, 0), (44.0, 0), (45.6, 0), (44.9, 1)], 1):
        _kurs(c, pid, i, wert)
        assert m.auswerten(n) == neu, wert
    assert _regel(n, rid)["ausloesungen"] == 2
    f = _ausgang(n)[0][2]
    assert f["prozent"] == 10.0 and "10,0 % unter dem höchsten Schlusskurs seit deinem Kauf" in texte.text("kurs_hoch_abstand", f, "prozente", "x")[1]


ARTEN = [("kurs_marke", {"marke": 1000}), ("kurs_tag", {"prozent": 5}), ("kurs_hoch_abstand", {"prozent": 10})]


@pytest.mark.parametrize("art, parameter", ARTEN)
def test_papier_verkauft_ruht_geloescht_verwaist(papier, art, parameter):
    m, n, uhr, bote, c, pid = papier
    rid = m.regel_anlegen(n, art, ziel="papier", ziel_id=NORD, parameter=parameter)
    muster.roh(c, "verkauf", _tag(0), pid, stueck_e6=10 * MIO, netto_ct=1)
    _kurs(c, pid, 1, 5000.0)
    assert m.auswerten(n) == 0 and _regel(n, rid)["zustand"] == "ruht"
    muster.roh(c, "kauf", _tag(1), pid, stueck_e6=MIO, netto_ct=1)                   # wieder im Bestand: wieder scharf
    _kurs(c, pid, 2, 5000.0 if art == "kurs_tag" else 1.0)
    m.auswerten(n)
    assert _regel(n, rid)["zustand"] != "ruht"
    c.execute("UPDATE papier SET isin = 'ZZ00NEUE0009' WHERE id = ?", (pid,))
    m.auswerten(n)
    assert _regel(n, rid)["zustand"] == "verwaist"


def test_neue_kennung_des_papiers_verwaist_nicht(papier):
    m, n, uhr, bote, c, pid = papier
    rid = m.regel_anlegen(n, "kurs_marke", ziel="papier", ziel_id=NORD, parameter={"marke": 105})
    c.execute("UPDATE papier SET isin = 'ZZ00NEUE0009' WHERE id = ?", (pid,))
    c.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES (?, 'isin', ?)", (NORD, pid))
    _kurs(c, pid, 1, 106.0)
    assert m.auswerten(n) == 1 and _regel(n, rid)["zustand"] == "ausgeloest"


def test_pause_meldet_nach_ihrem_ende_nichts_altes(papier):
    m, n, uhr, bote, c, pid = papier
    rid = m.regel_anlegen(n, "kurs_marke", ziel="papier", ziel_id=NORD, parameter={"marke": 105})
    con = mdb.oeffnen(n)
    con.execute("UPDATE regel SET zustand = 'pausiert', zustand_vor = 'scharf' WHERE id = ?", (rid,))
    _kurs(c, pid, 1, 106.0)
    m.auswerten(n)
    con.execute("UPDATE regel SET zustand = zustand_vor, zustand_vor = NULL WHERE id = ?", (rid,))
    con.close()
    _kurs(c, pid, 2, 107.0)
    assert m.auswerten(n) == 0 and [z for _, z, _ in _ausgang(n)] == ["ausgelassen"]


@pytest.mark.parametrize("art, ziel, ziel_id, parameter", [
    ("kurs_marke", "alle", None, {"marke": 5}), ("kurs_marke", "papier", "ZZ00FEHLT003", {"marke": 5}), ("kurs_marke", "papier", None, {"marke": 5}),
    ("kurs_marke", "papier", "IDX-WELT", {"marke": 5}),
    *[("kurs_marke", "papier", NORD, p) for p in ({"marke": 0}, {"marke": -1}, {"marke": "5"}, {"marke": True}, {"marke": float("nan")},
      {"marke": float("inf")}, {"marke": 5, "richtung": "seitwaerts"}, {"marke": 5, "abstand": 21}, {"marke": 5, "einheit": "gold"}, {"marke": 5, "x": 1})],
    ("kurs_tag", "papier", NORD, {"prozent": 0}), ("kurs_tag", "papier", NORD, {"prozent": 101}), ("kurs_hoch_abstand", "papier", NORD, {"prozent": 100}),
    ("abgleich", "papier", NORD, {}), ("abgleich", "alle", NORD, {}), ("abgleich", "alle", None, {"marke": 5})])
def test_ziel_und_parameter_werden_geprueft(papier, art, ziel, ziel_id, parameter):
    m, n, uhr, bote, c, pid = papier
    muster.papier(c, "IDX-WELT", "Erfundener Weltindex", ist_index=1)
    with pytest.raises(Ungueltig):
        m.regel_anlegen(n, art, ziel=ziel, ziel_id=ziel_id, parameter=parameter)
