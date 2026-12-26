"""Papiere zusammenführen und trennen in beliebiger Folge mit Korrekturen, neuen Belegen und Ketten: Trennen stellt den Stand davor
her, oder der Schritt wird vorher mit einer Meldung abgelehnt. Nur erfundene Daten."""
import json
import random

import pytest

from lotwise import db
from lotwise.ausgabe import export_gesamt
from lotwise.einlesen import annahme, antworten, buchen_aus_extrakt as bx, datei_gesamt, offen, papier_selbst as ps, stapel
from lotwise.kern import buchen, verknuepfen
from tests import test_einlesen_muster as m
from tests.test_import_gesamt import bauen, zerlegen
from tests.test_import_stapel import KOPF, nimm, vorschau

A, B, C, D = "ZZ00ALTA0001", "ZZ00HAND0002", "ZZ00WELT0001", "ZZ00KRAN0005"
WKN = "ZZG001"
NAME = {A: "ALTWERK AG NAMENS-AKTIEN O.N.", B: "NEUBAU SE INHABER-AKTIEN", C: "WELTFONDS", D: "KRANBAU AG"}
TAG = "2026-09-30"


@pytest.fixture
def con(tmp_path):
    """A legt Lotwise aus dem Beleg an, B steht von Hand ohne WKN da; beide haben auf den Belegen dieselbe WKN."""
    c = m.leer(tmp_path / "t.db")
    with c:
        c.execute("INSERT INTO papier(isin, name, kursquelle) VALUES (?, ?, 'bank')", (B, NAME[B]))
    yield c
    c.close()


def ein(con, tmp_path, *extrakte):
    return annahme.einreichen(con, [(f"{i}-{id(e)}.pdf", m.datei(e)) for i, e in enumerate(extrakte)], tmp_path / "belege", lesen=m.lesen)


NR = iter(range(5_000_001, 9_000_000))


def kauf(isin, stueck="10", datum="2026-03-13", wkn=WKN, **mehr):
    return m.abrechnung(isin=isin, stueck=stueck, datum=datum, wkn=wkn, name=NAME[isin], beleg=str(next(NR)), **mehr)


def zeile(isin, stueck):
    return {**m.position(isin, stueck), "name": NAME[isin], "wkn": WKN}


def nr(con, isin):
    return con.execute("SELECT id FROM papier WHERE isin = ?", (isin,)).fetchone()[0]


def wo(con):
    """{Buchung: ISIN des Papiers, an dem sie hängt}"""
    return dict(con.execute("SELECT b.id, p.isin FROM buchung b JOIN papier p ON p.id = b.papier_id ORDER BY b.id").fetchall())


def bild(con):
    """Alles, was Zusammenführen berührt."""
    def alle(sql):
        return [tuple(r) for r in con.execute(sql)]
    return {"buchungen": alle("SELECT id, papier_id, gegen_papier_id, storno_von, gehoert_zu, stueck_e6, aktiv FROM buchung ORDER BY id"),
            "bestand": alle("SELECT id, papier_id FROM bestand_bank ORDER BY id"),
            "kennungen": alle("SELECT kennung, typ, papier_id FROM papier_kennung ORDER BY 1, 2"),
            "fragen": alle("SELECT schluessel, papier_id FROM pruefpunkt WHERE status = 'offen' ORDER BY 1"),
            "abgleich": alle("SELECT depot_id, stichtag, papier_id, bank_e6, app_e6, status FROM abgleich ORDER BY 1, 2, 3")}


def start(con, tmp_path):
    """Je Papier ein Kauf (B zwei); der Depotauszug nennt bei A und C weniger, die Abweichung bei A ist hingenommen."""
    ein(con, tmp_path, kauf(B, "10"), kauf(B, "3"), kauf(C, "5", wkn="ZZC001"), kauf(D, "4", wkn="ZZD001"))
    lege_a_an(con)
    ein(con, tmp_path, kauf(A, "7"))
    ein(con, tmp_path, m.bestandsbericht([zeile(A, "5"), zeile(B, "13"), {**zeile(C, "4"), "wkn": "ZZC001"}, {**zeile(D, "4"), "wkn": "ZZD001"}], TAG))
    frage = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND papier_id = ?", (nr(con, A),)).fetchone()[0]
    antworten.antworten(con, frage, "quittieren", {}, None)
    b = con.execute("SELECT id FROM buchung WHERE papier_id = ?", (nr(con, A),)).fetchone()[0]
    db.schreibe(con, lambda c: c.executemany("INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, buchung_id, text) VALUES (?, ?, ?, ?, ?, 'Frage')", [
        ("kurs_unplausibel", "sprung", f"kurs_unplausibel:sprung:{i}", nr(con, i), None) for i in (A, B, C)] + [
        ("doppelt_verdacht", "kandidaten", "doppelt_verdacht:muster", nr(con, A), b)]))


def lege_a_an(con):
    """Wie von selbst angelegt; die gleiche WKN steht nur auf den Belegen von B."""
    db.schreibe(con, lambda c: ps.anlegen(c, {"isin": A, "wkn": WKN, "bankname": NAME[A]}))
    assert nr(con, A) and buchen.papier_id(con, WKN) == nr(con, A)


def abgelehnt(fn):
    with pytest.raises(buchen.Fehler) as e:
        fn()
    assert e.value.status in (404, 409, 422) and e.value.text
    return e.value


# --- Gleiche WKN, Belege dazwischen ---

def test_trennen_laesst_dem_anderen_papier_seine_buchungen(con, tmp_path):
    start(con, tmp_path)
    vorher = bild(con)
    assert sorted(wo(con).values()) == sorted([A, B, B, C, D])
    ps.zusammenfuehren(con, A, B)
    assert set(wo(con).values()) == {B, C, D}
    ps.trennen(con, A)
    assert bild(con) == vorher


def test_belege_dazwischen_gehen_nach_ihrer_isin(con, tmp_path):
    start(con, tmp_path)
    vorher = wo(con)
    ps.zusammenfuehren(con, A, B)
    ein(con, tmp_path, kauf(A, "2", "2026-10-05"), kauf(B, "1", "2026-10-06"), m.bestandsbericht([zeile(A, "11"), zeile(B, "14")], "2026-12-15"))
    ps.trennen(con, A)
    jetzt = wo(con)
    assert {b: jetzt[b] for b in vorher} == vorher and [jetzt[b] for b in sorted(set(jetzt) - set(vorher))] == [A, B]
    assert [r[0] for r in con.execute("SELECT papier_id FROM bestand_bank WHERE stichtag = '2026-12-15' ORDER BY zeile")] == [nr(con, A), nr(con, B)]


def test_kontozeile_dazwischen_geht_nach_ihrer_isin(con, tmp_path):
    start(con, tmp_path)
    ps.zusammenfuehren(con, A, B)
    ein(con, tmp_path, m.kontoauszug([m.umsatz("2026-10-05", "3.00", "dividende", isin=B, wkn=WKN), m.umsatz("2026-10-06", "4.00", "dividende", isin=A, wkn=WKN)],
                                     konto="9999999 01", von="2026-10-01", bis="2026-10-31"))
    dok, x = con.execute("SELECT d.id, x.id FROM dokument d JOIN extrakt x ON x.dokument_id = d.id WHERE d.belegart = 'kontoauszug'").fetchone()
    ids = [db.schreibe(con, lambda c, p=p: bx.beleg_buchen(c, {"art": "kauf", "depot": "eigen", "isin": B, "datum": f"2026-10-0{4 + p}", "stueck": str(p), "netto": f"{2 + p}.00", "einstand_quelle": "konto"},
                                                           dok, x, position=p, ohne_kandidaten=True))["buchungen"][0] for p in (1, 2)]
    ps.trennen(con, A)
    assert [wo(con)[i] for i in ids] == [B, A]


def test_kaufen_von_hand_dazwischen_bleibt_beim_bleibenden_papier(con, tmp_path):
    start(con, tmp_path)
    ps.zusammenfuehren(con, A, B)
    bid = buchen.anlegen(con, {"art": "kauf", "depot": "eigen", "isin": B, "datum": "2026-10-05", "stueck": "1", "netto": "10.00", "einstand_quelle": "eigen"})
    ps.trennen(con, A)
    assert wo(con)[bid] == B


# --- Korrigieren, zurücknehmen, zusammenführen, trennen ---

def test_korrektur_bringt_keine_buchung_an_ein_zusammengefuehrtes_papier(con, tmp_path):
    start(con, tmp_path)
    bid = next(b for b, i in wo(con).items() if i == A)
    k = buchen.korrigieren(con, bid, {"isin": C})[0]
    vorher = bild(con)
    ps.zusammenfuehren(con, A, B)
    e = abgelehnt(lambda: buchen.ruecknehmen(con, k))
    assert e.grund == "zusammengefuehrt" and "Trenn" in e.text and NAME[A] in e.text
    ps.trennen(con, A)
    assert bild(con)["buchungen"] == vorher["buchungen"] and bild(con)["kennungen"] == vorher["kennungen"]
    buchen.ruecknehmen(con, k)
    assert wo(con)[bid] == A


def test_schon_zusammengefuehrtes_geht_nicht_noch_einmal(con, tmp_path):
    start(con, tmp_path)
    ps.zusammenfuehren(con, A, B)
    vorher = bild(con)
    e = abgelehnt(lambda: ps.zusammenfuehren(con, A, C))
    assert e.grund == "zusammengefuehrt" and NAME[B] in e.text
    assert bild(con) == vorher


def test_ruecknahme_nach_dem_trennen_fuehrt_nicht_zum_falschen_papier(con, tmp_path):
    """Während beide zusammen waren, ging die Buchung an ein drittes Papier: Ihr altes Papier von damals ist nicht mehr dasselbe."""
    start(con, tmp_path)
    bid = next(b for b, i in wo(con).items() if i == A)
    ps.zusammenfuehren(con, A, B)
    k = buchen.korrigieren(con, bid, {"isin": C})[0]
    ps.trennen(con, A)
    assert wo(con)[bid] == C
    assert abgelehnt(lambda: buchen.ruecknehmen(con, k)).grund == "getrennt" and wo(con)[bid] == C


def test_bewusst_zugeordnete_buchung_bleibt_beim_trennen(con, tmp_path):
    start(con, tmp_path)
    bid = next(b for b, i in wo(con).items() if i == A)
    ps.zusammenfuehren(con, A, B)
    buchen.korrigieren(con, bid, {"isin": C})
    buchen.korrigieren(con, bid, {"isin": B})
    ps.trennen(con, A)
    assert wo(con)[bid] == B


def test_beleg_loesen_geht_zusammengefuehrt_und_getrennt(con, tmp_path):
    start(con, tmp_path)
    bid = buchen.anlegen(con, {"art": "kauf", "depot": "eigen", "isin": A, "datum": "2026-10-05", "stueck": "2", "netto": "61.00", "einstand_quelle": "eigen"})
    ein(con, tmp_path, kauf(A, "2", "2026-10-05"))
    dok = con.execute("SELECT max(id) FROM dokument").fetchone()[0]
    if not con.execute("SELECT 1 FROM beleg_bezug WHERE buchung_id = ? AND dokument_id = ?", (bid, dok)).fetchone():
        verknuepfen.verknuepfen(con, bid, dok, {"isin": A, "stueck": "2", "netto": "60.90"})
    ps.zusammenfuehren(con, A, B)
    verknuepfen.loesen(con, bid, dok)
    assert wo(con)[bid] == B
    ps.trennen(con, A)
    assert wo(con)[bid] == A


# --- Ketten ---

def test_kette_rueckwaerts_mit_belegen_dazwischen(con, tmp_path):
    start(con, tmp_path)
    eins = bild(con)
    ps.zusammenfuehren(con, A, B)
    zwei = bild(con)
    ps.zusammenfuehren(con, B, C)
    e = abgelehnt(lambda: ps.trennen(con, A))
    assert e.grund == "weiter_zusammengefuehrt" and NAME[B] in e.text
    ein(con, tmp_path, kauf(A, "2", "2026-10-05"), kauf(B, "1", "2026-10-06"), kauf(C, "1", "2026-10-07", wkn="ZZC001"))
    neu = [b for b in wo(con) if b > len(eins["buchungen"])]
    assert {wo(con)[b] for b in neu} == {C}
    ps.trennen(con, B)
    assert bild(con)["buchungen"][:5] == zwei["buchungen"] and bild(con)["fragen"] == zwei["fragen"] and bild(con)["abgleich"] == zwei["abgleich"]
    assert [wo(con)[b] for b in neu] == [B, B, C]
    ps.trennen(con, A)
    assert bild(con)["buchungen"][:5] == eins["buchungen"] and {k: v for k, v in bild(con).items() if k != "buchungen"} == {k: v for k, v in eins.items() if k != "buchungen"}
    assert [wo(con)[b] for b in neu] == [A, B, C]


# --- Umtausch, Bezug, Storno ---

def test_umtausch_bezug_und_storno_kommen_zurueck(con, tmp_path):
    start(con, tmp_path)
    db.schreibe(con, lambda c: c.execute("""INSERT INTO buchung(depot_id, papier_id, art, datum, verh_z, verh_n, gegen_papier_id, quelle)
                                            VALUES ('eigen', ?, 'kennungswechsel', '2026-11-02', 1, 1, ?, 'hand')""", (nr(con, D), nr(con, A))))
    bezug = buchen.anlegen(con, {"art": "bezug", "depot": "eigen", "isin": A, "datum": "2026-08-03", "stueck": "1", "netto": "10.00", "einstand_quelle": "eigen"})
    db.schreibe(con, lambda c: c.execute("""INSERT INTO buchung(depot_id, papier_id, art, datum, brutto_ct, netto_ct, gehoert_zu, quelle)
                                            VALUES ('eigen', ?, 'bezugsrecht', '2026-08-01', -100, -100, ?, 'hand')""", (nr(con, B), bezug)))
    vorher = bild(con)
    assert abgelehnt(lambda: ps.zusammenfuehren(con, A, D)).grund == "verbunden"
    ps.zusammenfuehren(con, A, B)
    assert abgelehnt(lambda: ps.zusammenfuehren(con, B, D)).grund == "verbunden"
    # ein Storno, das beim Zusammensein aus einem Beleg mit der anderen ISIN kam, bleibt bei seiner Buchung
    orig = next(b for b, i in wo(con).items() if i == B and b == 1)
    dok = con.execute("SELECT dokument_id FROM beleg_bezug b JOIN buchung x ON x.id = b.buchung_id WHERE x.stueck_e6 = 7000000").fetchone()[0]
    r = dict(con.execute("SELECT * FROM buchung WHERE id = ?", (orig,)).fetchone()) | {"id": None, "storno_von": orig}

    def storno(c):
        neu = c.execute(f"INSERT INTO buchung({','.join(r)}) VALUES ({','.join('?' * len(r))})", list(r.values())).lastrowid
        c.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, rolle, position) VALUES (?, ?, 'haupt', 9)", (neu, dok))
        return neu
    neu = db.schreibe(con, storno)
    ps.trennen(con, A)
    assert wo(con)[neu] == wo(con)[orig] == B and bild(con)["buchungen"][:-1] == vorher["buchungen"]


# --- Hingenommene Abweichungen ---

def quittiert(con):
    return {tuple(r) for r in con.execute("SELECT stichtag, p.isin FROM abgleich a JOIN papier p ON p.id = a.papier_id WHERE status = 'quittiert'")}


@pytest.mark.parametrize("von, nach", [(A, B), (B, A)])
def test_hingenommene_abweichung_uebersteht_beides(con, tmp_path, von, nach):
    start(con, tmp_path)
    vorher = bild(con)
    assert quittiert(con) == {(TAG, A)}
    ps.zusammenfuehren(con, von, nach)
    assert quittiert(con) == {(TAG, nach)}
    assert not [f for f in bild(con)["fragen"] if f[0].startswith("bestand") and f[1] == nr(con, nach)]
    ps.trennen(con, von)
    assert quittiert(con) == {(TAG, A)} and bild(con) == vorher


def test_nicht_hingenommene_abweichung_wird_beim_zusammenfuehren_nicht_verdeckt(con, tmp_path):
    start(con, tmp_path)
    ps.zusammenfuehren(con, A, C)                    # C weicht selbst ab, das hat niemand hingenommen
    assert quittiert(con) == set() and [f for f in bild(con)["fragen"] if f[0].startswith("bestand") and f[1] == nr(con, C)]


def test_trennen_und_wieder_zusammenfuehren_behaelt_die_hingenommene_summe(con, tmp_path):
    start(con, tmp_path)
    ps.zusammenfuehren(con, A, C)
    frage = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND papier_id = ? AND art = 'bestand_abweichung'", (nr(con, C),)).fetchone()[0]
    antworten.antworten(con, frage, "quittieren", {}, None)
    vorher = bild(con)
    ps.trennen(con, A)
    ps.zusammenfuehren(con, A, C)
    assert bild(con)["abgleich"] == vorher["abgleich"] and quittiert(con) == {(TAG, C)}


def test_gesamtexport_traegt_den_rueckweg(con, tmp_path):
    start(con, tmp_path)
    vorher = bild(con)
    ps.zusammenfuehren(con, A, B)
    ps.zusammenfuehren(con, B, C)
    ziel = db.oeffnen(tmp_path / "ziel.db")
    datei_gesamt.einspielen(ziel, b"".join(export_gesamt.strom(con)))
    ps.trennen(ziel, B)
    ps.trennen(ziel, A)
    assert bild(ziel) == vorher
    ziel.close()


# --- Importdatei eingespielt und zurückgenommen ---

def importieren(con, *isins, tag="2026-11-05"):
    """Eine Datei mit je einem Kauf, alle Zeilen gewählt, auch was einer anderen Buchung ähnelt; gibt (Stapel, [Buchungen])."""
    preis = 21 + con.execute("SELECT count(*) FROM stapel").fetchone()[0]
    text = KOPF + "".join(f"{tag};kauf;{i};1;{preis},{n:02};0;;\n" for n, i in enumerate(isins))
    r = nimm(con, text, auswahl=[z["nr"] for z in vorschau(con, text)["zeilen"]])
    assert len(r["buchungen"]) == len(isins)
    return r["stapel"]["id"], r["buchungen"]


def gleich(con, ziel):
    """Dasselbe Bild. Vorher alle Belege prüfen: Sonst sieht Lotwise nach einem Schritt nur die betroffenen an, nach dem Einspielen aber alle."""
    for c in (con, ziel):
        db.schreibe(c, lambda c: offen.nachbewerten(c, alle=True))
    assert bild(ziel) == bild(con)


def eingespielt(con, pfad):
    """Der unveränderte Gesamtexport geht in ein leeres Lotwise, und dort steht dasselbe."""
    ziel = db.oeffnen(pfad)
    datei_gesamt.einspielen(ziel, b"".join(export_gesamt.strom(con)))
    gleich(con, ziel)
    return ziel


@pytest.mark.parametrize("danach", [0, 1, 3])
def test_zurueckgenommener_import_laesst_den_gesamtexport_einspielbar(con, tmp_path, danach):
    start(con, tmp_path)
    vorher = bild(con)
    sid, ids = importieren(con, A, B, A)
    ps.zusammenfuehren(con, A, B)
    ps.trennen(con, A)
    stapel.zuruecknehmen(con, sid)
    assert bild(con) == vorher
    if danach:                                             # neue Buchungen bekommen die Nummern der gelöschten
        assert importieren(con, *[C, A, B][:danach])[1] == ids[:danach]
    eingespielt(con, tmp_path / "ziel.db").close()


def test_im_verlauf_steht_nach_der_ruecknahme_nichts_mehr_von_den_geloeschten_buchungen(con, tmp_path):
    start(con, tmp_path)
    bleibt = [b for b, i in wo(con).items() if i == A]
    sid, ids = importieren(con, A)
    ps.zusammenfuehren(con, A, B)
    ps.trennen(con, A)
    stapel.zuruecknehmen(con, sid)
    merk = json.loads(con.execute("SELECT wert_alt FROM korrektur WHERE json_type(wert_alt, '$.ziel') = 'integer'").fetchone()[0])
    assert merk["buchungen"] == [[b, "papier_id"] for b in bleibt] and merk["bis"] < ids[0]
    with pytest.raises(Exception, match="unveraenderlich"):
        con.execute("UPDATE korrektur SET grund = 'x'")
    con.rollback()


def test_trennen_nach_zurueckgenommenem_import_holt_nichts_zurueck_und_haengt_nichts_fremdes_um(con, tmp_path):
    start(con, tmp_path)
    vorher = bild(con)
    sid, ids = importieren(con, B, B)
    ps.zusammenfuehren(con, A, B)
    stapel.zuruecknehmen(con, sid)
    ein(con, tmp_path, kauf(A, "2", "2026-10-05"), kauf(B, "1", "2026-10-06"))
    neu = sorted(set(wo(con)) - {b[0] for b in vorher["buchungen"]})
    assert neu == ids                                      # dieselben Nummern, andere Buchungen
    ziel = eingespielt(con, tmp_path / "ziel.db")
    for c in (con, ziel):
        ps.trennen(c, A)
        assert [wo(c)[b] for b in neu] == [A, B] and bild(c)["buchungen"][:-2] == vorher["buchungen"] and bild(c)["kennungen"] == vorher["kennungen"]
    ziel.close()


def test_export_mit_schon_frueher_geloeschten_buchungen_geht_durch(con, tmp_path):
    """Bestand, in dem eine ältere Fassung beim Zurücknehmen den Verlauf nicht nachgezogen hat. Neue Buchungen tragen dort dieselben Nummern."""
    start(con, tmp_path)
    ps.zusammenfuehren(con, A, B)
    ps.trennen(con, A)
    x, neu = _export(con), max(wo(con)) + 1
    z, i = _haupt(x), spalte(x, "wert_alt")
    w = json.loads(z[i])
    z[i] = json.dumps({**w, "bis": neu + 1, "buchungen": [*w["buchungen"], [neu, "papier_id"], [neu + 1, "papier_id"]]})
    t = x["tabellen"]["buchung"]
    dazu = list(t["zeilen"][0])
    dazu[t["spalten"].index("id")], dazu[t["spalten"].index("erstellt")] = neu, "2099-01-01T00:00:00"
    t["zeilen"].append(dazu)
    ziel = db.oeffnen(tmp_path / "ziel.db")
    datei_gesamt.einspielen(ziel, bauen(x))
    dazu[t["spalten"].index("erstellt")] = "2000-01-01T00:00:00"                      # die gab es damals schon: Dann fehlt ihre Folgezeile
    zweites = db.oeffnen(tmp_path / "zwei.db")
    with pytest.raises(buchen.Regelverstoss):
        datei_gesamt.einspielen(zweites, bauen(x))
    ziel.close()
    zweites.close()


# --- Depotauszug neu gelesen ---

def auszug_neu_lesen(con, tmp_path, reihenfolge):
    """Den Depotauszug von TAG neu lesen; reihenfolge(Zeilen) gibt sie in neuer Folge, danach sind sie neu nummeriert."""
    dok = con.execute("SELECT dokument_id FROM bestand_bank WHERE stichtag = ?", (TAG,)).fetchone()[0]
    e = bx.jungster_extrakt(con, dok)[1]
    e = {**e, "bestand": [{**p, "zeile": i + 1} for i, p in enumerate(reihenfolge(e["bestand"]))]}
    g = {"zustand": "gelesen", "belegart": con.execute("SELECT belegart FROM dokument WHERE id = ?", (dok,)).fetchone()[0], "technik": "C", "extrakt": e}
    return annahme.neu_lesen(con, dok, tmp_path / "belege", lesen=lambda _: g)


@pytest.mark.parametrize("reihenfolge", [lambda z: z[::-1], lambda z: [{**zeile(D, "1"), "wkn": "ZZD001"}, *z], lambda z: [z[1], z[0], *z[2:]]], ids=["rueckwaerts", "eine_davor", "vertauscht"])
def test_neu_gelesener_auszug_mit_anderer_reihenfolge_vertauscht_keine_zeilen(con, tmp_path, reihenfolge):
    start(con, tmp_path)
    ps.zusammenfuehren(con, A, B)
    assert auszug_neu_lesen(con, tmp_path, reihenfolge)["geaendert"]
    ps.trennen(con, A)
    zeilen = con.execute("SELECT kennung_roh, p.isin, stueck_e6 FROM bestand_bank b JOIN papier p ON p.id = b.papier_id").fetchall()
    assert all(k == i for k, i, _ in zeilen) and {(A, 5_000_000), (B, 13_000_000)} <= {(i, n) for _, i, n in zeilen}


# --- Veränderter Gesamtexport ---

def spalte(x, name):
    return x["tabellen"]["korrektur"]["spalten"].index(name)


def _folge(x, feld):
    """Die Folgezeilen des Zusammenführens mit diesem Feld."""
    return [z for z in x["tabellen"]["korrektur"]["zeilen"] if z[spalte(x, "feld")] == feld and z[spalte(x, "zu_korrektur")] is not None]


def _haupt(x):
    return next(z for z in x["tabellen"]["korrektur"]["zeilen"] if '"ziel"' in (z[spalte(x, "wert_alt")] or ""))


def _dazu(x, vorlage, **werte):
    """Eine Zeile wie die Vorlage mit anderen Werten anhängen; gibt ihre Nummer."""
    zeilen = x["tabellen"]["korrektur"]["zeilen"]
    neu = list(vorlage)
    for s, w in {"id": max(z[0] for z in zeilen) + 1, **werte}.items():
        neu[spalte(x, s)] = w
    zeilen.append(neu)
    return neu[spalte(x, "id")]


def _merk(**werte):
    def f(x, _):
        z, i = _haupt(x), spalte(x, "wert_alt")
        z[i] = json.dumps({**json.loads(z[i]), **werte})
    return f


def _wert(feld, name, wert):
    return lambda x, _: _folge(x, feld)[0].__setitem__(spalte(x, name), wert)


def _fremde_buchung(x, nr_):
    _dazu(x, _folge(x, "papier_id")[0], buchung_id=1)                    # ein Kauf von B, der nie umzog


def _getauschte_buchung(x, nr_):
    _folge(x, "papier_id")[0][spalte(x, "buchung_id")] = 1


def _kreis(x, nr_):
    z = _haupt(x)
    w = {**json.loads(z[spalte(x, "wert_alt")]), "kennung": B, "ziel": nr_[A], "zeilen": [], "zeilen_dort": [], "buchungen": [], "fragen": [], "geschlossen": [], "hingenommen": [], "hingenommen_dort": []}
    _dazu(x, z, papier_id=nr_[B], wert_alt=json.dumps(w))


def _zweimal(x, nr_):
    z = _haupt(x)
    _dazu(x, z, wert_alt=json.dumps({**json.loads(z[spalte(x, "wert_alt")]), "ziel": nr_[C], "buchungen": []}))


def _ohne_folge(x, nr_):
    x["tabellen"]["korrektur"]["zeilen"].remove(_folge(x, "papier_id")[0])


def _fremde_kennung(x, nr_):
    _dazu(x, _folge(x, "kennung")[1], papier_id=nr_[B], wert_alt=None, wert_neu=json.dumps({"kennung": B, "typ": "isin"}))


GEFAELSCHT = {"fremde_buchung": _fremde_buchung, "getauschte_buchung": _getauschte_buchung, "folge_fehlt": _ohne_folge,
              "ohne_typ": lambda x, n: _folge(x, "kennung")[0].__setitem__(spalte(x, "wert_alt"), json.dumps({"kennung": A})),
              "leerer_wert": _wert("kennung", "wert_alt", None), "leeres_papier": _wert("papier_id", "wert_neu", None),
              "drittes_papier": lambda x, n: _folge(x, "papier_id")[0].__setitem__(spalte(x, "wert_alt"), str(n[C])),
              "kreis": _kreis, "in_sich_selbst": lambda x, n: _merk(ziel=n[A])(x, n), "zweimal_aufgegangen": _zweimal, "fremde_kennung": _fremde_kennung,
              "kein_papier": _merk(ziel=99_999), "andere_isin": _merk(kennung=C), "kein_tag": _merk(hingenommen=[["eigen", "irgendwann", 1, 2]])}


def _export(con):
    return zerlegen(b"".join(export_gesamt.strom(con)))


@pytest.mark.parametrize("fall", GEFAELSCHT)
def test_veraenderter_verlauf_einer_zusammenfuehrung_wird_abgelehnt(con, tmp_path, fall):
    start(con, tmp_path)
    ps.zusammenfuehren(con, A, B)
    x = _export(con)
    GEFAELSCHT[fall](x, {i: nr(con, i) for i in NAME})
    ziel = db.oeffnen(tmp_path / "ziel.db")
    with pytest.raises(buchen.Regelverstoss) as e:
        datei_gesamt.einspielen(ziel, bauen(x))
    assert "korrektur, Zeile" in e.value.text or "Verlauf der zusammengeführten Papiere" in e.value.text
    assert datei_gesamt.leer(ziel)
    ziel.close()


def test_lange_kette_im_verlauf_ist_schnell_geprueft(con):
    import time
    n, erste = 2000, 10_001
    merk = lambda i: json.dumps({"kennung": f"ZZ00K{i:07}", "typ": "isin", "ziel": erste + i + 1, "bis": 0, "bis_zeile": 0, "bis_frage": 0, "zeilen": [], "fragen": [],   # noqa: E731
                                 "geschlossen": [], "hingenommen": [], "hingenommen_dort": [], "fehlt": {}})

    def kette(c):
        c.executemany("INSERT INTO papier(id, isin, name, kursquelle) VALUES (?, ?, 'Glied', 'bank')", [(erste + i, f"ZZ00K{i:07}") for i in range(n + 1)])
        c.executemany("INSERT INTO korrektur(papier_id, feld, wert_alt, wert_neu, grund) VALUES (?, 'kennung', ?, 'null', ?)",
                      [(erste + i, merk(i), f"{ps.ZUSAMMEN}: ZZ") for i in range(n)])
    db.schreibe(con, kette)
    t = time.perf_counter()
    assert ps.verlauf_fehler(con) is None and time.perf_counter() - t < 3
    db.schreibe(con, lambda c: c.execute("INSERT INTO korrektur(papier_id, feld, wert_alt, wert_neu, grund) VALUES (?, 'kennung', ?, 'null', ?)",
                                         (erste + n, json.dumps({**json.loads(merk(n)), "ziel": erste}), f"{ps.ZUSAMMEN}: ZZ")))
    assert "Kreis" in ps.verlauf_fehler(con)


def test_veraenderter_verlauf_einer_trennung_wird_abgelehnt(con, tmp_path):
    start(con, tmp_path)
    ps.zusammenfuehren(con, A, B)
    ps.trennen(con, A)
    x = _export(con)
    t = next(z for z in x["tabellen"]["korrektur"]["zeilen"] if z[spalte(x, "nimmt_zurueck")] == _haupt(x)[0])
    t[spalte(x, "wert_neu")] = None
    ziel = db.oeffnen(tmp_path / "ziel.db")
    with pytest.raises(buchen.Regelverstoss):
        datei_gesamt.einspielen(ziel, bauen(x))
    ziel.close()


@pytest.mark.parametrize("startwert", range(40))
def test_beliebig_veraenderter_verlauf_laesst_trennen_nie_abstuerzen(con, tmp_path, startwert):
    start(con, tmp_path)
    ps.zusammenfuehren(con, A, B)
    if startwert % 2:
        ps.trennen(con, A)
    x, z = _export(con), random.Random(startwert)
    haupt = _haupt(x)
    zeilen = [k for k in x["tabellen"]["korrektur"]["zeilen"] if haupt[0] in (k[0], k[spalte(x, "zu_korrektur")], k[spalte(x, "nimmt_zurueck")])]
    k = z.choice(zeilen)
    if k is haupt and z.random() < 0.8:
        w = json.loads(k[spalte(x, "wert_alt")])
        w[z.choice(list(w))] = z.choice([None, [], {}, "x", -1, 3, [[1, 1]], [["eigen", "2026-13-01", 1, 1]], {"1": 5}])
        k[spalte(x, "wert_alt")] = json.dumps(w)
    else:
        s = z.choice(["wert_alt", "wert_neu", "papier_id", "buchung_id", "feld", "zu_korrektur", "nimmt_zurueck", "grund"])
        k[spalte(x, s)] = z.choice([None, "null", "1", "3", 1, 2, json.dumps({"kennung": C, "typ": "isin"}), "papier_id", "kennung", haupt[0]])
    ziel = db.oeffnen(tmp_path / "ziel.db")
    try:
        datei_gesamt.einspielen(ziel, bauen(x))
    except buchen.Fehler:
        assert datei_gesamt.leer(ziel)
    else:
        for tun in (lambda: ps.trennen(ziel, A), lambda: ps.zusammenfuehren(ziel, A, B), lambda: ps.trennen(ziel, A)):
            try:
                tun()
            except buchen.Fehler:
                pass
    ziel.close()


def test_export_ohne_die_spaeter_ergaenzten_angaben_geht_weiter(con, tmp_path):
    """Verlauf aus einer Fassung, die Buchungen und die Zeilen des anderen Papiers noch nicht aufzählte."""
    start(con, tmp_path)
    vorher = bild(con)
    ps.zusammenfuehren(con, A, B)
    x = _export(con)
    z, i = _haupt(x), spalte(x, "wert_alt")
    w = json.loads(z[i])
    w.pop("buchungen", None), w.pop("zeilen_dort", None)
    z[i] = json.dumps({**w, "zeilen": [r[:2] for r in w["zeilen"]]})
    ziel = db.oeffnen(tmp_path / "ziel.db")
    datei_gesamt.einspielen(ziel, bauen(x))
    ps.trennen(ziel, A)
    assert bild(ziel) == vorher
    ziel.close()


# --- Beliebige Folgen ---

class Modell:
    """Wohin jede Buchung gehört, unabhängig vom Verlauf: `heim` ist ihr eigenes Papier, `in_` nennt je zusammengeführtem Papier das andere."""

    def __init__(self, con):
        self.con, self.heim, self.in_, self.korrekturen, self.gehoert = con, wo(con), {}, [], {}
        self.ertraege = []                                 # (Buchung, Angaben des Belegs), noch nicht storniert
        self.dateien = []                                  # (Stapel, Buchungen) je eingespielter Importdatei

    def neue(self, _=None):
        """Was eben aus Belegen gebucht wurde, auch ein früherer, der bis jetzt wartete: ein Storno gehört, wohin seine Buchung gehört, alles
        andere zur ISIN seines Belegs."""
        aus = []
        for b, o, isin in self.con.execute("""SELECT b.id, b.storno_von, (SELECT json_extract(x.daten, '$.vorgaenge[0].isin') FROM beleg_bezug z JOIN extrakt x
                                              ON x.dokument_id = z.dokument_id WHERE z.buchung_id = b.id) FROM buchung b ORDER BY b.id""").fetchall():
            if b not in self.heim:
                self.heim[b] = self.heim[o] if o else isin
                aus.append(b)
        return aus

    def ziel(self, isin):
        while isin in self.in_:
            isin = self.in_[isin]
        return isin

    def stimmt(self):
        assert wo(self.con) == {b: self.ziel(i) for b, i in self.heim.items()}
        assert {i: self.con.execute("SELECT isin FROM papier WHERE id = ?", (buchen.papier_id(self.con, i),)).fetchone()[0] for i in NAME} == {i: self.ziel(i) for i in NAME}
        for s, o in self.con.execute("SELECT s.papier_id, o.papier_id FROM buchung s JOIN buchung o ON o.id = s.storno_von"):
            assert s == o
        assert dict(self.con.execute("SELECT id, gehoert_zu FROM buchung WHERE gehoert_zu IS NOT NULL").fetchall()) == self.gehoert
        for kennung, isin in self.con.execute("SELECT kennung_roh, p.isin FROM bestand_bank b JOIN papier p ON p.id = b.papier_id"):
            assert isin == self.ziel(kennung)
        offen = dict(self.con.execute("SELECT schluessel, p.isin FROM pruefpunkt q JOIN papier p ON p.id = q.papier_id WHERE q.status = 'offen' AND unterart = 'sprung'").fetchall())
        assert offen == {f"kurs_unplausibel:sprung:{i}": i for i in (A, B, C) if i not in self.in_}


def _schritt(z, con, tmp_path, w: Modell):
    """Ein zufälliger Schritt; (Name, Funktion, was im Modell daraus folgt)."""
    isins = list(NAME)
    was = z.choices(["zusammen", "trennen", "korrigieren", "zurueck", "beleg", "neu_lesen", "ertrag", "storno", "bezug", "import", "import_zurueck"], [10, 10, 6, 6, 2, 2, 3, 4, 2, 4, 5])[0]
    if was == "zusammen":
        a, b = z.sample(isins, 2)
        return was, (a, b), lambda: ps.zusammenfuehren(con, a, b), lambda _: w.in_.__setitem__(a, w.ziel(b))
    if was == "trennen":
        a = z.choice(isins)
        return was, (a,), lambda: ps.trennen(con, a), lambda _: w.in_.pop(a)
    if was == "korrigieren":
        bid, a = z.choice(list(w.heim)), z.choice(isins)

        def danach(ids):
            if ids:
                w.korrekturen.append((ids[0], bid, w.heim[bid]))
                w.heim[bid] = w.ziel(a)
        return was, (bid, a), lambda: buchen.korrigieren(con, bid, {"isin": a}), danach
    if was == "zurueck":
        if not w.korrekturen:
            return None
        k, bid, heim = z.choice(w.korrekturen[-4:])

        def zurueck(ids):                                  # auch eine Rücknahme lässt sich zurücknehmen
            w.korrekturen.append((ids[0], bid, w.heim[bid]))
            w.heim[bid] = heim
        return was, (k, bid), lambda: buchen.ruecknehmen(con, k), zurueck
    if was == "import":
        welche = z.choices(isins, k=z.randint(1, 3))       # an anderen Tagen als „beleg“: Der übernähme sonst eine gleiche Zeile der Datei

        def importiert(r):                                 # ohne Beleg: hängt, wo die Datei es hinbrachte
            w.heim.update({b: w.ziel(i) for b, i in zip(r[1], welche)})
            w.dateien.append(r)
        return was, tuple(welche), lambda: importieren(con, *welche, tag=f"2026-10-{z.randint(10, 28)}"), importiert
    if was == "import_zurueck":
        if not w.dateien:
            return None
        datei = z.choice(w.dateien)

        def geloescht(_):
            w.dateien.remove(datei)
            w.korrekturen = [k for k in w.korrekturen if k[1] not in datei[1]]
            for b in datei[1]:
                del w.heim[b]
        return was, tuple(datei[1]), lambda: stapel.zuruecknehmen(con, datei[0]), geloescht
    if was == "neu_lesen":
        return was, (), lambda: auszug_neu_lesen(con, tmp_path, lambda zeilen: z.sample(zeilen, len(zeilen))), lambda _: None
    if was == "storno":
        if not w.ertraege:
            return None
        bid, isin, werte = w.ertraege.pop(z.randrange(len(w.ertraege)))
        # der Beleg nennt die ISIN seiner Buchung oder die eines Papiers, das gerade dasselbe ist
        a = z.choice([i for i in isins if w.ziel(i) == w.ziel(isin)])
        return was, (bid, a), lambda: ein(con, tmp_path, m.ertrag(isin=a, storno=True, belegdatum="2026-12-01", **werte)), w.neue
    a = z.choice(isins)
    if was == "ertrag":
        werte = {"zahltag": f"2026-10-{z.randint(10, 28)}", "ex_tag": "2026-10-08", "stueck": "1", "brutto": f"{z.randint(100, 9999) / 100:.2f}", "steuern": "0.00"}

        def gebucht(_):
            if len(neu := w.neue()) == 1:
                w.ertraege.append((neu[0], a, werte))
        return was, (a,), lambda: ein(con, tmp_path, m.ertrag(isin=a, **werte)), gebucht
    if was == "bezug":                                    # von Hand: Der Bezug und seine Rechte hängen, wo sie eingetragen wurden, auch an zwei Papieren
        b = z.choice(isins)

        def eintragen():
            hand = {"depot": "eigen", "datum": f"2026-11-{z.randint(10, 28)}"}
            bezug = buchen.anlegen(con, {**hand, "art": "bezug", "isin": a, "stueck": "1", "netto": "10.00", "einstand_quelle": "eigen"})
            return bezug, buchen.anlegen(con, {**hand, "art": "bezugsrecht", "isin": b, "netto": "-1.00", "gehoert_zu": bezug})

        def eingetragen(ids):
            w.heim.update({ids[0]: w.ziel(a), ids[1]: w.ziel(b)})
            w.gehoert[ids[1]] = ids[0]
        return was, (a, b), eintragen, eingetragen

    e = kauf(a, "1", f"2026-11-{z.randint(10, 28)}", wkn={C: "ZZC001", D: "ZZD001"}.get(a, WKN))
    return was, (a,), lambda: ein(con, tmp_path, e), w.neue


@pytest.mark.parametrize("startwert", range(60))
def test_jede_folge_endet_sauber_oder_wird_vorher_abgelehnt(con, tmp_path, startwert):
    start(con, tmp_path)
    z, w, verlauf, gelungen = random.Random(startwert), Modell(con), [], set()
    w.stimmt()
    seit = []                                             # (Papier, Bild vor dem Zusammenführen), solange danach nur Zusammenführen und Trennen von innen geschah
    for _ in range(30):
        s = _schritt(z, con, tmp_path, w)
        if s is None:
            continue
        was, womit, tun, danach = s
        vorher = bild(con)
        verlauf.append((was, *womit))
        try:
            ergebnis = tun()
        except buchen.Fehler as e:
            assert e.status in (404, 409, 422) and e.text, verlauf
            assert bild(con) == vorher, verlauf
            verlauf.append(("abgelehnt", e.grund))
            continue
        danach(ergebnis)
        gelungen.add(was)
        try:
            w.stimmt()
            if was == "zusammen":
                seit.append((womit[0], vorher))
            elif was == "trennen" and seit and seit[-1][0] == womit[0]:
                assert bild(con) == seit.pop()[1]
            else:
                seit.clear()
        except AssertionError as e:
            raise AssertionError(f"{json.dumps(verlauf)}\n{e}") from e
    # der ganze Verlauf geht durch einen Gesamtexport
    ziel = eingespielt(con, tmp_path / "ziel.db")
    # am Ende lässt sich jede Kette von außen her auflösen, auch im eingespielten Stand
    while w.in_:
        a = next(a for a, b in w.in_.items() if b not in w.in_)
        ps.trennen(con, a)
        ps.trennen(ziel, a)
        w.in_.pop(a)
        w.stimmt()
    gleich(con, ziel)
    ziel.close()
    eingespielt(con, tmp_path / "zweites.db").close()
    assert "zusammen" in gelungen
