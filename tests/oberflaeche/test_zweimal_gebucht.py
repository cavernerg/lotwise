"""Die Frage zu einem Beleg, der zweimal gebucht ist: am Laptop und am Handy, mit „Rückgängig“. Nur erfundene Daten."""
import pytest
from playwright.sync_api import expect

import muster_server as ms
from lotwise import db
from lotwise.einlesen import annahme, zweimal
from lotwise.kern import buchen
from tests.oberflaeche import zwei_depots as Z
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_fragliche_gestaltung import ALLES, SCHIEF
from tests.oberflaeche.test_rueckgaengig_fragen import _nachlauf_fertig
from tests.oberflaeche.test_zwei_depots_echt import _laden, zwei  # noqa: F401  (Fixture)

pytestmark = pytest.mark.frist(600)
LIND = "ZZ00LIND0009"


def _fall(s, beide):
    """Was der Fehler hinterließ, danach die Neuprüfung: ein Beleg, zwei Buchungen, eine Frage."""
    _laden(s, Z.kauf_lindenhof())
    con = db.oeffnen(ms.datenbank(s.env))
    alt = con.execute("SELECT b.id FROM buchung b JOIN papier p ON p.id = b.papier_id WHERE p.isin = ? AND b.quelle = 'import' ORDER BY b.id DESC", (LIND,)).fetchone()[0]
    dok = con.execute("SELECT dokument_id FROM beleg_bezug WHERE buchung_id = ? AND rolle = 'haupt'", (alt,)).fetchone()[0]
    if beide:
        buchen.ruecknehmen(con, buchen.korrigieren(con, alt, {"notiz": "x"}, "Muster")[0], "Muster")
    else:
        k = buchen.ruecknehmen(con, buchen.ausser_kraft(con, alt, "Muster")[0], "Muster")
        buchen.ruecknehmen(con, k[0], "Muster")

    def fehler(c):
        c.execute("DELETE FROM beleg_bezug WHERE buchung_id = ? AND dokument_id = ?", (alt, dok))
        c.execute("UPDATE dokument SET zustand = 'pruefung' WHERE id = ?", (dok,))
        c.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, dokument_id, buchung_id, text, status, loesung)
                     VALUES ('rechenprobe', 'neu_gelesen', 'rechenprobe:neu_gelesen:muster', ?, ?, 'Muster', 'erledigt', 'beleg_stimmt')""", (dok, alt))
        annahme.versuchen(c, dok)
        zweimal.anlegen(c)
    db.schreibe(con, fehler)
    (pid, neu), = con.execute("SELECT id, buchung_id FROM pruefpunkt WHERE unterart = 'zweimal_gebucht' AND status = 'offen'").fetchall()
    con.close()
    return pid, alt, neu


def _zaehlt(s, *ids):
    return {b["id"] for b in s.ersatz.echt("/api/buchungen")["buchungen"] if b["aktiv"] and b["id"] in ids}


@pytest.mark.parametrize("breite,schema,beide", [(1440, "light", True), (390, "dark", True), (1440, "dark", False), (390, "light", False)])
def test_frage_zuruecknehmen_und_rueckgaengig(zwei, browser, breite, schema, beide):  # noqa: F811
    pid, alt, neu = _fall(zwei, beide)
    vorher = {alt, neu} if beide else {neu}
    titel, knopf, lassen = ("Dieser Beleg ist zweimal eingetragen", "2. Buchung über 209,90 € zurücknehmen", "Beide zählen: 209,90 € und 209,90 €") if beide else \
        ("Soll die 2. Buchung zählen?", "2. Buchung über 209,90 € zurücknehmen", "2. Buchung über 209,90 € weiter zählen lassen")
    s = Seite(browser, zwei.basis, breite, schema)
    try:
        p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
        fall = p.locator("#pfall")
        expect(fall.locator(".fr-eintrag table")).to_have_count(2)
        expect(p.locator("#h-frage")).to_have_text(titel)
        expect(fall.locator(".knopf.haupt")).to_have_text([knopf] if beide else [])          # zählte danach gar keine mehr, ist nichts hervorgehoben
        expect(fall.locator("[data-antwort=ausser_kraft]")).to_have_text(knopf)
        s.ruhig()
        assert _zaehlt(s, alt, neu) == vorher and p.evaluate(SCHIEF) == []
        if breite == 390:
            assert min(b.bounding_box()["height"] for b in fall.locator(".fr-weg .knopf").all()) >= 44
        s.foto(f"zweimal-{'beide' if beide else 'wieder'}-{breite}-{schema}")
        wort = fall.locator(".pfall-text .wort", has_text="Warum?")                                    # warum es so ist, steht nur in der Erklärung
        wort.focus()
        expect(p.locator(".erkl-blase")).to_contain_text("gibt es zwei Buchungen")
        p.keyboard.press("Escape")
        fall.locator("button", has_text=knopf).click()
        meldung = p.locator("#toast", has_text="Buchung zurückgenommen")
        meldung.wait_for()
        assert _zaehlt(s, alt, neu) == vorher - {neu}
        meldung.get_by_role("button", name="Rückgängig").click()
        p.locator("#toast", has_text="Zurückgenommen").wait_for()
        _nachlauf_fertig(s, p)
        assert _zaehlt(s, alt, neu) == vorher
        expect(p.locator("#h-frage")).to_have_text(titel)
        fall.locator("button", has_text=lassen).click()                    # alles lassen, und auch das geht zurück
        p.locator("#toast", has_text="Frage abgeschlossen").get_by_role("button", name="Rückgängig").click()
        p.locator("#toast", has_text="wieder geöffnet").wait_for()
        _nachlauf_fertig(s, p)
        assert _zaehlt(s, alt, neu) == vorher
        expect(p.locator("#h-frage")).to_have_text(titel)
        p.locator("#verbergenBtn:visible, #verbergenBtn2:visible").click()
        fall.locator(".fr-eintrag table").first.wait_for()
        s.ruhig()
        assert "209,90" not in p.evaluate(ALLES)
        s.sauber()
    finally:
        s.schliessen()
