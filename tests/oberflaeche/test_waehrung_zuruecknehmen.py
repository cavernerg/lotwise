"""Eine Antwort zur Währung der Kurse lässt sich nicht zurücknehmen, solange eine spätere zu einem einzelnen Kurs gilt. Nur erfundene Daten."""
import sqlite3

import pytest
from playwright.sync_api import expect

import muster_server as ms
from lotwise import db
from lotwise.einlesen import antworten
from tests import fragen_muster as F
from tests.oberflaeche.conftest import Seite


@pytest.mark.parametrize("breite, schema", [(1440, "light"), (390, "light"), (320, "light"), (390, "dark")])
def test_wieder_oeffnen_verweist_auf_die_spaetere_antwort(browser, tmp_path, breite, schema):
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    pfad = ms.datenbank(env)
    with ms.laufender_server(env) as basis:
        nr = F.in_datei(pfad, ["kurs_unplausibel/waehrungswechsel"])["kurs_unplausibel/waehrungswechsel"]
        con = db.oeffnen(pfad)
        antworten.antworten(con, nr, "waehrung_alt")
        pid, waehrung = con.execute("SELECT p.id, p.waehrung FROM papier p JOIN pruefpunkt q ON q.papier_id = p.id WHERE q.id = ?", (nr,)).fetchone()
        con.execute("""INSERT OR REPLACE INTO kurs(papier_id, datum, quelle, kurs, roh, waehrung, status, grund, abgerufen)
                       VALUES (?, '2026-12-11', 'yahoo', 58.41, 58.41, ?, 'verdacht', NULL, '2999-01-01T00:00:00')""", (pid, waehrung))
        spaeter = con.execute("""INSERT INTO pruefpunkt(art, schluessel, papier_id, text, daten) VALUES ('kurs_unplausibel', ?, ?, 'Frage', '{"tag": "2026-12-11"}')""",
                              (f"kurs_unplausibel:{pid}:2026-12-11", pid)).lastrowid
        con.commit()
        antworten.antworten(con, spaeter, "sperren")
        con.close()
        s = Seite(browser, basis, breite, schema)
        p = s.oeffne("#/belege?t=erledigt")
        p.locator(f".fr-erledigt-l li[data-frage='{nr}']").get_by_role("button", name="Wieder öffnen").click()
        satz = p.locator("#seite .am-knopf")
        expect(satz).to_contain_text("Nimm zuerst diese Antwort zurück.")
        assert satz.bounding_box()["width"] > 0.7 * satz.locator("xpath=..").bounding_box()["width"]      # über die ganze Zeile, nicht nur neben dem Knopf
        s.foto("waehrung-spaetere-antwort")
        s.sauber(erlaubt=["409"])
        with sqlite3.connect(pfad) as roh:
            assert roh.execute("SELECT status FROM pruefpunkt WHERE id = ?", (nr,)).fetchone()[0] != "offen"
        s.schliessen()
