"""„Rückgängig“ in der Meldung nach einer Antwort auf „Belege“: Danach gilt der Stand vor der Antwort, dieselbe Frage steht
wieder offen da und hat den Fokus. Über alle Fragearten, die sich im Muster mit zwei Depots stellen. Nur erfundene Daten."""
import contextlib
import re
import sqlite3

import pytest
from playwright.sync_api import expect

import muster_server as ms
from tests import fragen_muster as F
from tests.oberflaeche import zwei_depots as Z
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_zwei_depots_echt import _laden, zwei  # noqa: F401  (Fixture)

pytestmark = pytest.mark.frist(600)


def _stand(s):
    """Wirksame Buchungen und offene Fragen, wie sie die Schnittstelle nennt."""
    b = sorted((x["id"], x["art"], x["isin"], x["datum"], x["stueck"], x["netto"], x["einstand_quelle"]) for x in s.ersatz.echt("/api/buchungen")["buchungen"] if x["aktiv"])
    return b, sorted((p["id"], p["art"], p["unterart"], p["text"]) for p in s.ersatz.echt("/api/pruefliste")["pruefpunkte"])


def _nachlauf_fertig(s, seite):
    """Nach der letzten Antwort laufen wartende Belege im Hintergrund weiter; die Seite kennt danach denselben Stand wie der Server."""
    for _ in range(60):
        s.ruhig()
        st = s.ersatz.echt("/api/status")
        if not st["belege"]["wartend"] and seite.evaluate("import('/js/daten.js').then(m => m.D && m.D.datenstand)") == st["datenstand"]:
            return
        seite.wait_for_timeout(500)
    raise AssertionError((st['datenstand'], st['belege'], seite.evaluate("import('/js/daten.js').then(m => [m.D && m.D.datenstand, m.STATUS.datenstand])"), seite.url))


def _hin_und_zurueck(s, p, klick):
    seite = s.oeffne(f"#/belege?t=pruefen&p={p['id']}")
    titel = seite.locator("#h-frage")
    expect(seite.locator("#pfall .fr-links").first).to_be_visible()
    _nachlauf_fertig(s, seite)
    text, vorher = titel.inner_text(), _stand(s)
    klick(seite)
    meldung = seite.locator("#toast", has_text="Erledigt")
    try:
        meldung.wait_for(timeout=20000)
    except Exception:
        raise AssertionError((p["art"], p["unterart"], seite.locator("#pfall").inner_text(), seite.locator("#toast").inner_text())) from None
    s.ruhig()
    assert p["id"] not in [x[0] for x in _stand(s)[1]]
    knopf = meldung.get_by_role("button", name="Rückgängig")
    if not knopf.count():
        _nachlauf_fertig(s, seite)
        return False
    knopf.click()
    expect(seite.locator("#toast")).to_contain_text(re.compile("Zurückgenommen|wieder geöffnet"))
    expect(titel).to_have_text(text)
    expect(titel).to_be_focused()
    _nachlauf_fertig(s, seite)
    assert _stand(s) == vorher, p
    expect(titel).to_be_focused()                                      # auch nach dem Nachladen noch
    expect(seite.locator(f".pliste a[href*='p={p['id']}']").first).to_be_visible()
    return True


def _vorschlag(seite):
    """Der erste Vorschlag; Fragen mit zwei Werten zur Wahl haben keinen, dort die erste Antwort."""
    art = seite.locator("#pfall input[name=was-war-es]")          # gleichwertige Antworten: erst die Art wählen
    if art.count():
        art.first.check()
    vorschlag = seite.locator(".vorschlaege .vorschlag button")
    (vorschlag if vorschlag.count() else seite.locator("#pfall .fr-antworten .knopf")).first.click()


def _kaufpreis(seite):
    seite.fill("#pfall input[name=netto]", "500,00")
    seite.locator("#pfall button.haupt").click()


def _weglassen(seite):
    if seite.locator(".andere-angaben summary").count():
        seite.locator(".andere-angaben summary").first.click()
    knopf = seite.locator("#pfall [data-antwort=ignorieren]")
    fragt = knopf.inner_text().endswith("…")                      # ohne „…“ geht es sofort, mit „Rückgängig“
    knopf.click()
    if fragt:
        seite.locator("#formular button.haupt").click()


def test_rueckgaengig_je_frageart(zwei):  # noqa: F811
    s = zwei
    _laden(s, Z.kauf_kranich(), Z.kauf_lindenhof(), Z.bericht_maerz(), Z.bericht_juni(), Z.auszug_juli(Z.KAPITAL),
           Z.auszug((Z.KAUFZEILE,), "01.01.2026", "31.01.2026", "31. Januar 2026", "1"))
    fragen, geprueft = [p for p in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if not p["wartet"]], {}
    for p in fragen:
        art = f"{p['art']}/{p['unterart']}"
        if art in geprueft:
            continue
        geprueft[art] = _hin_und_zurueck(s, p, _kaufpreis if p["art"] == "einstand_offen" else _vorschlag)
        if geprueft[art] and "ignorieren" in p["antworten"]:
            assert _hin_und_zurueck(s, p, _weglassen), art
    assert {"einstand_offen", "bestand_abweichung", "eingang_ohne_beleg", "kapitalmassnahme"} <= {a.split("/")[0] for a, ok in geprueft.items() if ok}, geprueft
    s.sauber()


KURSANTWORTEN = [("kurs_unplausibel", "kurs_ok", "Kurs bestätigt"), ("kurs_unplausibel", "sperren", "Kurs wird nicht verwendet"),
                 ("kurs_unplausibel/quelle_pruefen", "bankkurse", "eigener Kurs gespeichert"), ("kurs_unplausibel/anderes_papier", "kurs_ok", "Kurs bestätigt")]


@pytest.mark.parametrize("fall,antwort,fertig", KURSANTWORTEN)
def test_kursantwort_mit_einem_klick_und_zurueck(browser, tmp_path, fall, antwort, fertig):
    """Die Antwort gilt sofort, ohne Rückfrage; „Rückgängig“ und „Wieder öffnen“ stellen jeden Kurs genau wieder her."""
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    pfad = ms.datenbank(env)
    with ms.laufender_server(env) as basis:
        nr = F.in_datei(pfad, [fall])[fall]
        s = Seite(browser, basis, 1440, "light")
        # die Frage zur Quelle im Muster löst sich nach dem Rückweg von selbst: Dort liegen Bank und Quelle nicht wirklich auseinander
        _antwort_und_zurueck(s, pfad, nr, antwort, fertig, ("Rückgängig",) if antwort == "bankkurse" else ("Rückgängig", "Wieder öffnen"))
        s.schliessen()


def _antwort_und_zurueck(s, pfad, nr, antwort, fertig, wege):
    def kurse():
        with contextlib.closing(sqlite3.connect(pfad)) as con:
            return con.execute("SELECT * FROM kurs ORDER BY 1, 2, 3").fetchall(), con.execute("SELECT wert FROM einstellung WHERE schluessel = 'kurs_herkunft'").fetchall()
    p = s.oeffne(f"#/belege?t=pruefen&p={nr}")
    titel, vorher = p.locator("#h-frage"), kurse()
    text = titel.inner_text()
    for weg in wege:
        p.locator(f"#pfall [data-antwort={antwort}]").click()
        expect(p.locator("#toast")).to_contain_text(fertig)
        s.ruhig()
        assert kurse() != vorher
        if weg == "Rückgängig":
            p.locator("#toast button", has_text=weg).click()
        else:
            s.oeffne("#/belege?t=erledigt")
            p.locator(".fr-erledigt-l li", has_text=text).get_by_role("button", name=weg).first.click()
        expect(p.locator("#toast")).to_contain_text("wieder geöffnet")
        s.ruhig()
        assert kurse() == vorher
        if len(wege) > 1:
            s.oeffne(f"#/belege?t=pruefen&p={nr}")
            expect(titel).to_have_text(text)
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_kaufpreis_am_kauf_zuruecknehmen_oeffnet_die_frage(seite, breite):
    """Am Kauf eingetragen, dort zurückgenommen: Die Frage steht wieder offen da, nicht unter „Erledigte Fragen“."""
    s = seite(breite)
    frage = [p["id"] for p in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if p["art"] == "einstand_offen"]
    buchung = next(t for t in s.ersatz.echt("/api/depot")["tranchen"] if t["einstand_offen"])
    p = s.oeffne(f"#/papier/{buchung['isin']}?k={buchung['id']}")
    p.locator("button:visible", has_text="Kaufpreis eintragen").first.click()
    p.fill("#formular input[name=einstand]", "500,00")
    p.locator("#formular button[type=submit]").click()
    p.locator("#toast", has_text="Kaufpreis gespeichert").wait_for()
    s.ruhig()
    assert not [x for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if x["id"] in frage]
    p.locator("#toast button", has_text="Rückgängig").click()
    p.locator("#toast", has_text="Zurückgenommen").wait_for()
    s.ruhig()
    assert [x["id"] for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if x["id"] in frage] == frage
    assert p.evaluate("document.activeElement !== document.body")                       # der Fokus geht nicht verloren
    s.sauber()


def test_schon_zurueckgenommen_sagt_es(seite):
    """In einem zweiten Fenster schon zurückgenommen: Der Rückweg meldet das in Worten, und der Stand bleibt, wie er davor war."""
    s = seite()
    vorher = _stand(s)
    frage = next(p for p in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if p["art"] == "einstand_offen")
    p = s.oeffne(f"#/belege?t=pruefen&p={frage['id']}")
    _kaufpreis(p)
    p.locator("#toast", has_text="Erledigt").wait_for()
    s.ruhig()
    p.route(re.compile(r".*/api/pruefliste/\d+/rueckgaengig$"), lambda r: (r.fetch(), r.continue_()))
    p.locator("#toast").get_by_role("button", name="Rückgängig").click()
    expect(p.locator("body")).to_contain_text("Das wurde schon zurückgenommen.")
    s.ruhig()
    assert _stand(s) == vorher
    s.sauber(erlaubt=("409",))
