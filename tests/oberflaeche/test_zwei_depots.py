"""Zwei Depots und zwei Konten: jedes Formular, das eine Buchung anlegt, fragt das Depot (vorbelegt mit dem Depot der Frage,
bei einem Depot unsichtbar); fehlt es, sagt die Oberfläche es in einem Satz und markiert das Feld. Jeder Weg endet mit
der gebuchten Buchung im richtigen Depot. Nur erfundene Daten."""
import re

import pytest
from playwright.sync_api import expect

import muster_server as ms
from tests.oberflaeche import zwei_depots as Z
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_ablaeufe import eingabe_oeffnen, papier_waehlen


def andere_angaben(p):
    """Das Formular steht unter den Vorschlägen des Servers zugeklappt, ohne Vorschlag hinter „Von Hand eintragen“: zeigen, falls zu."""
    p.locator("#h-frage").wait_for()
    p.locator("#pfall :is(form, details.andere-angaben, .fr-antworten)").first.wait_for(state="attached")
    zu = p.locator("#pfall details.andere-angaben:not([open]) > summary")
    if zu.count():
        zu.click()
    if p.locator("#eobForm[hidden]").count():
        p.locator("#pfall button", has_text="Von Hand eintragen").click()


def _server(tmp_path, zwei=True):
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    if zwei:
        Z.einrichten(env)
    return env


def test_kauf_von_hand_fragt_das_depot(browser, tmp_path):
    env = _server(tmp_path)
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            p = s.oeffne("#/kaeufe?g=kauf")
            eingabe_oeffnen(p)
            depot = p.locator("#einForm select[name=depot]")
            expect(depot).to_be_visible()
            expect(depot).to_have_value("")                                            # keine Vorgabe: bitte wählen
            papier_waehlen(p, "Welt", "Weltaktien")
            p.fill("#einForm input[name=datum]", "2026-04-08")
            p.fill("#einForm input[name=stueck]", "3")
            p.fill("#einForm input[name=kurs]", "90")
            p.click("#speichern")
            expect(p.locator("#esFehlt")).to_have_text("1 Angabe fehlt noch.")           # der Knopf sagt, was fehlt
            expect(depot).to_be_focused()
            depot.select_option("zweit")
            p.locator("#speichern:enabled").click()
            p.locator("#toast", has_text="Kauf gespeichert").wait_for()
            b = Z.buchungen(env, art="kauf", datum="2026-04-08")
            assert [x["depot_id"] for x in b] == ["zweit"] and b[0]["stueck_e6"] == 3_000_000
            s.sauber()
        finally:
            s.schliessen()


def test_eintrag_anlegen_vorbelegt_mit_dem_depot_der_frage(browser, tmp_path):
    env = _server(tmp_path)
    pid = Z.frage(env, "eingang_ohne_beleg", isin="ZZ00LIND0009", text="Bank hat mehr: Eingang ohne Beleg?",
                  daten={"depot": "zweit", "stichtag": "2026-09-30", "bank": 40, "app": 0, "vorschlag": {"art": "einlieferung", "stueck": 40, "datum": "2026-09-30"}})
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
            andere_angaben(p)
            form = p.locator("#eobForm")
            expect(form.locator("select[name=depot]")).to_have_value("zweit")
            form.locator("input[name=netto]").fill("1.000,00")
            form.locator("button", has_text="Eingang eintragen").click()
            p.locator("#toast", has_text="Erledigt").wait_for()
            b = Z.buchungen(env, art="einlieferung", datum="2026-09-30")
            assert [(x["depot_id"], x["stueck_e6"]) for x in b] == [("zweit", 40_000_000)]
            s.sauber()
        finally:
            s.schliessen()


def test_ohne_vorgabe_bitte_waehlen_und_markiert(browser, tmp_path):
    env = _server(tmp_path)
    pid = Z.frage(env, "eingang_ohne_beleg", isin="ZZ00LIND0009", text="Bank hat mehr: Eingang ohne Beleg?",
                  daten={"stichtag": "2026-09-30", "bank": 40, "app": 0})
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
            andere_angaben(p)
            form = p.locator("#eobForm")
            depot = form.locator("select[name=depot]")
            expect(depot).to_have_value("")
            form.locator("input[name=netto]").fill("1.000,00")
            form.locator("button", has_text="Eingang eintragen").click()
            expect(p.locator("#pfall .fehlerband")).to_contain_text("Wähl das Depot aus.")
            expect(depot).to_have_attribute("aria-invalid", "true")
            depot.select_option("eigen")
            expect(depot).not_to_have_attribute("aria-invalid", "true")
            form.locator("button", has_text="Eingang eintragen").click()
            p.locator("#toast", has_text="Erledigt").wait_for()
            assert [x["depot_id"] for x in Z.buchungen(env, art="kauf", datum="2026-09-30")] == ["eigen"]
            s.sauber()
        finally:
            s.schliessen()


def test_andere_buchung_aus_der_frage_im_depot_der_frage(browser, tmp_path):
    env = _server(tmp_path)
    pid = Z.frage(env, "kapitalmassnahme", "konto", isin="ZZ00LIND0009", text="Kapitaltransaktion laut Kontoauszug: wie vorgeschlagen buchen?",
                  daten={"depot": "zweit", "vorschlag": {"art": "gebuehr", "isin": "ZZ00LIND0009", "datum": "2026-10-05", "netto": -4.5}})
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
            andere_angaben(p)
            p.locator("#pfall button", has_text="Vorgang auswählen").click()
            dlg = p.locator("#formular[open]")
            expect(dlg.locator("select[name=depot]")).to_have_value("zweit")
            dlg.locator("select[name=depot]").select_option("eigen")                   # änderbar
            dlg.locator("select[name=depot]").select_option("zweit")
            dlg.locator("button[type=submit]").click()
            p.locator("#toast", has_text="Erledigt").wait_for()
            b = Z.buchungen(env, art="gebuehr", datum="2026-10-05")
            assert [x["depot_id"] for x in b] == ["zweit"]
            s.sauber()
        finally:
            s.schliessen()


def test_ein_depot_feld_unsichtbar(browser, tmp_path):
    env = _server(tmp_path, zwei=False)
    pid = Z.frage(env, "eingang_ohne_beleg", isin="ZZ00LIND0009", daten={"stichtag": "2026-09-30", "bank": 40, "app": 0})
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
            andere_angaben(p)
            p.locator("#eobForm").wait_for()
            expect(p.locator("#eobForm .depotfeld")).to_be_hidden()
            s.oeffne("#/kaeufe?g=kauf")
            eingabe_oeffnen(p)
            expect(p.locator("#einForm .depotfeld:visible")).to_have_count(0)
            s.sauber()
        finally:
            s.schliessen()


def test_antwort_bleibt_offen_oder_bucht_nichts_sagt_warum(browser, tmp_path):
    """Bleibt die Frage nach der Antwort offen, bleibt die Ansicht an der Frage und nennt oben den Grund (vom Server, sonst
    ein allgemeiner Satz); bucht eine buchende Antwort nichts, sagt die Meldung es. Nie stumm zurück zur Liste."""
    import re
    env = _server(tmp_path)
    pid = Z.frage(env, "eingang_ohne_beleg", isin="ZZ00LIND0009", daten={"depot": "zweit", "stichtag": "2026-09-30", "bank": 40, "app": 0})
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
            antwort = {"pruefpunkt": {"id": pid, "status": "offen"}, "buchungen": [], "korrekturen": [], "datenstand": 1,
                       "hinweis": "Der Beleg braucht noch die Stückzahl."}
            p.route(re.compile(rf".*/api/pruefliste/{pid}$"), lambda r: r.fulfill(json=antwort) if r.request.method == "POST" else r.continue_())
            andere_angaben(p)
            form = p.locator("#eobForm")
            form.locator("input[name=netto]").fill("1.000,00")
            form.locator("button", has_text="Eingang eintragen").click()
            expect(p.locator("#toast")).to_contain_text("die Frage bleibt offen")
            expect(p.locator("#nachAntwort")).to_have_text(re.compile("Der Beleg braucht noch die Stückzahl."))
            assert f"p={pid}" in p.url                                                   # an der Frage geblieben
            antwort.update(pruefpunkt={"id": pid, "status": "erledigt"}, hinweis=None)
            andere_angaben(p)
            p.locator("#eobForm input[name=netto]").fill("1.000,00")
            p.locator("#eobForm button", has_text="Eingang eintragen").click()
            expect(p.locator("#toast")).to_contain_text("Eingetragen wurde dabei nichts")
            s.sauber()
        finally:
            s.schliessen()


def _mit_vorschlaegen(p, pid, felder):
    """GET /api/pruefliste wie vom Server, die Frage pid um die Formularfelder (api_formate 1.5) ergänzt."""
    import re

    def route(r):
        if r.request.method != "GET":
            return r.continue_()
        antwort = r.fetch().json()
        for x in antwort["pruefpunkte"]:
            if x["id"] == pid:
                x.update(felder)
        r.fulfill(json=antwort)
    p.route(re.compile(r".*/api/pruefliste(\?.*)?$"), route)


def test_split_vorschlag_tag_und_verhaeltnis_ein_klick(browser, tmp_path):
    env = _server(tmp_path)
    pid = Z.frage(env, "bestand_abweichung", isin="ZZ00KRAN0005", text="Bestand weicht ab: Split nicht gebucht?",
                  daten={"depot": "eigen", "stichtag": "2026-09-30", "bank": 600, "app": 150})
    buchung = {"art": "split", "isin": "ZZ00KRAN0005", "depot": "eigen", "datum": "2026-05-10", "verh_z": 4, "verh_n": 1}
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            _mit_vorschlaegen(s.page, pid, {"depot": "eigen", "depots": [{"id": "eigen", "name": "Eigenes Depot"}], "depot_hinweis": None,
                                            "vorschlaege": [{"titel": "Split 4:1 am 10.05.2026", "antwort": "von_hand", "werte": {"buchung": buchung}, "fehlt": [], "hinweis": None}]})
            p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
            v = p.locator(".vorschlaege .vorschlag").first
            expect(v).to_contain_text("Split 4:1 am 10.05.2026")
            expect(v.locator("input[name=datum]")).to_have_value("2026-05-10")
            expect(v.locator("input[name=verh_z]")).to_have_value("4")
            expect(v.locator("input[name=verh_n]")).to_have_value("1")
            v.locator("button", has_text="Split (aus 1 Stück werden 4) am 10.05.2026 eintragen").click()
            p.locator("#toast", has_text="Erledigt").wait_for()
            b = Z.buchungen(env, art="split")
            assert [(x["depot_id"], x["datum"]) for x in b if x["datum"] == "2026-05-10"] == [("eigen", "2026-05-10")]
            s.sauber()
        finally:
            s.schliessen()


@pytest.mark.parametrize("weg", ["eigen", "boersenwert"])
def test_eingang_einstand_weiss_ich_oder_boersenwert(browser, tmp_path, weg):
    env = _server(tmp_path)
    pid = Z.frage(env, "eingang_ohne_beleg", isin="ZZ00LIND0009", text="Bank hat mehr: Eingang ohne Beleg?",
                  daten={"depot": "zweit", "stichtag": "2026-09-30", "bank": 40, "app": 0})
    b = {"art": "einlieferung", "isin": "ZZ00LIND0009", "depot": "zweit", "datum": "2026-09-30", "stueck": 40}
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            _mit_vorschlaegen(s.page, pid, {"depot": "zweit", "depots": [{"id": "zweit", "name": "Zweitdepot"}], "depot_hinweis": None, "vorschlaege": [
                {"titel": "Eingang 40 Stück am 30.09.2026, Kaufpreis = Börsenwert", "antwort": "von_hand", "werte": {"buchung": {**b, "einstand_quelle": "marktwert"}}, "fehlt": [],
                 "hinweis": "Kaufpreis = Marktwert am Eingangstag"},
                {"titel": "Eingang 40 Stück am 30.09.2026 mit eigenem Kaufpreis", "antwort": "von_hand", "werte": {"buchung": {**b, "einstand_quelle": "eigen"}}, "fehlt": ["netto"], "hinweis": None}]})
            p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
            vs = p.locator(".vorschlaege .vorschlag")
            expect(vs.nth(0).locator("button")).to_have_text(re.compile(r"^Eingang von 40 Stück am 30\.09\.2026 mit [\d.]+,\d\d\s€ \(geschätzt\) eintragen$"))
            expect(vs.nth(0).locator("input[name=netto]")).to_have_count(0)
            if weg == "boersenwert":
                vs.nth(0).locator("button").click()
                p.locator("#toast", has_text="Erledigt").wait_for()
                r = Z.buchungen(env, art="einlieferung", datum="2026-09-30")
                assert [(x["depot_id"], x["einstand_quelle"]) for x in r] == [("zweit", "marktwert")]
                s.sauber()
                return
            eigen = vs.nth(1)
            knopf = eigen.locator("button[data-vorschlag]")
            expect(knopf).to_be_disabled()                                              # erst mit Kaufpreis; der Grund steht daneben
            expect(p.locator("#" + knopf.get_attribute("aria-describedby"))).to_contain_text("Kaufpreis")
            expect(p.locator("#pfall details.andere-angaben")).not_to_have_attribute("open", "")
            eigen.locator("input[name=netto]").fill("1.234,50")
            eigen.locator("button[data-vorschlag]").click()
            p.locator("#toast", has_text="Erledigt").wait_for()
            r = Z.buchungen(env, art="einlieferung", datum="2026-09-30")
            assert [(x["depot_id"], x["netto_ct"]) for x in r] == [("zweit", 123450)]
            s.sauber()
        finally:
            s.schliessen()


def test_abspaltung_mutterpapier_und_einstand(browser, tmp_path):
    env = _server(tmp_path)
    pid = Z.frage(env, "eingang_ohne_beleg", isin="ZZ00MOEN0006", text="Neues Papier bei der Bank: Abspaltung oder Sachdividende?",
                  daten={"depot": "eigen", "stichtag": "2026-09-30", "bank": 30, "app": 0})
    b = {"art": "abspaltung", "isin": "ZZ00MOEN0006", "depot": "eigen", "datum": "2026-08-01", "stueck": 30}
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            _mit_vorschlaegen(s.page, pid, {"depot": "eigen", "depots": [{"id": "eigen", "name": "Eigenes Depot"}], "depot_hinweis": None, "vorschlaege": [
                {"titel": "Abspaltung 30 Stück am 01.08.2026", "antwort": "von_hand", "werte": {"buchung": b}, "fehlt": ["gegen_isin", "netto"], "hinweis": None}]})
            p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
            v = p.locator(".vorschlaege .vorschlag").first
            expect(v.locator("button[data-vorschlag]")).to_be_disabled()             # erst, wenn das Gegenpapier gewählt ist
            v.locator("input[name=gegen_isin]").fill("Kranich")
            v.locator("[role=option]", has_text="Kranich").first.dispatch_event("mousedown")
            v.locator("input[name=netto]").fill("300,00")
            with p.expect_request(lambda r: f"/api/pruefliste/{pid}" in r.url and r.method == "POST") as a:
                v.locator("button[data-vorschlag]").click()
            gesendet = a.value.post_data_json["werte"]["buchung"]
            assert gesendet["gegen_isin"] == "ZZ00KRAN0005" and gesendet["netto"] == 300 and gesendet["depot"] == "eigen"
            p.locator("#toast", has_text="Erledigt").wait_for()
            r = Z.buchungen(env, art="abspaltung", datum="2026-08-01")
            assert [(x["depot_id"], x["netto_ct"]) for x in r] == [("eigen", 30000)]
            s.sauber()
        finally:
            s.schliessen()


def test_von_selbst_wieder_offen_sagt_warum(browser, tmp_path):
    env = _server(tmp_path)
    pid = Z.frage(env, "eingang_ohne_beleg", isin="ZZ00LIND0009", daten={"depot": "zweit", "stichtag": "2026-09-30", "bank": 40, "app": 0})
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            _mit_vorschlaegen(s.page, pid, {"wieder_offen": {"am": "2026-12-18T09:00:00Z", "grund": "die Buchung dazu wurde zurückgenommen"}})
            p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
            expect(p.locator("#nachAntwort")).to_contain_text("am 18.12.2026 von selbst wieder offen: die Buchung dazu wurde zurückgenommen")
            expect(p.locator(".pliste a[aria-current=true] .wieder-offen")).to_be_visible()
            s.sauber()
        finally:
            s.schliessen()
