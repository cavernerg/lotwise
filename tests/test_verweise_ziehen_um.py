"""Ändert sich die Zuordnung einer Nummer, ziehen die Verweise, die der Nutzer auf ihre Buchungen gesetzt hat, auf die neuen Buchungen derselben
Belege um: Danach steht alles so da, als hätte die Zuordnung von Anfang an gegolten. Geht das nicht eindeutig, sagt es die Vorschau. Nur erfundene Daten."""
import json
import sqlite3
from pathlib import Path

import pytest

from lotwise import db
from lotwise.ausgabe import export_gesamt
from lotwise.einlesen import annahme, antworten, datei_gesamt, depots, offen, verweise, zuordnung
from lotwise.kern import ableitung, buchen
from lotwise.kern.buchen import Konflikt
from tests import test_einlesen_muster as m
from tests.test_einlesen_selbst import KRAN, auszug, ein, kauf, zeile
from tests.test_kontozeile_zuordnung import N, aendern, neu, ruhig  # noqa: F401
from tests.test_zuordnung_von_hand import EINS, antworte, offene

ALT = Path(__file__).parent / "schema_stufe_3.sql"
WEGE = {"direkt": (), "frei": (zuordnung.FREI,), "ignoriert": (None,)}


def _depot(con):
    return con.execute("SELECT id FROM depot WHERE bank_nummern LIKE ?", (f"%{EINS}%",)).fetchone()[0]


def _bid(con, art, stueck):
    return con.execute("SELECT id FROM buchung WHERE art = ? AND stueck_e6 = ? AND aktiv = 1 AND storno_von IS NULL", (art, stueck * 10**6)).fetchone()[0]


def storno(con):
    """Zwei Käufe, den zweiten hat der Nutzer von Hand storniert."""
    ein(con, kauf(), kauf(beleg="7400503", stueck="5", datum="2026-02-10"))
    _stornieren(con, _bid(con, "kauf", 5))


def _stornieren(con, bid):
    b = buchen.als_api(con, bid)
    werte = {k: b[k] for k in ("art", "depot", "isin", "stueck", "brutto", "gebuehren", "steuern", "netto") if b[k] is not None and (b["art"] != "steuer" or k in ("art", "depot", "isin", "netto"))}
    buchen.anlegen(con, {**werte, "datum": "2026-02-12", "storno_von": bid, "quelle": "hand"})


def storno_verkauf(con):
    """Alles verkauft, den zweiten Verkauf hat der Nutzer storniert: Ohne das Storno wäre es ein Überverkauf."""
    ein(con, kauf(), m.abrechnung(art="verkauf", isin=KRAN, datum="2026-04-14", stueck="60", kurs="4.60", beleg="7400509"))
    _stornieren(con, _bid(con, "verkauf", 60))
    ein(con, m.abrechnung(art="verkauf", isin=KRAN, datum="2026-04-20", stueck="58", kurs="4.70", beleg="7400512"))


def bezugsrecht(con):
    ein(con, kauf(), m.abrechnung(art="bezug", isin=KRAN, datum="2026-03-10", stueck="8", kurs="3.90", beleg="7400510", gebuehren=()))
    buchen.anlegen(con, {"art": "bezugsrecht", "depot": _depot(con), "isin": KRAN, "datum": "2026-01-20", "netto": "-4.40", "gehoert_zu": _bid(con, "bezug", 8), "quelle": "hand"})


def kontozeile(con):
    """Der Kontoauszug nennt einen anderen Betrag; der Nutzer hat die Zeile dem Kauf zugeordnet."""
    ein(con, kauf(), auszug(m.umsatz("2026-02-03", "-271.40", "kauf", isin=KRAN, stueck="60", belegnummer="7400501")))
    (p,) = offene(con)
    antworten.antworten(con, p["id"], "gehoert_zu", {"buchung_id": _bid(con, "kauf", 60)})


def bestaetigt(con):
    """Dieselbe Zeile mit dem richtigen Betrag: Lotwise hat sie selbst zugeordnet."""
    ein(con, kauf(), auszug(m.umsatz("2026-02-03", "-255.90", "kauf", isin=KRAN, stueck="60", belegnummer="7400501")))
    assert offene(con) == []


FAELLE = {f.__name__: f for f in (storno, storno_verkauf, bezugsrecht, kontozeile, bestaetigt)}


def lage(con):
    """Was gilt, was offen ist, was daraus folgt, und worauf die Verweise zeigen."""
    b = ableitung.ableiten(con, buchen.kein_kurs)
    return {**ruhig(con), "kontrolle": offen.offene_vorgaenge(con),
            "tranchen": sorted((t["depot"], t["stueck"], t["einstand"] or 0) for t in b.tranchen), "hinweise": sorted(h["art"] for h in b.hinweise),
            "verweise": sorted(tuple(r) for r in con.execute("""SELECT b.art, b.datum, b.depot_id, o.art, o.datum, o.depot_id, o.aktiv FROM buchung b
                               JOIN buchung o ON o.id IN (b.storno_von, b.gehoert_zu) WHERE b.aktiv = 1"""))}


def mit_nummer(neu, name, ziel):  # noqa: F811
    con = neu(name, "eigen")
    if ziel == "zwei":
        for d, nummern in (("eigen", []), ("zwei", sorted([EINS, *json.loads(con.execute("SELECT bank_nummern FROM depot WHERE id = 'zwei'").fetchone()[0])]))):
            con.execute("UPDATE depot SET bank_nummern = ? WHERE id = ?", (json.dumps(nummern), d))
        con.commit()
    return con


def umziehen(con, weg, ziel):
    for zwischen in WEGE[weg]:
        assert zuordnung.aendern(con, depots._kennung("depot", EINS), zwischen, vorschau=True)["hindernisse"] == []
        aendern(con, zwischen, EINS, "depot")
        ruhig(con)
    if WEGE[weg] == (zuordnung.FREI,):
        antworte(con, "neues_depot", "depot_zu", {"depot": ziel})
    else:
        vorher = list(con.iterdump())
        assert zuordnung.aendern(con, depots._kennung("depot", EINS), ziel, vorschau=True)["hindernisse"] == [] and list(con.iterdump()) == vorher
        aendern(con, ziel, EINS, "depot")


@pytest.mark.parametrize("ziel", ["eigen", "zwei"])
@pytest.mark.parametrize("weg", WEGE)
@pytest.mark.parametrize("fall", FAELLE)
def test_wie_von_anfang_an(neu, fall, weg, ziel):  # noqa: F811
    a, b = mit_nummer(neu, "a", "eigen"), mit_nummer(neu, "b", ziel)
    FAELLE[fall](a)
    FAELLE[fall](b)
    umziehen(a, weg, ziel)
    assert lage(a) == lage(b)
    assert db.einstellung(a, verweise.MERKER, None) is None


def test_bestand_bleibt_sechzig(neu):  # noqa: F811
    con = mit_nummer(neu, "a", "eigen")
    storno(con)
    umziehen(con, "frei", "eigen")
    assert [t["stueck"] for t in ableitung.ableiten(con, buchen.kein_kurs).tranchen] == [60]


@pytest.mark.parametrize("fall", FAELLE)
def test_dazwischen_ist_nichts_still_verloren(neu, tmp_path, fall):  # noqa: F811
    """Solange die Nummer frei ist, und auch nach einem Export in diesem Augenblick."""
    a, b = mit_nummer(neu, "a", "eigen"), mit_nummer(neu, "b", "zwei")
    FAELLE[fall](a)
    FAELLE[fall](b)
    aendern(a, zuordnung.FREI, EINS, "depot")
    ziel = db.oeffnen(tmp_path / "ziel.sqlite")
    datei_gesamt.einspielen(ziel, b"".join(export_gesamt.strom(a)))
    antworte(ziel, "neues_depot", "depot_zu", {"depot": "zwei"})
    assert lage(ziel) == lage(b)
    ziel.close()


@pytest.mark.parametrize("ziel", ["eigen", "zwei"])
@pytest.mark.parametrize("fall", FAELLE)
def test_vorhandener_bestand_im_alten_format(neu, tmp_path, fall, ziel):  # noqa: F811
    """Eine Datei der Stufe 3, alle Zuordnungen von Hand: öffnen, dann die Nummer freigeben und wieder zuordnen."""
    a, b = mit_nummer(neu, "a", "eigen"), mit_nummer(neu, "b", ziel)
    FAELLE[fall](a)
    FAELLE[fall](b)
    alt = sqlite3.connect(tmp_path / "alt.sqlite", isolation_level=None)
    alt.executescript(ALT.read_text(encoding="utf-8"))
    alt.execute("PRAGMA foreign_keys = OFF")
    regeln = alt.execute("SELECT name, sql FROM sqlite_master WHERE type = 'trigger'").fetchall()
    for name, _ in regeln:
        alt.execute(f"DROP TRIGGER {name}")
    for (t,) in alt.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall():
        spalten = [r[1] for r in alt.execute(f"PRAGMA table_info({t})")]
        assert set(spalten) == {r[1] for r in a.execute(f"PRAGMA table_info({t})")}, t
        alt.execute(f"DELETE FROM {t}")
        alt.executemany(f"INSERT INTO {t}({','.join(spalten)}) VALUES ({','.join('?' * len(spalten))})", [tuple(r) for r in a.execute(f"SELECT {','.join(spalten)} FROM {t}")])
    for _, sql in regeln:
        alt.execute(sql)
    assert alt.execute("PRAGMA user_version").fetchone()[0] == 3
    assert not alt.execute("SELECT 1 FROM pruefpunkt WHERE loesung = 'von selbst' AND schluessel LIKE 'neues_%'").fetchone()
    alt.close()
    con = db.oeffnen(tmp_path / "alt.sqlite")
    assert con.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
    umziehen(con, "frei", ziel)
    assert lage(con) == lage(b)
    con.close()


def test_storno_auf_eine_von_selbst_gebuchte_zeile(neu):  # noqa: F811
    """Mit dem Depot des Kaufs geht die Steuerzeile aus dem anderen Auszug mit, und mit ihr das Storno von Hand."""
    def fall(con):
        ein(con, kauf(), auszug(zeile("steuer", "-5.35")))
        _stornieren(con, con.execute("SELECT id FROM buchung WHERE art = 'steuer'").fetchone()[0])
    a, b = mit_nummer(neu, "a", "eigen"), mit_nummer(neu, "b", "zwei")
    fall(a)
    fall(b)
    umziehen(a, "direkt", "zwei")
    assert lage(a) == lage(b)


def test_antwort_auf_eine_erneute_frage_zieht_den_verweis_mit(neu):  # noqa: F811
    """Der Bezug stand als Kontozeile da und war mit „wie vorgeschlagen“ gebucht. Mit dem neuen Konto fragt Lotwise noch einmal; erst die Antwort
    bucht ihn wieder, und das Bezugsrecht gehört wieder dazu."""
    con = neu("a", "eigen")
    ein(con, kauf(), auszug(zeile("bezug", "-31.20", stueck="8")))
    werte = {"buchung": {"art": "bezug", "isin": KRAN, "datum": "2026-03-17", "stueck": "8", "netto": "31.20"}}
    antworte(con, "konto", "wie_vorschlag", werte)
    buchen.anlegen(con, {"art": "bezugsrecht", "depot": "eigen", "isin": KRAN, "datum": "2026-01-20", "netto": "-4.40", "gehoert_zu": _bid(con, "bezug", 8), "quelle": "hand"})
    vorher = lage(con)
    aendern(con, zuordnung.FREI, N, "konto")
    assert "gehoert_zu_fehlt" in lage(con)["hinweise"]
    antworte(con, "neues_konto", "depot_zu", {"depot": "eigen"})
    antworte(con, "konto", "wie_vorschlag", werte)
    assert lage(con) == vorher


@pytest.mark.parametrize("quelle", ["zeile", "hand"])
def test_von_selbst_verbundenes_bezugsrecht_sucht_neu(neu, quelle):  # noqa: F811
    """Die Verbindung hat Lotwise hergestellt, weil Bezug und Bezugsrecht im selben Depot liegen: Sie gilt nur, solange das so ist, und sie hält
    keine weitere Änderung auf."""
    def fall(con):
        ein(con, kauf(), m.abrechnung(art="bezug", isin=KRAN, datum="2026-03-10", stueck="8", kurs="3.90", beleg="7400510", gebuehren=()))
        if quelle == "zeile":
            ein(con, auszug(zeile("bezugsrecht", "-4.40", tag="2026-03-03")))
            antworte(con, "konto", "andere_art", {"buchung": {"art": "bezugsrecht", "depot": "eigen", "isin": KRAN, "datum": "2026-03-03", "netto": "-4.40"}})
        else:
            buchen.anlegen(con, {"art": "bezugsrecht", "depot": "eigen", "isin": KRAN, "datum": "2026-03-03", "netto": "-4.40", "quelle": "hand"})
    a, b = mit_nummer(neu, "a", "eigen"), mit_nummer(neu, "b", "zwei")
    fall(a)
    fall(b)
    vorher = lage(a)
    assert vorher["verweise"] != [] and lage(b)["verweise"] == []
    if quelle == "zeile":
        assert zuordnung.aendern(a, depots._kennung("konto", N), "zwei", vorschau=True)["hindernisse"] == []
    umziehen(a, "direkt", "zwei")
    assert lage(a) == lage(b)
    umziehen(a, "direkt", "eigen")
    assert lage(a) == vorher
    if quelle == "zeile":
        assert zuordnung.aendern(a, depots._kennung("konto", N), "zwei", vorschau=True)["hindernisse"] == []


def test_was_der_nutzer_dazwischen_zuruecknimmt_bleibt_zurueck(neu):  # noqa: F811
    con = mit_nummer(neu, "a", "eigen")
    storno(con)
    aendern(con, zuordnung.FREI, EINS, "depot")
    buchen.ausser_kraft(con, con.execute("SELECT id FROM buchung WHERE storno_von IS NOT NULL").fetchone()[0], "war doch richtig")
    antworte(con, "neues_depot", "depot_zu", {"depot": "eigen"})
    assert [t["stueck"] for t in ableitung.ableiten(con, buchen.kein_kurs).tranchen] == [60, 5]


def test_nicht_eindeutig_steht_in_der_vorschau_und_wird_abgelehnt(neu, monkeypatch):  # noqa: F811
    """Dieselbe Buchung hängt an zwei Vorgängen der Belege: Welche der neuen gemeint ist, weiß niemand."""
    con = mit_nummer(neu, "a", "eigen")
    storno(con)
    bid = _bid(con, "kauf", 5)
    dok = con.execute("SELECT dokument_id FROM beleg_bezug WHERE buchung_id = ?", (bid,)).fetchone()[0]
    con.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, position, rolle) VALUES (?, ?, 2, 'haupt')", (bid, dok))
    con.commit()
    s = con.execute("SELECT id FROM buchung WHERE storno_von = ?", (bid,)).fetchone()[0]
    r = zuordnung.aendern(con, depots._kennung("depot", EINS), "zwei", vorschau=True, trotzdem=True)
    assert r["hindernisse"] == [{"buchung_id": s, "grund": "verweis"}]
    vorher = list(con.iterdump())
    with pytest.raises(Konflikt) as f:
        zuordnung.aendern(con, depots._kennung("depot", EINS), "zwei", trotzdem=True)
    assert f.value.grund == "zuordnung_hat_folgen" and f.value.daten["trotzdem_moeglich"] is False and "zurück" in f.value.text
    assert list(con.iterdump()) == vorher


def test_in_einer_anderen_aufgegangene_buchung_lebt_wieder_auf(neu):  # noqa: F811
    """Verknüpft ist der Beleg mit einer Buchung von Hand, eine zweite ging darin auf: Die Vorschau nennt es; mit „trotzdem“ gelten beide wieder."""
    from lotwise.kern import verknuepfen
    con = mit_nummer(neu, "a", "eigen")
    eine, andere = (buchen.anlegen(con, {"art": "kauf", "depot": "eigen", "isin": KRAN, "datum": "2026-01-15", "stueck": s, "netto": n, "quelle": "hand"}) for s, n in ((40, 164), (20, 82)))
    ein(con, kauf())
    con.execute("DELETE FROM pruefpunkt")
    if con.execute("DELETE FROM beleg_bezug").rowcount:
        buchen.ausser_kraft(con, _bid(con, "kauf", 60), "gehört zu denen von Hand")
    verknuepfen.verknuepfen(con, eine, 1, {"art": "kauf", "isin": KRAN, "datum": "2026-02-03", "stueck": "60", "netto": "255.90", "gebuehren": "9.90"}, weitere_hand=[andere])
    con.commit()
    assert con.execute("SELECT aktiv, ersetzt_durch FROM buchung WHERE id = ?", (andere,)).fetchone()[:] == (0, eine)
    assert [h["grund"] for h in zuordnung.aendern(con, depots._kennung("depot", EINS), zuordnung.FREI, vorschau=True)["hindernisse"]] == ["handeingabe"]
    with pytest.raises(Konflikt):
        aendern(con, zuordnung.FREI, EINS, "depot")
    zuordnung.aendern(con, depots._kennung("depot", EINS), zuordnung.FREI, trotzdem=True)
    assert [tuple(r) for r in con.execute("SELECT aktiv, ersetzt_durch, stueck_e6 FROM buchung WHERE quelle = 'hand' ORDER BY id")] == [(1, None, 40_000_000), (1, None, 20_000_000)]


def test_geloeschter_beleg_hinterlaesst_nichts(neu, tmp_path):  # noqa: F811
    con = mit_nummer(neu, "a", "eigen")
    storno(con)
    aendern(con, zuordnung.FREI, EINS, "depot")
    (k,) = db.einstellung(con, verweise.MERKER, None)
    annahme.loeschen(con, int(k.split(":")[0]), tmp_path)
    assert db.einstellung(con, verweise.MERKER, None) is None
