"""Sammelfenster („viele Fälle auf einmal“, ui/sammel.js): Einleitung, ein Haken „Alle auswählen“ über der Liste, Fuß mit der Zahl links,
leise „Abbrechen“ und dem Hauptknopf mit Anzahl und Tat. Den Ablauf prüfen die Tests der einzelnen Fenster."""
import json
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.conftest import groesse, unterwegs
from tests.oberflaeche.test_eingabefenster import text_maengel
from tests.oberflaeche.test_einordnen import neu  # noqa: F401  (Fixture: Bankkonto mit Vorschlägen)

ANSICHT = pytest.mark.parametrize("breite,schema", [(1440, "light"), (390, "dark")])


def _splits():
    b = lambda tag, bank, app=None: {"stichtag": tag, "bank": bank, "app": app or bank, "status": "abweichung" if app else "ok"}
    z = lambda i, isin, tag, wie, passt, nach, vorher, nachher: {"id": i, "isin": isin, "name": "Muster " + isin[-3:], "datum": tag, "verhaeltnis": wie, "passt": passt, "passt_nach": nach,
                                                            "depot": "eigen", "vorher": vorher, "nachher": nachher}
    return {"splits": [z(901, "ZZ00KRAN0005", "2013-06-10", "8:3", True, None, b("2013-03-31", 12), b("2013-09-30", 32, 12)),
                       z(902, "ZZ00KRAN0005", "2018-06-10", "7:4", False, 901, b("2018-03-31", 32, 12), b("2018-09-30", 56, 12)),
                       z(903, "ZZ00LIND0009", "2018-06-10", "7:4", False, None, b("2018-03-31", 12), b("2018-09-30", 21, 16))]}


FENSTER = {
    "papiere": ("**/api/pruefliste/papiere", {"papiere": [{"id": i, "isin": f"ZZ90NEU000{i}0", "wkn": None, "bankname": f"Musterwert {i} AG", "wartend": 1} for i in (1, 2, 3)]},
                "papiere.js').then(m => m.papiereDialog())", 2, "2 Papiere anlegen", "Papiere anlegen"),
    "splits": ("**/api/pruefliste/splits", _splits(), "splits.js').then(m => m.splitsDialog())", 2, "2 Splits eintragen", "Splits eintragen"),
    "sicher": ("**/api/pruefliste/sicher", {"fragen": [{"id": 10 + i, "art": a, "antwort": "buchen", "stueck": None, "betrag": "6.00", "verhaeltnis": "2:1" if a == "split" else None, "dokumente": [], "isin": "ZZ00LIND0009", "datum": "2026-07-15",
                                                       "depot": None, "dokument_id": None, "pruef": "x"} for i, a in enumerate(("gebuehr", "gebuehr", "split"))]},
               "sicher.js').then(m => m.sicherDialog())", 2, "2 Vorschläge eintragen", "Vorschläge eintragen"),
    "ablegen": ("**/api/pruefliste", {"pruefpunkte": [{"id": 20 + i, "art": "unbekanntes_layout", "unterart": "unbekannt", "status": "offen", "antworten": ["ablegen"], "dokument_id": None} for i in range(3)]},
                "ablegen.js').then(m => m.ablegenDialog(() => {}))", 3, "3 Dateien ablegen", "Dateien ablegen"),
}


def _oeffnen(s, name):
    adresse, antwort, aufruf, *rest = FENSTER[name]
    p = s.oeffne("#/hilfe")
    p.route(adresse, lambda r: r.fulfill(json=antwort) if r.request.method == "GET" else r.fallback())
    p.route(re.compile(r".*/api/papiere/ZZ90NEU000\d0$"), lambda r: r.fulfill(status=404, content_type="application/json", body=json.dumps(
        {"fehler": {"code": "nicht_gefunden", "text": "x"}, "vorschlag": {"name": "Musterwert AG", "art": None if "0010" in r.request.url else "Aktie", "waehrung": "EUR", "land": "Deutschland", "symbol": "ZZN.DE", "kursquelle": "yahoo"}})))
    p.evaluate("import('/js/ansichten/" + aufruf + ".then(() => null)")
    return p, p.locator("#formular[open]"), *rest


def _rahmen(dlg):
    """Folge der Teile und die Schrift der Einleitung: in jedem Fenster gleich. wort-an trägt der Hauptknopf nur,
    solange nichts gewählt ist und die Erklärung an ihm hängt."""
    return dlg.evaluate("""d => { const f = d.querySelector('form'), alle = f.querySelector('.sammel-alle'), intro = f.querySelector('h2 + p'), c = getComputedStyle(intro);
      return { intro: [c.fontSize, c.color], alle: [...f.children].indexOf(alle), fuss: [...f.querySelector('.fuss').children].filter(k => !k.hidden).map(k => k.className.replace(' wort-an', '')) }; }""")


@ANSICHT
def test_rahmen_ueberall_gleich(seite, breite, schema):
    s = seite(breite, schema)
    gesehen = {}
    for name in FENSTER:
        p, dlg, n, voll, leer = _oeffnen(s, name)
        alle = dlg.get_by_role("checkbox", name="Alle auswählen", exact=True)
        alle.wait_for()
        expect(dlg.locator(".fuss .sammel-zahl")).to_contain_text("ausgewählt")
        expect(dlg.locator(".fuss button").first).to_have_text("Abbrechen")
        expect(dlg.locator("h2")).to_be_focused()                                          # nicht der Ausgang
        assert not re.search(r"\d", dlg.locator("h2").inner_text())                         # die Zahl steht nur am Knopf
        if breite == 390:
            assert dlg.locator(".sammel-alle").bounding_box()["height"] >= 44
        gesehen[name] = _rahmen(dlg)
    assert len({json.dumps(r) for r in gesehen.values()}) == 1, gesehen
    s.sauber(erlaubt=("404",))


@pytest.mark.parametrize("name", list(FENSTER))
def test_alle_auswaehlen_mit_der_tastatur(seite, name):
    """Der Haken nimmt nur, was sich auswählen lässt; mit einem Teil steht er dazwischen."""
    s = seite()
    p, dlg, n, voll, leer = _oeffnen(s, name)
    alle, haupt = dlg.get_by_role("checkbox", name="Alle auswählen", exact=True), dlg.locator(".fuss button.haupt")
    if name == "ablegen":                                                        # hier ist nichts vorausgewählt
        expect(haupt).to_have_text(leer)
        alle.focus()
        p.keyboard.press("Space")
    gesperrt = name in ("papiere", "splits", "sicher")                           # eine Zeile lässt sich nicht auswählen oder ist die zweite von zwei gleichen
    expect(alle).to_have_js_property("indeterminate", gesperrt)
    expect(alle).to_be_checked(checked=not gesperrt)
    expect(haupt).to_have_text(voll)
    expect(dlg.locator(".sammel-zahl")).to_have_text(f"{n} ausgewählt")
    alle.focus()
    p.keyboard.press("Space")
    expect(haupt).to_have_text(leer)
    expect(haupt).to_be_disabled()
    expect(dlg.locator(".sammel-zahl")).to_have_text("0 ausgewählt")
    expect(haupt).to_have_accessible_description("Erst etwas auswählen.")         # sichtbar bleibt nur die Zahl
    expect(dlg).not_to_contain_text("Erst etwas auswählen")
    p.keyboard.press("Space")
    expect(haupt).to_have_text(voll)
    expect(haupt).to_have_accessible_description("")
    eine = dlg.locator("tbody, .sicher-zeilen").locator("input[type=checkbox]:checked").last
    eine.uncheck()
    expect(alle).to_have_js_property("indeterminate", True)
    s.sauber(erlaubt=("404",))


def test_schliessen_waehrend_des_laufs(seite):
    """Schließen und Esc fragen, solange der Lauf arbeitet: derselbe Kasten, „Weiterlaufen lassen“ nimmt ihn weg."""
    s = seite()
    p, dlg, *_ = _oeffnen(s, "ablegen")
    halten = []
    p.route("**/api/pruefliste/ablegen", lambda r: halten.append(r))
    dlg.get_by_role("checkbox", name="Alle auswählen", exact=True).check()
    dlg.locator(".fuss button.haupt").click()
    for schliessen in (lambda: dlg.get_by_role("button", name="Abbrechen", exact=True).click(), lambda: p.keyboard.press("Escape")):
        schliessen()
        kasten = dlg.locator(".hinweis[role=note]")
        expect(kasten).to_contain_text("Gerade wird abgelegt.")
        kasten.get_by_role("button", name="Weiterlaufen lassen").click()
        expect(kasten).to_have_count(0)
    dlg.get_by_role("button", name="Abbrechen", exact=True).click()
    dlg.get_by_role("button", name="Anhalten und schließen").click()
    expect(dlg).to_contain_text("Hält nach dem laufenden Paket an")
    unterwegs(p, halten)
    halten[0].fulfill(json={"ergebnisse": [{"id": 20 + i, "ok": True} for i in range(3)]})
    expect(p.locator("#formular[open]")).to_have_count(0)
    s.sauber()


def test_kontobewegungen_im_selben_rahmen(neu):
    oeffnen, _ = neu
    s = oeffnen()
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    p.get_by_role("button", name=re.compile("Vorschläge ansehen und bestätigen")).first.click()
    dlg = p.locator("#formular[open]")
    expect(dlg.locator(".sammel-alle")).to_have_text("Alle auswählen")
    expect(dlg.locator(".sammel-zahl")).to_have_text(re.compile(r"^\d+ ausgewählt$"))
    dlg.get_by_role("button", name="Abbrechen", exact=True).click()
    expect(p.locator("#formular[open]")).to_have_count(0)
    s.sauber()


def test_jedes_sammelfenster_ist_kurz_und_beschriftet(seite):
    s = seite()
    maengel = {}
    for name in FENSTER:
        groesse(s.page, 1440, 900)
        p, dlg, *_ = _oeffnen(s, name)
        dlg.get_by_role("checkbox", name="Alle auswählen", exact=True).wait_for()
        s.ruhig()
        if m := text_maengel(p):
            maengel[name] = m
    assert maengel == {}


@pytest.mark.parametrize("breite", [390, 320])
def test_am_handy_hat_jeder_wert_sein_wort(seite, breite):
    """Ohne Spaltenköpfe steht das Wort in der Zeile; die Knöpfe stehen in einer Reihe oder gleich breit untereinander."""
    s = seite(breite)
    for name in FENSTER:
        p, dlg, n, voll, leer = _oeffnen(s, name)
        dlg.locator(".fuss button.haupt").get_by_text(re.compile(voll if name != "ablegen" else leer)).wait_for()
        ohne = dlg.locator("table.papiere tbody td:not(.wahl):not(.p-name):not(.ablegen-weg):not([colspan])").evaluate_all(
            "l => l.filter(t => t.innerText.trim() || t.querySelector('.feld')).filter(t => !/^\"/.test(getComputedStyle(t, '::before').content)).map(t => t.outerHTML)")
        assert ohne == [], name
        for feld in dlg.locator("table.papiere tbody .feld").all()[:4]:
            assert feld.evaluate("n => /^\"/.test(getComputedStyle(n.closest('td'), '::before').content)"), name
        a, b = (dlg.locator(".fuss button:visible").nth(i).bounding_box() for i in (0, 1))
        assert abs(a["y"] + a["height"] / 2 - b["y"] - b["height"] / 2) < 2 or (a["x"] == b["x"] and a["width"] == b["width"]), (name, a, b)
        assert dlg.evaluate("d => d.scrollWidth <= d.clientWidth"), name
    s.sauber(erlaubt=("404",))


@pytest.mark.parametrize("breite", [390, 320])
def test_frage_oeffnen_steht_am_handy_unter_dem_text(seite, breite):
    s = seite(breite)
    p, dlg, *_ = _oeffnen(s, "sicher")
    for zeile in dlg.locator(".sicher-zeilen li").all():
        text, weg = zeile.locator("label > span").first.bounding_box(), zeile.locator("a").last.bounding_box()
        assert abs(text["x"] - weg["x"]) < 1, (text, weg)
        for grund in zeile.locator(":scope > .sub").all():
            assert weg["y"] >= grund.bounding_box()["y"] + 10                                  # erst der Grund, dann der Weg
    s.sauber()


def test_sichere_vorschlaege_unterscheiden_sich(seite):
    """Ein Split nennt sein Verhältnis statt eines Betrags. Von zwei gleichen Gebühren ist nur die erste angehakt, auch nach „Alle
    auswählen“; an der zweiten steht der Grund, und aus verschiedenen Belegen auch ihr Beleg."""
    s = seite()
    p, dlg, *_ = _oeffnen(s, "sicher")
    zeilen = dlg.locator(".sicher-zeilen li")
    expect(zeilen.last).to_contain_text("aus 1 Stück werden 2")
    expect(zeilen.last).not_to_contain_text("€")
    def nur_die_erste():
        expect(zeilen.nth(0).get_by_role("checkbox")).to_be_checked()
        expect(zeilen.nth(0)).not_to_contain_text("Wie die Zeile darüber")
        expect(zeilen.nth(1).get_by_role("checkbox")).not_to_be_checked()
        expect(zeilen.nth(1).get_by_role("checkbox")).to_have_accessible_description(re.compile("Wie die Zeile darüber"))
        expect(zeilen.nth(1)).to_contain_text("nur anhaken, wenn es wirklich zweimal vorkam.")
    nur_die_erste()
    rand = [zeilen.nth(i).locator("a,button").last.evaluate("n => Math.round(n.getBoundingClientRect().right)") for i in (0, 1)]
    assert rand[0] == rand[1], rand                                                            # der Hinweis schiebt „Frage öffnen“ nicht weg
    alle = dlg.get_by_role("checkbox", name="Alle auswählen", exact=True)
    gruppe = dlg.get_by_role("checkbox", name="Gebühr", exact=False).first
    for h in (alle, gruppe):                                                                   # eine von zweien ist nicht alle
        expect(h).to_have_js_property("indeterminate", True)
    alle.click(); expect(dlg.locator(".sicher-zeilen input:checked")).to_have_count(0)
    alle.click(); nur_die_erste()
    zeilen.nth(1).get_by_role("checkbox").check()                                              # von Hand geht es
    expect(dlg.locator("button.haupt")).to_have_text("3 Vorschläge eintragen")
    for h in (alle, gruppe):
        expect(h).to_have_js_property("indeterminate", False)
        expect(h).to_be_checked()
    p.keyboard.press("Escape")
    for i, f in enumerate(FENSTER["sicher"][1]["fragen"][:2]):
        f["dokumente"] = [{"id": 1 + i, "dateiname": f"Entgelt {i + 1}.pdf"}]
    try:
        p, dlg, *_ = _oeffnen(s, "sicher")
        nur_die_erste()
        for i in (0, 1):
            expect(zeilen.nth(i)).to_contain_text(f"aus Entgelt {i + 1}.pdf")
            expect(zeilen.nth(i).locator("a", has_text="Beleg ansehen")).to_have_attribute("href", re.compile(rf"/api/dokumente/{i + 1}/datei"))
    finally:
        for f in FENSTER["sicher"][1]["fragen"]:
            f["dokumente"] = []
    s.sauber()


def test_ein_grund_fuer_alle_splits(seite):
    s = seite()
    p, dlg, *_ = _oeffnen(s, "splits")
    kopf = dlg.locator("tr.abschnitt")
    expect(kopf).to_contain_text("1 Split passt noch nicht: Wahrscheinlich fehlt ein Verkauf oder Eingang.")
    assert dlg.inner_text().count("fehlt") == 1
    expect(dlg.locator("tr.unvollstaendig mark")).to_have_count(1)                             # in der Zeile nur die Zahl, die abweicht
    expect(dlg.locator("tr.unvollstaendig mark")).to_have_text("21")
    expect(dlg.locator("tr.unvollstaendig")).to_contain_text("weicht ab, erwartet: 28")
    s.sauber()


def test_unvollstaendige_papiere_in_einem_richtigen_satz(seite):
    s = seite()
    p, dlg, *_ = _oeffnen(s, "papiere")
    expect(dlg.locator("[role=status]").first).to_contain_text("1 Papier steht oben, weil noch etwas fehlt.")
    s.sauber(erlaubt=("404",))


def test_split_der_nicht_passt_sagt_warum_mehr_erwartet_ist(seite):
    """12 Stück vorher, aus 4 werden 7, aber erwartet sind 28: Dazwischen kamen 4 Stück dazu. Die Stände daneben sind die um den Tag des Splits."""
    s = seite()
    p, dlg, *_ = _oeffnen(s, "splits")
    dritter = dlg.locator("tr.unvollstaendig")
    expect(dritter).to_contain_text("erwartet: 28, weil dazwischen 4 Stück dazukamen")
    for zeile in dlg.locator("tbody tr:has(input)").all():
        tage = [t[6:] for t in re.findall(r"\d\d\.\d\d\.\d{4}", zeile.inner_text())]
        assert len(tage) == 3 and len(set(tage)) == 1, tage
