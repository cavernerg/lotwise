"""Erstattungen ohne Papierangabe: eine Frage für alle Zeilen; ein Depot für alle oder aufgeklappt nur für gewählte Zeilen
(die Frage bleibt dann mit den übrigen offen). Nur erfundene Daten."""
import json
import re
import sqlite3

from playwright.sync_api import expect

import muster_server as ms
from tests.oberflaeche.conftest import Seite

ZEILEN = [{"dokument_id": None, "position": 9999, "text": f"ERSTATTUNG QUELLENSTEUER ZU REFERENZ MUSTER-{i}",
           "umsatz": {"buchungstag": f"2026-0{5 + i}-10", "betrag": "3.20", "waehrung": "EUR"}} for i in range(3)]


def _frage(env):
    con = sqlite3.connect(ms.datenbank(env))
    for z, (d,) in zip(ZEILEN, con.execute("SELECT id FROM dokument ORDER BY id LIMIT 3").fetchall()):
        z["dokument_id"] = d                       # vorhandene Musterbelege; Position 9999 gibt es darin nicht, gebucht wird nichts
    con.execute("INSERT INTO depot(id, name, bank_nummern) VALUES ('zweit', 'Zweitdepot', '[]')")
    cur = con.execute("INSERT INTO pruefpunkt(art, unterart, schluessel, text, daten) VALUES (?,?,?,?,?)",
                      ("eingang_ohne_beleg", "ohne_papier", "eingang_ohne_beleg:ohne_papier", "3 Erstattungen ohne Papierangabe: welches Depot?",
                       json.dumps({"zeilen": ZEILEN, "anzahl": 3})))
    con.commit(); pid = cur.lastrowid; con.close()
    return pid


def _daten(env, pid):
    con = sqlite3.connect(ms.datenbank(env))
    r = con.execute("SELECT status, daten FROM pruefpunkt WHERE id = ?", (pid,)).fetchone(); con.close()
    return r[0], json.loads(r[1] or "{}")


def test_ohne_papier_einzelne_und_alle(browser, tmp_path):
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    pid = _frage(env)
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
            expect(p.get_by_role("button", name=re.compile(r"^Alle 3 Erstattungen \([\d,]+\s€\) eintragen$"))).to_be_disabled()
            p.get_by_text("Einzelne Zeilen ansehen und auswählen (3)").click()
            tab = p.locator("table.ohne-papier")
            expect(tab.locator("tbody tr")).to_have_count(3)
            expect(tab.locator("tbody tr").first).to_contain_text("10.05.2026")
            expect(tab.locator("tbody tr").first).to_contain_text("3,20")
            expect(tab.locator("tbody tr").first).to_contain_text("MUSTER-0")
            nur = p.get_by_role("button", name="Erst Zeilen auswählen")
            expect(nur).to_be_disabled()
            p.get_by_label("Zeile vom 10.06.2026 auswählen").check()
            p.locator("select[name=depot]").select_option("zweit")
            p.get_by_role("button", name="Nur die gewählte Zeile dort eintragen").click()
            expect(p.locator(".toast").last).to_contain_text("1 Zeile zugeordnet, 2 bleiben offen.")
            s.ruhig()
            status, d = _daten(env, pid)
            assert status == "offen" and [z["text"][-8:] for z in d["zeilen"]] == ["MUSTER-0", "MUSTER-2"]
            p.locator("select[name=depot]").select_option("zweit")
            alle = p.get_by_role("button", name=re.compile(r"^Beide Erstattungen \([\d,]+\s€\) in „Zweitdepot“ eintragen$"))
            alle.click()
            s.ruhig()
            expect(alle).to_have_count(0)
            assert _daten(env, pid)[0] == "erledigt"
            s.sauber()
        finally:
            s.schliessen()
