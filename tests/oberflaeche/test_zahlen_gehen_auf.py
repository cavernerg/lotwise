"""Dieselbe Zahl überall, und jede Summenzeile ist die Summe ihrer Zeilen, auch mit einem Kauf ohne Kaufpreis; die Käufe auf der Seite
eines Papiers lassen sich nach jeder Spalte sortieren und nennen den Vergleich mit dem Index. Nur Musterdaten."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.test_kauf_im_blatt import cent
from tests.oberflaeche.test_ohne_kaufpreis import OHNE, neu  # noqa: F401  (neu: Fixture)

WELT, LIND = "ZZ00WELT0001", "ZZ00LIND0009"
SPALTEN = ("einsatz", "erhalten", "wert", "gewinn")


def betraege(p, wo, spalte):
    """Erster Betrag jeder Zelle in Cent; leere Zellen zählen 0, die umgeklappte Rechnung eines Kaufs nicht."""
    texte = p.locator(f"{wo} > tr:not(.auszug) > [data-sp={spalte}]").all_text_contents()
    return [cent(t) if "€" in t else 0 for t in texte]


def summen_pruefen(p):
    tab = "#seite table.wp-tabelle" if p.locator("#seite table.wp-tabelle").count() else "#seite table.pa-kaeufe"
    if not p.locator(f"{tab} > tfoot").count():
        return False
    for sp in SPALTEN:
        zeilen, summe = betraege(p, f"{tab} > tbody", sp), betraege(p, f"{tab} > tfoot", sp)
        assert abs(sum(zeilen) - summe[0]) <= len(zeilen), (p.url, sp, sum(zeilen), summe[0])      # je Zeile höchstens ein gerundeter Cent
    return True


def test_jede_summenzeile_ist_die_summe_ihrer_zeilen(seite):
    s = seite()
    p = s.oeffne("#/kaeufe")
    isins = p.evaluate("fetch('/api/depot').then(r => r.json()).then(d => [...new Set(d.tranchen.map(t => t.isin))])")
    for zr in ("", "&zr=j2025", "&zr=1j"):
        for g in ("papier", "kauf", "land", "jahr"):
            s.oeffne(f"#/kaeufe?g={g}{zr}")
            assert summen_pruefen(p)
    geprueft = 0
    for isin in isins:
        s.oeffne("#/papier/" + isin)
        geprueft += summen_pruefen(p)
    assert geprueft >= 3
    s.sauber()


def test_summe_nennt_den_teil_mit_kaufpreis(neu):                                                  # noqa: F811
    s = neu()
    p = s.oeffne("#/kaeufe?g=kauf")
    assert summen_pruefen(p)
    expect(p.locator("tfoot [data-sp=erhalten]")).to_have_text(re.compile(r"^8,00\s€davon im Gewinn gezählt.* 0,00\s€$"))
    s.sauber()


@pytest.mark.parametrize("zr", ["seit", "j2025", "lj"])
def test_dividenden_in_uebersicht_und_auf_der_dividendenseite(seite, zr):
    """Der Kauf ohne Kaufpreis zahlt Dividenden; die Übersicht zählt sie nicht im Gewinn, nennt sie aber, und beide Seiten nennen dieselbe Summe."""
    s = seite()
    p = s.oeffne(f"#/uebersicht?zr={zr}")
    zeile = p.locator("#rechnung tr", has=p.locator("th", has_text=re.compile("^Dividenden und Zinsen")))
    im_gewinn, text = cent(zeile.locator("td.n").inner_text()), zeile.locator("th").text_content()
    dazu = re.search(r"Dazu kommen ([\d.,]+\s€) aus 50 Stück .+? ohne Kaufpreis, zusammen ([\d.,]+\s€)", text)
    rueck = p.locator("#rechnung tr", has=p.locator("th", has_text=re.compile("^Kapitalrückzahlung")))
    rueck = cent(rueck.locator("td.n").inner_text()) if rueck.count() else 0
    p = s.oeffne(f"#/ertraege?zr={zr}")
    summe = p.locator("#ertrRechnung tr.su")
    ausgezahlt = cent(summe.locator("td.n").inner_text())
    if zr == "seit":
        assert dazu, text
    if dazu:
        assert cent(dazu[2]) == im_gewinn + cent(dazu[1]) and cent(dazu[2]) + rueck == ausgezahlt
        expect(summe.locator(".erkl-text").first).to_contain_text(re.sub(r"\s", " ", "Davon kommen " + dazu[1]))
    else:
        assert im_gewinn + rueck == ausgezahlt
        expect(summe.locator(".erkl-text").first).not_to_contain_text("Davon kommen")
    assert "Dieselbe Abgrenzung" not in p.content()
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 1280, 390])
def test_kaeufe_eines_papiers_nach_jeder_spalte(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/papier/" + WELT)
    tab = p.locator("table.pa-kaeufe")
    tage = [t[-4:] + t[-7:-5] + t[-10:-8] for t in tab.locator(".pa-kauf").all_inner_texts()]
    assert tage == sorted(tage) and len(tage) == 7                                                 # ohne Wahl in der Reihenfolge der Käufe
    if breite < 500:
        wahl = p.get_by_label("Sortieren", exact=True)
        wahl.select_option(label="Nach Kaufpreis")
        expect(p).to_have_url(re.compile("ks=einsatz-ab"))
        werte = betraege(p, "table.pa-kaeufe > tbody", "einsatz")
        assert werte == sorted(werte, reverse=True)
        expect(tab.locator("tbody [data-sp=gewinn]").first).to_contain_text(re.compile(r"[\d.]+\s€ (mehr|weniger) als mit dem Index"))
        expect(tab.locator("tfoot [data-sp=gewinn]")).to_contain_text("als mit dem Index")
        s.foto("m1-papier-kaeufe", ganz=False)
        s.sauber()
        return
    kopf = tab.locator("thead")
    for name, sp in (("Kaufpreis", "einsatz"), ("Erhalten und gezahlt", "erhalten"), ("Wert heute", "wert"), ("Gewinn", "gewinn")):
        for richtung in ("descending", "ascending"):
            kopf.get_by_role("button", name=name, exact=True).or_(kopf.get_by_role("button", name=re.compile(f"^{name} [▲▼]"))).click()
            expect(kopf.locator(f"th[aria-sort={richtung}]")).to_contain_text(name)
            werte = betraege(p, "table.pa-kaeufe > tbody", sp)
            assert werte == sorted(werte, reverse=richtung == "descending"), (name, werte)
    kopf.get_by_role("button", name=re.compile("^Rendite gesamt")).click()
    expect(kopf.locator("th[aria-sort=descending]")).to_contain_text("Rendite gesamt")
    zahl = lambda t: float(re.search(r"([+−]?)([\d.]+(,\d)?)", t)[0].replace(".", "").replace(",", ".").replace("−", "-"))
    werte = [zahl(t) for t in tab.locator("tbody [data-sp=gewinn] .sub").all_inner_texts()]
    assert werte == sorted(werte, reverse=True)
    kopf.get_by_role("button", name=re.compile("^Gegenüber Index")).click()
    expect(kopf.locator("th[aria-sort=descending]")).to_contain_text("Gegenüber Index")
    werte = [zahl(t) * (-1 if "weniger" in t else 1) for t in tab.locator("tbody [data-sp=idx]").all_inner_texts() if "€" in t]
    assert len(werte) >= 5 and werte == sorted(werte, reverse=True)
    expect(tab.locator("tfoot [data-sp=idx]")).to_contain_text("€")
    assert p.evaluate("(() => { const b = document.querySelector('.pa-kaeufe').parentElement; return b.scrollWidth <= b.clientWidth; })()")
    # Die Wahl übersteht den Blick in einen Kauf
    tab.locator(".pa-kauf").first.click()
    expect(p.locator("#kaufAuszug .re")).to_be_visible()
    expect(kopf.locator("th[aria-sort=descending]")).to_contain_text("Gegenüber Index")
    s.foto("m1-papier-kaeufe")
    s.sauber()


def test_wertpapiere_nach_rendite_gesamt(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?g=kauf")
    p.locator("#seite thead").get_by_role("button", name=re.compile("^Rendite gesamt")).click()
    expect(p).to_have_url(re.compile("sort=rendite"))
    expect(p.locator("#seite th[aria-sort=descending]")).to_contain_text("Rendite gesamt")
    p.locator("#seite tbody input[type=checkbox]").first.check()
    p.locator("#seite tbody input[type=checkbox]").nth(1).check()
    s.ruhig()
    preise = betraege(p, "#seite table.wp-tabelle > tbody", "einsatz")[:2]
    leiste = p.locator(".auswahl").inner_text()
    euro = int(re.search(r"Kaufpreis ([\d.]+) €", leiste)[1].replace(".", ""))
    assert abs(euro * 100 - sum(preise)) <= 50
    s.sauber()
