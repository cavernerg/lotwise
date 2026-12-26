"""Jedes Eingabefenster folgt derselben Vorlage (docs/gestaltung.md 6): leer abgeschickt steht an jedem Pflichtfeld ein Satz und der Fokus
im ersten; lehnt der Server ab, steht sein Satz am Feld; sonst bleibt der Fokus am Knopf. Der Knopf nennt die Sache, am Handy füllt das
Fenster den Schirm. Die Liste steht in fenster.py, der Wächter dazu in test_rueckfragen.py. Nur erfundene Daten."""
import json
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.fenster import EINGABEN, RUECKFRAGEN, lage
from tests.oberflaeche.test_einstellungen_klar import DOPPELT
from tests.oberflaeche.test_kaufliste_klar import OHNE_WORT
from tests.oberflaeche.test_richtlinie import SAETZE, lange_saetze

SCHREIBT = re.compile(r".*/api/.*")


def _auf(s, e):
    e.oeffnen(s)
    dlg = s.page.locator("#formular[open]")
    dlg.locator("button.haupt").wait_for()
    s.ruhig()
    if e.vorher:
        e.vorher(s.page)
    return dlg


def _feld(dlg, name):
    return dlg.locator(f"[name='{name}']").first


def _ausfuellen(dlg, e):
    for name, wert in e.ausfuellen.items():
        f = _feld(dlg, name)
        if f.evaluate("n => n.tagName") == "SELECT":
            f.select_option(wert)
        else:
            f.fill(wert)


@pytest.mark.parametrize("e", EINGABEN, ids=lambda e: e.kennung)
def test_eingabefenster_nach_vorlage(browser, tmp_path, e):
    with lage(e.lage, browser, tmp_path) as s:
        p = s.page
        dlg = _auf(s, e)
        senden = dlg.locator(".fuss button.haupt")
        titel = dlg.locator("h2").first
        expect(titel).to_have_text(e.titel)
        expect(dlg).to_have_attribute("aria-labelledby", titel.get_attribute("id"))
        expect(senden).to_contain_text(e.knopf)
        assert senden.inner_text() not in ("Speichern", "Anlegen", "Weiter", "OK", "Übernehmen")
        assert dlg.locator(".fuss button").count() == 2 and "leise" in dlg.locator(".fuss button").first.get_attribute("class")
        for text in dlg.locator("label").all_inner_texts():
            assert "*" not in text and "(leer" not in text, text
        grund = dlg.locator("[name=grund]")
        if grund.count():                                                              # immer das letzte Feld, überall gleich
            assert grund.evaluate("n => n.closest('label').textContent") == "Grund (freiwillig)"
            assert dlg.locator("input, select, textarea").last.get_attribute("name") == "grund"
            assert bool(grund.input_value()) == grund.evaluate("n => !!n.closest('details:not([open])')")
        # am Handy füllt es den Schirm, die Knöpfe stehen unten im Bild
        p.set_viewport_size({"width": 390, "height": 844})
        k = dlg.bounding_box()
        assert (round(k["x"]), round(k["y"]), round(k["width"]), round(k["height"])) == (0, 0, 390, 844)
        expect(senden).to_be_in_viewport(ratio=1)
        assert senden.evaluate("n => getComputedStyle(n).flexGrow") == "0"               # überall gleich breit wie sein Text
        p.set_viewport_size({"width": 1440, "height": 900})
        expect(senden).to_be_in_viewport(ratio=1)
        assert all(h < 60 for h in dlg.locator(".wahlen label").evaluate_all("l => l.map(n => n.offsetHeight)"))      # Antworten stehen in Zeilen
        gesendet = []
        p.route(SCHREIBT, lambda r: r.fallback() if r.request.method == "GET" or "vorschau" in r.request.url or "pruefen=1" in r.request.url else gesendet.append(r))
        if e.pflicht:
            for name in e.leeren:
                _feld(dlg, name).fill("")
            senden.click()
            expect(_feld(dlg, e.pflicht[0])).to_be_focused()
            for name in e.pflicht:
                feld, satz = _feld(dlg, name), dlg.locator(f"[id='fehlt-{name}']")
                expect(satz).to_be_visible()
                assert re.search(r"[.!?]$", satz.inner_text()), satz.inner_text()       # ein ganzer Satz
                assert satz.evaluate("n => getComputedStyle(n).color") == dlg.locator("#esFehlt").evaluate("n => getComputedStyle(n).color")      # rot wie die Zusammenfassung
                expect(feld).to_have_attribute("aria-invalid", "true")
                assert f"fehlt-{name}" in feld.get_attribute("aria-describedby")
            expect(dlg.locator("#esFehlt")).to_be_visible()                             # einmal die Zusammenfassung beim Knopf
            expect(dlg.locator("#esFehlt")).to_be_in_viewport(ratio=1)
            assert gesendet == []
            if e.pflicht[0] in e.ausfuellen:                                            # sobald etwas dasteht, geht der Satz
                _feld(dlg, e.pflicht[0]).fill(e.ausfuellen[e.pflicht[0]])
                expect(dlg.locator(f"[id='fehlt-{e.pflicht[0]}']")).to_have_count(0)
        s.sauber(("422",) if e.kennung == "einlesefrage" else ())        # diese Frage stellt der Server mit einem 422


@pytest.mark.parametrize("e", [*RUECKFRAGEN, *EINGABEN], ids=lambda e: e.kennung)
def test_am_handy_stehen_die_knoepfe_in_einer_reihe(browser, tmp_path, e):
    """Ein langer Knopf bricht in sich um; „Abbrechen“ und die Tat stehen nie versetzt untereinander."""
    with lage(e.lage, browser, tmp_path) as s:
        e.oeffnen(s)
        dlg = s.page.locator("dialog[open]")
        dlg.locator(".fuss button.haupt").wait_for()
        if getattr(e, "vorher", None):
            e.vorher(s.page)
        for breite in (390, 320):
            s.page.set_viewport_size({"width": breite, "height": 844})
            a, b = (k.bounding_box() for k in dlg.locator(".fuss button:visible").all())
            assert abs(a["y"] + a["height"] / 2 - b["y"] - b["height"] / 2) < 2 and a["x"] + a["width"] <= b["x"], (breite, a, b)
            assert a["x"] >= 0 and b["x"] + b["width"] <= breite, (breite, b)


def test_empfaenger_erst_nach_der_wahl(browser, tmp_path):
    """Vor der Wahl des Dienstes ist der Knopf gesperrt, und der Grund steht über ihm."""
    e = next(x for x in EINGABEN if x.kennung == "empfaenger_felder")
    with lage(e.lage, browser, tmp_path) as s:
        e.oeffnen(s)
        dlg = s.page.locator("#formular[open]")
        expect(dlg.locator("button.haupt")).to_be_disabled()
        expect(dlg.locator("button[type=submit]")).to_have_attribute("aria-describedby", "erstDienst")
        expect(dlg.locator("#erstDienst")).to_have_text("Wähle zuerst, wohin die Nachricht gehen soll.")
        e.vorher(s.page)
        expect(dlg.locator("button.haupt")).to_be_enabled()
        expect(dlg.locator("#erstDienst")).to_be_hidden()
        s.sauber()


MERKEN = "() => document.addEventListener('click', e => { if (!e.target.closest('dialog[open]') || !window.AUSLOESER) window.AUSLOESER = e.target.closest('button,a,summary') || window.AUSLOESER; }, true)"
FOKUS = """() => { const n = document.activeElement, d = document.querySelector('dialog[open]'), r = n.getBoundingClientRect(), c = getComputedStyle(n);
  if (!d || !d.contains(n) || n === d) return null;
  const alle = [...d.querySelectorAll('*')], mitte = document.elementFromPoint(r.x + r.width / 2, r.y + Math.min(r.height / 2, 20));
  return { platz: alle.indexOf(n), was: n.outerHTML.slice(0, 120), rahmen: c.outlineStyle !== 'none' && parseFloat(c.outlineWidth) >= 2, frei: !!mitte && (n.contains(mitte) || mitte.contains(n) || !!mitte.closest('label')),
    titel: n.matches('h2') }; }"""


@pytest.mark.parametrize("e", [*RUECKFRAGEN, *EINGABEN], ids=lambda e: e.kennung)
def test_nur_mit_der_tastatur(browser, tmp_path, e):
    """Tab geht jedes Fenster von oben nach unten durch, der Fokus ist immer zu sehen, Escape schließt, und der Fokus steht wieder davor."""
    with lage(e.lage, browser, tmp_path) as s:
        p = s.page
        p.add_init_script(f"({MERKEN})()")
        e.oeffnen(s)
        dlg = p.locator("dialog[open]")
        dlg.locator(".fuss button.haupt").wait_for()
        s.ruhig()
        weg = [p.evaluate(FOKUS)]
        assert weg[0], "der Fokus steht nicht im Fenster"
        for taste, richtung in (("Tab", 1), ("Shift+Tab", -1)):
            for _ in range(60):
                p.keyboard.press(taste)
                da = p.evaluate(FOKUS)
                if da is None or (da["platz"] - weg[-1]["platz"]) * richtung <= 0 and da["platz"] != weg[-1]["platz"]:
                    break                                                               # am Ende verlässt der Fokus das Fenster oder beginnt von vorn
                assert da["rahmen"] and da["frei"], da
                weg.append(da)
        haupt = dlg.locator(".fuss button.haupt")
        if haupt.is_enabled():
            assert any("haupt" in w["was"] for w in weg), weg
        if p.locator("#erkl-blase:visible").count():
            p.keyboard.press("Escape")                                                  # eine offene Erklärung schließt zuerst nur sich selbst
            expect(dlg).to_have_count(1)
        p.evaluate("() => { window.ZU = false; document.addEventListener('close', () => { window.ZU = true; }, { capture: true, once: true }); }")
        p.keyboard.press("Escape")
        expect(dlg).to_have_count(0)
        p.wait_for_function("() => window.ZU")                                          # das Ereignis kommt einige Millisekunden nach dem Schließen; erst darin geht der Fokus zurück
        s.ruhig()
        ziel = p.evaluate("() => ({ da: !window.AUSLOESER || document.activeElement !== document.body, selbst: !window.AUSLOESER || !AUSLOESER.isConnected || !AUSLOESER.checkVisibility() || AUSLOESER === document.activeElement, was: document.activeElement.outerHTML.slice(0, 150) })")
        assert ziel["da"] and ziel["selbst"], ziel


@pytest.mark.parametrize("e", [e for e in EINGABEN if e.server], ids=lambda e: e.kennung)
def test_abgelehnt_steht_am_feld(browser, tmp_path, e):
    with lage(e.lage, browser, tmp_path) as s:
        p = s.page
        dlg = _auf(s, e)
        if e.vorher and e.vorher.__name__ == "_bestimmte":
            dlg.locator("input[name=wem][value=alle]").check()
        _ausfuellen(dlg, e)
        s.ruhig()
        senden, wartend, antworten = dlg.locator(".fuss button.haupt"), [], [
            (500, {"fehler": {"code": "intern", "text": "Interner Fehler."}}),
            (422, {"fehler": {"code": "regel", "text": "Bitte prüfen.", "felder": {e.server[0]: "passt so nicht"}}})]
        p.route(SCHREIBT, lambda r: r.fallback() if r.request.method == "GET" or "vorschau" in r.request.url or "pruefen=1" in r.request.url else wartend.append(r))
        ruhe = senden.inner_text()
        for status, inhalt in antworten:
            senden.focus()
            p.keyboard.press("Enter")
            expect(senden).to_have_attribute("aria-disabled", "true")
            expect(senden).to_have_text(re.compile("^(Wird|Werden) .* …$"))              # sagt, was geschieht, und bleibt fokussiert
            expect(senden).to_be_focused()
            p.keyboard.press("Enter")                                                  # ein zweites Mal sendet nicht noch einmal
            p.wait_for_function("() => document.documentElement.dataset.anfragen")
            p.evaluate("() => new Promise(r => setTimeout(r, 100))")
            assert len(wartend) == 1
            wartend.pop().fulfill(status=status, content_type="application/json", body=json.dumps(inhalt))
            expect(senden).not_to_have_attribute("aria-disabled", "true")
            expect(senden).to_have_text(ruhe)
            if status == 500:
                expect(dlg.locator(".fehlerband")).to_be_in_viewport()
                expect(senden).to_be_focused()
        feld = _feld(dlg, e.server[1])
        expect(dlg.locator(f"[id='fehlt-{e.server[1]}']")).to_have_text("Passt so nicht.")
        expect(feld).to_be_focused()
        expect(feld).to_have_attribute("aria-invalid", "true")
        expect(dlg.locator(".fehlerband")).to_have_count(0)                             # der Satz steht nur am Feld
        for name, wert in e.ausfuellen.items():
            expect(_feld(dlg, name)).to_have_value(wert)
        s.sauber(erlaubt=("422", "500"))


def test_enter_speichert_im_eingabefenster(browser, tmp_path):
    """Nur Rückfragen sperren Enter; in einem Eingabefenster speichert es, auch aus dem zugeklappten Grund heraus."""
    e = next(x for x in EINGABEN if x.kennung == "kaufpreis")
    with lage(e.lage, browser, tmp_path) as s:
        dlg = _auf(s, e)
        expect(_feld(dlg, "einstand")).to_be_focused()
        _feld(dlg, "einstand").fill("1.900,00")
        dlg.locator("summary", has_text="Weitere Angaben").click()
        _feld(dlg, "grund").press("Enter")
        s.page.locator("#toast", has_text="Kaufpreis gespeichert").wait_for()
        s.sauber()


def text_maengel(p):
    """Zu lange Sätze (test_richtlinie: höchstens zwölf Wörter, ein Satz je Absatz), Überschriften, die nur ihren Knopf wiederholen, und
    Zahlen, die am Handy ohne ihr Wort dastehen: dieselben Prüfungen wie auf den Seiten."""
    p.evaluate("() => document.querySelectorAll('dialog[open] details').forEach(d => { d.open = true; })")
    im_fenster = lambda js: p.evaluate(js.replace("'#seite'", "'dialog[open]'").replace("#seite", "dialog[open]"))        # noqa: E731
    aus = [f"zu lang: {x}" for x in lange_saetze(im_fenster(SAETZE))] + [f"Überschrift wie Knopf: {x}" for x in im_fenster(DOPPELT) if x not in fenstertitel(p)]
    p.set_viewport_size({"width": 390, "height": 844})
    return aus + [f"ohne Wort: {x}" for x in im_fenster(OHNE_WORT)]


def fenstertitel(p):
    """Der Titel des Fensters nennt seine Sache, der Knopf im Fuß die Tat; bei „Nutzer anlegen“ ist das dasselbe Wort, mit den Feldern dazwischen."""
    return [t.lower().rstrip("?") for t in p.locator("dialog[open] h2").all_inner_texts()]


@pytest.mark.parametrize("e", [*RUECKFRAGEN, *EINGABEN], ids=lambda e: e.kennung)
def test_jedes_fenster_ist_kurz_und_beschriftet(browser, tmp_path, e):
    with lage(e.lage, browser, tmp_path) as s:
        e.oeffnen(s)
        s.page.locator("dialog[open] .fuss button.haupt").wait_for()
        s.ruhig()
        assert text_maengel(s.page) == []


def test_leeres_neues_passwort_sagt_was_fehlt(browser, tmp_path):
    e = next(x for x in EINGABEN if x.kennung == "passwort")
    with lage(e.lage, browser, tmp_path) as s:
        dlg = _auf(s, e)
        dlg.locator(".fuss button.haupt").click()
        expect(dlg.locator("#fehlt-neu")).to_have_text("Gib ein neues Passwort ein.")
        assert dlg.inner_text().count("Mindestens 12 Zeichen") == 1
        _feld(dlg, "neu").fill("kurz")
        dlg.locator(".fuss button.haupt").click()
        expect(dlg.locator("#fehlt-neu")).to_contain_text("12 Zeichen")


def test_zuordnung_nennt_ihr_ergebnis_am_knopf(browser, tmp_path):
    """Hängt etwas daran, sagt es das Fenster; der Knopf nennt das Ergebnis, und ein Druck darauf ist die Antwort."""
    e = next(x for x in EINGABEN if x.kennung == "zuordnung")
    with lage(e.lage, browser, tmp_path) as s:
        p, gesendet = s.page, []

        def antwort(r):
            if r.request.method != "PUT":
                r.fallback()
                return
            d = json.loads(r.request.post_data)
            if "vorschau" not in r.request.url:
                gesendet.append(d)
            if d.get("trotzdem"):
                r.fulfill(json={"belege": 2, "buchungen": 1})
            else:
                r.fulfill(status=409, json={"fehler": {"code": "konflikt", "grund": "zuordnung_hat_folgen", "text": "x", "trotzdem_moeglich": True, "belege": 2, "buchungen": 1,
                                                        "hindernisse": [{"buchung_id": 10, "grund": "handeingabe"}]}})
        p.route(re.compile(r".*/api/einlesen/zuordnungen/.*"), antwort)
        dlg = _auf(s, e)
        senden = dlg.locator(".fuss button.haupt")
        expect(senden).to_have_text("Zuordnung speichern")
        _feld(dlg, "ziel").select_option("")
        expect(senden).to_have_text(re.compile("^Nummer .* nicht verwenden$"))
        expect(dlg).to_contain_text("Daran hängt noch etwas")
        expect(dlg.locator("input[type=checkbox]")).to_have_count(0)
        senden.click()
        p.locator("#toast", has_text="Zuordnung geändert").wait_for()
        assert [d["trotzdem"] for d in gesendet] == [True]
        s.sauber(erlaubt=("409",))


def test_storno_von_hand_oeffnet_die_maske(browser, tmp_path):
    with lage("frage:eingang_ohne_beleg/storno_ohne_original", browser, tmp_path) as s:
        p = s.oeffne(f"#/belege?t=pruefen&p={s.frage}")
        s.aufklappen("#trotzdem-jetzt")                                         # die Frage wartet auf den stornierten Beleg
        p.locator("#pfall").get_by_role("button", name=re.compile("[Vv]on Hand eintragen")).first.click()
        expect(p.locator("#formular[open] select[name=art]")).to_be_visible()
        s.sauber()
