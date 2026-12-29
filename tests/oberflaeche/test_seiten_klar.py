"""Seite „Konten“, Übersicht, Papierseite und Handyrahmen: fehlende Kontoauszüge stimmen in Hinweis und Liste überein, eine leere Übersicht zeigt
keine Null, eine unbekannte Adresse führt weiter, und die Menüleiste passt auf jedes Handy. Alles erfunden."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.seiten import PAPIER, SEITEN

SCHMAL = pytest.mark.parametrize("breite", [390, 320])
BREITEN = pytest.mark.parametrize("breite", [1440, 390])
LISTE, KONTEN = SEITEN["umsaetze-liste"], SEITEN["umsaetze-konten"]


# --- Fehlende Kontoauszüge ------------------------------------------------------------------------------------------
@BREITEN
def test_fehlende_auszuege_oben_und_in_der_liste_gleich(seite_konto, breite):
    s = seite_konto(breite)
    p = s.oeffne(LISTE)
    expect(p.locator("#umsAbdeckung summary mark")).to_have_text("Zwei Monate ohne Kontoauszug.")
    expect(p.locator("#umsAbdeckung summary")).to_contain_text("Zu einem Kontoauszug ist eine Frage offen.")
    zeilen = p.locator("#umsInhalt tbody tr.bk-fehlt")
    assert [re.sub(r"\s+", " ", t).split(" Konto")[0].strip() for t in zeilen.all_inner_texts()] == ["April 2026: Zum Auszug ist eine Frage offen. Frage klären", "März 2026: Auszug fehlt", "Mai 2025: Auszug fehlt"]
    # jede steht an ihrer Stelle: über der ersten Bewegung desselben oder eines früheren Monats
    folge = p.locator("#umsInhalt tbody tr").evaluate_all("l => l.map(z => z.dataset.fehlt || (t => t[3] + '-' + t[2])(z.textContent.match(/(\\d\\d)\\.(\\d\\d)\\.(\\d{4})/)))")
    assert folge == sorted(folge, reverse=True), folge
    p.locator("#umsMehr").click()
    p.locator("#umsFolge").click()
    expect(p.locator("#umsFolge")).to_contain_text("Älteste zuerst")
    expect(p.locator("#umsInhalt tbody tr")).to_have_count(30)
    folge = p.locator("#umsInhalt tbody tr").evaluate_all("l => l.map(z => z.dataset.fehlt || (t => t[3] + '-' + t[2])(z.textContent.match(/(\\d\\d)\\.(\\d\\d)\\.(\\d{4})/)))")
    assert folge == sorted(folge) and len(folge) == 30, folge
    p = s.oeffne("#/umsaetze?uf=a%3Dliste%26r%3Daus")                # mit Filter zeigt die Liste nur, was passt
    expect(zeilen).to_have_count(0)
    p = s.oeffne("#/umsaetze")
    assert p.locator("tr[data-monat]", has_text="Auszug fehlt").count() == 2
    april = p.locator("tr[data-monat='2026-04']")                    # der Auszug ist da: kein „fehlt“, sondern der Weg zu seiner Frage
    expect(april).to_contain_text("Frage zum Auszug offen")
    april.get_by_role("link", name="Frage klären").click()
    expect(p.locator("#pfall #h-frage")).to_have_text("Welche Fassung gilt?")
    s.sauber()


@BREITEN
def test_monate_ohne_bewegung_stehen_da(seite_konto, breite):
    p = seite_konto(breite).oeffne("#/umsaetze")
    euro = p.locator("section[aria-labelledby=h-bk-EUR] tbody tr")
    still = [re.sub(r"\s+", " ", t).strip() for t in euro.filter(has_text="keine Kontobewegungen").all_inner_texts()]
    assert any(t.startswith("Oktober bis November 2025") for t in still) and any(t.startswith("Juli 2025") for t in still), still
    assert "Kontoauszug" not in " ".join(still)


@BREITEN
def test_hinweis_steht_nicht_zwischen_filter_und_liste(seite_konto, breite):
    p = seite_konto(breite).oeffne("#/umsaetze?uf=a%3Dliste%26min%3D99999999")
    y = lambda n: p.locator(n).first.bounding_box()["y"]
    assert y("#umsAbdeckung") < y("#seite nav.reiter") < y("#umsFilter")


# --- Konten, Kleines ---------------------------------------------------------------------------------------------
def test_warnung_zur_csv_steht_am_verweis(seite_konto):
    s = seite_konto()
    p = s.oeffne(LISTE)
    link = p.get_by_role("link", name="Als CSV laden")
    link.hover()
    expect(p.locator(".erkl-blase").first).to_contain_text("Verwendungszwecke")
    assert "trägt sie aus dem geschützten Server" not in p.locator("#seite").inner_text()


def test_aendern_ist_ueberall_unterstrichen(seite_konto):
    s = seite_konto()
    for adresse in (LISTE, KONTEN, SEITEN["einstellungen/papiere"], SEITEN["einstellungen/depots"]):
        p = s.oeffne(adresse)
        k = p.locator("#seite button:visible", has_text=re.compile(r"^Ändern"))
        assert k.count(), adresse
        stile = k.evaluate_all("l => [...new Set(l.map(n => getComputedStyle(n).textDecorationLine))]")
        assert stile == ["underline"], (adresse, stile)


def test_bankkonto_ohne_namen(seite_konto):
    s = seite_konto()
    p = s.oeffne(KONTEN)
    z = p.locator("#bankkontenTab tbody tr").first
    expect(z).to_contain_text("Konto …03")
    expect(z.get_by_role("button", name="Namen geben")).to_have_text("Namen geben")
    expect(p.locator("#bankkontenTab tbody tr", has_text="Tagesgeld").get_by_role("button", name="Umbenennen")).to_be_visible()
    expect(p.locator("#h-regeln .wort")).not_to_contain_text("Regeln")
    expect(p.get_by_role("button", name="Regeln …")).to_be_visible()


@SCHMAL
def test_filterleiste_am_handy_zugeklappt(seite_konto, breite):
    s = seite_konto(breite)
    p = s.oeffne("#/umsaetze?uf=a%3Dliste%26min%3D99999999")
    suche, knopf = p.locator("#umsSuche").bounding_box(), p.locator("#umsMehr").bounding_box()
    assert abs(suche["y"] - knopf["y"]) < 4, (suche, knopf)
    expect(p.locator("#umsMehr")).to_have_text("Filter, 1 aktiv")
    for feld in ("#umsMonat", "#umsFolge", "#umsMin"):
        expect(p.locator(feld)).to_be_hidden()
    p.locator("#umsMehr").click()
    for feld in ("#umsMonat", "#umsFolge", "#umsMin"):
        expect(p.locator(feld)).to_be_visible()
    p = s.oeffne(LISTE)
    expect(p.get_by_role("link", name="Als CSV laden")).to_have_count(1)
    s.sauber()


# --- Übersicht, Papier ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("breite", [1440, 390, 320])
@pytest.mark.parametrize("adresse, weg", [("#/uebersicht?f=land:Nirgends", "Filter zurücksetzen"), ("#/uebersicht?zr=j2001", "Seit Kauf zeigen")])
def test_uebersicht_ohne_treffer_zeigt_keine_null(seite, breite, adresse, weg):
    s = seite(breite)
    p = s.oeffne(adresse)
    expect(p.locator("#seite .leere-ansicht")).to_have_count(1)
    assert "0,00" not in p.locator("#seite").inner_text()
    expect(p.locator("#depotwert")).to_have_count(0)
    p.get_by_role("button", name=weg).click()
    expect(p.locator("#depotwert")).to_be_visible()
    s.sauber()


@BREITEN
def test_unbekanntes_papier_fuehrt_weiter(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/papier/ZZ00GIBTS0000")
    leer = p.locator("#seite .leere-ansicht")
    expect(leer).to_be_visible()
    leer.get_by_role("link", name="Zu den Papieren").click()
    expect(p.locator("#seite h1")).to_have_text("Papiere")
    s.sauber()


def test_seitenliste_zeigt_ohne_preis_wirklich(seite):
    p = seite().oeffne(SEITEN["papier-ohne-preis"])
    assert "nicht gefunden" not in p.locator("#seite").inner_text()
    expect(p.locator("#ohneKaufpreis")).to_be_visible()


@SCHMAL
@pytest.mark.parametrize("adresse", [PAPIER, "#/papier/ZZ00WELT0001?k=3"])
def test_benachrichtigen_steht_am_handy_unter_den_zahlen(seite, breite, adresse):
    p = seite(breite).oeffne(adresse)
    k = p.locator("#meldenBei")
    expect(k).to_have_count(1)
    stand = p.locator("#standHeute").bounding_box()
    assert k.bounding_box()["y"] >= stand["y"] + stand["height"] - 1


# --- Rahmen am Handy ------------------------------------------------------------------------------------------------
LEISTE = r"""() => { const w = innerWidth, felder = [...document.querySelectorAll('#tabbar a')].map(a => { const r = a.getBoundingClientRect(), t = document.createRange(); t.selectNodeContents(a);
    const b = [...t.getClientRects()].filter(x => x.width); return { l: r.left, r: r.right, h: r.height, tl: Math.min(...b.map(x => x.left)), tr: Math.max(...b.map(x => x.right)), name: a.textContent, voll: a.scrollWidth <= a.clientWidth && r.width - (Math.max(...b.map(x => x.right)) - Math.min(...b.map(x => x.left))) < 6 }; });
  const aus = []; const b = felder.map(f => f.r - f.l);
  const gleich = b.filter((x, i) => !felder[i].voll);                      // breiter als die anderen ist ein Feld nur, wenn sein Wort es ganz füllt
  if (felder.length !== 5 || w >= 360 && (Math.max(...gleich) - Math.min(...gleich) > 1 || Math.max(...b) - Math.max(...gleich) > 12)) aus.push('ungleich breit: ' + b.map(Math.round));
  felder.forEach((f, i) => { if (f.h < 44) aus.push('niedrig ' + f.name); if (f.tl < 2 || f.tr > w - 2) aus.push('am Rand ' + f.name + ' ' + f.tl + ' ' + f.tr);
    if (i && f.tl - felder[i - 1].tr < 4) aus.push('stößt an ' + felder[i - 1].name + '|' + f.name + ' ' + (f.tl - felder[i - 1].tr)); });
  return aus; }"""


@SCHMAL
def test_menueleiste_passt_auf_jeder_seite(seite_konto, breite):
    s = seite_konto(breite)
    funde = {}
    for name, adresse in SEITEN.items():
        p = s.oeffne(adresse)
        if f := p.evaluate(LEISTE):
            funde[name] = f
    assert not funde, funde
    assert re.search(r"Belege\s*\d", p.locator("#tabbar").inner_text())
    s.sauber()


@pytest.mark.parametrize("breite", [320, 359, 360, 389])
def test_beispiel_steht_auch_auf_schmalen_handys(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/mehr")
    b = p.locator(".mobilkopf .beispiel")
    expect(b).to_be_visible()
    r, rechts = b.bounding_box(), p.locator(".mobilkopf .r").bounding_box()
    assert r["x"] + r["width"] <= rechts["x"] + 0.5 or r["y"] >= rechts["y"] + rechts["height"], (r, rechts)
    s.sauber()


# --- Dunkel ---------------------------------------------------------------------------------------------------------
def test_leere_haken_im_dunkeln_wie_textfelder(seite):
    s = seite(schema="dark")
    for adresse in ("#/einstellungen/darstellung", "#/einstellungen/benachrichtigungen"):
        p = s.oeffne(adresse)
        l = p.locator("#seite :is(input[type=checkbox],input[type=radio]):not(:checked):not(:disabled)").evaluate_all(
            "l => l.filter(n => n.checkVisibility()).map(n => { const c = getComputedStyle(n); return [c.backgroundColor, c.borderTopColor]; })")
        feld = p.evaluate("""() => { const f = document.createElement('input'); f.className = 'feld'; document.querySelector('#seite').append(f); const c = getComputedStyle(f), r = [c.backgroundColor, c.borderTopColor]; f.remove(); return r; }""")
        assert l and all(x == feld for x in l), (adresse, l, feld)


@pytest.mark.parametrize("breite", [390, 320])
def test_am_handy_beginnt_jede_zeile_am_selben_rand(seite_konto, breite):
    """Auch was in die nächste Zeile rutscht, die Datei unter der Liste, die Summenzeile und der Tag einer Buchung von Hand."""
    s = seite_konto(breite)
    links = """(sel) => [...document.querySelectorAll(sel)].filter(e => e.checkVisibility()).map(e => { const r = document.createRange(); r.selectNodeContents(e); return r.getBoundingClientRect().left; })"""
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    p.locator(".ums-artzelle").first.wait_for()
    # jeder Knopf in der Zeile, der als erster in einer Reihe steht, beginnt dort, wo die Zelle beginnt
    schief = p.evaluate("""() => [...document.querySelectorAll('.ums-t .bk-zusatz')].flatMap(z => {
      const links = z.getBoundingClientRect().left + parseFloat(getComputedStyle(z).paddingLeft);
      const l = [...z.querySelectorAll('button,a')].filter(k => k.checkVisibility()).map(k => { const r = document.createRange(); r.selectNodeContents(k); return { k, r: r.getBoundingClientRect() }; });
      return l.filter((x, i) => (i ? x.r.top >= l[i - 1].r.bottom : x.k === z.firstElementChild && !x.k.querySelector('.marke-s')) && Math.abs(x.r.left - links) > 2).map(x => x.k.textContent); })""")
    assert schief == []
    rand = p.locator("#seite h1").bounding_box()["x"]
    assert abs(p.evaluate(links, "#umsInhalt a[download]")[0] - rand) <= 1
    p = s.oeffne("#/umsaetze?uf=a%3Dkonten")
    p.locator("#kbTafel tbody tr").first.wait_for()
    erste = p.evaluate("""() => [...document.querySelectorAll('#kbTafel tbody tr')].map(tr => [tr.cells[0], tr.cells[1]].map(c => c.getBoundingClientRect().left + parseFloat(getComputedStyle(c).paddingLeft)))""")
    assert all(abs(a - b) <= 1 for a, b in erste), erste
    p = s.oeffne("#/papier/ZZ00LIND0009")
    v = p.locator("tfoot .ohne-preis").first
    v.wait_for()
    assert v.evaluate("e => getComputedStyle(e).textAlign") == "left"
    s.sauber()


# Ein leiser Knopf, vor dem in seiner Reihe nichts steht, beginnt mit seinem Text am Rand wie Überschrift und Absatz
EINGERUECKT = """() => { const rand = document.querySelector('#seite h1').getBoundingClientRect().left, aus = [];
  const kasten = n => { const r = document.createRange(); r.selectNodeContents(n); return r.getBoundingClientRect(); };
  for (const k of document.querySelectorAll('#seite .knopf.leise')) { if (!k.checkVisibility()) continue;
    const ab = kasten(k).left - rand; if (ab > 2 && ab < 12) aus.push(k.textContent.trim() + ' ' + Math.round(ab)); }
  return aus; }"""


@pytest.mark.parametrize("breite", [390, 320])
def test_leise_knoepfe_beginnen_am_rand(seite_konto, seite, breite):
    funde = {}
    for s in (seite_konto(breite), seite(breite)):
        for name, adresse in SEITEN.items():
            p = s.oeffne(adresse)
            if f := p.evaluate(EINGERUECKT):
                funde[name] = f
    assert not funde, funde
    p = s.oeffne("#/papier/ZZ00POLA0004")
    assert p.locator("#seite .knopf.leise", has_text="Kurs eintragen").count() == 1          # der Fall, an dem es auffiel
