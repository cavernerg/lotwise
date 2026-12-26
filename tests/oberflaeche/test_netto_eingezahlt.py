"""Übersicht mit Kontoauszügen: „Investiertes Kapital“ kommt aus den Auszügen, wenn der Zeitraum lückenlos ist, sonst bleibt die Schätzung
und es steht da, was fehlt. Handrechnung an einem kleinen erfundenen Depot (5 Stück für 500 €, zuletzt 130 € je Stück)."""
import re

import pytest
from playwright.sync_api import expect

import muster_server as ms
from lotwise import db
from lotwise.einlesen import depots
from tests.muster.depot import papier, roh
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_uebersicht_kennzahlen import betrag, euro, notiz, posten, satz, zahlen
from tests.oberflaeche.test_verbergen import _pruefen
from tests.test_kontofluss import A, _auszug, _hoch

ZAHLUNGEN = {
    1: ("2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-05", "1000.00", "einzahlung"), ("2026-01-10", "-500.00", "wertpapier"),
                                                   ("2026-01-20", "-200.00", "auszahlung"), ("2026-01-30", "20.00", "zins")]),
    2: ("2026-02-01", "2026-02-28", "2", "320.00", [("2026-02-10", "-5.00", "gebuehr")]),
    3: ("2026-03-01", "2026-03-31", "3", "315.00", [("2026-03-03", "50.00", "einzahlung")])}


@pytest.fixture
def neu(browser, tmp_path):
    """neu(monate, sql=None, breite=1440) → Seite mit den Auszügen dieser Monate."""
    env = ms.umgebung(tmp_path, muster=False, entwicklung=True)
    offen, server = [], []

    def oeffnen(monate, sql=None, breite=1440, bezahlt=True):
        con = db.oeffnen(ms.datenbank(env))
        pid = papier(con, "ZZ0000000011", "Beispiel AG")
        con.executemany("INSERT INTO kurs(papier_id, datum, kurs, waehrung, quelle, status) VALUES (?,?,?,'EUR','hand','ok')",
                        [(pid, "2026-01-09", 100.0), (pid, "2026-02-02", 120.0), (pid, "2026-03-31", 130.0)])
        kauf = roh(con, "kauf", "2026-01-10", papier_id=pid, stueck_e6=5_000_000, brutto_ct=50_000, netto_ct=50_000, herkunft="kauf")
        con.commit()
        depots.konto_zuordnen(con, A, "eigen")
        _hoch(con, tmp_path, *[_auszug(A, *ZAHLUNGEN[m]) for m in monate])
        if bezahlt:
            con.execute("""INSERT INTO beleg_bezug(buchung_id, dokument_id, rolle, position) SELECT ?, f.dokument_id, 'bestaetigung', f.position
                           FROM kontobewegung_fundstelle f JOIN kontobewegung b ON b.id = f.bewegung_id WHERE b.buchungstag = '2026-01-10'""", (kauf,))
            con.commit()
        if sql:
            db.schreibe(con, lambda c: c.execute(sql))
        con.close()
        server.append(ms.laufender_server(env))
        offen.append(Seite(browser, server[-1].__enter__(), breite))
        return offen[-1]
    yield oeffnen
    for s in offen:
        s.schliessen()
    for x in server:
        x.__exit__(None, None, None)


def test_laut_kontoauszuegen(neu):
    s = neu((1, 2, 3))
    for zr in ("seit", "lj"):
        p = s.oeffne(f"#/uebersicht?zr={zr}")
        k, z = posten(p, "Investiertes Kapital"), zahlen(p)
        assert z["netto"] == 850                                # 1000 − 200 + 50
        expect(k).to_contain_text("eingezahlt minus entnommen, laut Kontoauszügen")
        expect(k.locator(".erkl-text")).to_contain_text(re.compile(r"auf deine Bankkonten eingezahlt.*Zum Vergleich: Geschätzt aus den Buchungen wären es 500 €"))
        assert z["wert"] == 1015                                                      # 650 Papiere + 365 Guthaben, wie die Rechnung darunter
        expect(p.locator(".ub-titel")).to_contain_text("Depot und Bankkonten")
        expect(p.locator(".ub-davon")).to_have_text(re.compile(r"^davon 365,00\s€ auf den Bankkonten$"))
        expect(satz(p)).to_contain_text("Heute sind es 1.015 €, davon 365 € Guthaben auf den Bankkonten.")
        assert z["gewinn"] == 165              # 650 + 365 − 850
        assert z["teile"] == [150, 15] and betrag(posten(p, "Zinsen und Entgelte der Bankkonten")) == 15       # 20 Zinsen − 5 Gebühr; Posten mit 0 stehen nicht da
        expect(p.locator("#kontoHinweis")).to_have_count(0)
    p.locator("#cVerlauf").focus()
    p.keyboard.press("End")
    expect(p.locator("body")).to_contain_text("Depotwert und Guthaben")
    s.foto("netto-laut-auszug")
    s.sauber()


def test_luecke_bleibt_bei_der_schaetzung(neu):
    s = neu((1, 3))
    p = s.oeffne("#/uebersicht")
    k, z = posten(p, "Investiertes Kapital"), zahlen(p)
    assert (z["wert"], z["netto"], z["gewinn"]) == (650, 500, 150)
    expect(k).to_contain_text("eingezahlt minus entnommen, geschätzt")
    fehlt = "Kontoauszug für Bankkonto …03 EUR vom 01.02.2026 bis 28.02.2026"
    expect(k.locator(".erkl-text")).to_contain_text(fehlt)
    expect(p.locator("#kontoHinweis")).to_contain_text(fehlt)
    expect(p.locator("#seite")).not_to_contain_text("auf den Bankkonten")
    expect(p.locator("#rechnung tr")).to_have_count(3)                                   # Kapital, Kursgewinn und die Summe
    p.locator("#kontoHinweis a").click()
    expect(p.locator("#seite h1")).to_have_text("Bankkonto")
    s.sauber()


def test_mehrere_buchungen_ohne_zahlung_stehen_in_einer_angabe(neu):
    s = neu((1, 2, 3), bezahlt=False, sql="""INSERT INTO buchung(depot_id, papier_id, art, datum, brutto_ct, netto_ct, quelle)
        SELECT 'eigen', papier_id, 'dividende', column1, 100, 100, 'import' FROM buchung, (VALUES ('2026-02-05'), ('2026-02-05'), ('2026-03-05'))""")
    p = s.oeffne("#/uebersicht")
    expect(p.locator("#kontoHinweis")).to_contain_text(
        "Für die genaue Zahl aus den Kontoauszügen fehlt: die Zahlung zu 4 Buchungen auf einem Kontoauszug, die älteste Buchung ist vom 10.01.2026.")
    s.foto("netto-viele-luecken")
    s.sauber()


def test_kauf_ohne_zahlung_bleibt_bei_der_schaetzung(neu):
    s = neu((1, 2, 3), bezahlt=False)
    p = s.oeffne("#/uebersicht")
    assert zahlen(p)["netto"] == 500
    expect(p.locator("#kontoHinweis")).to_contain_text("die Zahlung zu einer Buchung vom 10.01.2026, sie steht auf keinem Kontoauszug")
    s.sauber()


def test_vorlaeufig_mit_link_auf_die_vorschlaege(neu):
    s = neu((1, 2, 3), "UPDATE kontobewegung SET art_quelle = 'vorschlag' WHERE buchungstag IN ('2026-01-05','2026-03-03')")
    p = s.oeffne("#/uebersicht")
    expect(posten(p, "Investiertes Kapital")).to_contain_text("eingezahlt minus entnommen, vorläufig")
    expect(p.locator("#kontoHinweis")).to_contain_text("2 Zahlungen sind noch nicht bestätigt")
    p.locator("#kontoHinweis a").click()
    expect(p.locator("#umsInhalt [data-id]")).to_have_count(2)
    s.sauber()


def test_auswahl_von_kaeufen_bleibt_geschaetzt(neu):
    s = neu((1, 2, 3))
    p = s.oeffne("#/uebersicht?q=gibtesnicht")
    expect(p.locator("#seite")).not_to_contain_text("laut Kontoauszügen")
    s.sauber()


@pytest.mark.parametrize("monate", [(1, 2, 3), (1, 3)])
def test_verbergen_und_handy(neu, monate):
    s = neu(monate, breite=390)
    p = s.oeffne("#/uebersicht")
    s.foto("netto-" + str(len(monate)))
    p.keyboard.press("v")
    expect(p.locator("body")).to_have_class(re.compile(r"\bverborgen\b"))
    _pruefen(p, "Übersicht")
    s.sauber()
