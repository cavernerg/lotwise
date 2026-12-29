"""Einstellungen, Mein Konto und der Rahmen sagen, was sie tun: die Importvorschau zeigt am Handy jede Zahl mit ihrem Wort, die Anmeldung
mit Passwort lässt sich nur abschalten, wenn noch jemand hineinkommt, Benachrichtigungen gibt es einmal, und über keinem Knopf steht
dasselbe Wort noch einmal als Überschrift. Alles erfunden."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.seiten import PAPIER, SEITEN

SCHMAL = pytest.mark.parametrize("breite", [390, 320])
VORSCHAU = SEITEN["importvorschau"]


# --- Importvorschau -------------------------------------------------------------------------------------------------
@SCHMAL
def test_importvorschau_am_handy_ohne_schieben(seite, breite):
    """Jede Zelle liegt ganz im Bild, Betrag und Zeile tragen ihr Wort, das Ergebnis steht über der Art."""
    s = seite(breite)
    p = s.oeffne(VORSCHAU)
    z = p.locator("#importVorschau tbody tr").first
    r = z.evaluate("""z => { const o = {}; for (const [k, t] of [['ergebnis', /schon gebucht|neu/], ['art', /Einzahlung/], ['konto', /^Tagesgeld$/], ['tag', /05\\.01\\.2026/], ['betrag', /1\\.000,00/]]) {
        const c = [...z.cells].find(c => t.test(c.textContent)), b = c.getBoundingClientRect(); o[k] = { l: b.left, r: b.right, o: b.top, wort: c.dataset.wort || '' }; } return o; }""")
    assert all(x["l"] >= 0 and x["r"] <= breite for x in r.values()), r
    assert r["betrag"]["wort"] == "Betrag"
    assert r["ergebnis"]["o"] < r["art"]["o"] < r["konto"]["o"] and r["betrag"]["l"] > r["art"]["l"], r
    assert p.locator("#importVorschau .tab-scroll").evaluate("n => n.scrollWidth <= n.clientWidth")
    haken = z.locator("label").bounding_box()
    assert haken["width"] >= 44 and haken["height"] >= 44, haken
    s.sauber()


@SCHMAL
def test_schmale_zeilen_brechen_an_der_richtigen_stelle(seite, breite):
    """Kein Strich ohne Spaltenkopf, der Name behält neben einem alten Kurs seinen Platz, und Steuern und Betrag stehen in einer Zeile."""
    s = seite(breite)
    p = s.oeffne(VORSCHAU)
    unlesbar = p.locator("#importVorschau tbody tr", has_text="nicht lesbar")
    expect(unlesbar).to_have_count(1)
    assert not [t for t in unlesbar.inner_text().split("\n") if t.strip() in ("–", "-")], unlesbar.inner_text()
    p = s.oeffne("#/einstellungen/papiere")
    turbo = p.locator("table[aria-labelledby=h-pap] tbody tr", has_text="Turbo Long")
    name, zeile = turbo.locator("th").bounding_box(), turbo.bounding_box()
    assert name["width"] >= zeile["width"] * 0.45, (name, zeile)
    p = s.oeffne(PAPIER)
    s.aufklappen("#h-pv .k-knopf")                                   # zugeklappt hat der Text gar kein Rechteck
    steuern = p.locator("table.schmal th .nw", has_text=re.compile("Steuern|Stück"))
    assert steuern.count() >= 4
    assert steuern.evaluate_all("l => l.every(n => n.getClientRects().length === 1)")
    s.sauber()


def test_importvorschau_sagt_tag(seite):
    p = seite().oeffne(VORSCHAU)
    koepfe = p.locator("#importVorschau thead th").all_inner_texts()
    assert "Tag" in koepfe and "Datum" not in koepfe, koepfe


# --- Anmeldung mit Passwort -----------------------------------------------------------------------------------------
ERST = "Abschalten geht erst, wenn ein Verwalter mit SSO verknüpft ist."
DANN = "Abgeschaltet geht die Anmeldung nur noch über SSO."


@pytest.mark.parametrize("breite", [1440, 390])
def test_passwort_anmeldung_ohne_verwalter_mit_sso_gesperrt(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/konten")
    bereich = p.locator("section[aria-labelledby=h-lokal]")
    expect(bereich.locator("input[name=lokal]")).to_be_disabled()
    expect(bereich).to_contain_text(ERST)
    assert "niemand mehr hinein" not in p.locator("#seite").inner_text()
    s.ersatz.konto["sso"] = True
    p = s.oeffne("#/konten")
    expect(bereich.locator("input[name=lokal]")).to_be_enabled()
    expect(bereich).to_contain_text(DANN)
    expect(bereich).not_to_contain_text(ERST)
    bereich.locator("input[name=lokal]").click()
    expect(p.locator("#toast")).to_contain_text("Anmeldung mit Passwort ist aus.")
    s.ersatz.konto["gesperrt"] = True                                # ein gesperrter Verwalter lässt niemanden hinein
    p = s.oeffne("#/konten")
    expect(bereich.locator("input[name=lokal]")).to_be_disabled()
    s.sauber()


# --- Benachrichtigungen ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("breite", [1440, 390])
def test_benachrichtigungen_nur_in_den_einstellungen(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/mehr")
    p.locator("#seite").get_by_role("link", name="Benachrichtigungen").click()
    expect(p.locator("#h-ruhe")).to_be_visible()
    assert p.url.endswith("#/einstellungen/benachrichtigungen"), p.url
    p = s.oeffne("#/meldungen")                                      # Adresse von früher
    assert p.url.endswith("#/einstellungen/benachrichtigungen"), p.url
    if breite > 500:
        expect(p.locator(".es-reiter a[aria-current=page]")).to_have_text("Benachrichtigungen")
    else:
        expect(p.locator("#seite a.zurueck")).to_contain_text("Alle Einstellungen")
    s.sauber()


def test_woerter_der_benachrichtigungen(seite):
    s = seite()
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    text = p.locator("#seite").inner_text()
    for t in ("Nachrichten bündeln (Minuten)", "Höchstens am Tag, je Empfänger", "Benachrichtigungen pausieren"):
        assert t in text, t
    assert "Alle Benachrichtigungen aus" not in text
    wort = p.locator("#h-server .wort")
    expect(wort).to_have_text("Erlaubte eigene Server")
    wort.click()
    expect(p.locator("#erkl-blase, .erkl-blase").first).to_contain_text("in deinem eigenen Netz")
    s.sauber()


# --- Nutzer, Überschriften ------------------------------------------------------------------------------------------
def test_nutzer_verwalten_sagt_verwalten(seite):
    p = seite().oeffne("#/konten")
    zeile = p.locator("#seite tbody tr", has_text="lena")
    expect(zeile.get_by_role("button", name="Verwalten: lena")).to_have_text("Verwalten")


# Überschrift und Bedienelement mit demselben Wort: im Abschnitt derselben Überschrift, ohne Fenster und ohne Zugeklapptes
DOPPELT = r"""() => { const rein = t => t.replace(/[\s…›‹]+/g, ' ').trim().toLowerCase(), aus = [];
  const sicht = n => { const k = n.cloneNode(true); k.querySelectorAll('.erkl-text,.vh,.nur-vorlesen').forEach(x => x.remove()); return rein(k.textContent); };
  for (const h of document.querySelectorAll('#seite :is(h2,h3)')) { if (!h.checkVisibility()) continue;
    const wort = sicht(h), ort = h.closest('section') || h.parentElement;
    const tun = [...ort.querySelectorAll('button,a,label.schalter')].filter(b => b.checkVisibility() && !h.contains(b));
    for (const b of tun) if (sicht(b) === wort) aus.push(wort);
    const rest = [...ort.children].filter(n => n !== h && n.checkVisibility());
    if (rest.length === 1 && rest[0].matches('button,a,label.schalter') && wort.split(' ').every(w => sicht(rest[0]).split(' ').includes(w))) aus.push(wort + ' / ' + sicht(rest[0]));
    if (h.matches('h2') && ort.querySelector('h3') && ort.querySelector('.leere-ansicht h3') && rest.length === 1) aus.push(wort + ' über leerer Ansicht'); }
  return aus; }"""


@pytest.mark.parametrize("breite", [1440, 390])
def test_keine_ueberschrift_wiederholt_ihren_knopf(seite, breite):
    s = seite(breite)
    funde = {}
    for name, adresse in SEITEN.items():
        p = s.oeffne(adresse)
        if f := p.evaluate(DOPPELT):
            funde[name] = f
    assert not funde, funde


def test_mein_konto_hat_eine_anmeldung(seite):
    s = seite()
    p = s.oeffne("#/konto")
    a = p.locator("section[aria-labelledby=h-anmeldung]")
    expect(a.locator("h2")).to_have_text("Anmeldung")
    for t in ("Passwort ändern", "Mit Authelia verknüpfen", "Abmelden"):
        expect(a.get_by_role("button", name=t)).to_be_visible()
    expect(p.locator("#seite").get_by_role("link", name="Nutzer verwalten")).to_be_visible()
    assert "Nutzer verwalten" not in p.locator("#seite h2").all_inner_texts()
    s.sauber()


# --- Rahmen ---------------------------------------------------------------------------------------------------------
def test_hilfe_steht_links_ueber_mein_konto(seite):
    s = seite()
    p = s.oeffne("#/belege")
    hilfe, konto = p.locator(".rail").get_by_role("link", name="Hilfe"), p.locator("#kontoBtn")
    expect(hilfe).to_be_visible()
    assert hilfe.bounding_box()["y"] < konto.bounding_box()["y"]
    hilfe.click()
    expect(p.locator("#seite h1")).to_have_text("Hilfe")
    expect(hilfe).to_have_attribute("aria-current", "page")
    konto.click()
    expect(p.locator("#kontoMenue").get_by_role("link", name="Hilfe")).to_have_count(0)       # nicht zweimal
    s.sauber()


def test_konto_eintrag_zeigt_den_namen(seite):
    s = seite()
    p = s.oeffne("#/belege")
    p.evaluate("""async () => { (await import('/js/ui/rahmen.js')).KONTO.name = 'Lena'; dispatchEvent(new Event('lotwise:glocke')); }""")
    expect(p.locator("#kontoBtn")).to_have_text("Lena")
    p.evaluate("""async () => { (await import('/js/ui/rahmen.js')).KONTO.name = ''; (await import('/js/daten.js')).STATUS.entwicklung = false; dispatchEvent(new Event('lotwise:glocke')); }""")
    expect(p.locator("#kontoBtn")).to_have_text("Mein Konto")                       # solange der Name nicht da ist
    expect(p.locator("#kontoBtn")).to_have_attribute("aria-label", "Mein Konto")
    p.locator("#kontoBtn").click()
    p.locator("#kontoMenue").get_by_role("link", name="Mein Konto").click()
    expect(p.locator("#seite h1")).to_have_text("Mein Konto")


@pytest.mark.parametrize("breite", [1440, 390])
def test_stand_der_zahlen_wichtigstes_zuerst(seite_konto, breite):
    s = seite_konto(breite)
    p = s.oeffne("#/mehr")
    zeichen = [t.strip()[0] for t in p.locator(".es-stand li").all_inner_texts()]
    rang = {"!": 0, "i": 1, "✓": 2}
    assert "!" in zeichen and "i" in zeichen
    assert [rang[z] for z in zeichen] == sorted(rang[z] for z in zeichen), zeichen
    assert not [t for t in p.locator(".es-stand li").all_inner_texts() if re.match(r"\S\s*ZZ\w{10}|.*\n\s*ZZ\w{10}", t)]     # die Nummer steht nie vorn
    s.sauber()


# --- Schreibweisen und Kleines --------------------------------------------------------------------------------------
def test_kopf_der_depots_heisst_art(seite):
    p = seite().oeffne("#/einstellungen/depots")
    assert p.locator(".es-depots thead th").first.inner_text() == "Art"


def test_letzter_abruf_noch_nie(seite):
    s = seite()
    s.page.route(re.compile(r".*/api/status$"), lambda r: r.fulfill(json=(lambda d: {**d, "kurse": {**d["kurse"], "letzter_lauf": None}})(r.fetch().json())))
    p = s.oeffne("#/einstellungen/ueber")
    expect(p.locator("section[aria-labelledby=h-stand-daten] dl > div", has_text="Letzter Abruf").locator("dd")).to_have_text("noch nie")


def test_gesamtexport_ist_erklaert(seite):
    p = seite().oeffne("#/einstellungen/daten")
    knopf = p.locator("#import-export").get_by_role("link", name="Gesamtexport laden")
    knopf.hover()
    expect(p.locator(".erkl-blase").first).to_contain_text("alles")


def test_hilfe_zaehlt_beide_dividenden_gleich(seite):
    p = seite().oeffne("#/hilfe")
    zeilen = p.locator(".hf-beispiel").nth(1).locator("tbody tr", has_text=re.compile("März|Juni"))
    expect(zeilen).to_have_count(2)
    for i, t in enumerate(("+12,00", "+13,00")):
        expect(zeilen.nth(i)).to_contain_text(t)
        expect(zeilen.nth(i).locator(".pos")).to_have_count(1)


def test_verweis_beleg_ansehen_wo_platz_ist(seite):
    s = seite()
    p = s.oeffne(PAPIER)
    texte = set(p.locator("#seite table a[href*='/api/dokumente/']:visible").all_inner_texts())
    assert texte == {"Beleg ansehen"}, texte
    p = s.oeffne("#/ertraege")
    assert set(p.locator("#seite table a[href*='/api/dokumente/']:visible").all_inner_texts()) == {"Beleg ansehen"}
    s.sauber()


# --- Änderungen der KI-Programme ------------------------------------------------------------------------------------
@pytest.mark.parametrize("breite", [1440, 390])
def test_ki_aenderung_ist_eine_zeile_in_der_vergangenheit(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/einstellungen/mcp")
    zeilen = p.locator("#kiVerlauf tbody tr")
    expect(zeilen).to_have_count(2)
    erste, zweite = zeilen.nth(0).inner_text(), zeilen.nth(1).inner_text()
    assert "1 Buchung angelegt" in erste and "Buchung anlegen" not in erste, erste
    assert "2 Belege hochgeladen" in zweite and "Beleg hochladen" not in zweite, zweite
    expect(zeilen.nth(0).get_by_role("link", name="Kauf Polarstern Software Inc. vom 10.03.2026")).to_be_visible()
    expect(zeilen.nth(1).locator(".es-ki-ziele > span")).to_have_text(["Gebühr vom 11.03.2026", "Buchung (gelöscht)"])      # ohne Papier kein Verweis; gelöscht nur, was fehlt
    hoch = [b["y"] + b["height"] / 2 for b in zeilen.nth(1).locator(".es-ki-ziele > *").evaluate_all("l => l.map(n => { const r = n.getBoundingClientRect(); return { y: r.y, height: r.height }; })")]
    reihen = {round(h / 6) for h in hoch}
    assert breite == 390 or len(reihen) < len(hoch), hoch              # nicht jedes in seiner eigenen Zeile; am Handy füllt ein Dateiname eine ganze
    s.sauber()
