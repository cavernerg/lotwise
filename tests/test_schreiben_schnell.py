"""Schneller Schreibweg: Bestand für alle Stichtage in einem Durchlauf, Stückzahlen ohne Verteilung auf Cent, Überverkauf aus
Stückzahlen. Nachweis gegen den alten Rechenweg (tests/rechenweg_alt, eingefroren): gleiche Bestände, Überverkäufe,
Abgleichzeilen, Prüfpunkte und Bestätigungen über viele zufällige, aber feste Buchungsfolgen und auf einem großen Musterbestand;
dazu die Zahl der Durchläufe je Schreibvorgang (gezählt, nicht gestoppt). Nur erfundene Daten."""
import datetime as dt
import json
import random
import sqlite3

import pytest

from lotwise import db
from lotwise.abgleich import bank
from lotwise.kern import ableitung, buchen
from lotwise.kurse import splits
from tests.muster import depot as muster
from tests.rechenweg_alt import bank as bank_alt, splits as splits_alt

MIO = 10**6
ISINS = [f"ZZ00SCHW{i:03d}0" for i in range(1, 7)]
FLUECHTIG = {"erstellt", "erledigt", "eingang"}          # Zeitpunkte des Schreibens, keine Rechenergebnisse
EINSTELLUNG_FLUECHTIG = {"selbstkontrolle", "datenstand"}


# --- Zufallsdepot mit allen Buchungsarten ---------------------------------------------------------------------------

def _zufall(rnd, n=None):
    con = muster.leere_db(":memory:")
    con.execute("INSERT INTO depot(id, name) VALUES ('zweit', 'Zweit')")
    for i, isin in enumerate(ISINS, 1):
        muster.papier(con, isin, pid=i, art=rnd.choice(("Aktie", "Zertifikat", "Anleihe")),
                      **({"kursquelle": "yahoo", "symbol": f"S{i}.DE"} if i % 2 else {}))
    con.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES ('ZZ00SCHWBR01', 'anrecht', 1)")
    tag, ids, bezuege, belege = dt.date(2019, 1, 2), [], [], 1000
    stichtage = _stichtage(dt.date(2019, 1, 2), dt.date(2022, 12, 31))
    for _ in range(n or rnd.randint(10, 90)):
        tag += dt.timedelta(rnd.randint(0, 25))
        if rnd.random() < .1:                         # auf einen Stichtag (Splits am Stichtag, Käufe und Verkäufe am Stichtag)
            tag = dt.date.fromisoformat(rnd.choice([s for s in stichtage if s >= tag.isoformat()] or [tag.isoformat()]))
        t, p, dep = tag.isoformat(), rnd.randint(1, len(ISINS)), rnd.choice(("eigen", "eigen", "zweit"))
        zeit = rnd.choice((None, None, "09:00:00", "15:00:00"))
        quelle = rnd.choice(({}, {}, {}, {"quelle": "hand"}, {"quelle": "hand", "beleg_erwartet": 0}))
        w = rnd.random()
        if w < .3:
            ids.append(muster.roh(con, rnd.choice(("kauf", "kauf", "einlieferung")), t, p, depot=dep, zeit=zeit,
                                  stueck_e6=rnd.randint(1, 400) * MIO + rnd.choice((0, 0, 1, 50, 333_333)),
                                  netto_ct=rnd.randint(0, 10**6), **quelle))
        elif w < .5:
            art = rnd.choice(("verkauf", "verkauf", "rueckgabe", "rueckzahlung", "knockout", "auslieferung"))
            betrag = {"netto_ct": rnd.randint(0, 10**6), "gebuehren_ct": rnd.randint(0, 999)}
            if art == "auslieferung":
                betrag = rnd.choice(({}, {"netto_ct": 500, "brutto_ct": 500}))
            ids.append(muster.roh(con, art, t, p, depot=dep, zeit=zeit, **betrag, **quelle,
                                  stueck_e6=rnd.randint(1, 300) * MIO + rnd.choice((0, 99, 101, 1, 666_667))))
        elif w < .62:
            ids.append(muster.roh(con, rnd.choice(("dividende", "ausschuettung", "kupon")), t, p, depot=dep,
                                  ex_tag=(tag - dt.timedelta(rnd.randint(0, 50))).isoformat() if rnd.random() < .8 else None,
                                  netto_ct=rnd.randint(-500, 9000), brutto_ct=9000))
        elif w < .7:
            z, nn = rnd.choice(((2, 1), (1, 3), (5, 2), (1, 10), (3, 1)))
            ids.append(muster.roh(con, "split", t, p, verh_z=z, verh_n=nn))
        elif w < .73:
            q = rnd.choice([x for x in range(1, len(ISINS) + 1) if x != p])
            ids.append(muster.roh(con, "kennungswechsel", t, q, gegen_papier_id=p, verh_z=rnd.choice((1, 2)), verh_n=1))
        elif w < .77:
            q = rnd.choice([x for x in range(1, len(ISINS) + 1) if x != p])
            ids.append(muster.roh(con, "abspaltung", t, q, depot=dep, gegen_papier_id=p, stueck_e6=rnd.randint(1, 50) * MIO,
                                  netto_ct=rnd.randint(0, 9000), steuern_ct=rnd.randint(0, 99), ex_tag=t))
        elif w < .79:
            ids.append(muster.roh(con, "wahldividende", t, p, depot=dep, gegen_papier_id=p, ex_tag=t, stueck_e6=rnd.randint(1, 9) * MIO,
                                  netto_ct=rnd.randint(0, 9000)))
        elif w < .81:
            b = muster.roh(con, "bezug", t, p, depot=dep, stueck_e6=rnd.randint(1, 20) * MIO, netto_ct=rnd.randint(0, 50_000))
            ids.append(b)
            ids.append(muster.roh(con, "bezugsrecht", t, p, depot=dep, gehoert_zu=b, netto_ct=-rnd.randint(1, 900), brutto_ct=-100))
        elif w < .86 and ids:
            o = con.execute("SELECT * FROM buchung WHERE id = ?", (rnd.choice(ids),)).fetchone()
            if o["art"] in ("kauf", "verkauf", "dividende") and o["storno_von"] is None and not con.execute(
                    "SELECT 1 FROM buchung WHERE storno_von = ?", (o["id"],)).fetchone():
                f = {k: o[k] for k in ("zeit", "stueck_e6", "netto_ct", "brutto_ct", "gebuehren_ct", "steuern_ct", "ex_tag") if o[k] is not None}
                if o["art"] == "dividende":
                    f = {**f, "netto_ct": -o["netto_ct"], "brutto_ct": -o["brutto_ct"]}
                ids.append(muster.roh(con, o["art"], max(t, o["datum"]), o["papier_id"], depot=o["depot_id"], storno_von=o["id"], **f))
        elif w < .9 and ids:                         # außer Kraft gesetzt
            con.execute("UPDATE buchung SET aktiv = 0 WHERE id = ? AND art NOT IN ('bezug')", (rnd.choice(ids),))
        elif w < .94 and ids:                         # Korrektur: Datum oder Stückzahl geändert
            k = rnd.choice(ids)
            if rnd.random() < .5:
                neu = (dt.date(2019, 1, 2) + dt.timedelta(rnd.randint(0, 1400))).isoformat()
                con.execute("UPDATE buchung SET datum = ? WHERE id = ? AND art NOT IN ('split', 'kennungswechsel') AND ex_tag IS NULL", (neu, k))
            else:
                con.execute("UPDATE buchung SET stueck_e6 = stueck_e6 + ? WHERE id = ? AND stueck_e6 IS NOT NULL", (rnd.randint(1, 5) * MIO, k))
        else:
            ids.append(muster.roh(con, "gebuehr", t, None, depot=dep, unterart="depotentgelt", netto_ct=-rnd.randint(1, 999)))
        if ids and rnd.random() < .5 and con.execute("SELECT quelle = 'import' FROM buchung WHERE id = ?", (ids[-1],)).fetchone()[0]:
            belege += 1
            muster.dokument(con, belege)
            muster.bezug(con, ids[-1], belege)
    return con, stichtage


def _stichtage(von, bis):
    aus, j = [], von.year
    while True:
        for m, d in ((3, 31), (6, 30), (9, 30), (12, 31)):
            s = dt.date(j, m, d)
            if von <= s <= bis:
                aus.append(s.isoformat())
            if s > bis:
                return aus
        j += 1


def _berichte(con, rnd, stichtage):
    """Bestandsberichte: der Bestand der App (alter Rechenweg) mit zufälligen Abweichungen jeder Art."""
    stand = bank_alt._Stand(con)
    nr = 5000
    for s in rnd.sample(stichtage, min(len(stichtage), rnd.randint(1, 10))):
        for depot in ("eigen", "zweit"):
            if rnd.random() < .2:
                continue
            for wiederholt in range(rnd.choice((1, 1, 1, 2))):     # zwei Berichte zum selben Tag: der jüngste gilt
                nr += 1
                muster.dokument(con, nr)
                zeilen = []
                for p, n in sorted(stand.ist(depot, s).items()):
                    w = rnd.random()
                    if w < .55:
                        pass
                    elif w < .65:
                        n = n * rnd.choice((2, 3, 10))                       # Split nicht gebucht
                    elif w < .72:
                        n += rnd.randint(1, 9) * MIO                         # Bank hat mehr
                    elif w < .78:
                        n = max(1, n - rnd.randint(1, 9) * MIO)              # Bank hat weniger
                    elif w < .82:
                        n += rnd.choice((1, 10_000, 30_000))                 # Staub, Toleranz
                    elif w < .86:
                        continue                                             # fehlt bei der Bank
                    letzte = rnd.choice((None, s, (dt.date.fromisoformat(s) - dt.timedelta(rnd.randint(1, 80))).isoformat()))
                    pid = rnd.choice((p, p, None))                           # ohne Zuordnung: über die Kennung
                    isin = con.execute("SELECT isin FROM papier WHERE id = ?", (p,)).fetchone()[0]
                    teile = [n] if rnd.random() < .8 or n < 2 else [n // 2, n - n // 2]   # dasselbe Papier in zwei Zeilen
                    for teil in teile:
                        zeilen.append((pid, isin, None, teil, letzte, rnd.choice((None, teil * 21 // 10_000))))
                if rnd.random() < .3:
                    zeilen.append((None, rnd.choice(("ZZ00SCHWBR01", "XF0000000001")), rnd.choice(("ANR. MUSTER", None)),
                                   rnd.randint(1, 50) * MIO, None, None))   # Recht im Bestand
                if rnd.random() < .2:
                    q = rnd.randint(1, len(ISINS))
                    zeilen.append((q, ISINS[q - 1], None, rnd.randint(1, 50) * MIO, s, None))   # neues Papier bei der Bank
                for i, (pid, kennung, name, st, letzte, wert) in enumerate(zeilen, 1):
                    con.execute("""INSERT INTO bestand_bank(depot_id, stichtag, dokument_id, zeile, papier_id, kennung_roh, name_roh,
                                   stueck_e6, marktwert_ct, datum_letzte_buchung) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                                (depot, s, nr, i, pid, kennung, name, st, wert, letzte))
    for p in range(1, len(ISINS) + 1, 2):                                   # Kurse der Quelle für die Yahoo-Papiere
        for s in stichtage:
            if rnd.random() < .7:
                con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?,?, 'yahoo', ?, 'EUR', 'ok')",
                            (p, s, rnd.choice((2.1, 2.1, 2.5, 9.0))))
    for k in range(rnd.randint(0, 4)):                                       # Splitfragen des Kurslaufs, Meldung einer Abspaltung
        p, datum = rnd.randint(1, len(ISINS)), rnd.choice(stichtage)
        con.execute("""INSERT OR IGNORE INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten)
                       VALUES ('kapitalmassnahme', 'split', ?, ?, 'Split?', ?)""",
                    (f"kapitalmassnahme:split:{p}:{datum}", p, json.dumps({"datum": datum, "z": 2, "n": 1})))
    if rnd.random() < .3:
        con.execute("""INSERT INTO pruefpunkt(art, schluessel, papier_id, text, daten) VALUES ('kapitalmassnahme', 'km:1', 1, 'Abspaltung',
                       ?)""", (json.dumps({"tag": rnd.choice(stichtage)}),))


def _einige(rnd, menge, k):
    menge = sorted(set(menge))
    return rnd.sample(menge, min(k, len(menge)))


# --- Vergleich ------------------------------------------------------------------------------------------------------

def _klon(con):
    ziel = sqlite3.connect(":memory:", isolation_level=None)
    con.backup(ziel)
    ziel.row_factory = sqlite3.Row
    for p in ("foreign_keys=ON", "recursive_triggers=ON"):
        ziel.execute("PRAGMA " + p)
    return ziel


def _zustand(con):
    """Alle Tabellen ohne Zeitpunkte des Schreibens, sortiert."""
    aus = {}
    for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"):
        spalten = [r[1] for r in con.execute(f"PRAGMA table_info({t})") if r[1] not in FLUECHTIG]
        zeilen = sorted(tuple(r) for r in con.execute(f"SELECT {','.join(spalten)} FROM {t}"))
        if t == "einstellung":
            zeilen = [z for z in zeilen if z[0] not in EINSTELLUNG_FLUECHTIG]
        aus[t] = zeilen
    return aus


def _haken(con, alt):
    """Abgleich und Splitprüfung, wie nach einem Schreibvorgang (die übrigen Haken rechnen nicht mit Beständen)."""
    con.execute("BEGIN IMMEDIATE")
    if alt:
        bank_alt.nachbewerten(con)
        splits_alt.nachbewerten(con)
    else:
        bank.nachbewerten(con)
        splits.nachbewerten(con)
    con.execute("COMMIT")


def _aendern(con, rnd):
    """Dieselbe Änderung auf beiden Seiten: neue Buchung, geänderte Bankzeile, quittierte und beantwortete Fragen."""
    rnd = random.Random(rnd)
    muster.roh(con, "verkauf", "2020-06-30", rnd.randint(1, len(ISINS)), stueck_e6=rnd.randint(1, 5) * MIO, netto_ct=100)
    con.execute("UPDATE bestand_bank SET stueck_e6 = stueck_e6 + ? WHERE id = (SELECT min(id) FROM bestand_bank)", (MIO,))
    r = con.execute("SELECT depot_id, stichtag, papier_id FROM abgleich WHERE status = 'abweichung' ORDER BY 1, 2, 3 LIMIT 1").fetchone()
    if r:
        con.execute("UPDATE abgleich SET status = 'quittiert' WHERE depot_id = ? AND stichtag = ? AND papier_id = ?", tuple(r))
    con.execute("""UPDATE pruefpunkt SET status = 'erledigt', loesung = 'ignorieren' WHERE id = (SELECT min(id) FROM pruefpunkt
                   WHERE status = 'offen' AND art IN ('bestand_abweichung', 'eingang_ohne_beleg', 'kurs_unplausibel'))""")


@pytest.mark.parametrize("saat", range(120))
def test_bestand_ueberverkauf_und_abgleich_gleich_wie_alter_rechenweg(saat, monkeypatch):
    # Ausgenommene fachliche Änderung seit dem alten Rechenweg: „Recht im Bestand“ zählt auch eine Kapitalmaßnahme bis
    # RECHTE_VOR_TAGE vor dem Stichtag (alter Rechenweg: nur danach). Für diesen Vergleich gilt die alte Regel.
    monkeypatch.setattr(bank, "RECHTE_VOR_TAGE", 0)
    monkeypatch.setattr(splits, "frage_zum_bestand", lambda *a: None)      # ohne die gemeinsame Frage, wie im Vergleichsstand
    rnd = random.Random(saat)
    con, stichtage = _zufall(rnd)
    buchungen, _ = ableitung._buchungen(con)
    pap = ableitung._Papiere(buchungen, [])
    # Überverkauf: aus Stückzahlen gleich wie aus der vollständigen Ableitung, für jede Folge
    for folge in ableitung.FOLGEN:
        assert ableitung.ueberverkauf(con, folge) == ableitung.ableiten(con, buchen.kein_kurs, folge).ueberverkauf, folge
        assert ableitung._mengen(buchungen, folge, pap)[0] == ableitung._lauf(buchungen, folge, None, pap, [])[2], folge
    con.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES ('verbrauchsfolge', ?)", (json.dumps(rnd.choice(ableitung.FOLGEN)),))
    assert buchen.ueberverkauf(con) == ableitung.ableiten(con, buchen.kein_kurs).ueberverkauf
    # Bestand je Stichtag: ein Durchlauf gleich einem Lauf je Stichtag, je Depot und Papier, auch am Tag eines Splits
    massnahmen = {b["datum"] for b in buchungen if b["art"] in ("split", "kennungswechsel")}
    tage = sorted(set(stichtage) | massnahmen | {(dt.date.fromisoformat(t) - dt.timedelta(days=1)).isoformat() for t in massnahmen}
                  | set(_einige(rnd, {b["datum"] for b in buchungen}, 10)) | {"2018-12-31", "2030-01-01"})
    alt, neu = bank_alt._Stand(con), bank._Stand(con)
    for depot in ("eigen", "zweit"):
        for s in tage:
            assert neu.ist(depot, s) == alt.ist(depot, s), (depot, s)
            for p in range(1, len(ISINS) + 1):
                ids = lambda st, von: [x["id"] for x in st.eigene(depot, p, von, s)]   # neu liest nur die nötigen Spalten
                assert ids(neu, "") == ids(alt, "") and ids(neu, s[:8]) == ids(alt, s[:8])
    for s in tage[::3]:
        for depot in ("eigen", "zweit"):
            for p in range(1, len(ISINS) + 1):
                assert ableitung.bestand(con, depot, p, s) == splits_alt.bestand(con, depot, p, s), (depot, p, s)
    # Abgleich, Prüfpunkte, Bestätigungen, Kursfaktoren, Splitfragen: Endzustand gleich, auch beim zweiten Lauf und nach Änderungen
    _berichte(con, rnd, stichtage)
    a, n = _klon(con), _klon(con)
    for runde in range(3):
        _haken(a, alt=True)
        _haken(n, alt=False)
        assert _zustand(a) == _zustand(n), runde
        if runde == 1:
            _aendern(a, saat)
            _aendern(n, saat)


@pytest.mark.parametrize("saat", range(25))
def test_gegenstandslos_aus_einem_durchlauf_gleich_wie_einzeln(saat):
    rnd = random.Random(1000 + saat)
    con, stichtage = _zufall(rnd)
    buchungen = ableitung._buchungen(con)[0]
    daten = sorted({b["datum"] for b in buchungen if b["art"] in ("split", "kennungswechsel")} | set(_einige(rnd, stichtage, 4))
                   | set(_einige(rnd, {b["datum"] for b in buchungen}, 4)))
    m = splits.mengen(con, daten)
    for p in range(1, len(ISINS) + 1):
        for d in daten:
            assert splits.gegenstandslos(con, p, d, m) == splits.gegenstandslos(con, p, d) == splits_alt.gegenstandslos(con, p, d)


# --- großer Musterbestand -------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def gross(tmp_path_factory):
    from tests.muster.schreibbestand import bauen
    pfad = tmp_path_factory.mktemp("schreib") / "gross.sqlite"
    con, info = bauen(pfad, wartende=0)
    con.close()
    return pfad, info


def _oeffnen(gross, tmp_path, name):
    import shutil
    ziel = tmp_path / name
    shutil.copy(gross[0], ziel)
    return db.oeffnen(ziel)


def test_grosser_bestand_endzustand_gleich_wie_alter_rechenweg(gross, tmp_path, monkeypatch):
    """Nachbewertung, CSV-Stapel mit 12 Käufen und ein Split aus der Prüfliste: alt und neu ergeben denselben Endzustand."""
    from lotwise.einlesen import antworten, konto, offen
    monkeypatch.setattr(splits, "frage_zum_bestand", lambda *a: None)      # ohne die gemeinsame Frage, wie im Vergleichsstand
    zustaende = []
    for alt in (True, False):
        con = _oeffnen(gross, tmp_path, f"{alt}.sqlite")
        h_bank, h_splits = (bank_alt, splits_alt) if alt else (bank, splits)
        monkeypatch.setattr(db, "NACHBEWERTUNG", [h_bank.nachbewerten, konto.nachbewerten, offen.nachbewerten, h_splits.nachbewerten])
        monkeypatch.setattr(buchen, "ueberverkauf", (lambda c: ableitung.ableiten(c, buchen.kein_kurs).ueberverkauf) if alt
                            else ableitung.ueberverkauf)
        db.schreibe(con, lambda c: None)
        isins = [r[0] for r in con.execute("SELECT isin FROM papier WHERE id BETWEEN 60 AND 71 ORDER BY id")]
        buchen.anlegen_stapel(con, "pp-depot", "c" * 64, [{"art": "kauf", "isin": i, "datum": "2026-09-28", "stueck": 3, "netto": 120.5,
                                                         "depot": "eigen"} for i in isins])
        with pytest.raises(buchen.Konflikt):          # Überverkauf: abgelehnt, nichts gebucht
            buchen.anlegen_stapel(con, "pp-depot", "d" * 64, [{"art": "verkauf", "isin": isins[0], "datum": "2026-09-29",
                                                             "stueck": 10**5, "netto": 1.0, "depot": "eigen"}])
        pid = gross[1]["splitfragen"][0]

        def ein_split(c):
            antworten.antworten(c, pid, "wie_vorschlag", None, "Split laut Kurslauf", danach=lambda: None)
            h_bank.nachbewerten(c)
        db.schreibe(con, ein_split)
        zustaende.append(_zustand(con))
        con.close()
    assert zustaende[0]["abgleich"] and zustaende[0]["buchung"]
    assert zustaende[0] == zustaende[1]


class _Zaehler:
    def __init__(self, monkeypatch):
        self.lauf, self.mengen = 0, 0
        lauf, mengen = ableitung._lauf, ableitung._mengen

        def l(*a, **k):
            self.lauf += 1
            return lauf(*a, **k)

        def m(*a, **k):
            self.mengen += 1
            return mengen(*a, **k)
        monkeypatch.setattr(ableitung, "_lauf", l)
        monkeypatch.setattr(ableitung, "_mengen", m)


def test_durchlaeufe_je_schreibvorgang_unabhaengig_von_der_zahl_der_stichtage(gross, tmp_path, monkeypatch):
    """Gezählt statt gestoppt: ein leerer Schreibvorgang rechnet die Bestände einmal (nicht je Stichtag) und nie die vollständige
    Ableitung; ein CSV-Stapel zusätzlich zweimal den Überverkauf; jeder Split zweimal Überverkauf und einmal den Abgleich."""
    from lotwise.einlesen import antworten
    con = _oeffnen(gross, tmp_path, "z.sqlite")
    assert con.execute("SELECT count(DISTINCT depot_id || stichtag) FROM bestand_bank").fetchone()[0] == 26
    monkeypatch.setattr(db, "NACHBEWERTUNG", [f for f in db.NACHBEWERTUNG if f is not splits.selbst_buchen])      # hier beantwortet der Nutzer die Splitfragen
    db.schreibe(con, lambda c: None)                  # Splitprüfung einmal nachgezogen
    z = _Zaehler(monkeypatch)
    db.schreibe(con, lambda c: None)
    assert (z.lauf, z.mengen) == (0, 1)
    z = _Zaehler(monkeypatch)
    buchen.anlegen_stapel(con, "pp-depot", "e" * 64, [{"art": "kauf", "isin": "ZZ00SB000600", "datum": "2026-09-28", "stueck": 1,
                                                     "netto": 10.0, "depot": "eigen"}] * 12)
    assert (z.lauf, z.mengen) == (0, 2 + 1 + 1)        # Überverkauf vorher und nachher, Abgleich, Splitprüfung (neue Buchungen)
    ids = gross[1]["splitfragen"]
    z = _Zaehler(monkeypatch)

    def alle(c):
        for pid in ids:
            antworten.antworten(c, pid, "wie_vorschlag", None, "Split laut Kurslauf", danach=lambda: None)
            bank.nachbewerten(c)
    db.schreibe(con, alle)
    assert z.lauf == 0 and z.mengen == len(ids) * 3 + 1      # danach ist keine Splitfrage mehr offen: die Splitprüfung rechnet nicht
    assert con.execute("SELECT count(*) FROM pruefpunkt WHERE id IN (%s) AND status = 'offen'" % ",".join(map(str, ids))).fetchone()[0] == 0


def test_von_selbst_gebuchte_splits_gleichen_nur_einmal_neu_ab(gross, tmp_path, monkeypatch):
    con = _oeffnen(gross, tmp_path, "s.sqlite")
    z = _Zaehler(monkeypatch)
    db.schreibe(con, lambda c: None)
    n = con.execute("SELECT count(*) FROM pruefpunkt WHERE loesung = ?", (splits.SELBST,)).fetchone()[0]
    assert n >= 5 and z.lauf == 0 and z.mengen <= 2 * n + 5     # je Split zweimal der Überverkauf, der Abgleich einmal für alle Papiere
