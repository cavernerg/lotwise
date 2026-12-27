"""Die Gestaltungsrichtlinie (docs/gestaltung.md), gemessen auf jeder Seite (seiten.py): eine neue Seite wird von selbst mitgeprüft."""
import re

import pytest
from playwright.sync_api import expect

import muster_server as ms
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.seiten import FENSTER, KAUF, SEITEN
from tests.oberflaeche.test_handy_links import ZU_KLEIN

OFFLINE = ("Failed to load resource", "ERR_FAILED", "ERR_INTERNET_DISCONNECTED")


@pytest.fixture
def server(server_mit_konto):
    """Alle Seiten mit Kontoauszügen und Buchungen von Hand; ohne sie misst test_bankkonto_ohne_daten."""
    return server_mit_konto


WEITEN = pytest.mark.parametrize("breite", [1440, 390])


def netz_weg(p, art="offline"):
    """Verbindung weg oder Anmeldung abgelaufen, so wie es der Browser sieht; die Oberfläche merkt es bei der nächsten Anfrage."""
    p.route(re.compile(r".*/(api/|healthz).*"),
            lambda r: r.abort("internetdisconnected") if art == "offline" else r.fulfill(status=401, body=""))
    p.evaluate("() => window.dispatchEvent(new Event('lotwise:neu'))")
    p.locator("body.nur-lesen").wait_for(state="attached")


def test_liste_nennt_jede_seite(seite):
    p = seite().oeffne("#/hilfe")
    seiten, reiter = p.evaluate("""async () => [Object.keys((await import('/js/texte.js')).T.seiten), (await import('/js/zustand.js')).REITER]""")
    genannt = {a.strip("#/").split("?")[0].split("/")[0] for a in SEITEN.values()}
    # eine einzelne Benachrichtigung braucht ihre Nummer; test_meldungen_* prüft sie
    # „ki“ ist nur eine weitere Adresse und führt zu einstellungen/mcp (test_ki_seite.py)
    # „meldungen“ ebenso: sie führt zu einstellungen/benachrichtigungen (test_einstellungen_klar.py)
    assert set(seiten) - genannt == {"meldung", "ki", "meldungen"}
    assert {f"#/einstellungen/{r}" if r else "#/einstellungen" for r in reiter} <= set(SEITEN.values())


@pytest.mark.frist(600)
@pytest.mark.parametrize("art", ["offline", "anmeldung"])
@WEITEN
def test_nur_lesen_sperrt_jede_aenderung(seite, breite, art):
    """Ohne Verbindung oder Anmeldung ändert keine Bedienung etwas, auch nicht mit der Tastatur; sie sagt einem
    Vorleseprogramm, dass sie gesperrt ist. (Den Server prüft tests/test_web_offen.py: ohne Sitzung 401 auf jeder Route.)"""
    s = seite(breite)
    p = s.page
    gesendet, geprueft, offen = [], 0, []
    p.on("request", lambda r: gesendet.append((r.method, r.url)) if r.method not in ("GET", "HEAD") else None)
    for name, adresse in SEITEN.items():
        p.unroute_all(behavior="ignoreErrors")
        s.oeffne(adresse)
        gesendet.clear()
        p.evaluate("() => document.querySelectorAll('#seite details').forEach(d => { d.open = true; })")
        s.ruhig()
        netz_weg(p, art)
        ohne = p.evaluate("""() => [...document.querySelectorAll('[data-schreibt]')].filter(n => n.getAttribute('aria-disabled') !== 'true')
          .map(n => n.outerHTML.slice(0, 120))""")
        offen += [(name, h) for h in ohne]
        for k in p.locator("[data-schreibt]:visible").all():
            if not k.is_enabled() and k.get_attribute("disabled") is not None:
                continue
            vorher = k.evaluate("n => n.checked ?? null")
            k.focus()
            for taste in ("Enter", "Space"):
                p.keyboard.press(taste)
            assert k.evaluate("n => n.checked ?? null") == vorher, (name, k.evaluate("n => n.outerHTML.slice(0, 120)"))
            assert p.locator("dialog[open]").count() == 0, (name, k.evaluate("n => n.outerHTML.slice(0, 120)"))
            geprueft += 1
        assert gesendet == [], (name, gesendet)
    assert offen == [], offen
    assert geprueft > 40, geprueft
    p.unroute_all(behavior="ignoreErrors")
    p.evaluate("() => window.dispatchEvent(new Event('lotwise:neu'))")
    p.locator("body:not(.nur-lesen)").wait_for(state="attached")
    assert p.locator("[data-schreibt][data-gesperrt], [data-schreibt][aria-disabled=true]").count() == 0     # danach wieder frei
    s.sauber(erlaubt=OFFLINE)


@WEITEN
def test_nur_lesen_im_offenen_fenster(seite, breite):
    """Fällt die Verbindung aus, während ein Fenster offen ist: Speichern ist gesperrt, auch mit Enter im Feld; die Eingabe bleibt,
    und danach geht es weiter."""
    s = seite(breite)
    p = s.oeffne(KAUF)
    p.locator("#einBtn:visible, #einBtn2:visible").first.click()
    p.locator("dialog[open]").get_by_text("Kauf", exact=False).first.wait_for()
    p.evaluate("""async () => { (await import('/js/ansichten/eingabe.js')).allgemeineMaske({ art: 'kauf' }); }""")
    knopf = p.locator("dialog[open] #speichern")
    knopf.wait_for()
    gesendet = []
    p.on("request", lambda r: gesendet.append(r.url) if r.method not in ("GET", "HEAD") else None)
    s.ruhig()                                       # eine noch laufende Antwort hieße sonst: wieder verbunden
    netz_weg(p)
    expect(knopf).to_have_attribute("aria-disabled", "true")
    feld = p.locator("dialog[open] input[type=text]:visible, dialog[open] input:not([type]):visible").first
    feld.fill("7")
    feld.press("Enter")
    knopf.click(force=True)
    assert gesendet == [] and feld.input_value() == "7"
    p.locator("#toast:visible", has_text="Ohne Verbindung kannst du nur lesen.").wait_for()
    p.unroute_all(behavior="ignoreErrors")
    p.evaluate("() => window.dispatchEvent(new Event('lotwise:neu'))")
    p.locator("body:not(.nur-lesen)").wait_for(state="attached")
    assert knopf.get_attribute("aria-disabled") is None and feld.input_value() == "7"


def test_fokus_nie_verdeckt(seite):
    """Am Handy liegt nichts, was den Fokus bekommt, unter der Kopfzeile oder der unteren Leiste, vorwärts wie rückwärts."""
    s = seite(390)
    verdeckt = []
    for name, adresse in SEITEN.items():
        s.oeffne(adresse)
        verdeckt += [(name, *v) for v in s.page.evaluate("""() => {
          const leiste = document.querySelector('#tabbar').getBoundingClientRect(), kopf = document.querySelector('.mobilkopf');
          const ziele = [...document.querySelectorAll('#seite :is(a[href],button,input,select,summary,textarea,[tabindex="0"])')]
            .filter(n => n.checkVisibility() && !n.disabled && n.getBoundingClientRect().width > 2);
          const aus = [];
          for (const [richtung, l] of [['vor', ziele], ['zurück', [...ziele].reverse()]]) for (const n of l) {
            n.focus({ focusVisible: true });
            if (document.activeElement !== n) continue;
            const r = n.getBoundingClientRect(), k = kopf.getBoundingClientRect();
            if (r.height > leiste.top - k.bottom) continue;
            if (r.bottom > leiste.top + 1 || r.top < k.bottom - 1) aus.push([richtung, n.outerHTML.slice(0, 90), Math.round(r.top), Math.round(r.bottom)]);
          }
          return aus; }""")]
    assert not verdeckt, (len(verdeckt), verdeckt[:12])


GRUNDSTOCK = ("/api/depot", "/api/status", "/api/einstellungen", "/api/depots", "/api/konto", "/api/anmeldung/zustand")


@pytest.mark.frist(600)
@WEITEN
def test_misslungenes_laden_bietet_noch_einmal(seite, breite):
    """Was eine Seite selbst lädt, scheitert überall gleich: was fehlt, der Grund, „Noch einmal“; danach steht der Inhalt da.
    Beim Lesen sagt kein Fehler „Nichts geändert.“"""
    s = seite(breite)
    p = s.page
    mit_fehler = []
    for name, adresse in SEITEN.items():
        p.unroute_all(behavior="ignoreErrors")
        s.ersatz.einhaengen(p)
        p.route(re.compile(r".*/api/.*"), lambda r: r.fallback() if r.request.url.split("?")[0].endswith(GRUNDSTOCK) and name != "konto"
                else r.fulfill(status=500, body=""))
        p.goto("about:blank")
        p.goto(s.basis + "/" + adresse)
        p.locator("#seite :is(h1, h3)").first.wait_for()
        s.ruhig()
        text = p.locator("#seite").inner_text()
        assert "Nichts geändert" not in text, name
        assert p.locator("#seite .fehlertext:visible").count() == 0, name
        baender = p.locator("#seite .fehlerband:visible")
        for b in baender.all():
            assert b.get_by_role("button", name="Noch einmal").or_(b.get_by_role("button", name="Neu laden")).count() == 1, (name, b.inner_text())
        if baender.count():
            mit_fehler.append(name)
        p.unroute_all(behavior="ignoreErrors")
        s.ersatz.einhaengen(p)
        for _ in range(8):
            k = p.locator("#seite").get_by_role("button", name="Noch einmal", exact=True)
            if not k.count():
                break
            k.first.click()
            s.ruhig()
        assert p.locator("#seite .lade-fehler:visible").count() == 0, (name, p.locator("#seite .lade-fehler").all_inner_texts())
    assert {"belege", "belege-alle", "abgleich", "umsaetze", "einstellungen/depots", "einstellungen/papiere", "konten", "konto", "einstellungen/benachrichtigungen"} <= set(mit_fehler), mit_fehler
    assert not [f for f in s.fehler if "Failed to load resource" not in f], s.fehler


def aufklappen(p):
    p.evaluate("() => document.querySelectorAll('#seite details').forEach(d => { d.open = true; })")


@WEITEN
def test_kein_title_als_erklaerung(seite, breite):
    """Eine Erklärung steht in der Blase (ui/erklaerung.js). title wiederholt höchstens den Namen, etwa bei gekürzten Dateinamen."""
    s = seite(breite)
    falsch = set()
    for name, adresse in SEITEN.items():
        p = s.oeffne(adresse)
        aufklappen(p)
        s.ruhig()
        falsch |= {(name, t) for t in p.evaluate("""() => [...document.body.querySelectorAll('[title]')]
          .filter(n => ![n.textContent.trim(), n.value, n.getAttribute('aria-label')].includes(n.title)).map(n => n.title.slice(0, 80))""")}
    assert falsch == set()


@pytest.mark.parametrize("adresse, bild", [("#/uebersicht", "#cErtrag"), ("#/ertraege", "#cErtrag2"), ("#/uebersicht", "#cVerlauf")])
def test_bild_mit_tastatur_und_als_tabelle(seite, adresse, bild):
    """Jedes Bild lässt sich mit den Pfeilen ablesen und nennt im Namen, was es zeigt; die Säulen gibt es auch als Zahlen."""
    s = seite()
    p = s.oeffne(adresse)
    k = p.locator(bild)
    k.locator("svg").wait_for()
    assert re.search(r"\d{4}.*€.*Pfeiltasten", k.get_attribute("aria-label")), k.get_attribute("aria-label")
    k.focus()
    p.keyboard.press("ArrowLeft")
    expect(p.locator("#ttip")).to_be_visible()
    vorher = p.locator("#ttip").inner_text()
    p.keyboard.press("Home")
    expect(p.locator("#ttip")).not_to_have_text(vorher)
    p.keyboard.press("Escape")
    expect(p.locator("#ttip")).to_be_hidden()
    if bild != "#cVerlauf":
        zahlen = p.locator("section", has=k).locator("details")
        zahlen.locator("summary").click()
        expect(zahlen.locator("tbody tr").nth(1)).to_be_visible()
    s.sauber()


# Sichtbarer Text ist kurz (Abschnitt 2). Ausgenommen ist nur, was die Richtlinie nennt; im Code trägt es data-satz mit einer dieser Arten.
SATZ_ARTEN = {"einwilligung", "folge", "fehler", "frage", "warnung"}
SAETZE = r"""() => {
  const weg = '.erkl-text,.nur-vorlesen,.vh,[hidden],script,style,svg,option,[data-satz],.fehlerband,.feld-fehler,textarea,#erkl-blase,#toast,.pfall';
  const flach = n => [...n.children].every(k => getComputedStyle(k).display.startsWith('inline') && flach(k) || k.matches(weg) || getComputedStyle(k).display === 'none');
  const text = n => [...n.childNodes].map(k => k.nodeType === 3 ? k.data : k.nodeType !== 1 || k.matches(weg) || getComputedStyle(k).display === 'none' ? '' : text(k)).join('');
  const l = [], gang = n => { if (n.matches(weg) || !n.checkVisibility()) return; const rest = [...n.childNodes].filter(k => k.nodeType === 3 && k.data.trim()).length;
    if (flach(n) || rest) l.push(text(n)); if (!flach(n)) for (const k of n.children) if (!(rest && getComputedStyle(k).display.startsWith('inline'))) gang(k); };
  gang(document.querySelector('#seite'));
  return l.map(t => t.replace(/\s+/g, ' ').trim()).filter(Boolean);
}"""


def lange_saetze(texte, hoechstens=12):
    """Sätze über der Grenze und Absätze mit mehr als einem ganzen Satz (Satz: endet mit Punkt und hat mindestens fünf Wörter)."""
    funde = []
    for t in dict.fromkeys(texte):
        saetze = [x for x in re.split(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ„\d])", t) if x]
        lang = [x for x in saetze if x[-1] in ".!?" and len(re.findall(r"[\wÄÖÜäöüß][\w.,%€/&-]*", x)) > hoechstens]      # eine Zeile mit Angaben ist kein Satz
        ganze = [x for x in saetze if x.endswith(".") and len(x.split()) >= 5]
        if lang or len(ganze) > 1:
            funde.append((lang or ganze)[0] if lang else " ".join(ganze))
    return funde


@pytest.mark.parametrize("name", [n for n in SEITEN if n != "hilfe"])
def test_sichtbare_saetze_sind_kurz(seite, name):
    s = seite(1440)
    p = s.oeffne(SEITEN[name])
    s.ruhig()
    arten = set(p.locator("[data-satz]").evaluate_all("l => l.map(n => n.dataset.satz)"))
    assert arten <= SATZ_ARTEN, arten
    funde = lange_saetze(p.evaluate(SAETZE))
    assert not funde, f"{name}: " + " | ".join(funde)


@WEITEN
@pytest.mark.parametrize("name", list(SEITEN))
def test_hoechstens_ein_hauptknopf(seite, name, breite):
    """Je Ansicht höchstens ein gefüllter Knopf (Abschnitt 6); „Hinzufügen“ gehört zum Rahmen, nicht zur Ansicht."""
    s = seite(breite)
    p = s.oeffne(SEITEN[name])
    s.ruhig()
    haupt = p.evaluate("() => [...document.querySelectorAll('#seite .knopf.haupt')].filter(k => k.checkVisibility()).map(k => k.textContent.trim())")
    assert len(haupt) <= 1, haupt


@pytest.mark.parametrize("fall", list(FENSTER))
def test_fenster_kurz_und_mit_einem_hauptknopf(seite, fall):
    s = seite(1440)
    p = s.oeffne("#/uebersicht")
    p.locator("#meldenBei").wait_for()
    p.evaluate("async () => { " + FENSTER[fall] + "; }")
    p.evaluate("() => document.querySelectorAll('dialog[open] details').forEach(d => { d.open = true; })")
    dlg = p.locator("dialog[open]")
    dlg.wait_for()
    s.ruhig()
    assert not (funde := lange_saetze(p.evaluate(SAETZE.replace("'#seite'", "'dialog[open]'")))), " | ".join(funde)
    fuss = dlg.locator(".fuss .knopf:visible")
    haupt = dlg.locator(".knopf.haupt:visible")
    assert haupt.count() <= 1, haupt.all_inner_texts()
    if haupt.count() and fuss.count() > 1:                                         # der Hauptknopf steht rechts
        assert "haupt" in fuss.last.get_attribute("class"), fuss.all_inner_texts()


@pytest.mark.parametrize("fall", list(FENSTER))
def test_fenster_nur_lesen_und_am_handy(seite, fall):
    """In jedem Fenster sind ohne Verbindung alle Knöpfe gesperrt, die etwas ändern; am Handy ist alles Bedienbare mindestens 44 px hoch."""
    s = seite(390)
    p = s.oeffne("#/uebersicht")
    p.locator("#meldenBei").wait_for()
    p.evaluate("async () => { " + FENSTER[fall] + "; }")
    p.locator("dialog[open]").wait_for()
    p.evaluate("() => document.querySelectorAll('dialog[open] details').forEach(d => { d.open = true; })")
    s.ruhig()
    klein = p.locator("dialog[open] :is(button,select,summary,input:not([type=radio],[type=checkbox],[type=file])):visible").evaluate_all(
        "l => l.filter(n => n.getBoundingClientRect().height < 43.5).map(n => n.outerHTML.slice(0, 90))")
    assert klein == []
    assert p.evaluate("() => { const d = document.querySelector('dialog[open]'); return d.scrollWidth <= d.clientWidth + 1; }")
    gesendet = []
    p.on("request", lambda r: gesendet.append(r.url) if r.method not in ("GET", "HEAD") else None)
    netz_weg(p)
    haupt = p.locator("dialog[open] .knopf.haupt:visible")
    for k in haupt.all():
        expect(k).to_have_attribute("aria-disabled", "true")
    for k in p.locator("dialog[open] [data-schreibt]:visible").all():
        expect(k).to_have_attribute("aria-disabled", "true")
        k.focus()
        p.keyboard.press("Enter")
        p.keyboard.press("Space")
    assert gesendet == [] and p.locator("dialog[open]").count() == 1


@WEITEN
def test_bankkonto_ohne_daten(browser, tmp_path, breite):
    """Die leere Seite „Bankkonto“: kurze Sätze, ein Hauptknopf, am Handy 44 px, „nur lesen“ sperrt."""
    with ms.laufender_server(ms.umgebung(tmp_path, muster=True, entwicklung=True)) as basis:
        s = Seite(browser, basis, breite)
        try:
            p = s.oeffne("#/umsaetze")
            expect(p.locator("#seite .knopf.haupt:visible")).to_have_count(1)
            assert not (funde := lange_saetze(p.evaluate(SAETZE))), funde
            if breite == 390:
                assert p.evaluate(ZU_KLEIN) == []
            netz_weg(p)
            knopf = p.locator("#umsVonHand")
            expect(knopf).to_have_attribute("aria-disabled", "true")
            knopf.focus()
            p.keyboard.press("Enter")
            assert p.locator("dialog[open]").count() == 0
        finally:
            s.schliessen()


def test_meldung_wartet_bei_maus_und_fokus(seite):
    p = seite().oeffne("#/hilfe")
    p.clock.install()
    zeige = "async () => (await import('/js/ui/meldung.js')).toast('Gespeichert.', () => {})"
    p.evaluate(zeige)
    p.locator("#toast").hover()
    p.clock.run_for(30000)
    expect(p.locator("#toast")).to_be_visible()
    p.locator("#toast button").focus()
    p.mouse.move(5, 5)
    p.clock.run_for(30000)
    expect(p.locator("#toast")).to_be_visible()
    p.locator("#toast button").blur()
    p.clock.run_for(8000)
    expect(p.locator("#toast")).to_be_visible()                                    # die Zeit beginnt neu
    p.clock.run_for(2000)
    expect(p.locator("#toast")).to_be_hidden()


def test_misslungene_handlung_steht_am_knopf(seite):
    """Der Grund steht bei dem Knopf, der die Handlung ausgelöst hat; unten erscheint nichts. Ist der Knopf weg, bleibt die Meldung unten."""
    s = seite()
    p = s.oeffne("#/hilfe")
    p.evaluate("""async () => {
      const { fehlerAmKnopf } = await import('/js/ui/felder.js'), { el } = await import('/js/dom.js');
      const k = el('button', { type: 'button', id: 'probe', onclick: () => fehlerAmKnopf({ code: 'nicht_gefunden' }) }, 'Probe');
      document.querySelector('#seite').prepend(el('div', { class: 'knopfreihe', id: 'reihe' }, k));
    }""")
    p.locator("#probe").click()
    expect(p.locator("#reihe + .am-knopf[role=alert]")).to_be_visible()
    expect(p.locator("#toast")).to_be_hidden()
    p.locator("#probe").click()
    expect(p.locator(".am-knopf")).to_have_count(1)                                # nie zwei untereinander
    p.evaluate("async () => { document.querySelector('#reihe').remove(); (await import('/js/ui/felder.js')).fehlerAmKnopf({ code: 'nicht_gefunden' }); }")
    expect(p.locator("#toast")).to_be_visible()


def test_grund_des_servers_steht_unter_dem_feld(seite):
    p = seite().oeffne("#/hilfe")
    p.evaluate("""async () => {
      const { felderMarkieren } = await import('/js/ui/meldung.js'), { textFeld } = await import('/js/ui/felder.js');
      document.querySelector('#seite').prepend(textFeld('land', 'Land'));
      felderMarkieren({ land: 'höchstens 2 Zeichen' }, document.querySelector('#seite'));
      felderMarkieren({ land: 'höchstens 2 Zeichen' }, document.querySelector('#seite'));
    }""")
    feld = p.locator("input[name=land]")
    expect(feld).to_be_focused()
    expect(feld).to_have_accessible_description("höchstens 2 Zeichen")
    expect(p.locator(".feldfehler", has_text="höchstens")).to_have_count(1)
    feld.fill("DE")
    expect(p.locator(".feldfehler", has_text="höchstens")).to_have_count(0)


def test_zahl_wird_erst_beim_verlassen_beanstandet(seite):
    p = seite().oeffne("#/hilfe")
    p.evaluate("""async () => { document.querySelector('#seite').prepend((await import('/js/ui/felder.js')).zahlFeld({ name: 'probe', label: 'Betrag' }).knoten); }""")
    feld = p.locator("input[name=probe]")
    feld.press_sequentially("12x")
    expect(p.locator("#fz-probe .feldfehler")).to_have_count(0)
    feld.press("Tab")
    expect(p.locator("#fz-probe .feldfehler")).to_have_count(1)
    feld.fill("12")
    expect(p.locator("#fz-probe .feldfehler")).to_have_count(0)


@pytest.mark.parametrize("adresse,tabelle", [("#/ertraege", "#ertrZuletzt"), ("#/belege?t=alle", ".fr-belege"), ("#/einstellungen/papiere", "table[aria-labelledby=h-pap]")])
def test_tabellen_lassen_sich_sortieren(seite, adresse, tabelle):
    s = seite()
    p = s.oeffne(adresse)
    t = p.locator(tabelle)
    namen = lambda: [x.split("\n")[0].lower() for x in t.locator("tbody th[scope=row]").all_inner_texts()]  # noqa: E731
    t.locator("tbody tr").first.wait_for()
    knopf = t.locator("thead button", has_text=re.compile("^(Papier|Beleg|Wertpapier)")).first
    if knopf.locator("xpath=ancestor::th").get_attribute("aria-sort") != "ascending":                # die Kurse stehen schon nach dem Namen
        knopf.click()
    expect(t.locator("th[aria-sort=ascending]")).to_have_count(1)
    s.ruhig()
    auf = namen()
    t.locator("th[aria-sort=ascending] button").click()
    expect(t.locator("th[aria-sort=descending]")).to_have_count(1)
    s.ruhig()
    assert len(set(auf)) > 1 and auf[0] < namen()[0], (auf[:3], namen()[:3])
    s.sauber()


def test_das_feld_bankkonto_fragt_nach_dem_bankkonto(seite):
    p = seite().oeffne("#/umsaetze")
    p.evaluate("async () => { (await import('/js/ansichten/kontobuchung.js')).kontobuchungDialog({ art: 'einzahlung' }); }")
    expect(p.locator("dialog[open] select[name=konto] option").first).to_have_text("Bankkonto wählen")
