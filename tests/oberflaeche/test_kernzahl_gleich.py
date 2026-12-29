"""Jede Kernzeile am Handy nennt die Zahl, die in der offenen Kachel und auf den anderen Seiten steht, und das Gelbe zählt, was wirklich fehlt.
Musterdepot, wo nötig mit einer Änderung an der Antwort von GET /api/depot. Nur erfundene Daten."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.test_papier_kacheln import geaendert, gelb, kern

HAFEN, NORD, WELT = "ZZ00HAFN0011", "ZZ00NORD0002", "ZZ00WELT0001"
NICHTS = "nichts ausgezahlt, nur Steuern und Gebühren"


def von(j, isin):
    return [t for t in j["tranchen"] if t["isin"] == isin]


def alles_belegt(j):
    for t in j["tranchen"]:
        for x in (t, *t["abgaenge"], *t["ertraege"]):
            x["ohne_beleg"] = False


def glatt(text):
    return re.sub(r"\s", " ", text).strip()


def summe(p, h):
    """Letzte Zelle „Ausgezahlt“ der Summenzeile in dieser Kachel."""
    return glatt(p.locator(f"section[aria-labelledby={h}] tfoot td[data-wort]").inner_text())


def je_papier(s, name):
    """Was „Dividenden & Zinsen“ für dieses Papier nennt; None: Es steht dort nicht."""
    p = s.oeffne("#/ertraege")
    if p.locator("#h-ertr-papier .k-knopf[aria-expanded=false]").count():
        s.aufklappen("#h-ertr-papier .k-knopf")
    werte = dict(p.locator("#ertrPapiere .name").evaluate_all("l => l.map(n => [n.textContent, n.nextElementSibling.textContent])"))
    assert len(werte) > 5, werte
    return glatt(werte[name]) if name in werte else None


def test_nur_steuern_sind_keine_auszahlung(seite):
    s = seite(390)
    p = s.oeffne(f"#/papier/{HAFEN}")
    expect(kern(p, "h-pe")).to_have_text(NICHTS)
    s.aufklappen("#h-pe .k-knopf")
    assert summe(p, "h-pe") == "0,00 €"
    expect(p.locator("section[aria-labelledby=h-pe] tfoot")).to_contain_text(re.compile(r"0 Zahlungen, dazu \d+,\d\d\s€ ohne Auszahlung"))
    assert je_papier(s, "Hafen Kapital Fonds (thesaurierend)") is None
    s.sauber()


def test_dividende_und_vorabpauschale_auf_allen_seiten_gleich(seite):
    s = seite(390)

    def aendern(j):
        t = von(j, HAFEN)[0]
        t["ertraege"].append({**t["ertraege"][0], "buchung_id": 99001, "datum": "2026-06-02", "typ": "dividende", "brutto": 100, "netto": 100, "gebuehren": 0})
    geaendert(s, aendern)
    p = s.oeffne(f"#/papier/{HAFEN}")
    expect(kern(p, "h-pe")).to_have_text(re.compile(r"^100,00\s€ ausgezahlt"))
    s.aufklappen("#h-pe .k-knopf")
    assert summe(p, "h-pe") == "100,00 €"
    expect(p.locator("section[aria-labelledby=h-pe] tfoot")).to_contain_text("1 Zahlung, dazu")
    assert je_papier(s, "Hafen Kapital Fonds (thesaurierend)") == "100,00 €"
    s.sauber()


def test_papiere_statt_geld_sind_keine_auszahlung(seite):
    s = seite(390)

    def aendern(j):
        for t in von(j, NORD):
            t["ertraege"] = [e for e in t["ertraege"] if e["typ"] == "sachdividende"]
    geaendert(s, aendern)
    p = s.oeffne(f"#/papier/{NORD}")
    expect(kern(p, "h-pe")).to_have_text("Papiere statt Geld")
    s.aufklappen("#h-pe .k-knopf")
    expect(p.locator("section[aria-labelledby=h-pe] tbody")).to_contain_text("kein Geldzufluss")
    s.sauber()


@pytest.mark.parametrize("vermerkt", [True, False])
def test_fehlender_beleg_am_verkauf_zaehlt_nur_dort(seite, vermerkt):
    """Der Kauf ist belegt, der Verkauf nicht: Gelb steht an „Verkäufe“, einmal; mit „Es gibt keinen Beleg“ nirgends. Ein Verkauf aus zwei Käufen ist einer."""
    s = seite(390)

    def aendern(j):
        alles_belegt(j)
        for t in von(j, WELT):
            for a in t["abgaenge"]:
                if a["buchung_id"] == 6:
                    a.update(ohne_beleg=True, beleg=None, korrigiert=["beleg_erwartet"] if vermerkt else [])
    geaendert(s, aendern)
    p = s.oeffne(f"#/papier/{WELT}")
    expect(p.locator("table.pa-kaeufe")).not_to_contain_text("Beleg fehlt")
    p.locator("#h-pk .k-knopf").tap()
    expect(gelb(p, "h-pk")).to_have_count(0)
    if vermerkt:
        expect(gelb(p, "h-pv")).to_have_count(0)
    else:
        expect(gelb(p, "h-pv")).to_have_text("1 Beleg fehlt Beleg anhängen")
    s.oeffne("#/kaeufe?g=kauf&f=papier:" + WELT)
    expect(p.locator("#seite tbody")).not_to_contain_text("Beleg fehlt")
    expect(p.locator("#seite tbody mark", has_text="Beleg zum Verkauf fehlt")).to_have_count(0 if vermerkt else 2)
    s.sauber()


def test_belege_zaehlen_buchungen_wie_die_rechnung_daneben(seite):
    """Zwei Buchungen desselben Papiers am selben Tag (zwei Depots) sind zwei Belege, eine Buchung aus mehreren Käufen ist einer."""
    s = seite(390)

    def aendern(j):
        alles_belegt(j)
        t = von(j, NORD)[1]
        e = {**t["ertraege"][0], "datum": "2026-12-14", "typ": "dividende", "brutto": 10, "netto": 10, "gebuehren": 0, "ohne_beleg": True, "beleg": None, "korrigiert": []}
        t["ertraege"] += [{**e, "buchung_id": 99001}, {**e, "buchung_id": 99002}]
        von(j, NORD)[2]["ertraege"].append({**e, "buchung_id": 99002})
    geaendert(s, aendern)
    p = s.oeffne("#/ertraege")
    expect(p.locator("#ertrRechnung")).to_contain_text("Zu 2 Zahlungen fehlt der Beleg")
    p.locator("#h-ertr-zuletzt .k-knopf").tap()
    for adresse, h in (("#/ertraege", "h-ertr-zuletzt"), ("#/uebersicht", "h-zuletzt"), (f"#/papier/{NORD}", "h-pe")):
        s.oeffne(adresse)
        expect(gelb(p, h)).to_have_text("2 Belege fehlen Beleg anhängen")
    s.sauber()


def test_ein_fehlender_erloes_von_mehreren(seite):
    s = seite(390)

    def aendern(j):
        for t in von(j, WELT):
            for a in t["abgaenge"]:
                if a["buchung_id"] == 6:
                    a.update(brutto=None, netto=None, steuern=None, gebuehren=None, stueckzinsen=None)
                    t["erloes_offen"] = True
    geaendert(s, aendern)
    p = s.oeffne(f"#/papier/{WELT}")
    expect(kern(p, "h-pv")).to_have_text("1 von 2 Erlösen fehlt")
    s.oeffne(f"#/papier/{WELT}?zr=j2025")                                           # der Verkauf ohne Erlös liegt außerhalb
    expect(kern(p, "h-pv")).to_have_text(re.compile(r"^2\.236,25\s€ ausgezahlt"))
    s.aufklappen("#h-pv .k-knopf")
    assert summe(p, "h-pv") == "2.236,25 €"
    s.sauber()


def test_groesster_teil_auch_ohne_angabe(seite):
    s = seite(390)

    def aendern(j):
        for i, x in j["papiere"].items():
            if i != "ZZ00POLA0004":
                x["land"] = None
    geaendert(s, aendern)
    p = s.oeffne("#/uebersicht")
    expect(kern(p, "h-auf")).to_have_text(re.compile(r"^9\d,\d % Anteil, Ohne Angabe$"), use_inner_text=True)
    s.aufklappen("#h-auf .k-knopf")
    anteile = [float(re.match(r"[\d,]+", x)[0].replace(",", ".")) for x in p.locator("#cAuf .wert").all_inner_texts()]
    assert len(anteile) == 2
    assert kern(p, "h-auf").inner_text().startswith(f"{max(anteile):.1f}".replace(".", ","))
    s.sauber()


def test_uebertrag_ohne_beleg_steht_am_kauf(seite):
    """Ein Übertrag in ein anderes Depot steht nicht unter „Verkäufe“. Sein fehlender Beleg bleibt darum an „Deine Käufe“ zu sehen."""
    s = seite(390)

    def aendern(j):
        alles_belegt(j)
        for t in von(j, WELT):
            for a in t["abgaenge"]:
                if a["buchung_id"] == 6:
                    a.update(ohne_beleg=True, beleg=None, korrigiert=[], art="auslieferung", uebertrag=6)
    geaendert(s, aendern)
    p = s.oeffne(f"#/papier/{WELT}")
    expect(p.locator("table.pa-kaeufe mark")).to_have_text(["Beleg zum Übertrag fehlt"] * 2)
    p.locator("#h-pk .k-knopf").tap()
    expect(gelb(p, "h-pk")).to_have_text("1 Beleg fehlt Beleg anhängen")
    expect(gelb(p, "h-pv")).to_have_count(0)
    s.sauber()
