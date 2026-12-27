"""Jede Rückfrage folgt derselben Vorlage (docs/gestaltung.md 6): Titel als Frage, der Gegenstand in eigener Zeile, Folge, ob es sich
zurücknehmen lässt, Fokus auf „Abbrechen“, Enter im Feld löst nichts aus, der Knopf nennt die Tat. Die Liste steht in fenster.py; der
Wächter liest den Quelltext: ein neues Fenster ohne Vorlage oder ohne Eintrag wird rot. Nur erfundene Daten."""
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.conftest import unterwegs
from tests.oberflaeche.fenster import EINGABEN, RUECKFRAGEN, lage

JS = Path(__file__).parents[2] / "oberflaeche" / "js"
SCHREIBT = re.compile(r".*/api/.*")
# Jedes Fenster öffnet maske.js; „Eingaben verwerfen?“ steht in dialogschutz.js, das auch showModal umhüllt
EIGENE_HUELLE = {"dialogschutz.js", "maske.js"}
# Löschen mit einem Klick: ganz zurückzunehmen, die Meldung hat „Rückgängig“ (test_ein_klick.py), oder es ist selbst eine Rücknahme
SOFORT = {"aktionen.js:buchungZurueck", "aktionen.js:handkursLoeschen", "aktionen.js:buchungZuruecknehmen", "einordnen.js:regelnDialog", "meldungen.js:regelLoeschen",
          "konto.js:hinweiseTafel", "kontobuchung.js:ausserKraft", "kontobuchung.js:weg"}       # „Gelesen“ löscht nur den Hinweis


def _stellen(muster):
    """Datei:Funktion jeder Stelle im Quelltext, an der das Muster steht (Funktion auf oberster Ebene)."""
    aus = []
    for f in sorted(JS.rglob("*.js")):
        funktion = "-"
        for zeile in f.read_text(encoding="utf-8").splitlines():
            m = re.match(r"(?:export )?(?:async )?(?:function|const) (\w+)", zeile)
            funktion = m.group(1) if m else funktion
            if re.search(muster, zeile) and not re.match(r"\s*(//|import|export (async )?function (formDialog|rueckfrage)\b)", zeile):
                aus.append(f"{f.name}:{funktion}")
    return aus


def test_waechter_jede_rueckfrage_steht_in_der_liste():
    assert set(_stellen(r"\brueckfrage\(")) - {"aktionen.js:rueckfrage"} == {r.ort for r in RUECKFRAGEN}


def test_waechter_jedes_eingabefenster_steht_in_der_liste():
    eigene = {"eingabe.js", "einordnen.js"}                     # diese Hüllen bauen ihr Formular selbst
    da = set(_stellen(r"\bformDialog\(")) - {"aktionen.js:rueckfrage"}
    assert da <= {e.ort for e in EINGABEN}, "neues Fenster: in fenster.py eintragen"
    assert {e.ort for e in EINGABEN if e.ort.split(":")[0] not in eigene} <= da


def test_waechter_kein_fenster_an_den_bausteinen_vorbei():
    assert {x.split(":")[0] for x in _stellen(r"\.showModal\(|\.showModal\b.*=>")} <= EIGENE_HUELLE


def test_waechter_keine_frage_als_eingabefenster():
    """Ein Titel mit Fragezeichen gehört in `rueckfrage`; jedes Eingabefenster steht mit seinem Titel in der Liste."""
    assert [e.ort for e in EINGABEN if e.titel.endswith("?")] == []
    text = (JS / "ansichten" / "aktionen.js").read_text(encoding="utf-8")
    kopf = text[text.index("export function rueckfrage("):]
    assert "formDialog({" in kopf[:kopf.index("\n}\n")]         # ein Baustein auf dem anderen, keine zweite Hülle


def test_waechter_loeschen_fragt_oder_laesst_sich_zuruecknehmen():
    da = {x for x in _stellen(r"'DELETE'") if x.split(":")[0] not in {"pruefung.js", "fragen.js"}}
    assert da - SOFORT <= {r.ort for r in RUECKFRAGEN}, "neues Löschen: rueckfrage() oder „Rückgängig“ mit Test"


# Danach ist etwas weg, das niemand wiederherstellen kann; nur dort steht der Warnsatz
WEG = {"beleg_loeschen", "depot", "nutzer_loeschen", "empfaenger", "hinnehmen", "konten_vereinen"}
WARNUNG = "Das lässt sich nicht rückgängig machen."


@pytest.mark.parametrize("r", RUECKFRAGEN, ids=lambda r: r.kennung)
def test_gewarnt_wird_nur_vor_echtem_verlust(browser, tmp_path, r):
    with lage(r.lage, browser, tmp_path) as s:
        r.oeffnen(s)
        dlg = s.page.locator(r.dialog + "[open]")
        text = dlg.locator(".rf-zurueck").inner_text()
        assert (WARNUNG in text) == (r.kennung in WEG), text
        if r.kennung == "hinnehmen":
            expect(dlg.locator(".rf-folge")).to_have_text(re.compile(r"^[\d.,]+ Stück laut Bank, [\d.,]+ in Lotwise\. "))
        if r.kennung == "laut_beleg":
            expect(dlg.locator(".rf-folge")).to_have_text(re.compile(r"^Der Beleg sagt 36,99.€, errechnet sind "))


@pytest.mark.parametrize("r", RUECKFRAGEN, ids=lambda r: r.kennung)
def test_rueckfrage_nach_vorlage(browser, tmp_path, r):
    with lage(r.lage, browser, tmp_path) as s:
        p = s.page
        r.oeffnen(s)
        dlg = p.locator(r.dialog + "[open]")
        ab, tat = dlg.get_by_role("button", name="Abbrechen"), dlg.locator("button[type=submit]")
        expect(ab).to_be_focused()
        titel = dlg.locator("h2")
        expect(titel).to_have_text(r.frage)
        expect(dlg).to_have_attribute("aria-labelledby", titel.get_attribute("id"))            # vorgelesen wird die Frage
        gegenstand = dlg.locator(".rf-gegenstand")
        expect(gegenstand).to_have_count(1)
        assert re.search(r.gegenstand, gegenstand.inner_text().strip()), gegenstand.inner_text()
        expect(dlg.locator(".rf-folge")).to_have_count(1)
        expect(dlg.locator(".rf-zurueck")).to_have_count(1)
        assert dlg.locator(".rf-bleibt").count() <= 1
        ordnung = dlg.locator("h2, .rf-gegenstand, .rf-folge, .rf-zurueck, .rf-bleibt, .fuss").evaluate_all("l => l.map(n => n.className.replace('rf-', '') || 'titel')")
        assert ordnung == [x for x in ["titel", "gegenstand", "folge", "zurueck", "bleibt", "fuss"] if x in ordnung]
        text = dlg.inner_text()
        assert text.count(r.frage) == 1 and "Konto löschen" not in text
        knoepfe = [k for k in dlg.locator(".fuss button").all_inner_texts()]
        assert knoepfe == ["Abbrechen", r.tat]
        # Enter im Feld löst nichts aus
        gesendet = []
        p.route(SCHREIBT, lambda a: a.fallback() if a.request.method == "GET" else gesendet.append(a))         # bleibt ohne Antwort
        assert tuple(dlg.locator("input.feld").evaluate_all("l => l.map(n => n.name)")) == r.felder
        for name in r.felder:
            feld = dlg.locator(f"[name={name}]")
            if name == "grund":
                assert feld.input_value() == ""
                assert feld.evaluate("n => n.closest('label').textContent") == "Grund (freiwillig)"
            feld.fill(r.ausfuellen.get(name, "Erfunden"))
            feld.press("Enter")
        expect(tat).to_have_text(r.tat)
        assert gesendet == []
        # und mit der Tastatur geht es über den Knopf, der dann sagt, was geschieht
        if r.haken:
            expect(tat).to_be_disabled()
            dlg.locator("input[name=bestaetigt]").focus()
            p.keyboard.press("Space")
            expect(tat).to_be_enabled()
        if r.api:
            tat.focus()
            p.keyboard.press("Enter")
            expect(tat).to_have_text(r.wartet)
            expect(tat).to_have_attribute("aria-disabled", "true")
            expect(tat).to_be_focused()
            unterwegs(p, gesendet)
            p.keyboard.press("Enter")
            p.wait_for_timeout(100)                                            # käme eine zweite, wäre sie jetzt da
            assert len(gesendet) == 1
        else:
            with p.expect_download():
                tat.click()
            expect(dlg).to_have_count(0)
        s.sauber(("409",) if r.kennung in ("ein_beleg", "storno") else ())


@pytest.mark.parametrize("r", [r for r in RUECKFRAGEN if r.ausfuellen], ids=lambda r: r.kennung)
def test_was_man_eintippen_muss_steht_am_feld(browser, tmp_path, r):
    with lage(r.lage, browser, tmp_path) as s:
        r.oeffnen(s)
        dlg = s.page.locator(r.dialog + "[open]")
        name = next(iter(r.ausfuellen))
        dlg.locator("button[type=submit]").click()
        feld = dlg.locator(f"[name={name}]")
        expect(feld).to_be_focused()
        expect(feld).to_have_attribute("aria-invalid", "true")
        expect(dlg.locator(f"#fehlt-{name}")).to_be_visible()
        s.sauber()
