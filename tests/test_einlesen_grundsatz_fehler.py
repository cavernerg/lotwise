"""Grundsatz: 13 eingebaute Fehler, jeder muss in offene_vorgaenge anschlagen (und damit in der Nachbewertung
zur Frage werden). Erst wird ein richtiger Zustand gebaut und geprüft, dann genau ein Fehler direkt in der Datenbank gesetzt."""
import datetime as dt

import pytest

from lotwise import db
from lotwise.einlesen import annahme, antworten, depots, konto, offen
from lotwise.kern import buchen
from tests import test_einlesen_muster as m

NORD, KRAN = m.ISIN["nord"], m.ISIN["kran"]


@pytest.fixture
def welt(tmp_path):
    con = m.leer(tmp_path / "x.sqlite")
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    o = tmp_path / "b"

    def ein(*ex):
        return annahme.einreichen(con, [(f"{i}.pdf", m.datei(e) if isinstance(e, dict) else e) for i, e in enumerate(ex)], o,
                                  lesen=m.lesen)["dateien"]
    buchen.anlegen(con, {"art": "kauf", "isin": NORD, "datum": "2026-01-02", "stueck": 100, "netto": 1000, "quelle": "import"})
    w = {"con": con, "ein": ein}
    w["abr"] = ein(m.abrechnung())[0]["dokument_id"]
    w["einzel"] = ein(m.abrechnung(art="verkauf", beleg="601", stueck="10", kurs="30.00", datum="2026-03-20"))[0]["dokument_id"]
    w["zus"] = ein(m.abrechnung(art="verkauf", stueck="30", kurs="30.00", datum="2026-03-20", zusammenfassung=True, ordernummer="9",
                                teile=[("601", "10", "300.00"), ("602", "20", "600.00")]))[0]["dokument_id"]
    w["konto"] = ein(m.kontoauszug([m.umsatz("2026-03-10", "-45.00", "depotentgelt"),
                                    m.umsatz("2026-03-13", "-1029.90", "kauf", belegnummer="1000001"),
                                    m.umsatz("2026-03-20", "50.00", "kapitaltransaktion", isin=NORD,
                                             vorschlag={"art": "kapitalrueckzahlung", "betrag": "50.00"})]))[0]["dokument_id"]
    w["konto2"] = ein(m.kontoauszug([m.umsatz("2026-04-10", "-12.00", "depotentgelt")], von="2026-04-01", bis="2026-04-30",
                                    nummer="4"))[0]["dokument_id"]
    w["bestand"] = ein(m.bestandsbericht([m.position(NORD, "30"), m.position(KRAN, "5")]))[0]["dokument_id"]
    w["offen"] = ein(m.abrechnung(beleg="77", urteil="pruefen", gruende=["unbekannte Zeile: X"]))[0]["dokument_id"]
    w["andere"] = ein(m.abrechnung(beleg="78", datum="2026-03-25", stueck="7"))[0]["dokument_id"]
    w["sql"] = lambda q, *a: con.execute(q, a)
    assert offen.offene_vorgaenge(con) == []
    yield w
    con.close()


def bezug_von(w, dok):
    return w["sql"]("SELECT buchung_id FROM beleg_bezug WHERE dokument_id = ? AND rolle = 'haupt'", dok).fetchone()[0]


FEHLER = {
    "bezug_weg": lambda w: w["sql"]("DELETE FROM beleg_bezug WHERE dokument_id = ?", w["abr"]),
    "pruefung_ohne_frage": lambda w: w["sql"]("UPDATE pruefpunkt SET status = 'erledigt', loesung = 'von selbst' WHERE dokument_id = ?", w["offen"]),
    "kontoposition_ohne_bezug": lambda w: w["sql"]("DELETE FROM beleg_bezug WHERE dokument_id = ? AND position = 1", w["konto"]),
    "bestandszeile_weg": lambda w: w["sql"]("DELETE FROM bestand_bank WHERE dokument_id = ? AND zeile = 2", w["bestand"]),
    "ignoriert_ohne_grund": lambda w: w["sql"]("UPDATE dokument SET zustand = 'ignoriert', grund = NULL WHERE id = ?", w["offen"]),
    "teil_der_zusammenfassung_fehlt": lambda w: w["sql"](
        "DELETE FROM beleg_bezug WHERE dokument_id = ? AND rolle = 'bestaetigung'", w["zus"]),
    "faelschlich_fassung": lambda w: (w["sql"]("DELETE FROM pruefpunkt WHERE dokument_id = ?", w["offen"]),
                                      w["sql"]("DELETE FROM beleg_schluessel WHERE dokument_id = ?", w["offen"]),
                                      w["sql"]("UPDATE dokument SET fassung_von = ? WHERE id = ?", w["abr"], w["offen"])),
    "faelschlich_ignoriert": lambda w: (w["sql"]("DELETE FROM pruefpunkt WHERE dokument_id = ?", w["offen"]),
                                        w["sql"]("UPDATE dokument SET zustand = 'ignoriert', grund = 'Depot ignoriert' WHERE id = ?", w["offen"])),
    "beantwortet_ohne_wirkung": lambda w: w["sql"](
        "UPDATE pruefpunkt SET status = 'erledigt', loesung = 'wie_vorschlag' WHERE art = 'kapitalmassnahme' AND dokument_id = ?", w["konto"]),
    "schluessel_bei_fremdem_auszug": lambda w: (
        w["sql"]("DELETE FROM beleg_bezug WHERE dokument_id = ? AND position = 1", w["konto"]),
        w["sql"]("UPDATE beleg_schluessel SET dokument_id = ? WHERE dokument_id = ? AND schluessel LIKE 'umsatz:%' AND schluessel LIKE '%#0' "
                 "AND schluessel LIKE '%2026-03-10%'", w["konto2"], w["konto"])),
    "inaktive_buchung": lambda w: w["sql"]("UPDATE buchung SET aktiv = 0 WHERE id = ?", bezug_von(w, w["andere"])),
    "bestandszeile_weg_bei_offener_frage": lambda w: (
        w["sql"]("""INSERT INTO pruefpunkt(art, schluessel, dokument_id, text) VALUES ('bestand_abweichung', 'bestand_abweichung:eigen:x:1', ?,
                    'Bestand weicht ab')""", w["bestand"]),
        w["sql"]("DELETE FROM bestand_bank WHERE dokument_id = ? AND zeile = 1", w["bestand"])),
    "dokument_ohne_extrakt": lambda w: w["sql"]("DELETE FROM extrakt WHERE dokument_id = ?", w["offen"]),
}


def hand(w):
    return w["sql"]("SELECT id FROM buchung WHERE quelle='import' AND id NOT IN (SELECT buchung_id FROM beleg_bezug)").fetchone()[0]

FEHLER_WERTE = {   # Werte, Teile, fremde Fragen, Depot, Fassung, Storno, Positionen
    # Bezug zeigt auf eine andere wirksame Buchung (anderer Vorgang, 7 statt 40 Stück)
    "bezug_auf_fremde_buchung": lambda w: w["sql"]("UPDATE beleg_bezug SET buchung_id = ? WHERE dokument_id = ? AND rolle='haupt'", bezug_von(w, w["andere"]), w["abr"]),
    # Zusammenfassung: alle Bezüge weg, nur ein 'teil'-Bezug auf eine fremde Buchung
    "teil_bezug_deckt_zusammenfassung": lambda w: (w["sql"]("DELETE FROM beleg_bezug WHERE dokument_id = ?", w["zus"]),
        w["sql"]("INSERT INTO beleg_bezug(buchung_id, dokument_id, rolle) VALUES (?,?, 'teil')", hand(w), w["zus"])),
    # beantwortete Rechenprobe 'ignorieren' deckt den Beleg, Buchung fehlt
    "rechenprobe_ignoriert_ohne_buchung": lambda w: (w["sql"]("DELETE FROM beleg_bezug WHERE dokument_id = ?", w["abr"]),
        w["sql"]("INSERT INTO pruefpunkt(art, schluessel, dokument_id, text, status, loesung) VALUES ('rechenprobe', ?, ?, 'x', 'erledigt', 'ignorieren')", f"rechenprobe:x:dok:{w['abr']}", w["abr"])),
    # offene Frage einer fremden Art (Kurs) mit dok:-Schlüssel deckt den Beleg
    "fremde_offene_frage_mit_dok_schluessel": lambda w: (w["sql"]("DELETE FROM beleg_bezug WHERE dokument_id = ?", w["abr"]),
        w["sql"]("INSERT INTO pruefpunkt(art, schluessel, dokument_id, text) VALUES ('kurs_unplausibel', ?, ?, 'x')", f"kurs_unplausibel:dok:{w['abr']}", w["abr"])),
    # Stück der gebuchten Buchung weicht vom Beleg ab
    "stueck_falsch": lambda w: w["sql"]("UPDATE buchung SET stueck_e6 = 4000000 WHERE id = ?", bezug_von(w, w["abr"])),
    # Bestätigung des Kauf-Umsatzes zeigt auf eine andere Buchung
    "konto_bestaetigung_falsche_buchung": lambda w: w["sql"]("UPDATE beleg_bezug SET buchung_id = ? WHERE dokument_id = ? AND position = 2", bezug_von(w, w["andere"]), w["konto"]),
    # Bestandszeile mit falscher Stückzahl
    "bestandszeile_falsch": lambda w: w["sql"]("UPDATE bestand_bank SET stueck_e6 = 1 WHERE dokument_id = ? AND zeile = 1", w["bestand"]),
    # Buchung in ein anderes Depot verschoben
    "buchung_anderes_depot": lambda w: (w["sql"]("INSERT OR IGNORE INTO depot(id, name) VALUES ('zweit','Zweit')"),
        w["sql"]("UPDATE buchung SET depot_id = 'zweit' WHERE id = ?", bezug_von(w, w["abr"]))),
    # Antwort 'fassung' ohne passende Werte: Beleg 'andere' (7 St) als Fassung von 'abr' (40 St), Buchung weg
    "fassung_beantwortet_falsch": lambda w: (w["sql"]("DELETE FROM beleg_bezug WHERE dokument_id = ?", w["andere"]),
        w["sql"]("INSERT INTO pruefpunkt(art, schluessel, dokument_id, text, status, loesung) VALUES ('doppelt_verdacht', ?, ?, 'x', 'erledigt', 'fassung')", f"doppelt_verdacht:dok:{w['andere']}:0", w["andere"]),
        w["sql"]("UPDATE dokument SET fassung_von = ?, zustand='gebucht' WHERE id = ?", w["abr"], w["andere"])),
    # Belegbuchung durch eine Storno-Buchung ohne Beleg aufgehoben
    "storno_ohne_beleg": lambda w: w["sql"]("""INSERT INTO buchung(art, depot_id, papier_id, datum, stueck_e6, netto_ct, quelle, storno_von, aktiv)
        SELECT art, depot_id, papier_id, datum, stueck_e6, -netto_ct, 'hand', id, 1 FROM buchung WHERE id = ?""", bezug_von(w, w["andere"])),
    # Kontoauszug: ein Umsatz-Bezug zeigt auf eine Position, die es nicht gibt, der echte fehlt
    "konto_position_verschoben": lambda w: w["sql"]("UPDATE beleg_bezug SET position = 9 WHERE dokument_id = ? AND position = 1", w["konto"]),
    # Dokument 'gebucht' ohne Bezug, aber mit erledigter Frage 'kommt_nicht' (beleg_fehlt) aus dem Abgleich ohne dok-Position
    "kommt_nicht_deckt_abrechnung": lambda w: (w["sql"]("DELETE FROM beleg_bezug WHERE dokument_id = ?", w["abr"]),
        w["sql"]("INSERT INTO pruefpunkt(art, schluessel, dokument_id, text, status, loesung) VALUES ('beleg_fehlt', ?, ?, 'x', 'erledigt', 'kommt_nicht')", f"beleg_fehlt:x:dok:{w['abr']}", w["abr"])),
}

def test_dreizehn_fehler():
    assert len(FEHLER) == 13


@pytest.mark.parametrize("name", sorted(FEHLER))
def test_jeder_eingebaute_fehler_schlaegt_an(welt, name):
    con = welt["con"]
    con.execute("PRAGMA foreign_keys=OFF")
    FEHLER[name](welt)
    con.execute("PRAGMA foreign_keys=ON")
    assert offen.offene_vorgaenge(con), name


def test_luecke_wird_frage(welt):
    con = welt["con"]
    FEHLER["beantwortet_ohne_wirkung"](welt)
    db.schreibe(con, lambda c: offen.nachbewerten(c, alle=True))    # Vollprüfung (sonst jeder 50. Schreibvorgang)
    assert con.execute("SELECT count(*) FROM pruefpunkt WHERE unterart = 'luecke' AND status = 'offen'").fetchone()[0] == 1


@pytest.mark.parametrize("name", sorted(FEHLER_WERTE))
def test_jeder_falsche_wert_und_verweis_schlaegt_an(welt, name):
    con = welt["con"]
    con.execute("PRAGMA foreign_keys=OFF")
    con.execute("PRAGMA ignore_check_constraints=ON")
    FEHLER_WERTE[name](welt)
    con.execute("PRAGMA ignore_check_constraints=OFF")
    con.execute("PRAGMA foreign_keys=ON")
    assert offen.offene_vorgaenge(con), name
