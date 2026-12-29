"""Keine Seite ist breiter als der Schirm und kein Knopf steht außerhalb: gemessen gegen die feste Breite des Geräts (innerWidth
wächst auf dem Handy mit der Seite mit). Dazu ein Papier mit sehr langem Namen. Nur erfundene Daten."""
import sqlite3

import pytest

import muster_server as ms
from tests.oberflaeche.conftest import Seite

pytestmark = pytest.mark.frist(600)
SEITEN = ["uebersicht", "kaeufe", "charts", "charts/vergleich", "ertraege", "belege", "belege?t=alle", "abgleich", "einstellungen/papiere", "einstellungen/berechnung", "papier/ZZ00WELT0001"]
LANG = "Musterfonds " + "Weltweitenachhaltigkeitsinfrastruktur" * 5 + "Inhaber-Anteile thesaurierend und ausschüttend " * 3
AUSSEN = """b => [...document.querySelectorAll('#seite :is(button, a, .marke-s, input, select)')].filter(e => {
    const r = e.getBoundingClientRect(), s = e.closest('.tab-scroll, .reiter, .reiter-zeile, .pillen, .berichte, .blatt-scroll, .vh, .balken .name, .liste .a1');   // schiebt in sich
    return r.width && r.right > b + 1 && !s; }).map(e => e.textContent.trim().slice(0, 40) + ' ' + Math.round(e.getBoundingClientRect().right))"""


@pytest.mark.parametrize("lang", [False, True], ids=["muster", "langer_name"])
def test_keine_seite_breiter_als_der_schirm(browser, tmp_path, lang):
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    if lang:
        con = sqlite3.connect(ms.datenbank(env))
        con.execute("UPDATE papier SET name = ? WHERE isin IN ('ZZ00WELT0001', 'ZZ00NORD0002')", (LANG,))
        con.commit(); con.close()
    fehler = []
    with ms.laufender_server(env) as basis:
        for breite in (390, 1440):
            s = Seite(browser, basis, breite)
            for pfad in SEITEN:
                page = s.oeffne("#/" + pfad)
                ist = page.evaluate("document.documentElement.scrollWidth")
                aussen = page.evaluate(AUSSEN, breite)
                if ist > breite or aussen:
                    fehler.append((breite, pfad, ist, aussen[:4]))
                if breite == 390 and pfad in ("ertraege", "einstellungen/papiere"):
                    s.foto(pfad.replace("/", "-") + ("-lang" if lang else ""))
            s.schliessen()
    assert not fehler, "\n".join(map(str, fehler))
