"""„Vergleich mit der Bank“ nennt falsche Währungen, die schon gespeichert sind: Feld und ISIN, nie den Wert. Nur erfundene Daten."""
import sqlite3

from playwright.sync_api import expect

import muster_server as ms
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_zwei_depots import _server


def test_falsche_waehrung_steht_im_vergleich_mit_der_bank(browser, tmp_path):
    env = _server(tmp_path)
    con = sqlite3.connect(ms.datenbank(env))
    con.execute("UPDATE papier SET waehrung = 'Q?Z' WHERE isin = 'ZZ00LIND0009'")
    con.commit()
    con.close()
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            p = s.oeffne("#/abgleich")
            zeile = p.locator("#abglHinweise li")
            expect(zeile).to_have_count(1)
            expect(zeile).to_contain_text("Falsche Währung bei einem Wertpapier (ZZ00LIND0009)")
            expect(p.locator("body")).not_to_contain_text("Q?Z")
            s.sauber()
        finally:
            s.schliessen()
