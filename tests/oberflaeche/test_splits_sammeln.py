"""Splits aus dem Kurslauf gesammelt: der Kurslauf hat zwei Splits gemeldet; zu einem passt der Bestandsbericht
danach (die Bank hat genau viermal so viele Stück; ein Bericht davor fehlt, sonst wäre er von selbst gebucht), zum anderen nicht. Passende vorausgewählt,
nicht passende getrennt mit Grund; ein Abbruch am Proxy nach dem Schreiben bucht nichts doppelt."""
import json
import re
import sqlite3

import pytest
from playwright.sync_api import expect

import muster_server as ms
from tests.oberflaeche.belege_muster import bestandsbericht, datei
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.sichtbar import abgeschnitten


def test_splits_pruefen_und_buchen(browser, tmp_path):
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    con = sqlite3.connect(ms.datenbank(env))
    for isin, z in (("ZZ00KRAN0005", 4), ("ZZ00LIND0009", 2)):                      # so legt der Kurslauf sie an
        pid = con.execute("SELECT id FROM papier WHERE isin = ?", (isin,)).fetchone()[0]
        con.execute("INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten) VALUES (?,?,?,?,?,?)",
                    ("kapitalmassnahme", "split", f"kapitalmassnahme:split:{pid}:2026-05-10", pid, f"Yahoo meldet einen Split {z}:1; Split buchen?",
                     json.dumps({"datum": "2026-05-10", "z": z, "n": 1})))
    con.commit(); con.close()
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            depot = s.ersatz.echt("/api/depot")
            stk = sum(t["stueck"] - sum(a["stueck"] for a in t["abgaenge"]) for t in depot["tranchen"] if t["isin"] == "ZZ00KRAN0005")
            p = s.oeffne("#/belege")
            p.set_input_files("#datei", files=[datei("Bericht 30.06.2026.pdf", bestandsbericht(depot, "2026-06-30", mehr={"ZZ00KRAN0005": 3 * stk}))])
            expect(p.locator("#lauf button", has_text="Ausblenden")).to_be_visible(timeout=120000)
            s.ruhig(timeout=120000)
            s.oeffne("#/belege?pa=splits")
            bereich = p.locator(".pbereich[data-bereich=splits]")
            expect(bereich.locator(".pliste a")).to_have_count(1)                                  # nur der passende: ein Fall, die Frage selbst
            expect(bereich.locator(".pliste a")).to_contain_text("einen Split?")
            expect(p.locator("#naechsterSchritt")).to_have_count(0)
            p.evaluate("import('/js/ansichten/splits.js').then(m => m.splitsDialog())")
            dlg = p.locator("#formular")
            kran = dlg.locator("tbody tr", has_text="ZZ00KRAN0005")
            lind = dlg.locator("tbody tr", has_text="ZZ00LIND0009")
            expect(kran).to_contain_text("aus 1 Stück werden 4")
            expect(kran.locator("input[type=checkbox]")).to_be_checked()
            expect(lind.locator("input[type=checkbox]")).to_be_disabled()
            expect(lind.locator("mark")).to_have_count(1)
            expect(dlg.locator("tr.abschnitt")).to_contain_text("1 Split passt noch nicht")
            s.foto("splits-sammeln", ganz=False)
            gesendet = []
            def proxy(route):                                                          # Server bucht, Proxy bricht ab
                if route.request.method != "POST":
                    return route.continue_()
                gesendet.append(json.loads(route.request.post_data)["ids"])
                route.fetch()
                route.fulfill(status=504, content_type="text/html", body="Gateway Timeout")
            p.route(re.compile(r".*/api/pruefliste/splits$"), proxy)
            dlg.locator("button.haupt", has_text="1 Split eintragen").click()
            p.locator("#toast", has_text="1 Split eingetragen").wait_for(timeout=60000)
            assert len(gesendet) == 1                                                    # nachgesehen statt doppelt gebucht
            splits = [b for b in s.ersatz.echt("/api/buchungen?isin=ZZ00KRAN0005")["buchungen"] if b["art"] == "split"]
            assert len(splits) == 1
            s.sauber(erlaubt=("504",))
        finally:
            s.schliessen()


def test_zweiter_split_passt_nach_dem_vorigen(browser, tmp_path):
    """Ein zweiter Split desselben Papiers, der erst nach dem vorigen passt (passt_nach): mit angehakt und so beschriftet;
    ohne den vorigen nicht wählbar."""
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    b = lambda tag, stk: {"stichtag": tag, "bank": stk, "app": stk, "status": "ok"}
    liste = {"splits": [
        {"id": 901, "isin": "ZZ00KRAN0005", "name": "Kranich AG", "datum": "2011-06-10", "verhaeltnis": "5:2", "passt": True, "passt_nach": None, "depot": "eigen", "vorher": b("2011-03-31", 10), "nachher": b("2011-09-30", 25)},
        {"id": 902, "isin": "ZZ00KRAN0005", "name": "Kranich AG", "datum": "2019-06-10", "verhaeltnis": "8:5", "passt": False, "passt_nach": 901, "depot": "eigen", "vorher": b("2019-03-31", 25), "nachher": b("2019-09-30", 40)},
        {"id": 903, "isin": "ZZ00LIND0009", "name": "Linde Muster", "datum": "2019-06-10", "verhaeltnis": "10:3", "passt": False, "passt_nach": None, "depot": "eigen", "vorher": b("2019-03-31", 6), "nachher": b("2019-09-30", 7)}],
        "anzahl": 3, "passend": 1}
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            p = s.oeffne("#/belege")
            p.route(re.compile(r".*/api/pruefliste/splits$"), lambda r: r.fulfill(json=liste) if r.request.method == "GET" else r.abort())
            p.evaluate("import('/js/ansichten/splits.js').then(m => m.splitsDialog())")
            dlg = p.locator("#formular")
            erst, zweit = dlg.locator("tbody tr", has_text="2011"), dlg.locator("tbody tr", has_text="aus 5 Stück werden 8")
            expect(zweit).to_contain_text("passt nach dem vorigen Split")
            expect(zweit.locator("input[type=checkbox]")).to_be_checked()
            expect(dlg.locator("button.haupt")).to_have_text("2 Splits eintragen")
            erst.locator("input[type=checkbox]").uncheck()
            expect(zweit.locator("input[type=checkbox]")).not_to_be_checked()
            expect(zweit.locator("input[type=checkbox]")).to_be_disabled()
            expect(dlg.locator("button.haupt")).to_have_text("Splits eintragen")
            erst.locator("input[type=checkbox]").check()
            zweit.locator("input[type=checkbox]").check()
            expect(dlg.locator("button.haupt")).to_have_text("2 Splits eintragen")
            expect(dlg.locator("tr.abschnitt")).to_contain_text("1 Split passt noch nicht")
            s.sauber()
        finally:
            s.schliessen()


def _zwei_splits(env):
    """Zwei Splitfragen wie vom Kurslauf; ihre Kennungen."""
    con = sqlite3.connect(ms.datenbank(env)); ids = []
    for isin, z in (("ZZ00KRAN0005", 4), ("ZZ00LIND0009", 2)):
        pid = con.execute("SELECT id FROM papier WHERE isin = ?", (isin,)).fetchone()[0]
        ids.append(con.execute("INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten) VALUES (?,?,?,?,?,?)",
                               ("kapitalmassnahme", "split", f"kapitalmassnahme:split:{pid}:2026-05-10", pid, f"Yahoo meldet einen Split {z}:1; Split buchen?",
                                json.dumps({"datum": "2026-05-10", "z": z, "n": 1}))).lastrowid)
    con.commit(); con.close()
    return ids


def _liste(ids, passend):
    """Zum unpassenden gehört der längste Satz einer Zelle: Der Bestand davor stimmt, danach kamen Stücke dazu."""
    b = lambda tag, bank, app, st: {"stichtag": tag, "bank": bank, "app": app, "status": st}
    return {"splits": [{"id": i, "isin": isin, "name": name, "datum": "2026-05-10", "verhaeltnis": v, "passt": i in passend, "passt_nach": None, "depot": "eigen",
                        "vorher": b("2026-03-31", 10, 10, "ok"), "nachher": b("2026-06-30", 40, 10, "abweichung") if i in passend else b("2026-06-30", 27, 15, "abweichung")}
                       for i, isin, name, v in zip(ids, ("ZZ00KRAN0005", "ZZ00LIND0009"), ("Kranich AG", "Linde Muster"), ("4:1", "2:1"))],
            "anzahl": 2, "passend": len(passend)}


@pytest.mark.parametrize("breite", [390, 320])
def test_hinweis_passt_auch_am_handy_ins_fenster(browser, tmp_path, breite):
    """Der Satz über den Splits, die noch nicht passen, brach nicht um: Der Rand schnitt ihn ab."""
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    ids = _zwei_splits(env)
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis, breite)
        try:
            p = s.oeffne("#/belege")
            p.route(re.compile(r".*/api/pruefliste/splits$"), lambda r: r.fulfill(json=_liste(ids, {ids[0]})) if r.request.method == "GET" else r.abort())
            p.evaluate("import('/js/ansichten/splits.js').then(m => m.splitsDialog())")
            satz = p.locator("#formular tr.abschnitt")
            expect(satz).to_contain_text("Wahrscheinlich fehlt ein Verkauf oder Eingang.")
            assert "dazwischen" in p.locator("#formular tbody tr").last.inner_text()        # sonst wäre keine Zelle breit genug, um es zu zeigen
            assert abgeschnitten(p, (breite,)) == []
            s.sauber()
        finally:
            s.schliessen()


def test_naechster_schritt_nur_mit_passendem_split(browser, tmp_path, monkeypatch):
    """Ein passender und ein unpassender Split: der Nächste Schritt öffnet das Splits-Fenster; der unpassende steht bei den
    Prüffällen, im Fenster mit dem Satz, was zu tun ist. Passt beim Öffnen doch keiner mehr: Hinweis und ein Knopf weiter."""
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    ids = _zwei_splits(env)
    stand = {"passend": {ids[0]}}
    from lotwise.kurse import splits                                                         # Gruppe und Rang rechnet der Server
    monkeypatch.setattr(splits, "vorschlaege", lambda con: _liste(ids, stand["passend"])["splits"])
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            p = s.page
            p.route(re.compile(r".*/api/pruefliste/splits$"), lambda r: r.fulfill(json=_liste(ids, stand["passend"])) if r.request.method == "GET" else r.abort())
            def geaendert(passend):
                stand["passend"] = passend
                con = sqlite3.connect(ms.datenbank(env)); con.execute("UPDATE pruefpunkt SET text = text"); con.commit(); con.close()
            s.oeffne("#/belege?t=pruefen")
            expect(p.locator(".pbereich[data-bereich=splits] .pliste li")).to_have_count(1)            # ein passender: eine Zeile, die Frage selbst
            expect(p.locator("#naechsterSchritt")).to_have_count(0)
            expect(p.locator("#h-frage")).to_have_text(p.locator(".pbereich[data-bereich=splits] .pliste .t1").inner_text())
            expect(p.locator(".pbereich[data-bereich=faelle] .pliste a", has_text="passt noch nicht")).to_have_count(1)
            geaendert(set(ids))                                                          # inzwischen passen beide: zusammen eintragen
            s.oeffne("#/uebersicht")
            s.oeffne("#/belege?t=pruefen")
            expect(p.locator("#naechsterSchritt")).to_have_text("Splits ansehen")
            geaendert({ids[0]})
            p.locator("#naechsterSchritt").click()
            dlg = p.locator("#formular")
            expect(dlg.locator("button.haupt")).to_have_text("1 Split eintragen")
            expect(dlg.locator("tr.abschnitt")).to_contain_text("Wahrscheinlich fehlt ein Verkauf oder Eingang.")
            expect(dlg.locator("tr.abschnitt")).not_to_contain_text("einzeln bei den Fragen")
            dlg.locator("button", has_text="Abbrechen").click()
            geaendert(set())                                                             # inzwischen passt keiner mehr
            p.locator("#naechsterSchritt").click()
            expect(dlg).to_contain_text("Hier ist gerade nichts einzutragen")
            expect(dlg.locator("button", has_text="eintragen")).to_have_count(0)
            erste = next(x for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if x["id"] not in ids)
            dlg.locator("button.haupt", has_text="Nächste Frage").click()
            p.wait_for_url(re.compile(rf"p={erste['id']}(&|$)"))
            s.oeffne("#/belege?t=pruefen")                                               # ohne passenden: kein Splits-Bereich
            expect(p.locator(".pbereich[data-bereich=splits]")).to_have_count(0)
            expect(p.locator("#naechsterSchritt")).to_have_count(0)                       # keine Sammelaufgabe: gleich die erste Frage
            expect(p.locator(".pliste a").first).to_have_attribute("aria-current", "true")
            s.sauber()
        finally:
            s.schliessen()
