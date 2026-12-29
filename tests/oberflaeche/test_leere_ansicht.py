"""Leere Ansicht und „nichts gefunden“ (docs/gestaltung.md, Abschnitt 7): eine Form auf jeder Seite der gemeinsamen Liste (seiten.py).
Eine neue Seite wird von selbst mitgeprüft: leer zeigt sie die Vorlage mit genau einem Hauptknopf, oder sie steht mit Grund in OHNE_HAUPTLISTE."""
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

import muster_server as ms
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.seiten import KAUF, SEITEN

JS = Path(__file__).parents[2] / "oberflaeche"
# Seiten, die auch ohne einen einzigen Beleg etwas anderes zeigen als eine leere Hauptliste
UNBEKANNT = "gibt es nicht: der Seitentitel sagt es, darunter steht nur der Weg weiter"
OHNE_HAUPTLISTE = {
    "uebersicht": "Begrüßung mit Beispielrechnung", "papier": UNBEKANNT, "papier-ohne-preis": UNBEKANNT, "papier-unbekannt": UNBEKANNT,
    "einstellungen": "Liste der Bereiche", "einstellungen/depots": "ein Depot ist immer da", "einstellungen/berechnung": "nur Schalter",
    "einstellungen/daten": "Knöpfe zum Sichern und Einlesen", "einstellungen/darstellung": "nur Schalter", "einstellungen/ueber": "nur Angaben",
    "konto": "das eigene Konto", "konten": "das eigene Konto", "mehr": "nur Wege", "hilfe": "nur Text",
    "importvorschau": "eine Datei steht zur Wahl", "einstellungen/mcp": "Schalter und Angaben; die leeren Listen darin sind kleine Teile",
}
# Wege zurück: genau diese Wörter, genau einmal
WEGE = re.compile("^(Filter zurücksetzen|Suche leeren|Alle zurücksetzen|Seit Kauf zeigen)$")
GEFILTERT = {
    "uebersicht": "#/uebersicht?f=land:Nirgends", "kaeufe": "#/kaeufe?f=land:Nirgends", "kaeufe-zwei": "#/kaeufe?f=land:Nirgends&q=xyzzy", "ertraege": "#/ertraege?f=land:Nirgends",
    "belege-alle": "#/belege?t=alle&st=fehler", "umsaetze-liste": "#/umsaetze?uf=a%3Dliste%26min%3D99999999",
}
ZEITRAUM = {"uebersicht": "#/uebersicht?zr=j2001", "kaeufe": "#/kaeufe?zr=j2001", "ertraege": "#/ertraege?zr=j2001", "charts": "#/charts?zr=j2001", "charts-vergleich": "#/charts/vergleich?zr=j2001", "papier": "#/papier/ZZ00POLA0004?zr=j2001", "kauf": "#/papier/ZZ00POLA0004?zr=j2001&k=3"}
LAGE = "#seite [data-lage={}]"


@pytest.fixture
def leer(browser, tmp_path):
    env = ms.umgebung(tmp_path, muster=False, entwicklung=True)
    offen = []
    with ms.laufender_server(env) as basis:
        def neu(breite=1440, schema="light"):
            offen.append(Seite(browser, basis, breite, schema))
            return offen[-1]
        yield neu
        for s in offen:
            s.schliessen()


@pytest.fixture
def voll(seite_konto):
    """Musterdepot mit Kontobewegungen und Buchungen von Hand: so hat jede Liste etwas zu durchsuchen."""
    return seite_konto


def kleine_sind_leise(p, name):
    """Lage 4: ein Satz, keine Überschrift, kein Knopf."""
    for k in p.locator(LAGE.format("klein")).all():
        assert k.locator("h2, h3, h4, button, a").count() == 0, (name, k.inner_text())
        assert len(re.findall(r"[.!?](?:\s|$)", k.inner_text())) == 1, (name, k.inner_text())


@pytest.mark.frist(600)
@pytest.mark.parametrize("breite", [1440, 390])
def test_jede_leere_seite_zeigt_die_vorlage(leer, breite):
    s = leer(breite)
    falsch, groessen = [], {}
    for name, adresse in SEITEN.items():
        p = s.oeffne(adresse)
        kleine_sind_leise(p, name)
        assert p.locator(LAGE.format("treffer")).count() == 0, name
        a = p.locator(LAGE.format("anfang") + ":visible")
        if name in OHNE_HAUPTLISTE:
            if OHNE_HAUPTLISTE[name] is UNBEKANNT:
                expect(a.get_by_role("link", name="Zu den Papieren")).to_have_count(1)
            elif a.count():
                falsch.append((name, "steht zu Unrecht in OHNE_HAUPTLISTE"))
            continue
        if a.count() != 1:
            falsch.append((name, a.count(), "leere Ansichten"))
            continue
        titel, haupt, seitenweit = a.locator("h2, h3").all_inner_texts(), a.locator(".knopf.haupt:visible").count(), p.locator("#seite .knopf.haupt:visible").count()
        if len(titel) != 1 or titel[0].endswith("."):
            falsch.append((name, titel, "Überschrift ohne Punkt"))
        groessen.setdefault(a.locator("h2, h3").first.evaluate("n => getComputedStyle(n).fontSize"), []).append(name)
        if a.locator(":scope > p").count() != 1 or haupt != 1 or seitenweit != 1 or a.locator(".knopf").count() > 2:
            falsch.append((name, a.inner_text(), haupt, seitenweit))
        s.sauber()
    assert not falsch, falsch
    assert len(groessen) == 1, groessen                                             # überall gleich groß


def test_liste_der_ausnahmen_ist_aktuell():
    assert set(OHNE_HAUPTLISTE) <= set(SEITEN)


def koepfe_ohne_zeilen(p):
    return p.evaluate("() => [...document.querySelectorAll('#seite table')].filter(t => t.tHead && t.tHead.checkVisibility() && ![...t.tBodies].some(b => b.rows.length)).length")


@pytest.mark.frist(600)
@pytest.mark.parametrize("breite", [1440, 390])
def test_jede_suche_ohne_treffer_zeigt_den_weg_zurueck(voll, breite):
    """Das Suchfeld einer Seite findet der Test selbst: „Suche leeren“ steht genau einmal da und führt zurück zur ganzen Liste."""
    s = voll(breite)
    durchsucht, falsch = set(), []
    for name, adresse in SEITEN.items():
        p = s.oeffne(adresse)
        feld = p.locator("#seite input[type=search]:visible")
        if not feld.count():
            continue
        durchsucht.add(name)
        zeilen = p.locator("#seite tbody tr").count()
        if name == "umsaetze":                                                      # von den Monaten führt die Suche in die Liste, geleert steht sie ganz da
            p = s.oeffne(SEITEN["umsaetze-liste"])
            zeilen = p.locator("#seite tbody tr").count()
            p = s.oeffne(adresse)
        feld.fill("xyzzy")
        t = p.locator(LAGE.format("treffer") + ":visible")
        expect(t, name).to_have_count(1)                                            # die Suche wartet auf das Ende des Tippens
        s.ruhig()
        wege = p.locator("#seite button:visible").filter(has_text=WEGE).all_inner_texts()
        if t.count() != 1 or wege != ["Suche leeren"] or koepfe_ohne_zeilen(p) or feld.input_value() != "xyzzy" or t.locator("h2, h3").count():
            falsch.append((name, t.all_inner_texts(), wege, koepfe_ohne_zeilen(p)))
            continue
        t.get_by_role("button", name="Suche leeren").click()
        expect(p.locator(LAGE.format("treffer"))).to_have_count(0)
        s.ruhig()
        expect(p.locator("#seite tbody tr")).to_have_count(zeilen)
        expect(p.locator("#seite input[type=search]")).to_have_value("")
        s.sauber()
    assert not falsch, falsch
    assert {"kaeufe", "kaeufe-einzeln", "belege-alle", "umsaetze-liste", "einstellungen/papiere"} <= durchsucht, durchsucht


def test_belegsuche_findet_auch_noch_nicht_gezeigte_belege(voll):
    """Gezeigt werden zuerst 50 Belege; die Suche geht über alle, sonst wäre „Kein Beleg passt dazu“ falsch."""
    s = voll(1440)
    p = s.oeffne(SEITEN["belege-alle"])
    expect(p.locator("#belegeWeiter")).to_be_visible()
    name = p.evaluate("async () => (await (await fetch('/api/dokumente?seite=2')).json()).dokumente[0].dateiname")
    assert p.locator("#seite tbody th", has_text=name).count() == 0
    p.locator("#bsuche").fill(name)
    expect(p.locator("#seite tbody th", has_text=name).first).to_be_visible()
    expect(p.locator("#belegeWeiter")).to_have_count(0)
    p.locator("#bsuche").fill("xyzzy")
    expect(p.locator(LAGE.format("treffer"))).to_be_visible()
    expect(p.locator("#belegeWeiter")).to_have_count(0)
    p.locator("#bsuche").fill("")
    expect(p.locator("#seite tbody tr")).to_have_count(50)
    s.sauber()


@pytest.mark.parametrize("name", list(GEFILTERT))
@pytest.mark.parametrize("breite", [1440, 390])
def test_filter_ohne_treffer(voll, name, breite):
    s = voll(breite)
    p = s.oeffne(GEFILTERT[name])
    t = p.locator(LAGE.format("treffer"))
    expect(t).to_have_count(1)
    assert t.locator("p").count() == 1 and t.locator("h2, h3").count() == 0
    assert p.locator("#seite button:visible").filter(has_text=WEGE).all_inner_texts() == ["Filter zurücksetzen"]
    assert koepfe_ohne_zeilen(p) == 0
    t.get_by_role("button", name="Filter zurücksetzen").click()
    expect(t).to_have_count(0)
    s.ruhig()
    assert p.locator("#seite tbody tr").count() > 0
    p.wait_for_function("() => document.activeElement !== document.body")
    s.sauber()


@pytest.mark.parametrize("name", list(ZEITRAUM))
def test_zeitraum_leer(seite, name):
    s = seite()
    p = s.oeffne(ZEITRAUM[name])
    t = p.locator(LAGE.format("zeitraum"))
    expect(t.first).to_be_visible()
    assert t.first.locator("p").count() == 1 and t.first.locator("h2, h3").count() == 0
    kleine_sind_leise(p, name)
    t.first.get_by_role("button", name="Seit Kauf zeigen").click()
    expect(t).to_have_count(0)
    s.ruhig()
    assert "zr=" not in p.url
    s.sauber()


def test_suche_und_zeitraum_nacheinander(seite):
    """Sind Suche und Zeitraum zugleich leer, geht es Schritt für Schritt zurück und endet nie bei einem Knopf ohne Wirkung."""
    s = seite()
    p = s.oeffne("#/kaeufe?zr=j2001&q=xyzzy")
    p.get_by_role("button", name="Seit Kauf zeigen").click()
    p.get_by_role("button", name="Suche leeren").click()
    p.locator(".wp-tabelle tbody tr").first.wait_for()


def test_offene_fragen_ohne_beleg_sagen_nicht_alles_geklaert(leer):
    p = leer().oeffne("#/belege")
    expect(p.locator("#h-frage")).to_have_text("Noch keine Belege")
    expect(p.locator("#seite")).not_to_contain_text("Alles geklärt")


def test_ohne_frage_aber_mit_belegen_ist_alles_geklaert(voll):
    s = voll()
    s.page.route("**/api/pruefliste", lambda r: r.fulfill(json={"anzahl": 0, "pruefpunkte": []}))
    p = s.oeffne("#/belege")
    expect(p.locator("#h-frage")).to_have_text("Alles geklärt")


@pytest.mark.parametrize("breite", [1440, 390])
def test_papier_nicht_gefunden_hat_den_gewoehnlichen_kopf(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/papier/ZZ00NIEDA000")
    expect(p.locator("#seite .seitenkopf h1")).to_have_text("Papier nicht gefunden")
    weg = p.locator("#seite").get_by_role("link", name="Zu den Papieren")            # der eine Weg weiter, unter dem Titel
    assert weg.bounding_box()["y"] > p.locator("#seite h1").bounding_box()["y"]
    expect(p.locator("#seite a.zurueck")).to_have_count(0)
    s.sauber()


# --- Fehler sehen nie aus wie leer; die alten Klassen sind weg ---
ALT = ("leer", "bk-leer", "dv-leer", "le-kurz", "es-satz", "es-zeile", "bk-teil", "dv-teil", "ub-teil")


def test_keine_der_alten_klassen():
    funde = []
    for f in sorted((JS / "js").rglob("*.js")):
        for wort in re.findall(r"class: \(?'([^']*)'", f.read_text(encoding="utf-8")):
            funde += [(f.name, k) for k in wort.split() if k in ALT]
    css = (JS / "app.css").read_text(encoding="utf-8")
    funde += [("app.css", k) for k in ALT for _ in re.findall(rf"\.{k}(?![\w-])", css)]
    assert funde == []


def test_ein_fehler_sieht_nie_wie_leer_aus(seite):
    """Scheitert ein Teil einer Seite, steht dort der Ladefehler mit „Noch einmal“, und der Knopf versucht es neu."""
    s = seite()
    p = s.oeffne("#/hilfe")
    p.evaluate("""async () => {
      const { teil, kasten } = await import('/js/ui/bausteine.js'), { el } = await import('/js/dom.js');
      let kaputt = 2;
      const bauen = () => { if (kaputt-- > 0) throw new Error('Probe'); return el('p', { class: 'wieder-da' }, 'Inhalt'); };
      const box = el('div', { id: 'probeKasten' });
      document.querySelector('#seite').prepend(el('div', { id: 'probeTeil' }, teil(bauen)), box);
      kasten(box, b => b.replaceChildren(bauen()));
    }""")
    for wo in ("#probeTeil", "#probeKasten"):
        b = p.locator(wo)
        expect(b.locator(".fehlerband[role=alert]")).to_contain_text("Dieser Teil ließ sich nicht anzeigen.")
        expect(b.locator("[data-lage]")).to_have_count(0)
        b.get_by_role("button", name="Noch einmal").click()
        expect(b.locator(".wieder-da")).to_be_visible()


def test_kauf_adresse_bleibt_in_der_liste():
    assert SEITEN["kauf"] == KAUF                                                   # leer führt sie zu „Papiere“


@pytest.mark.parametrize("breite", [1440, 390])
def test_ohne_belege_steht_jeder_weg_nur_einmal_da(leer, breite):
    """Hochladen nur in der leeren Ansicht; erledigte Fragen und Benachrichtigungen erst, wenn es Belege gibt."""
    s = leer(breite)
    for reiter in ("pruefen", "alle", "bank", "erledigt"):
        p = s.oeffne(f"#/belege?t={reiter}")
        p.locator(LAGE.format("anfang")).wait_for()
        expect(p.locator("#seite").get_by_role("button", name=re.compile("hochladen$"))).to_have_count(1)
        expect(p.locator("#seite").get_by_role("link", name="Erledigte Fragen")).to_have_count(0)
        expect(p.locator("#meldenBei")).to_have_count(0)
    s.sauber()
