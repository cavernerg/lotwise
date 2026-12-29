"""Am Handy: Reiter ganz zu sehen, Luft in der unteren Leiste, gleiche Angaben zugeklappt, der Beleg auf Antippen, jede Zahl mit ihrem
Wort. Dazu ein Ort für Bankkonten: die Seite „Konten“."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.fenster import MCP, lage
from tests.oberflaeche.test_fragen_aufbau import frage, muster  # noqa: F401  (Fixtures)

pytestmark = pytest.mark.frist(600)


@pytest.fixture
def seite(browser, muster):  # noqa: F811
    offen = []

    def neu(breite):
        offen.append(Seite(browser, muster[0], breite))
        return offen[-1]
    yield neu
    for s in offen:
        s.sauber()
        s.schliessen()


@pytest.mark.parametrize("breite", [320, 1440])
@pytest.mark.parametrize("adresse, kurz, lang", [
    ("#/belege", ["Fragen", "Alle", "Bankvergleich"], ["Offene Fragen", "Alle Belege", "Vergleich mit der Bank"]),
    ("#/umsaetze", ["Monate", "Bewegungen", "Konten"], ["Monate", "Kontobewegungen", "Konten und Regeln"])])
def test_reiter_passen_ganz(browser, tmp_path, adresse, kurz, lang, breite):
    with lage("bank", browser, tmp_path, breite) as s:
        namen = kurz if breite == 320 else lang
        p = s.oeffne(adresse)
        r = p.locator("#seite nav.reiter")
        r.wait_for()
        assert [re.sub(r"\s*\d+$", "", t).strip() for t in r.locator("a").all_inner_texts()] == namen
        assert r.evaluate("z => z.scrollWidth - z.clientWidth") <= 2
        s.sauber()


def test_woerter_der_unteren_leiste_haben_luft(seite):
    p = seite(320).oeffne("#/")
    luecken = p.evaluate("""() => { const r = [...document.querySelectorAll('#tabbar a')].map(a => { const t = [...a.childNodes].find(n => n.nodeType === 3 || !n.matches('.zahl')), x = document.createRange();
        x.selectNodeContents(t); return x.getBoundingClientRect(); }); return r.slice(1).map((b, i) => b.left - r[i].right); }""")
    assert min(luecken) >= 8, luecken


def test_seiten_heissen_am_rechner_wie_am_handy(seite):
    s = seite(1440)
    p = s.oeffne("#/kaeufe")
    expect(p.locator("#seite h1")).to_have_text("Papiere")
    expect(p.locator("#nav a").nth(1)).to_have_text("Papiere")
    s.oeffne("#/belege")
    expect(p.locator("#seite h1")).to_have_text("Belege")


def test_gleiche_angaben_und_beleg_zugeklappt(seite, frage):  # noqa: F811
    nr = frage("doppelt_verdacht")
    p = seite(320).oeffne(f"#/belege?t=pruefen&p={nr}")
    f = p.locator("#pfall")
    gleich = f.locator("details.fr-gleich")
    expect(gleich.locator("summary")).to_have_text(re.compile(r"^\d Angaben stimmen überein$"))
    n = int(gleich.locator("summary").inner_text()[0])
    assert n == gleich.locator("tr").count() >= 2
    for t in f.locator(".fr-quelle tr, .fr-eintrag tr").all():                     # nichts steht doppelt da
        assert t.get_attribute("data-feld") not in gleich.locator("tr").evaluate_all("l => l.map(z => z.dataset.feld)")
    bild = f.locator("figure.blatt")
    expect(bild).to_be_hidden()
    f.locator("#belegVorschau > summary").click()
    expect(bild).to_be_visible()
    p = seite(1440).oeffne(f"#/belege?t=pruefen&p={nr}")
    expect(p.locator("#pfall figure.blatt")).to_be_visible()
    expect(p.locator("#pfall details.fr-gleich")).to_have_count(0)


def test_eingaenge_am_handy_mit_waehrung(browser, tmp_path):
    with lage("bank", browser, tmp_path, 320) as s:
        p = s.oeffne("#/umsaetze")
        unten = p.locator("#umsInhalt .sub.nur-schmal")
        unten.first.wait_for()
        assert all(re.search(r"(€|[A-Z]{3})$", t.strip()) for t in unten.all_inner_texts())
        s.sauber()


def test_letzte_anmeldung_am_handy_mit_wort(seite_konto):
    s = seite_konto(320)
    p = s.oeffne("#/konto")
    expect(p.locator("#seite")).to_contain_text(re.compile(r"zuletzt \d\d\.\d\d\.\d{4}"))


def test_weg_zum_fehlenden_kaufpreis_steht_auch_am_handy(seite):
    s = seite(390)
    p = s.oeffne("#/kaeufe")
    offen = [t["isin"] for t in s.ersatz.echt("/api/depot")["tranchen"] if t["einstand_offen"]]
    assert offen
    expect(p.locator("#seite table").get_by_role("link", name=re.compile("Kaufpreis eintragen|Ansehen")).first).to_be_visible()


def test_betraege_eines_schluessels_am_handy_mit_wort(browser, tmp_path):
    with lage("ki", browser, tmp_path, 320) as s:
        p = s.oeffne(MCP)
        expect(p.locator(".es-ki-t tbody tr").first).to_contain_text(re.compile("Beträge (sichtbar|verborgen)"))
        s.sauber()


def test_bankkonten_nur_unter_bankkonto(browser, tmp_path):
    with lage("bank", browser, tmp_path) as s:
        p = s.oeffne("#/einstellungen/depots")
        expect(p.locator(".es-depots")).to_contain_text("Depot")
        expect(p.locator(".es-depots")).not_to_contain_text("Bankkonto")
        p.get_by_role("link", name="Bankkonten verwalten").click()
        tab = p.locator("#bankkontenTab")
        ohne = tab.locator("tbody tr", has_text="…06")
        ohne.locator(".wort", has_text="ohne Depot").hover()
        expect(p.locator(".erkl-blase")).to_contain_text("zählt als Auszahlung")
        ohne.get_by_role("button", name="Depot ändern").click()
        dlg = p.locator("#formular")
        expect(dlg.locator("h2")).to_have_text("Zuordnung ändern")
        dlg.locator("select[name=ziel]").select_option(index=0)
        dlg.locator("button[type=submit]").click()
        expect(tab.locator("tbody tr", has_text="…06")).not_to_contain_text("ohne Depot")
        s.sauber()


def test_beide_fassungen_erst_auf_antippen_und_kein_wort_im_dateinamen(seite, frage):  # noqa: F811
    nr = frage("doppelt_verdacht/fassung/auszug")
    p = seite(390).oeffne(f"#/belege?t=pruefen&p={nr}")
    f = p.locator("#pfall")
    expect(f.locator(".fr-wozu")).to_contain_text("Fassung.pdf")
    expect(f.locator(".fr-wozu .begriff")).to_have_count(0)                          # Dateinamen sind keine Wörter des Wörterbuchs
    expect(f.locator(".fassungen")).to_be_hidden()
    f.locator("#belegVorschau > summary").click()
    expect(f.locator(".fassungen .fassung")).to_have_count(2)
    expect(f.locator(".fassungen")).to_be_visible()


def test_gleiche_angaben_bleiben_ohne_gewaehlte_frage_bei_ihrer_frage(seite, frage):  # noqa: F811
    nr = frage("doppelt_verdacht")
    s = seite(390)

    def nur_diese(route):
        r = route.fetch()
        d = r.json()
        d["pruefpunkte"] = [x for x in d["pruefpunkte"] if str(x["id"]) == str(nr)]
        route.fulfill(response=r, json=d)
    s.page.route("**/api/pruefliste", nur_diese)
    p = s.oeffne("#/belege?t=pruefen")
    gleich = p.locator("#pfall details.fr-gleich")
    gleich.locator("summary").click()
    expect(gleich).to_have_attribute("open", "")
    p.evaluate("h => { location.hash = h; }", f"#/belege?t=pruefen&p={nr}")
    s.ruhig()
    expect(gleich).to_have_attribute("open", "")


def test_gleiche_angaben_je_klaerung(seite):
    """Ohne Frage in der Adresse (Vorschau der Importdatei) hat jede Klärung ihren eigenen Aufklapper."""
    p = seite(390).oeffne("#/belege")
    offen = p.evaluate("""async () => { const { klaerung } = await import('/js/ansichten/fragebild.js');
      const angaben = [{ feld: 'art', typ: 'art', wert: 'kauf' }, { feld: 'stueck', typ: 'stueck', wert: 3 }];
      const baue = schluessel => { const k = klaerung({ schluessel, titel: 'Doppelt?', quelle: { art: 'import', dokumente: [], angaben }, eintrag: { eintraege: [{ angaben }], weitere: 0 }, antworten: [] });
        document.getElementById('seite').append(k); return k.querySelector('details.fr-gleich'); };
      const a = baue('zeile-1'); a.open = true; await new Promise(r => setTimeout(r, 50));
      return [baue('zeile-2').open, baue('zeile-1').open]; }""")
    assert offen == [False, True]
