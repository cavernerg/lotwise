"""Angaben, die man ohne Nachfragen versteht: Fragen zu einer Datei zeigen jedes Papier mit Kurs und Betrag, eine Anleihe zählt nach
Nennwert, gespeicherte Zugangsdaten bleiben beim Ändern, und der Vergleich nennt den Index, mit dem gerade gerechnet wird."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.belege_muster import datei
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.fenster import EINGABEN, lage
from tests.oberflaeche.test_fragen_aufbau import muster  # noqa: F401  (Fixture)

pytestmark = pytest.mark.frist(600)
KOPF = "Datum;Art;ISIN;Papiername;Stück;Kurs;Betrag\n"


@pytest.fixture
def s(browser, muster):  # noqa: F811
    s = Seite(browser, muster[0])
    yield s
    s.sauber()
    s.schliessen()


def _datei(s, zeilen):
    p = s.oeffne("#/einstellungen/daten")
    p.set_input_files("#importDatei", files=[datei("fragen.csv", (KOPF + zeilen).encode(), "text/csv")])
    p.locator("#importVorschau table").first.wait_for()
    return p.locator("#importVorschau")


def _namen(f):
    return [" ".join(x.split()) for x in f.locator("[data-antwort]").all_inner_texts()]


def test_kurs_der_anleihen_zeigt_jedes_papier_mit_beiden_ergebnissen(s):
    v = _datei(s, "2026-07-01;kauf;ZZ00ANLA0011;Hafen Anleihe;5000;98,5;4925\n2026-07-02;kauf;ZZ00ANLB0012;Fluss Anleihe;10000;101,5;10150\n")
    f = v.locator("[data-frage=einheit]")
    for i, (name, *werte) in enumerate((("Hafen Anleihe", "98,50", "4.925,00 €", "492.500,00 €"), ("Fluss Anleihe", "101,50", "10.150,00 €", "1.015.000,00 €"))):
        zeile = f.locator("tr[data-feld=papier]").nth(i)
        expect(zeile.locator("th")).to_have_text(name)
        text = " ".join(zeile.locator("td").inner_text().split())
        assert all(w in text for w in werte), text
    assert _namen(f) == ["Für alle 2 Papiere als Prozent lesen", "Für alle 2 Papiere als Preis je Stück lesen"]


def test_ein_papier_nennt_seinen_kurs_am_knopf(s):
    f = _datei(s, "2026-07-01;kauf;ZZ00ANLA0011;Hafen Anleihe;5000;98,5;4925\n").locator("[data-frage=einheit]")
    assert _namen(f) == ["98,50 als Prozent lesen", "98,50 als Preis je Stück lesen"]
    expect(f.locator("tr[data-feld=papier]")).to_contain_text("4.925,00")


def test_waehrung_des_kurses_steht_mit_dem_kurs_am_knopf(s):
    usd = next(i for i, p in s.ersatz.echt("/api/depot")["papiere"].items() if p["waehrung"] == "USD")
    f = _datei(s, f"2026-07-01;kauf;{usd};;2;12,5;25\n").locator("[data-frage=waehrung]")
    assert _namen(f) == ["12,50 USD je Stück", "12,50 € je Stück"]
    expect(f.locator("tr[data-feld=tag] td")).to_have_text("01.07.2026")
    expect(f.locator("tr[data-feld=kurs_datei] td")).to_have_text("12,50")


def test_betrag_gegen_kurs_zeigt_jede_zeile(s):
    f = _datei(s, "2026-07-01;kauf;ZZ00NORD0002;;10;25;251,50\n2026-07-02;kauf;ZZ00KRAN0005;;10;26;261,00\n").locator("[data-frage=betrag_kurs]")
    zeilen = [" ".join(x.split()) for x in f.locator("tr[data-feld=papier] td").all_inner_texts()]
    assert zeilen == ["In der Datei 251,50 €, Stück mal Kurs 250,00 €", "In der Datei 261,00 €, Stück mal Kurs 260,00 €"]
    assert _namen(f) == ["Beträge der Datei nehmen: 251,50 € und 261,00 €", "Errechnete nehmen: 250,00 € und 260,00 €", "Eigene Beträge eintragen …"]
    assert [x.startswith(f"Zeile {nr}, ") for nr, x in zip((2, 3), f.locator("tr[data-feld=papier] th").all_inner_texts())] == [True, True]


def test_vorschau_sagt_was_dem_format_fehlt(s):
    v = _datei(s, "2026-07-01;kauf;ZZ00HAFN0011;;2;75,25;150,5\n")
    expect(v).to_contain_text("Eine Lotwise-CSV enthält keine Belege.")
    expect(v).not_to_contain_text("enthält nicht alles")


def test_anleihe_zaehlt_nach_nennwert(s):
    d = s.ersatz.echt("/api/depot")
    t = next(t for t in d["tranchen"] if t["einheit"] == "prozent" and t["kurs"])
    p = s.oeffne("#/kaeufe?g=kauf")
    text = re.compile(r"[\d.]+\s€ Nennwert zu [\d.,]+\s%")
    expect(p.locator(f"#seite tr:has([data-k='{t['id']}'])")).to_contain_text(text)
    p = s.oeffne(f"#/papier/{t['isin']}?k={t['id']}")
    expect(p.locator("#kaufAuszug")).to_contain_text(re.compile(r"€ Nennwert"))
    assert not re.search(r"\d\sStück\b", p.locator("#seite").inner_text())


def test_ohne_indexkurse_steht_womit_verglichen_wird(s):
    def ohne(r):
        d = r.fetch().json()
        r.fulfill(json={"indizes": [{**i, "standard": False} for i in d["indizes"]] + [{"schluessel": "msci", "name": "MSCI World", "isin": None, "standard": True, "hat_kurse": False, "eigen": False}]})
    s.page.route(re.compile(r".*/api/indizes$"), ohne)
    s.page.route(re.compile(r".*/api/depot(\?.*)?$"), lambda r: r.fulfill(json={**r.fetch().json(), "index_standard": None}))
    p = s.oeffne("#/")
    idx = next(iter(s.ersatz.echt("/api/depot")["index"]))
    expect(p.locator(".ub-index-satz")).to_have_text(f"Bis Kurse für MSCI World da sind, vergleicht Lotwise mit dem {idx}.")


def test_rendite_im_jahr_erklaert_zuerst_den_unterschied(s):
    p = s.oeffne("#/")
    expect(p.locator("#n-rendite .erkl-text")).to_contain_text(re.compile("Durchschnitt der vollen Kalenderjahre, unter „(Wertpapiere|Papiere)“ steht die Rendite seit Kauf."))


def test_gespeicherte_zugangsdaten_bleiben_wenn_das_feld_leer_ist(browser, tmp_path):
    e = next(x for x in EINGABEN if x.kennung == "empfaenger_aendern")
    with lage(e.lage, browser, tmp_path) as s:
        e.oeffnen(s)
        dlg = s.page.locator("#formular")
        felder = dlg.locator(".meldeweg-felder input")
        assert felder.count() and felder.evaluate_all("l => l.every(x => x.placeholder === 'gespeichert')")
        expect(dlg.locator(".meldeweg-felder")).to_contain_text("Leer lassen behält die gespeicherten Angaben; sonst trag alle neu ein.")
        expect(dlg.locator(".meldeweg-felder")).not_to_contain_text("(freiwillig)")
        if felder.count() > 1:                                   # der Server ersetzt die Zugangsdaten im Ganzen: eine allein genügt nicht
            felder.last.fill("Erfunden1")
            dlg.locator("button[type=submit]").click()
            expect(dlg.locator(".meldeweg-felder .feldfehler").first).to_be_visible()
        s.sauber()
