"""Bankpraxis und Steuer in der Oberfläche: Übertrag zwischen eigenen Depots, Steuern ohne Papier, Erträge-Seite, Sachwerte.
Kleine erfundene Depots, alle Zahlen von Hand gerechnet."""
import re

import pytest
from playwright.sync_api import expect

import muster_server as ms
from lotwise import db
from tests.muster.depot import papier, roh
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_uebersicht_kennzahlen import betrag, euro, posten, zahlen

ISIN = "ZZ0000000011"


@pytest.fixture
def neu(browser, tmp_path):
    """neu(bauen, kurse) → Seite. bauen(con, pid) legt die Buchungen an."""
    env = ms.umgebung(tmp_path, muster=False, entwicklung=True)
    offen, server = [], []

    def oeffnen(bauen, kurse, breite=1440):
        con = db.oeffnen(ms.datenbank(env))
        pid = papier(con, ISIN, "Nord AG")
        con.executemany("INSERT INTO kurs(papier_id, datum, kurs, waehrung, quelle, status) VALUES (?,?,?,'EUR','hand','ok')", [(pid, t, k) for t, k in kurse])
        bauen(con, pid)
        con.commit()
        con.close()
        server.append(ms.laufender_server(env))
        offen.append(Seite(browser, server[-1].__enter__(), breite))
        return offen[-1]
    yield oeffnen
    for s in offen:
        s.schliessen()
    for x in server:
        x.__exit__(None, None, None)


def _uebertrag(con, pid):
    con.execute("INSERT INTO depot(id, name) VALUES ('zweit', 'Zweitdepot')")
    roh(con, "kauf", "2024-01-10", papier_id=pid, stueck_e6=10**8, brutto_ct=500000, netto_ct=500000)
    roh(con, "auslieferung", "2026-01-12", papier_id=pid, stueck_e6=10**8, brutto_ct=800000, netto_ct=800000)
    roh(con, "einlieferung", "2026-01-13", papier_id=pid, depot="zweit", stueck_e6=10**8, netto_ct=800000, einstand_quelle="marktwert")


def test_steuererstattung_ohne_papier(neu):
    """Kauf 10.000 €, Verkauf 11.000 €, 263,75 € Steuer, später erstattet, 12 € Depotentgelt: 988 € Gewinn."""
    def bauen(con, pid):
        roh(con, "kauf", "2024-01-10", papier_id=pid, stueck_e6=10**8, brutto_ct=1000000, netto_ct=1000000)
        roh(con, "verkauf", "2026-01-12", papier_id=pid, stueck_e6=10**8, brutto_ct=1100000, netto_ct=1073625, steuern_ct=26375)
        roh(con, "steuer", "2026-02-02", papier_id=None, unterart="steuererstattung_wertpapier", brutto_ct=0, netto_ct=26375, steuern_ct=-26375)
        roh(con, "gebuehr", "2026-02-03", papier_id=None, unterart="depotentgelt", brutto_ct=0, netto_ct=-1200, gebuehren_ct=1200)
    s = neu(bauen, [("2024-01-09", 100), ("2026-03-31", 110)])
    p = s.oeffne("#/uebersicht")
    z = zahlen(p)
    assert (z["gewinn"], z["summe"], z["netto"]) == (988, 988, -988)
    assert betrag(posten(p, "Steuern und Entgelte ohne Papier")) == 251.75
    s.foto("ohne-papier-gewinn")
    s.sauber()


def _posten(con, pid):
    """Nord für 10.000 €; Dividende 100 € (20 Steuer, 10 Spesen), Vorabpauschale 30 € Steuer, Rückzahlung 200 €; Abspaltung Süd 2.000 €."""
    sued = papier(con, "ZZ0000000022", "Süd AG")
    con.executemany("INSERT INTO kurs(papier_id, datum, kurs, waehrung, quelle, status) VALUES (?,?,20,'EUR','hand','ok')", [(sued, "2026-02-02"), (sued, "2026-03-31")])
    roh(con, "kauf", "2026-01-12", papier_id=pid, stueck_e6=10**8, brutto_ct=1000000, netto_ct=1000000)
    roh(con, "vorabpauschale", "2026-01-20", papier_id=pid, brutto_ct=0, netto_ct=-3000, steuern_ct=3000)
    roh(con, "dividende", "2026-03-02", papier_id=pid, brutto_ct=10000, netto_ct=7000, steuern_ct=2000, gebuehren_ct=1000, ex_tag="2026-02-27")
    roh(con, "kapitalrueckzahlung", "2026-03-03", papier_id=pid, brutto_ct=20000, netto_ct=20000)
    roh(con, "abspaltung", "2026-02-02", papier_id=sued, gegen_papier_id=pid, stueck_e6=10**8, netto_ct=200000)


@pytest.mark.parametrize("breite", [1440, 390])
def test_ertraege_seite_und_uebersicht_grenzen_gleich_ab(neu, breite):
    s = neu(_posten, [("2026-01-09", 100), ("2026-02-02", 80), ("2026-03-31", 80)], breite)
    p = s.oeffne("#/ertraege")
    def rechnung(id_):
        return {z.locator("th").inner_text().strip().split("\n")[0]: euro(z.locator("td.n .betrag, td.n .r").first.inner_text()) for z in p.locator(f"{id_} tr").all()}
    assert rechnung("#ertrRechnung") == {"Vor Steuern": 300, "Steuern": -20, "Spesen": -10, "Ausgezahlt": 270}         # geht auf: 300 − 20 − 10 = 270
    assert rechnung("#ertrSach") == {"Sachausschüttungen": 2000}                                                         # kein Geld: unter der Summe
    expect(p.locator("#ertrRechnung")).to_contain_text("2 Zahlungen, davon 200,00 € Kapitalrückzahlung")
    expect(p.locator("#ertrRechnung")).to_contain_text("dazu 30,00 € ohne Auszahlung")
    expect(p.locator("#ertrRechnung .r")).to_have_class(re.compile("offen"))                                              # Buchungen ohne Beleg
    expect(p.locator("#ertrRechnung tr.su")).to_contain_text("fehlt der Beleg")
    if breite == 390:
        s.aufklappen("#h-ertr-jahr .k-knopf")
    expect(p.locator("#cErtrag2 .f-muster")).to_have_count(1)                                                             # was abging, ist schraffiert, nicht farbig
    expect(p.locator("#ertrZuletzt tr", has_text="Kapitalrückzahlung")).to_contain_text("Beleg fehlt")
    expect(p.locator("#seite")).to_contain_text("kein Geldzufluss")
    s.foto("ertraege-posten")
    p = s.oeffne("#/uebersicht")
    zeilen = [betrag(posten(p, k)) for k in ("Kursgewinn", "Dividenden und Zinsen", "Abspaltungen und Sachausschüttungen", "Kapitalrückzahlungen", "Gebühren und Steuern")]
    assert zeilen == [-2000, 70, 2000, 200, -30]
    expect(posten(p, "Abspaltungen und Sachausschüttungen")).to_contain_text(re.compile("Sachwert aus Abspaltung\\..*kein Geldzufluss"))
    z = zahlen(p)
    assert (z["gewinn"], z["summe"]) == (240, 240)
    s.foto("uebersicht-posten")
    s.sauber()


def test_ezb_kurs_ist_gekennzeichnet(neu):
    def bauen(con, pid):
        fw = dict(papier_id=pid, waehrung_fw="USD", devisenkurs=1.25)
        roh(con, "kauf", "2026-01-12", stueck_e6=10**8, brutto_ct=800000, netto_ct=800000, betrag_fw_netto=1000000, fx_quelle="ezb", **fw)
        roh(con, "dividende", "2026-03-02", brutto_ct=8000, netto_ct=8000, betrag_fw_netto=10000, fx_quelle="beleg", **fw)
    s = neu(bauen, [("2026-01-09", 80), ("2026-03-31", 90)])
    p = s.oeffne("#/kaeufe?k=1")
    lade = p.locator("#kaufAuszug")
    expect(lade.locator(".ka-hinweise li", has_text="mit EZB-Kurs geschätzt")).to_contain_text("kein Betrag in Euro")
    expect(lade.locator(".re tr", has_text="Kaufpreis")).to_contain_text("mit EZB-Kurs geschätzt")
    lade.get_by_role("button", name="Alle zeigen").click()
    expect(lade.locator(".ka-zahlungen li", has_text="Dividende")).not_to_contain_text("EZB")
    s.foto("ezb-kurs")
    s.sauber()


def test_uebertrag_zwischen_eigenen_depots(neu):
    """Kauf 5.000 €, Übertrag bei 8.000 €, heute 8.000 €: 3.000 € Gewinn, 5.000 € eigenes Geld; auch nach dem Eintragen von Hand."""
    s = neu(_uebertrag, [("2024-01-09", 50), ("2026-01-09", 80), ("2026-03-31", 80)])
    z = zahlen(s.oeffne("#/uebersicht"))
    assert (z["wert"], z["netto"], z["gewinn"]) == (8000, 5000, 3000)
    p = s.oeffne("#/kaeufe?g=kauf&k=3")
    expect(p.locator("#seite table.pa-kaeufe > tbody")).to_contain_text("übertragen")
    lade = p.locator("#kaufAuszug")
    expect(lade).to_contain_text("Übertrag aus einem deiner Depots am 13.01.2026")
    expect(lade).to_contain_text("Kaufpreis und Kaufdatum sind mitgekommen")
    expect(lade.get_by_role("region", name="Kauf vom 10.01.2024")).to_be_visible()
    s.foto("uebertrag-kauf")
    lade.locator("button", has_text="Buchung ändern").click()
    f = p.locator("#formular[open]")
    expect(f).to_contain_text("Trag nur etwas ein, wenn das nicht stimmt")
    f.locator("input[name=einstand]").fill("5.200,00")
    f.locator("input[name=datum]").fill("2024-01-10")
    f.locator("button.haupt").click()
    p.locator("#toast").wait_for()
    b = s.ersatz.echt("/api/buchungen/3")["buchung"]
    assert (b["datum"], b["kaufdatum"], b["netto"]) == ("2026-01-13", "2024-01-10", 5200)
    assert zahlen(s.oeffne("#/uebersicht"))["gewinn"] == 3000                    # der Übertrag bleibt erkannt
    (frage,) = s.ersatz.echt("/api/pruefliste")["pruefpunkte"]
    p = s.oeffne(f"#/belege?t=pruefen&p={frage['id']}")
    expect(p.locator("#seite")).to_contain_text("Von dir eingetragen: 5.200,00 €. Laut altem Depot: 5.000,00 €.")
    s.foto("uebertrag-frage")
    p.locator("button", has_text="5.000,00 € vom alten Depot nehmen").first.click()
    p.locator("#toast", has_text="Erledigt").wait_for()
    assert s.ersatz.echt("/api/pruefliste")["pruefpunkte"] == []
    s.sauber()
