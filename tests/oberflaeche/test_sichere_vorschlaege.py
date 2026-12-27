"""Sichere Vorschläge gesammelt (GET/POST /api/pruefliste/sicher) mit zwei Depots gegen den echten Server: eigene Gruppe mit
„Nächster Schritt“, Fenster nach Art gruppiert mit einem Satz je Zeile, alle vorausgewählt; zwei erledigen sich
während des Laufs (die Depotauszüge bestätigen den Split, Lotwise bucht ihn beim ersten Schreiben von selbst); am Ende verständlich, was geschah, mit Links.
Abbruch am Proxy bucht nichts doppelt. Einzelne Fragen bleiben einzeln beantwortbar. Nur erfundene Daten."""
import json
import re
import sqlite3

import pytest
from playwright.sync_api import expect

import muster_server as ms
from tests.oberflaeche import zwei_depots as Z
from tests.oberflaeche.test_zwei_depots_echt import _gebucht, _laden, zwei  # noqa: F401  (Fixture)

pytestmark = pytest.mark.frist(600)


def _szenario(s):
    _laden(s, Z.kauf_kranich(), Z.kauf_lindenhof(), Z.bericht_maerz(), Z.bericht_juni(), Z.auszug_juli(Z.KAPITAL_ENTGELT), Z.dividende_anrecht())
    con = sqlite3.connect(ms.datenbank(s.env))                                       # Splitmeldung der Kursquelle, wie der Kurslauf sie anlegt
    pid = con.execute("SELECT id FROM papier WHERE isin = 'ZZ00KRAN0005'").fetchone()[0]
    con.execute("INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten) VALUES (?,?,?,?,?,?)",
                ("kapitalmassnahme", "split", f"kapitalmassnahme:split:{pid}:2026-05-10", pid, "Yahoo meldet einen Split 4:1; Split buchen?",
                 json.dumps({"datum": "2026-05-10", "z": 4, "n": 1})))
    con.commit(); con.close()


def _fenster(s):
    page = s.oeffne("#/belege?t=pruefen")
    bereich = page.locator(".pbereich[data-bereich=sicher]")
    aufgabe = bereich.locator(".pgruppen a")
    expect(aufgabe).to_have_text("2 Vorschläge, die zu den Angaben der Bank passen")   # Split aus dem Vergleich, Kontoauszug-Frage
    aufgabe.click()
    expect(page.locator("#h-frage")).to_have_text("2 Vorschläge, die zu den Angaben der Bank passen")
    page.locator("#naechsterSchritt").click()
    dlg = page.locator("#formular")
    expect(dlg.locator(".sicher-zeilen li")).to_have_count(4)
    return page, dlg


def test_alle_sicheren_vorschlaege_uebernehmen(zwei):
    s = zwei
    _szenario(s)
    page, dlg = _fenster(s)
    expect(dlg.locator(".sicher-gruppe")).to_have_count(3)                            # Rechte, Split, Entgelt
    expect(dlg.locator(".sicher-zeilen li", has_text="Gebühr")).to_contain_text("Gebühr −6,00 € für Lindenhof Immobilien AG am 15.07.2026")
    expect(dlg.locator(".sicher-zeilen li").first).to_contain_text("Kennung von Lindenhof Immobilien AG")
    expect(dlg.locator(".sicher-zeilen input[type=checkbox]:checked")).to_have_count(3)      # derselbe Split zweimal: nur einer ist angehakt
    dlg.locator(".sicher-gruppe[data-art=Split] li").nth(1).get_by_role("checkbox").check()
    expect(dlg.locator(".sicher-zeilen li", has_text="Gebühr").locator("a", has_text="Beleg ansehen")).to_have_attribute("href", re.compile(r"/api/dokumente/\d+/datei"))
    s.foto("sichere-vorschlaege", ganz=False)
    dlg.locator("button.haupt", has_text="4 Vorschläge eintragen").click()
    ende = dlg.locator(".sicher-ergebnis")
    expect(ende).to_contain_text("2 Vorschläge sind eingetragen. 2 haben sich durch frühere Buchungen erledigt.", timeout=60000)
    expect(dlg.locator(".sicher-zeilen li .marke-s", has_text="hat sich erledigt")).to_have_count(2)
    ende.locator("#sicherGebucht summary").click()
    expect(ende.locator("#sicherGebucht a").first).to_have_attribute("href", re.compile(r"papier"))
    s.ruhig(timeout=60000)
    assert [d for d, _ in _gebucht(s, "split", "ZZ00KRAN0005")] == ["zweit"]               # genau ein Split
    assert [d for d, _ in _gebucht(s, "gebuehr", "ZZ00LIND0009")] == ["zweit"]
    assert [x["datum"] for d, x in _gebucht(s, "dividende", "ZZ00LIND0009") if d == "zweit"] == ["2026-08-10"]
    # nichts mehr auszuwählen: der Hauptknopf heißt „Schließen“ und ist aktiv, „Abbrechen“ gibt es nicht mehr
    fuss = dlg.locator(".fuss")
    expect(fuss.locator("button", has_text="Abbrechen")).to_have_count(0)
    zu = fuss.locator("button.haupt")
    expect(zu).to_have_text("Schließen")
    expect(zu).to_be_enabled()
    zu.click()
    expect(page.locator("#formular[open]")).to_have_count(0)
    # die Prüfliste zeigt den neuen Stand; der Eingang dazu ist eine eigene Frage, kein sicherer Vorschlag
    s.ruhig(timeout=60000)
    expect(page.locator(".pbereich[data-bereich=faelle]")).to_contain_text("Wie kamen diese Stücke ins Depot?")
    expect(page.locator(".pbereich[data-bereich=sicher]")).to_have_count(0)
    s.sauber()


def test_naechster_schritt_ohne_papiere_und_splits(zwei):
    """Ohne Papiere und Splits davor steht der sichere Vorschlag vorn; ist es nur einer, als Frage selbst, in Liste und Titel gleich."""
    s = zwei
    _laden(s, Z.kauf_lindenhof(), Z.auszug_juli(Z.KAPITAL_ENTGELT))
    page = s.oeffne("#/belege?t=pruefen")
    expect(page.locator("#naechsterSchritt")).to_have_count(0)
    expect(page.locator("#h-frage")).to_have_text("Was ist hier passiert?")
    expect(page.locator(".pbereich[data-bereich=sicher] a")).to_contain_text("Was ist hier passiert?")
    page.locator("#pfall .vorschlaege .vorschlag button").first.click()
    page.locator("#toast", has_text="Erledigt").wait_for()
    assert [d for d, _ in _gebucht(s, "gebuehr", "ZZ00LIND0009")] == ["zweit"]
    s.sauber()


def test_abwaehlen_und_abbruch_am_proxy(zwei):
    s = zwei
    _szenario(s)
    page, dlg = _fenster(s)
    dlg.locator(".sicher-zeilen li", has_text="Gebühr").locator("input[type=checkbox]").uncheck()
    knopf = dlg.locator("button.haupt")
    expect(knopf).to_have_text("2 Vorschläge eintragen")
    gesendet = []

    def proxy(route):                                                                   # Server bucht, Proxy bricht ab
        if route.request.method != "POST":
            return route.continue_()
        gesendet.append(route.request.post_data_json["ids"])
        route.fetch()
        route.fulfill(status=504, content_type="text/html", body="Gateway Timeout")
    page.route(re.compile(r".*/api/pruefliste/sicher$"), proxy)
    knopf.click()
    expect(dlg.locator(".sicher-ergebnis")).to_contain_text("eingetragen", timeout=60000)
    assert len(gesendet) == 1 and 6 not in gesendet[0]
    s.ruhig(timeout=60000)
    assert len(_gebucht(s, "split", "ZZ00KRAN0005")) == 1 and _gebucht(s, "gebuehr", "ZZ00LIND0009") == []
    # die abgewählte Frage bleibt einzeln beantwortbar wie bisher
    page.unroute(re.compile(r".*/api/pruefliste/sicher$"))
    expect(dlg.locator(".fuss button", has_text="Abbrechen")).to_have_count(0)        # schon etwas übernommen: „Schließen“
    dlg.locator(".fuss button", has_text="Schließen").click()
    p = next(x for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if x["art"] == "kapitalmassnahme" and x["unterart"] == "konto")
    page = s.oeffne(f"#/belege?t=pruefen&p={p['id']}")
    page.locator(".vorschlaege .vorschlag button").first.click()
    page.locator("#toast", has_text="Erledigt").wait_for()
    assert [d for d, _ in _gebucht(s, "gebuehr", "ZZ00LIND0009")] == ["zweit"]
    s.sauber(erlaubt=("504",))


def test_unpassender_split_haelt_nicht_auf(zwei, monkeypatch):
    """Passt ein Split nicht (Bestand vor dem Split stimmt nicht), führt der Nächste Schritt zu den sicheren Vorschlägen; die
    Splitfrage steht bei den Prüffällen mit einem Satz, was zu tun ist. Passt der Split nach dem Neuladen, steht er wieder oben."""
    s = zwei
    _laden(s, Z.kauf_lindenhof(), Z.auszug_juli(Z.KAPITAL_ENTGELT))
    con = sqlite3.connect(ms.datenbank(s.env))
    pid = con.execute("SELECT id FROM papier WHERE isin = 'ZZ00KRAN0005'").fetchone()[0]
    sid = con.execute("INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten) VALUES (?,?,?,?,?,?)",
                      ("kapitalmassnahme", "split", f"kapitalmassnahme:split:{pid}:2026-05-10", pid, "Yahoo meldet einen Split 4:1; Split buchen?",
                       json.dumps({"datum": "2026-05-10", "z": 4, "n": 1}))).lastrowid
    con.commit(); con.close()
    passt = {"ja": False}
    def splits(route):
        if route.request.method != "GET":
            return route.abort()
        route.fulfill(json={"splits": [{"id": sid, "isin": "ZZ00KRAN0005", "name": "Kranich AG", "datum": "2026-05-10", "verhaeltnis": "4:1",
                                        "passt": passt["ja"], "passt_nach": None, "depot": "eigen",
                                        "vorher": {"stichtag": "2026-03-31", "bank": 12.0, "app": 10.0, "status": "ok" if passt["ja"] else "abweichung"},
                                        "nachher": {"stichtag": "2026-06-30", "bank": 40.0, "app": 10.0, "status": "abweichung"}}],
                            "anzahl": 1, "passend": int(passt["ja"])})
    s.page.route(re.compile(r".*/api/pruefliste/splits$"), splits)
    from lotwise.kurse import splits as im_server                                          # Gruppe und Rang rechnet der Server
    echt = im_server.vorschlaege
    monkeypatch.setattr(im_server, "vorschlaege", lambda con: [{**x, "passt": passt["ja"], "passt_nach": None} for x in echt(con)])
    page = s.oeffne("#/belege?t=pruefen")
    expect(page.locator("#h-frage")).to_have_text("Was ist hier passiert?")
    expect(page.locator(".pbereich[data-bereich=splits]")).to_have_count(0)
    reihe = page.locator(".pbereich").evaluate_all("bs => bs.map(b => b.dataset.bereich)")
    assert reihe.index("sicher") < reihe.index("faelle"), reihe
    zeile = page.locator(".pbereich[data-bereich=faelle] .pliste a", has_text="passt noch nicht")
    expect(zeile).to_have_count(1)
    zeile.click()
    expect(page.locator("#wasTun")).to_contain_text("Der Bestand vor dem Split stimmt noch nicht")
    page.locator(".pbereich[data-bereich=sicher] .pliste a").click()
    page.locator(".pbereich[data-bereich=sicher] .pliste a[aria-current=true]").wait_for()        # erst dann gehört der Knopf zu dieser Frage
    page.locator("#pfall .vorschlaege .vorschlag button").first.click()
    page.locator("#toast", has_text="Erledigt").wait_for()
    s.ruhig(timeout=60000)
    passt["ja"] = True                                                                  # nach dem Buchen passt der Split
    page = s.oeffne("#/belege?t=pruefen")
    expect(page.locator(".pbereich").first).to_have_attribute("data-bereich", "splits")
    expect(page.locator("#h-frage")).to_have_text(re.compile("^Gab es bei Kranich .* einen Split\\?$"))
    expect(page.locator(".pbereich[data-bereich=splits] .pliste a")).to_have_count(1)
    s.sauber()
