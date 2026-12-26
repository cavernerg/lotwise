"""Regeln über den wirklichen Weg: Kurslauf mit erfundenen Antworten der Kursquelle (samt Prüfung der Kurse), Buchungen wie von
Hand, Auswertung im Zeitplan, Ausgang. Hier zeigt sich, was Tests mit fertig eingetragenen Kursen nicht sehen. Alles erfunden."""
import datetime as dt

import pytest

from lotwise import db
from lotwise.einlesen import antworten
from lotwise.kern import buchen
from lotwise.kurse import quellen
from lotwise.meldungen import db as mdb, texte
from tests.muster import depot as muster
from tests.test_kurse_quellen import Netz, chart
from tests.test_meldungen_daten import _ausgang, _weg, lage  # noqa: F401
from tests.test_meldungen_kurs import _regel, _tag

NORD, SUED, NEU = "ZZ00NORD0001", "ZZ00SUED0002", "ZZ00NEUE0003"


class Weg:
    """Ein Konto mit seinem Alltag: abends der Kurslauf, danach die Auswertung, Buchungen dazwischen."""

    def __init__(self, m, n, uhr, bote, c):
        self.m, self.n, self.uhr, self.bote, self.c = m, n, uhr, bote, c
        self.reihen, self.splits = {}, {}

    def papier(self, isin, name, symbol, reihe):
        pid = muster.papier(self.c, isin, name, kursquelle="yahoo", symbol=symbol)
        self.reihen[symbol] = [(_tag(t), w) for t, w in reihe]
        return pid

    def buche(self, art, isin, tag, **f):
        return buchen.anlegen(self.c, {"art": art, "isin": isin, "datum": _tag(tag), "quelle": "hand", "depot": "eigen", **f})

    def auswerten(self):
        """Der Zeitplan nach einer Änderung: erst Ruhe abwarten, dann auswerten."""
        for _ in range(3):
            assert self.m.lauf() == "ok"
            self.uhr.t += 300

    def lauf(self, tag, **kurse):
        """Kurslauf am Abend des Tags; kurse: Symbol -> Kurs dieses Tages oder {Tag: Kurs} (Lauf holt mehrere nach)."""
        self.uhr.t = dt.datetime.combine(dt.date.fromisoformat(_tag(tag)), dt.time(22, 30), tzinfo=self.m.zone).timestamp()
        for s, w in kurse.items():
            self.reihen[s] += [(_tag(t), x) for t, x in (w if isinstance(w, dict) else {tag: w}).items()]
        netz = Netz({s: chart(s, r, splits=self.splits.get(s, ())) for s, r in self.reihen.items()})
        erg = quellen.lauf(self.c, netz, schlafen=lambda s: None, heute=dt.date.fromisoformat(_tag(tag)))
        assert erg["papiere"] == len(self.reihen), erg         # die Vergleichsindizes kennt die Attrappe nicht
        self.m.anstossen("kurse")
        self.auswerten()

    def regel(self, art, isin=None, **f):
        par = {k: v for k, v in f.items() if k != "einmalig"}
        return self.m.regel_anlegen(self.n, art, parameter=par, einmalig=f.get("einmalig", False), **({"ziel": "papier", "ziel_id": isin} if isin else {}))

    def gemeldet(self, rid=None):
        """[(Anlass, Fakten)], was hinausgeht (nicht Grundstand, nicht ausgelassen)."""
        con = mdb.oeffnen(self.n)
        try:
            ids = [r[0] for r in con.execute("SELECT regel_id FROM ausgang ORDER BY id")]
        finally:
            con.close()
        return [(a, f) for i, (a, z, f) in zip(ids, _ausgang(self.n), strict=True) if z in ("wartet", "gebuendelt") and rid in (None, i)]

    def einstellung(self, **w):
        con = mdb.oeffnen(self.n)
        try:
            for k, v in w.items():
                mdb.schreibe(con, lambda c: mdb.setze_einstellung(c, k, v))   # noqa: B023
        finally:
            con.close()


@pytest.fixture
def weg(lage):  # noqa: F811
    """Nord: 10 Stück zu 1.000 €, Schlusskurse 100 bis zum Tag vor dem Anlegen der Regeln."""
    m, nutzer, uhr, bote, dcon = lage
    w = Weg(m, nutzer[0], uhr, bote, dcon["muster"])
    w.papier(NORD, "Erfundene Nord AG", "NORD.X", [(t, 100.0) for t in (-9, -8, -7, -6, -5, -2, -1)])
    w.buche("kauf", NORD, -9, stueck=10, netto=1000)
    _weg(m, w.n)
    w.lauf(0, **{"NORD.X": 100.5})
    return w


def _satz(art, fakten, stufe="prozente"):
    return texte.text(art, fakten, stufe, "x")[1].split("\n")[0]


# --- große Sprünge, nachgeholte Tage ---
def test_grosser_tagessprung_meldet_sobald_er_bestaetigt_ist(weg):
    rid = weg.regel("kurs_tag", NORD, prozent=5)
    marke = weg.regel("kurs_marke", NORD, marke=80, richtung="unter")
    weg.lauf(1, **{"NORD.X": 70.0})                       # gilt noch als verdächtig
    assert weg.c.execute("SELECT status FROM kurs WHERE datum = ?", (_tag(1),)).fetchone()[0] == "verdacht" and weg.gemeldet() == []
    weg.lauf(2, **{"NORD.X": 70.5})
    [(anlass, f)] = weg.gemeldet(rid)
    assert anlass == f"tag:{_tag(1)}" and _satz("kurs_tag", f) == "Erfundene Nord AG: Tagesveränderung -30,3 % am 17.12.2026."
    [(_, f)] = weg.gemeldet(marke)
    assert (f["kurs"], f["datum"]) == (70.0, _tag(1))
    weg.lauf(5, **{"NORD.X": 70.4})
    assert len(weg.gemeldet()) == 2


def test_ausreisser_fuer_einen_tag_meldet_nie(weg):
    for art, par in (("kurs_tag", {"prozent": 5}), ("kurs_marke", {"marke": 80, "richtung": "unter"}), ("kurs_hoch_abstand", {"prozent": 10}),
                     ("depot_rueckgang", {"prozent": 10})):
        weg.regel(art, None if art.startswith("depot") else NORD, **par)
    weg.lauf(1, **{"NORD.X": 70.0})
    weg.lauf(2, **{"NORD.X": 100.0})
    weg.lauf(5, **{"NORD.X": 100.2})
    assert weg.gemeldet() == []


def test_ein_lauf_holt_mehrere_tage_nach(weg):
    ids = {weg.regel("kurs_tag", NORD, prozent=5): ("kurs_tag", 1), weg.regel("kurs_marke", NORD, marke=105): ("kurs_marke", 1),
           weg.regel("gewinn", NORD, wert=7): ("gewinn", 1), weg.regel("depot_hoch"): ("depot_hoch", 1),
           weg.regel("kurs_hoch_abstand", NORD, prozent=3): ("kurs_hoch_abstand", 2)}
    weg.lauf(5, **{"NORD.X": {1: 108.0, 2: 104.0, 5: 106.9}})
    for rid, (art, tag) in ids.items():
        assert [f["datum"] for _, f in weg.gemeldet(rid)] == [_tag(tag)], art
    weg.lauf(6, **{"NORD.X": 106.8})
    assert len(weg.gemeldet()) == len(ids)


def test_nach_wochen_ohne_kurse_zaehlt_nur_was_noch_neu_ist(weg):
    tag, marke = weg.regel("kurs_tag", NORD, prozent=5), weg.regel("kurs_marke", NORD, marke=110)
    zurueck = weg.regel("kurs_marke", NORD, marke=105)
    werktage = [t for t in range(1, 31) if dt.date.fromisoformat(_tag(t)).weekday() < 5]
    weg.lauf(30, **{"NORD.X": {t: 100.0 + (14 if t == 5 else 7 if t in (6, 7) else 12 if t == 30 else 6 if t == 29 else 0) for t in werktage}})
    assert [a for a, _ in weg.gemeldet(tag)] == [f"tag:{_tag(29)}", f"tag:{_tag(30)}"]
    assert [f["datum"] for _, f in weg.gemeldet(marke)] == [_tag(30)] and [f["datum"] for _, f in weg.gemeldet(zurueck)] == [_tag(29)]


def test_einmalige_regel_meldet_auch_beim_nachholen_nur_einmal(weg):
    rid = weg.regel("kurs_marke", NORD, marke=105, einmalig=True)
    weg.lauf(5, **{"NORD.X": {1: 106.0, 2: 100.0, 5: 107.0}})
    assert [f["datum"] for _, f in weg.gemeldet(rid)] == [_tag(1)] and _regel(weg.n, rid)["zustand"] == "erledigt"


# --- ruhen, ohne zu vergessen ---
def test_storno_und_neubuchung_melden_dieselbe_marke_nicht_noch_einmal(weg):
    rid, gewinn = weg.regel("kurs_marke", NORD, marke=105), weg.regel("gewinn", NORD, wert=5)
    weg.lauf(1, **{"NORD.X": 106.0})
    assert len(weg.gemeldet()) == 2
    kauf = weg.c.execute("SELECT id FROM buchung").fetchone()[0]
    buchen.ausser_kraft(weg.c, kauf, "Probe")
    weg.auswerten()
    assert {_regel(weg.n, r)["zustand"] for r in (rid, gewinn)} == {"ruht"}
    weg.buche("kauf", NORD, -9, stueck=10, netto=1000)
    weg.auswerten()
    assert len(weg.gemeldet()) == 2 and {_regel(weg.n, r)["zustand"] for r in (rid, gewinn)} == {"ausgeloest"}


# --- Kapitalmaßnahmen ---
ALLE_ARTEN = [("kurs_tag", {"prozent": 5}), ("kurs_marke", {"marke": 95, "richtung": "unter"}), ("kurs_hoch_abstand", {"prozent": 5}),
              ("gewinn", {"fall": "einstand"}), ("depot_rueckgang", {"prozent": 5})]


def _alle_regeln(weg):
    return {art: weg.regel(art, None if art.startswith("depot") else NORD, **par) for art, par in ALLE_ARTEN}


def test_abspaltung_meldet_weder_waehrend_der_frage_noch_nach_der_klaerung(weg):
    ids = _alle_regeln(weg)
    weg.splits["NORD.X"] = [(_tag(1), 11, 10)]
    weg.lauf(1, **{"NORD.X": 90.9})
    [frage] = weg.c.execute("SELECT id, unterart FROM pruefpunkt WHERE status = 'offen'").fetchall()
    assert frage["unterart"] == "unechter_split" and weg.gemeldet() == []
    assert {_regel(weg.n, r)["zustand"] for r in ids.values()} == {"ruht"}
    weg.lauf(2, **{"NORD.X": 90.0})
    antworten.antworten(weg.c, frage["id"], "ignorieren")
    weg.auswerten()
    weg.lauf(5, **{"NORD.X": 90.5})
    assert weg.gemeldet() == [] and "ruht" not in {_regel(weg.n, r)["zustand"] for r in ids.values()}
    weg.lauf(6, **{"NORD.X": 83.0})                       # ein wirklicher Rückgang: 8,3 % am Tag, 8,7 % seit der Abspaltung
    assert {len(weg.gemeldet(ids[a])) for a in ("kurs_tag", "kurs_hoch_abstand", "depot_rueckgang")} == {1}
    [(_, f)] = weg.gemeldet(ids["kurs_hoch_abstand"])
    assert _satz("kurs_hoch_abstand", f).endswith("8,7 % unter dem höchsten Schlusskurs seit der Kapitalmaßnahme vom 17.12.2026.")
    [(_, f)] = weg.gemeldet(ids["depot_rueckgang"])
    assert f["prozent"] == pytest.approx((1 - 83 / 90.5) * 100, abs=1.5)
    assert weg.gemeldet(ids["kurs_marke"]) == []          # unter 95 war der Kurs schon durch die Abspaltung


def test_gebuchte_abspaltung_erklaert_den_kurs_desselben_tages(weg):
    ids = _alle_regeln(weg)
    muster.papier(weg.c, NEU, "Erfundene Neu AG")
    weg.buche("abspaltung", NEU, 1, stueck=1, netto=100, gegen_isin=NORD, ex_tag=_tag(1))
    weg.lauf(1, **{"NORD.X": 90.0})
    weg.lauf(2, **{"NORD.X": 90.3})
    assert weg.gemeldet() == []
    weg.lauf(5, **{"NORD.X": 84.0})
    assert len(weg.gemeldet(ids["kurs_tag"])) == 1


def test_split_mit_abweichendem_buchungstag(weg):
    """Die Bank bucht den Split zwei Handelstage nach dem ersten Kurs in neuer Stückelung."""
    _alle_regeln(weg)
    weg.buche("split", NORD, 5, verh_z=4, verh_n=1)
    for t, k in ((1, 25.1), (2, 25.2), (5, 25.0), (6, 25.3)):
        weg.lauf(t, **{"NORD.X": k})
    assert weg.gemeldet() == []


# --- Kurse aus eigenen Belegen ---
def test_eigener_kaufkurs_ist_kein_schlusskurs(weg):
    pid = muster.papier(weg.c, SUED, "Erfundene Süd AG")
    weg.buche("kauf", SUED, -9, stueck=10, netto=1000)

    def bank(tag, kurs):
        db.schreibe(weg.c, lambda c: c.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?, ?, 'bank', ?, 'EUR', 'ok')",
                                               (pid, _tag(tag), kurs)))
    bank(0, 100.0)
    ids = [weg.regel("kurs_tag", SUED, prozent=5), weg.regel("kurs_marke", SUED, marke=105), weg.regel("kurs_hoch_abstand", SUED, prozent=5)]
    weg.buche("kauf", SUED, 1, stueck=1, netto=106, kurs=106, kurs_waehrung="EUR")
    weg.lauf(1, **{"NORD.X": 100.0})
    bank(2, 100.4)
    weg.lauf(2, **{"NORD.X": 100.0})
    assert weg.gemeldet() == []
    bank(5, 107.0)
    weg.lauf(5, **{"NORD.X": 100.0})
    assert [len(weg.gemeldet(r)) for r in ids] == [1, 1, 0]


# --- Gewinn ---
def test_rueckkehr_zum_einstand_gleich_mit_dem_ersten_neuen_kurs(weg):
    weg.lauf(1, **{"NORD.X": 85.0})
    rid = weg.regel("gewinn", NORD, fall="einstand")
    weg.lauf(2, **{"NORD.X": 101.0})
    [(_, f)] = weg.gemeldet(rid)
    assert f["datum"] == _tag(2)
    weg.lauf(5, **{"NORD.X": 102.0})
    assert len(weg.gemeldet(rid)) == 1


def test_knapp_unter_dem_einstand_angelegt_ist_noch_keine_rueckkehr(weg):
    weg.lauf(1, **{"NORD.X": 99.5})
    rid = weg.regel("gewinn", NORD, fall="einstand")
    weg.lauf(2, **{"NORD.X": 101.0})
    assert weg.gemeldet(rid) == []


# --- zwei Depots mit demselben Papier ---
@pytest.fixture
def zwei(weg):
    db.schreibe(weg.c, lambda c: c.execute("INSERT INTO depot(id, name, bank_nummern) VALUES ('zwei', 'Zweites Depot', '[]')"))
    weg.kauf_zwei = weg.buche("kauf", NORD, -9, stueck=10, netto=2000, depot="zwei")
    weg.kauf_eins = weg.c.execute("SELECT min(id) FROM buchung").fetchone()[0]
    return weg


def test_dividende_im_zweiten_depot_neben_einer_neu_gebuchten_im_ersten(zwei):
    rid = zwei.regel("ertrag_eingang")
    con = mdb.oeffnen(zwei.n)
    con.execute("UPDATE regel SET angelegt = '2020-01-01T00:00:00Z'")       # die Buchungen tragen die wirkliche Uhrzeit
    con.close()
    div = dict(brutto=20, steuern=5, netto=15, ex_tag=_tag(-1))
    erste = zwei.buche("dividende", NORD, 0, **div)
    zwei.c.execute("UPDATE buchung SET erstellt = '2026-12-16T11:00:00'")
    zwei.auswerten()
    buchen.ausser_kraft(zwei.c, erste, "Probe")
    zwei.buche("dividende", NORD, 0, **div)
    zweite = zwei.buche("dividende", NORD, 0, depot="zwei", **div)
    zwei.c.execute("UPDATE buchung SET erstellt = '2026-12-16T11:00:00'")
    zwei.auswerten()
    assert [a for a, _ in zwei.gemeldet(rid)] == [f"ertrag:buchung:{erste}", f"ertrag:buchung:{zweite}"]


def test_regel_eines_geloeschten_kaufs_springt_nicht_auf_den_im_anderen_depot(zwei):
    eins, z = sorted((zwei.kauf_eins, zwei.kauf_zwei))
    assert eins == zwei.kauf_eins and z == zwei.kauf_zwei
    ids = [zwei.m.regel_anlegen(zwei.n, art, ziel="kauf", ziel_id=str(eins)) for art in ("gewinn", "kauf_jahrestag")]
    buchen.ausser_kraft(zwei.c, eins, "Probe")
    zwei.lauf(1, **{"NORD.X": 101.0})
    zwei.m.termine()
    assert [_regel(zwei.n, r)["zustand"] for r in ids] == ["verwaist", "verwaist"]
    assert zwei.gemeldet() == []


# --- Dividende nach dem Verkauf ---
def test_dividende_nach_grossem_verkauf_ist_kein_hoechststand(weg):
    weg.papier(SUED, "Erfundene Süd AG", "SUED.X", [(t, 50.0) for t in (-9, -8, -7, -6, -5, -2, -1, 0)])
    weg.buche("kauf", SUED, -9, stueck=1, netto=50)
    weg.lauf(1, **{"NORD.X": 100.0, "SUED.X": 50.0})
    rid = weg.regel("depot_hoch")
    weg.buche("verkauf", NORD, 1, stueck=10, brutto=1000, netto=1000)
    weg.lauf(2, **{"NORD.X": 97.0, "SUED.X": 50.0})
    weg.buche("dividende", NORD, 5, brutto=30, netto=30)          # ohne Ex-Tag: verkauft ist verkauft
    weg.lauf(5, **{"NORD.X": 97.0, "SUED.X": 50.0})
    assert weg.gemeldet(rid) == []


def test_dividende_nach_verkauf_am_ex_tag(weg):
    """Der Kurs fällt am Ex-Tag um die Dividende, gezahlt wird erst nach dem Verkauf: weder Rückgang noch Höchststand."""
    weg.papier(SUED, "Erfundene Süd AG", "SUED.X", [(t, 50.0) for t in (-9, -8, -7, -6, -5, -2, -1, 0)])
    weg.buche("kauf", SUED, -9, stueck=1, netto=50)
    weg.lauf(1, **{"NORD.X": 100.0, "SUED.X": 50.0})
    ids = [weg.regel("depot_hoch"), weg.regel("depot_rueckgang", prozent=5)]
    weg.buche("dividende", NORD, 5, brutto=100, netto=100, ex_tag=_tag(2))
    weg.buche("verkauf", NORD, 5, stueck=10, brutto=900, netto=900)
    weg.lauf(5, **{"NORD.X": {2: 90.0, 5: 90.0}, "SUED.X": {2: 50.0, 5: 50.0}})
    weg.lauf(6, **{"NORD.X": 90.0, "SUED.X": 50.0})
    assert [weg.gemeldet(i) for i in ids] == [[], []]


# --- Alle Meldungen aus ---
def test_alle_meldungen_aus_verbraucht_keine_einmalige_regel(weg):
    rid, mehrfach = weg.regel("kurs_marke", NORD, marke=105, einmalig=True), weg.regel("kurs_marke", NORD, marke=105)
    weg.einstellung(aus=True)
    weg.lauf(1, **{"NORD.X": 106.0})
    weg.lauf(2, **{"NORD.X": 106.5})
    assert _regel(weg.n, rid)["zustand"] == "scharf" and weg.gemeldet() == []
    weg.einstellung(aus=False)
    weg.lauf(5, **{"NORD.X": 107.0})
    assert [f["datum"] for _, f in weg.gemeldet(rid)] == [_tag(5)] and _regel(weg.n, rid)["zustand"] == "erledigt"
    assert weg.gemeldet(mehrfach) == []                           # eine, die öfter meldet, wartet wie bisher auf den Rückgang


def test_alle_meldungen_aus_verbraucht_den_jahrestag_eines_kaufs_nicht(weg):
    kauf = weg.c.execute("SELECT id FROM buchung").fetchone()[0]
    rid = weg.m.regel_anlegen(weg.n, "kauf_jahrestag", ziel="kauf", ziel_id=str(kauf))
    weg.einstellung(aus=True)
    weg.uhr.t = dt.datetime(2027, 12, 7, 8, tzinfo=weg.m.zone).timestamp()
    weg.m.termine()
    assert _regel(weg.n, rid)["zustand"] == "scharf"
    weg.einstellung(aus=False)
    weg.uhr.t += 86400
    weg.m.termine()
    assert len(weg.gemeldet(rid)) == 1 and _regel(weg.n, rid)["zustand"] == "erledigt"


# --- Rückblick ---
def _monatsanfang(weg, jahr, monat):
    weg.uhr.t = dt.datetime(jahr, monat, 1, 8, tzinfo=weg.m.zone).timestamp()
    assert weg.m.termine() == "ok"


def test_rueckblick_ohne_kurse_nennt_keinen_gewinn(weg):
    weg.lauf(14, **{"NORD.X": {1: 101.0, 14: 102.0}})
    rid = weg.regel("rueckblick")
    weg.buche("dividende", NORD, 30, brutto=20, steuern=5, netto=15, ex_tag=_tag(28))     # 15. Januar; Kurse gibt es im Januar keine
    _monatsanfang(weg, 2027, 2)
    f = [f for a, f in weg.gemeldet(rid) if a == "rueckblick:2027-01"][0]
    assert _satz("rueckblick", f, "betraege") == ("Rückblick Januar 2027: Für 1 Papier fehlen Kurse, deshalb stehen Gewinn und Wert am Ende nicht dabei. "
                                                  "Erträge 15,00 €. Wert zu Beginn 1.020,00 €.")
    assert _satz("rueckblick", f) == "Rückblick Januar 2027: Für 1 Papier fehlen Kurse, deshalb steht der Gewinn nicht dabei."
    assert "gewinn_eur" not in f and "wert_eur" not in f


def test_rueckblick_mit_kursen_nennt_alles(weg):
    rid = weg.regel("rueckblick")
    weg.lauf(15, **{"NORD.X": {1: 101.0, 14: 102.0, 15: 103.0}})
    _monatsanfang(weg, 2027, 1)
    [(_, f)] = weg.gemeldet(rid)
    satz = _satz("rueckblick", f, "betraege")
    assert satz.startswith("Rückblick Dezember 2026: Gewinn 30,00 €, Rendite +") and "Wert am Ende 1.030,00 €" in satz and "fehl" not in satz


def test_rueckblick_mit_offener_frage_zu_einer_abspaltung(weg):
    rid = weg.regel("rueckblick")
    weg.splits["NORD.X"] = [(_tag(14), 11, 10)]
    weg.lauf(15, **{"NORD.X": {1: 100.0, 14: 91.0, 15: 91.0}})
    _monatsanfang(weg, 2027, 1)
    [(_, f)] = weg.gemeldet(rid)
    assert _satz("rueckblick", f) == ("Rückblick Dezember 2026: Zu 1 Papier ist eine Frage zu einer Kapitalmaßnahme offen, "
                                      "deshalb steht der Gewinn nicht dabei.")


def test_rueckblick_ohne_kurse_zu_beginn(weg):
    """Kurse nur bis Mitte Dezember und wieder Ende Januar: Der Wert zu Beginn des Januars ist nicht belegt."""
    rid = weg.regel("rueckblick")
    weg.lauf(43, **{"NORD.X": {1: 101.0, 43: 103.0}})                # 28. Januar
    _monatsanfang(weg, 2027, 2)
    [f] = [f for a, f in weg.gemeldet(rid) if a == "rueckblick:2027-01"]
    assert _satz("rueckblick", f, "betraege") == ("Rückblick Januar 2027: Für 1 Papier fehlen Kurse, deshalb stehen Gewinn und Wert zu Beginn nicht dabei. "
                                                  "Erträge 0,00 €. Wert am Ende 1.030,00 €.")


# --- Rechenzeit ---
@pytest.fixture
def gerechnet(monkeypatch):
    """Zählt, wie oft das ganze Depot gerechnet wird."""
    from lotwise.ausgabe import kennzahlen
    mal, echt = [], kennzahlen.rechner
    monkeypatch.setattr(kennzahlen, "rechner", lambda *a: mal.append(1) or echt(*a))
    return mal


def test_depot_wird_je_stand_und_tag_nur_einmal_gerechnet(weg, gerechnet):
    for wert in (5, 50, 500):                             # Vorschau, während jemand tippt
        weg.m.regel_pruefen(weg.n, "gewinn", parameter={"wert": wert})
    weg.regel("gewinn", wert=5)
    weg.regel("depot_hoch")
    weg.auswerten()
    assert len(gerechnet) == 1
    weg.buche("kauf", NORD, 0, stueck=1, netto=100)
    weg.m.regel_pruefen(weg.n, "gewinn", parameter={"wert": 5})
    assert len(gerechnet) == 2
    weg.uhr.t += 86400
    weg.m.regel_pruefen(weg.n, "gewinn", parameter={"wert": 5})
    assert len(gerechnet) == 3
    weg.uhr.t += 900                                      # nicht gebraucht: Der Speicher wird frei
    weg.m.lauf()
    weg.m.regel_pruefen(weg.n, "gewinn", parameter={"wert": 5})
    assert len(gerechnet) == 4


@pytest.mark.parametrize(("dauer", "wartet"), [(0.5, False), (3, True)])
def test_langsame_auswertung_nur_alle_fuenf_minuten(weg, monkeypatch, dauer, wartet):
    weg.regel("kurs_marke", NORD, marke=105)
    mal, echt = [], weg.m._auswerten

    def langsam(*a):
        mal.append(1)
        weg.uhr.t += dauer
        return echt(*a)
    monkeypatch.setattr(weg.m, "_auswerten", langsam)

    def aendern(sekunden):
        weg.buche("kauf", NORD, 0, stueck=1, netto=100 + len(mal) + sekunden)
        weg.m.lauf()
        weg.uhr.t += sekunden
        weg.m.lauf()
        return len(mal)
    assert aendern(90) == 1
    assert aendern(90) == (1 if wartet else 2)
    weg.m.anstossen("kurse")                              # ein Kurslauf wartet nicht
    weg.m.lauf()
    vorher = len(mal)
    assert aendern(310) == vorher + 1
