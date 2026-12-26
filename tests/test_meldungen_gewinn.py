"""Auslöser gewinn: je Kauf, Papier, Depot oder für alles; ab x Prozent oder x Euro, oder Rückkehr zum Einstand. Immer nach
Steuern und mit Erträgen, dieselbe Zahl wie die Übersicht (Kennzahlen im Server, geprüft gegen den Browser). Alles erfunden."""
import datetime as dt

import pytest

from lotwise import db
from lotwise.ausgabe import depot_json
from lotwise.kern.buchen import Ungueltig
from lotwise.meldungen import texte
from tests.muster import depot as muster
from tests.test_kennzahlen_gleich import browser, fall
from tests.test_meldungen_daten import _ausgang, lage  # noqa: F401
from tests.test_meldungen_kurs import MIO, _regel, _tag

NORD, SUED = "ZZ00NORD0001", "ZZ00SUED0002"


def _kurs(m, c, pid, n, wert):
    """Schlusskurs am Tag n; es ist der Abend dieses Tages (die Zahlen enden wie die Übersicht am heutigen Tag)."""
    m.uhr.t = max(m.uhr.t, dt.datetime.combine(dt.date.fromisoformat(_tag(n)), dt.time(23, 20), tzinfo=m.zone).timestamp())
    db.schreibe(c, lambda c: c.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?,?, 'yahoo', ?, 'EUR', 'ok')",
                                       (pid, _tag(n), wert)))


def _roh(c, *a, **f):
    """Buchung wie im Betrieb: Der Datenstand zählt weiter."""
    return db.schreibe(c, lambda c: muster.roh(c, *a, **f))


@pytest.fixture
def depot(lage):  # noqa: F811
    """Nord: 10 Stück zu 1.000 €, eine Dividende (15 € netto von 20 €); Süd: 10 Stück zu 500 € im zweiten Depot."""
    m, nutzer, uhr, bote, dcon = lage
    n, c = nutzer[0], dcon["muster"]
    c.execute("INSERT INTO depot(id, name, bank_nummern) VALUES ('zwei', 'Zweites Depot', '[]')")
    pn = muster.papier(c, NORD, "Erfundene Nord AG", kursquelle="yahoo", symbol="NORD.X")
    ps = muster.papier(c, SUED, "Erfundene Süd AG", kursquelle="yahoo", symbol="SUED.X")
    kn = muster.roh(c, "kauf", _tag(-30), pn, stueck_e6=10 * MIO, netto_ct=100000)
    ks = muster.roh(c, "kauf", _tag(-30), ps, depot="zwei", stueck_e6=10 * MIO, netto_ct=50000)
    muster.roh(c, "dividende", _tag(-10), pn, brutto_ct=2000, steuern_ct=500, netto_ct=1500, ex_tag=_tag(-12))
    for p, w in ((pn, 100.0), (ps, 50.0)):
        _kurs(m, c, p, -1, w)
    return m, n, c, pn, ps, kn, ks


def _satz(n, stufe="betraege", i=-1):
    return texte.text("gewinn", _ausgang(n)[i][2], stufe, "x")[1].split("\n")[0]


def test_ab_prozent_nach_steuern_und_mit_ertraegen(depot):
    m, n, c, pn, ps, kn, ks = depot
    rid = m.regel_anlegen(n, "gewinn", ziel="papier", ziel_id=NORD, parameter={"wert": 10})
    _kurs(m, c, pn, 1, 108.4)                                    # 84 € Kursgewinn + 15 € netto = 9,9 %; vor Steuern wären es 10,4 %
    assert m.auswerten(n) == 0
    _kurs(m, c, pn, 2, 108.5)
    assert m.auswerten(n) == 1 and m.auswerten(n) == 0
    assert _satz(n) == "Erfundene Nord AG: Gewinn seit Kauf 100,00 €, Rendite +10,0 % nach Steuern und mit Erträgen, Kurse vom 18.12.2026."
    assert _satz(n, "prozente") == "Erfundene Nord AG: Rendite seit Kauf +10,0 % nach Steuern und mit Erträgen, Kurse vom 18.12.2026."
    _kurs(m, c, pn, 3, 107.6)                                    # 9,1 %: noch nicht um den Abstand zurück
    _kurs(m, c, pn, 4, 109.0)
    assert m.auswerten(n) == 0
    _kurs(m, c, pn, 5, 107.0)                                    # 8,5 %
    assert m.auswerten(n) == 0 and _regel(n, rid)["zustand"] == "scharf"
    _kurs(m, c, pn, 6, 109.0)
    assert m.auswerten(n) == 1


def test_ab_euro_fuer_alles_und_fuer_ein_depot(depot):
    m, n, c, pn, ps, kn, ks = depot
    m.regel_anlegen(n, "gewinn", parameter={"einheit": "eur", "wert": 100})
    m.regel_anlegen(n, "gewinn", ziel="depot", ziel_id="zwei", parameter={"einheit": "eur", "wert": 80})
    _kurs(m, c, ps, 1, 58.0)                                     # Süd +80 €, zusammen +95 €
    assert m.auswerten(n) == 1
    assert _satz(n) == "Depot „Zweites Depot“: Gewinn 80,00 €, Rendite +16,0 % nach Steuern und mit Erträgen, Kurse vom 17.12.2026."
    assert _satz(n, "prozente") == "Eines deiner Depots: Rendite +16,0 % nach Steuern und mit Erträgen, Kurse vom 17.12.2026."
    _kurs(m, c, ps, 2, 58.5)
    assert m.auswerten(n) == 1
    assert _satz(n).startswith("Dein Depot: Gewinn 100,00 €, Rendite +6,7 %")


def test_ein_kauf_auch_neu_gebucht(depot):
    m, n, c, pn, ps, kn, ks = depot
    muster.roh(c, "kauf", _tag(-20), pn, stueck_e6=MIO, netto_ct=20000)       # ein zweiter, schlechterer Kauf zählt nicht mit
    rid = m.regel_anlegen(n, "gewinn", ziel="kauf", ziel_id=str(kn), parameter={"wert": 10})
    c.execute("UPDATE buchung SET aktiv = 0 WHERE id = ?", (kn,))
    neu = muster.roh(c, "kauf", _tag(-30), pn, stueck_e6=10 * MIO, netto_ct=100000)
    _kurs(m, c, pn, 1, 112.0)
    assert m.auswerten(n) == 1
    assert _satz(n).startswith("Erfundene Nord AG, Kauf vom 16.11.2026: Gewinn seit Kauf ") and _ausgang(n)[0][2]["buchung_id"] == neu
    c.execute("UPDATE buchung SET aktiv = 0 WHERE id = ?", (neu,))
    m.auswerten(n)
    assert _regel(n, rid)["zustand"] == "verwaist"


def test_rueckkehr_zum_einstand_nur_von_unten(depot):
    m, n, c, pn, ps, kn, ks = depot
    rid = m.regel_anlegen(n, "gewinn", ziel="papier", ziel_id=SUED, parameter={"fall": "einstand"})
    folge = [(51.0, 0), (49.8, 0), (50.2, 0),                 # nie um den Abstand (1 Prozentpunkt) darunter: keine Rückkehr
             (49.0, 0), (49.9, 0), (50.0, 1), (52.0, 0), (48.0, 0), (50.1, 1)]
    for i, (wert, neu) in enumerate(folge, 1):
        _kurs(m, c, ps, i, wert)
        assert m.auswerten(n) == neu, (i, wert)
    assert _satz(n, "prozente") == "Erfundene Süd AG ist wieder beim Kaufpreis: Rendite seit Kauf +0,2 % nach Steuern und mit Erträgen, Kurse vom 25.12.2026."
    assert _regel(n, rid)["ausloesungen"] == 2


def test_einstand_einmalig_und_von_hand_wieder_scharf_meldet_nicht_sofort(depot):
    from lotwise.meldungen import db as mdb
    m, n, c, pn, ps, kn, ks = depot
    rid = m.regel_anlegen(n, "gewinn", ziel="papier", ziel_id=SUED, parameter={"fall": "einstand"}, einmalig=True)
    for i, w in enumerate((48.0, 51.0), 1):
        _kurs(m, c, ps, i, w)
        m.auswerten(n)
    assert _regel(n, rid)["zustand"] == "erledigt" and len(_ausgang(n)) == 1
    con = mdb.oeffnen(n)
    con.execute("UPDATE regel SET zustand = 'scharf' WHERE id = ?", (rid,))
    con.commit()
    con.close()
    _kurs(m, c, ps, 3, 52.0)
    assert m.auswerten(n) == 0
    for i, w in enumerate((48.0, 51.0), 4):
        _kurs(m, c, ps, i, w)
        m.auswerten(n)
    assert len(_ausgang(n)) == 2


def test_beim_anlegen_schon_erreicht_meldet_erst_der_naechste_kurs(depot):
    m, n, c, pn, ps, kn, ks = depot
    _kurs(m, c, pn, 0, 130.0)
    m.regel_anlegen(n, "gewinn", ziel="papier", ziel_id=NORD, parameter={"wert": 10})
    assert m.auswerten(n) == 0
    _kurs(m, c, pn, 1, 131.0)
    assert m.auswerten(n) == 1


def test_vorgabe_liegt_ueber_dem_heutigen_gewinn(depot):
    m, n, c, pn, ps, kn, ks = depot
    assert m.regel_pruefen(n, "gewinn", "papier", NORD, {})[1]["wert"] == 10
    _kurs(m, c, pn, 0, 130.0)                                    # 31,5 %, 315 €
    assert m.regel_pruefen(n, "gewinn", "papier", NORD, {})[1]["wert"] == 40
    assert m.regel_pruefen(n, "gewinn", "papier", NORD, {"einheit": "eur"})[1]["wert"] == 400


def test_verkauft_ohne_kurs_oder_offene_split_frage(depot):
    m, n, c, pn, ps, kn, ks = depot
    rid = m.regel_anlegen(n, "gewinn", ziel="papier", ziel_id=NORD, parameter={"wert": 10})
    alle = m.regel_anlegen(n, "gewinn", parameter={"wert": 10})
    c.execute("INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text) VALUES "
              "('kapitalmassnahme', 'split_verdacht', 'x', ?, 'Frage')", (pn,))
    _kurs(m, c, pn, 1, 1000.0)
    assert m.auswerten(n) == 0 and _regel(n, rid)["zustand"] == _regel(n, alle)["zustand"] == "ruht"
    c.execute("DELETE FROM pruefpunkt")
    _roh(c, "verkauf", _tag(1), pn, stueck_e6=10 * MIO, netto_ct=200000)
    m.auswerten(n)
    assert _regel(n, rid)["zustand"] == "ruht"
    ohne = muster.papier(c, "ZZ00OHNE0009", "Ohne Kurs")
    _roh(c, "kauf", _tag(-3), ohne, stueck_e6=MIO, netto_ct=100)
    drei = m.regel_anlegen(n, "gewinn", ziel="papier", ziel_id="ZZ00OHNE0009", parameter={"wert": 10})
    m.auswerten(n)
    assert _regel(n, drei)["zustand"] == "ruht"


@pytest.mark.parametrize("ziel, ziel_id, par", [
    ("papier", "ZZ00FEHLT000", {}), ("depot", "fehlt", {}), ("kauf", "999", {}), ("kauf", None, {}), ("alle", None, {"wert": 0}),
    ("alle", None, {"wert": "10"}), ("alle", None, {"einheit": "usd"}), ("alle", None, {"fall": "x"}), ("alle", None, {"steuer": False}),
    ("alle", None, {"abstand": 21}), ("alle", None, {"fall": "einstand", "einheit": "eur"})])
def test_ungueltiges_wird_abgelehnt(depot, ziel, ziel_id, par):
    m, n = depot[:2]
    with pytest.raises(Ungueltig):
        m.regel_anlegen(n, "gewinn", ziel=ziel, ziel_id=ziel_id, parameter=par)


def test_vergleichsindex_ist_kein_papier(depot):
    m, n, c, *_ = depot
    muster.papier(c, "IDX-ERFUNDEN", "Erfundener Index", kursquelle="yahoo", symbol="IX", ist_index=1)
    for art in ("gewinn", "depot_anteil"):
        with pytest.raises(Ungueltig):
            m.regel_anlegen(n, art, ziel="papier", ziel_id="IDX-ERFUNDEN")


def test_regel_und_oberflaeche_nennen_dieselbe_zahl(depot, tmp_path):
    """Die Zahl der Regel und die der Übersicht (Module der Oberfläche in node), zur selben Zeit."""
    m, n, c, pn, ps, kn, ks = depot
    muster.roh(c, "verkauf", _tag(1), pn, stueck_e6=4 * MIO, brutto_ct=48000, gebuehren_ct=500, steuern_ct=1234, netto_ct=46266)
    m.regel_anlegen(n, "gewinn", parameter={"wert": 1})
    _kurs(m, c, pn, 1, 117.77)
    _kurs(m, c, ps, 1, 51.23)
    assert m.auswerten(n) == 1
    f, heute = _ausgang(n)[0][2], m.jetzt().astimezone(m.zone).date().isoformat()
    e, = browser(depot_json.daten(c, "x", heute), [fall()], tmp_path)
    assert f["gewinn_eur"] == pytest.approx(e["kopf"]["gewinn"], abs=1e-6)
    assert f["gewinn_pct"] == pytest.approx(e["summe"]["rendite"] * 100, abs=1e-6)
