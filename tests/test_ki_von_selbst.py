"""Was Lotwise nach dem Hochladen über den KI-Zugang von selbst tut, nennt die Antwort. Papier, Split und Kontozeile nimmt jeder Schlüssel
zurück, der ändern darf, mit dem genannten Aufruf; Depot und Konto nur der Mensch oder ein Schlüssel mit dem Recht. Nur erfundene Daten."""
import base64
import io
import json
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from lotwise import db
from lotwise.ausgabe import export_gesamt
from lotwise.einlesen import annahme, antworten, datei_gesamt, depots, selbst_zuordnen, von_selbst
from lotwise.kern import buchen
from tests import ki_hilfe as h
from tests import test_einlesen_muster as m
from tests.test_einlesen_selbst import KONTO, WELT, auszug, kauf, zeile
from tests.test_kontozeile_zuordnung import bild
from tests.test_selbst_zuordnen import _erstes_paket, _zweites_paket


def _lage(con):
    """Der Stand ohne die Fragen und ohne die Belege, die durch das Hochladen dazukommen."""
    b = bild(con)
    return {"buchungen": b["buchungen"], "konten": db.einstellung(con, "verrechnungskonten", {}), "nummern": sorted(n for (j,) in con.execute("SELECT bank_nummern FROM depot") for n in json.loads(j))}


@pytest.fixture
def bauen(tmp_path, monkeypatch):
    """bauen(füllen) → (Schlüssel ohne das Recht, Schlüssel mit ihm, Datenbank, hochladen(ki, *Extrakte))"""
    offen = []

    def machen(fuellen=None, depot=True):
        def datei(pfad):
            con = m.leer(pfad, depot=depot)
            con.ordner = tmp_path / "vorher"
            if fuellen:
                fuellen(con)
            con.commit()
            con.close()
        (tmp_path / "ki").mkdir()
        app = h.bauen(tmp_path / "ki", monkeypatch, muster=(datei, False))
        app.state.lesen, app.state.netz = m.lesen, lambda *a, **k: None
        client = TestClient(app, base_url=h.BASIS)
        client.__enter__()
        ohne, alles = (h.Ki(client, h.schluessel(app, "schreiben", name=n, ohne_rueckweg=darf)) for n, darf in (("Ohne", False), ("Alles", True)))
        con = db.oeffnen(app.state.konten.nutzer_ordner(1) / "depot.sqlite")
        offen.extend([con.close, lambda: client.__exit__(None, None, None)])
        return ohne, alles, con, app
    yield machen
    for f in offen:
        f()


def hochladen(ki, *extrakte):
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w") as z:
        for i, e in enumerate(extrakte):
            z.writestr(f"{i}.pdf", m.datei(e))
    return ki("beleg_hochladen", inhalt_base64=base64.b64encode(puffer.getvalue()).decode(), dateiname="belege.zip")


def _konto_zu(con, konto=KONTO):
    depots.konto_zuordnen(con, konto, "eigen")


def _vorher(*belege, konto=False):
    def fuellen(con):
        if konto:
            _konto_zu(con)
        annahme.einreichen(con, [(f"{i}.pdf", m.datei(e)) for i, e in enumerate(belege)], con.ordner, lesen=m.lesen)
    return fuellen


STEUER = auszug(zeile("steuer", "-5.35"))
FAELLE = {"depot": (None, False, [m.abrechnung(depot="05")]),
          "konto": (None, True, [STEUER, kauf(konto=KONTO)]),
          "papier": (None, True, [m.abrechnung(isin="ZZ00NEUW0001", name="NEUWERK AG", wkn="ZZN001")]),
          "kontozeile": (_vorher(kauf(), konto=True), True, [STEUER])}


def _gehen(ki, weg, **mehr):
    werte = {**weg["eingaben"], **{k: {"grund": "stimmt nicht", **mehr}[k] for k in weg["fehlt"]}}
    return ki(weg["werkzeug"], **werte, **({"bestaetigt": True} if weg["werkzeug"] == "buchung_ausser_kraft" else {}))


SATZ = "hat Lotwise von selbst zugeordnet; zurücknehmen kann es der Mensch in der Oberfläche oder ein Schlüssel mit dem Recht für Schritte ohne Rückweg."


@pytest.mark.parametrize("art", ["papier", "kontozeile"])
def test_der_genannte_rueckweg_geht_ohne_das_recht(bauen, art):
    fuellen, depot, belege = FAELLE[art]
    ohne, _, con, _ = bauen(fuellen, depot)
    vorher = _lage(con)
    r = hochladen(ohne, *belege)
    (g,) = r["von_selbst_getan"]
    assert g["art"] == art and r["von_selbst"] == {art: 1} == von_selbst.stand(con), r
    assert r["datenstand"] == db.datenstand(con) and r["belege_wartend"] == 0
    danach = _lage(con)
    assert danach != vorher
    if art == "papier":              # es geht im richtigen auf, und Trennen stellt es wieder her
        a = _gehen(ohne, g["rueckweg"], mit=WELT)
        assert a["endgueltig"] is False
        (zurueck,) = a["zuruecknehmen"]
        ohne(zurueck["werkzeug"], **zurueck["eingaben"])
        assert _lage(con) == danach
        return
    assert _gehen(ohne, g["rueckweg"])["endgueltig"] is False
    assert g["frage_id"] in [f["id"] for f in ohne("pruefliste", anzahl=200)["fragen"]]
    assert _lage(con) == vorher and ohne("zustand")["pruefliste"]["von_selbst"] == {}


@pytest.mark.parametrize("wer", ["schluessel", "mensch"])
@pytest.mark.parametrize("art", ["depot", "konto"])
def test_depot_und_konto_nimmt_nur_der_mensch_oder_das_recht_zurueck(bauen, art, wer):
    """Auch dann nicht, wenn dieser Schlüssel alle Belege gebracht und niemand etwas entschieden hat. Jede Stelle sagt dasselbe."""
    _, depot, belege = FAELLE[art]
    ohne, alles, con, _ = bauen(_vorher(*belege) if wer == "mensch" else None, depot)
    wege = []
    if wer == "schluessel":
        r = hochladen(ohne, *belege)
        wege += [g["rueckweg"] for g in r["von_selbst_getan"] if g["art"] == art]
        assert len(wege) == 1 and all(w["werkzeug"] != "frage_wieder_oeffnen" for w in r["zuruecknehmen"])
    (f,) = [x for x in ohne("pruefliste", bereich="von_selbst")["fragen"] if x["selbst"]["art"] == art]
    wege += [f["selbst"]["rueckweg"], ohne("frage", frage_id=f["id"])["frage"]["selbst"]["rueckweg"]]
    satz = f"Das {art.capitalize()} {SATZ}"
    assert all(w == {"werkzeug": None, "eingaben": {}, "fehlt": [], "hinweis": satz} for w in wege), wege
    vorher = bild(con)
    fehler = ohne.fehler("frage_wieder_oeffnen", frage_ids=[f["id"]])
    assert fehler["grund"] == "nur_oberflaeche" and satz in fehler["text"] and bild(con) == vorher
    assert ohne("frage_wieder_oeffnen", frage_ids=[f["id"]], probe=True)["endgueltig"] is True and bild(con) == vorher       # zeigen, was geschähe, geht
    weg = alles("frage", frage_id=f["id"])["frage"]["selbst"]["rueckweg"]
    assert weg["werkzeug"] == "frage_wieder_oeffnen"
    _gehen(alles, weg)
    assert bild(con)["buchungen"] != vorher["buchungen"] and ("neues_" + art) in [u for (u,) in con.execute("SELECT unterart FROM pruefpunkt WHERE status = 'offen'")]


def test_neu_zuordnen_darf_nur_der_mensch(bauen):
    ohne, alles, con, _ = bauen(None, False)
    (g,) = [x for x in hochladen(ohne, m.abrechnung(depot="05"))["von_selbst_getan"] if x["art"] == "depot"]
    assert alles("frage_wieder_oeffnen", frage_ids=[g["frage_id"]])["zuruecknehmen"] == []
    p = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND unterart = 'neues_depot'").fetchone()[0]
    assert ohne.fehler("nummern_zuordnen", zuordnungen=[{"frage_id": p, "antwort": "depot_neu", "name": "Meins"}], bestaetigt=True)["grund"] == "nur_oberflaeche"


def test_hingenommene_abweichung_uebersteht_das_zuruecknehmen(bauen):
    """Was der Mensch entschieden hat, geht nicht verloren: Ordnet er die Nummer wieder zu, gilt es weiter."""
    ohne, alles, con, _ = bauen(None, False)
    (g,) = [x for x in hochladen(ohne, m.abrechnung(depot="05"), m.bestandsbericht([m.position(m.ISIN["nord"], "39", "05")], "2026-09-30"))["von_selbst_getan"]
            if x["art"] == "depot"]
    p = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND art = 'bestand_abweichung'").fetchone()[0]
    alles("frage_beantworten", frage_id=p, antwort="quittieren", grund="so ist es", bestaetigt=True)
    vorher = con.execute("SELECT * FROM abgleich").fetchall()
    assert [r["status"] for r in vorher] == ["quittiert"]
    assert ohne.fehler("frage_wieder_oeffnen", frage_ids=[g["frage_id"]])["grund"] == "nur_oberflaeche"
    _gehen(alles, alles("frage", frage_id=g["frage_id"])["frage"]["selbst"]["rueckweg"])
    p = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND unterart = 'neues_depot'").fetchone()[0]
    alles("nummern_zuordnen", zuordnungen=[{"frage_id": p, "antwort": "depot_zu", "depot": "eigen"}], bestaetigt=True)
    for _ in range(100):
        if len(bild(con)["buchungen"]) == 1:
            break
        time.sleep(0.05)
    assert [tuple(r) for r in con.execute("SELECT * FROM abgleich")] == [tuple(r) for r in vorher]


@pytest.mark.parametrize("was", ["zuordnung", "buchung"])
def test_kennzeichen_aus_einem_export_erlaubt_nichts(tmp_path, bauen, was):
    """Ein Export behauptet, Lotwise habe die Nummern des Besitzers von selbst zugeordnet und seine Buchung von selbst gebucht."""
    quelle = m.leer(tmp_path / "q.sqlite", depot=False)
    quelle.ordner = tmp_path / "q"
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(selbst_zuordnen, "zuordnen", lambda c: False)
        annahme.einreichen(quelle, [(f"{i}.pdf", m.datei(e)) for i, e in enumerate([kauf(depot="05", konto=KONTO), STEUER])], quelle.ordner, lesen=m.lesen)
        from lotwise.einlesen import antworten
        for unterart, antwort, werte in (("neues_depot", "depot_neu", {"name": "Meins"}), ("neues_konto", "depot_zu", {"depot": "eigen"})):
            (p,) = quelle.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND unterart = ?", (unterart,)).fetchone()
            if unterart == "neues_konto":
                werte = {"depot": quelle.execute("SELECT id FROM depot").fetchone()[0]}
            antworten.antworten(quelle, p, antwort, werte)
            annahme.wartende(quelle)
        assert quelle.execute("SELECT count(*) FROM buchung").fetchone()[0] == 2
    did = quelle.execute("SELECT id FROM depot").fetchone()[0]
    quelle.execute("UPDATE pruefpunkt SET loesung = 'von selbst', daten = json_set(coalesce(daten, '{}'), '$.selbst', json_object('depot', ?)) WHERE unterart IN ('neues_depot', 'neues_konto')", (did,))
    ids = [i for (i,) in quelle.execute("SELECT id FROM pruefpunkt WHERE unterart IN ('neues_depot', 'neues_konto')")]
    # die Kontozeile „bestätigt“ in Wahrheit den Kauf des Besitzers
    kauf_id = quelle.execute("SELECT id FROM buchung WHERE art = 'kauf'").fetchone()[0]
    if was == "buchung":
        quelle.execute("UPDATE pruefpunkt SET daten = json_set(daten, '$.selbst.buchung', ?) WHERE unterart = 'konto'", (kauf_id,))
        quelle.execute("UPDATE beleg_bezug SET buchung_id = ?, rolle = 'bestaetigung' WHERE position IS NOT NULL", (kauf_id,))
    quelle.commit()
    inhalt = b"".join(export_gesamt.strom(quelle))
    quelle.close()

    def fuellen(con):
        con.execute("DELETE FROM papier")
        con.commit()
        datei_gesamt.einspielen(con, inhalt)
    ohne, _, con, _ = bauen(fuellen, False)
    vorher = bild(con)
    if was == "buchung":
        assert ohne.fehler("buchung_ausser_kraft", buchung_id=kauf_id, grund="gelogen", bestaetigt=True)["grund"] == "nur_oberflaeche"
    for i in ids:
        assert ohne("frage", frage_id=i)["frage"]["selbst"]["rueckweg"]["werkzeug"] is None
        assert ohne.fehler("frage_wieder_oeffnen", frage_ids=[i])["grund"] == "nur_oberflaeche"
    assert bild(con) == vorher


def test_anderes_depot_macht_das_konto_auch_hier_wieder_zur_frage(bauen):
    """Erst der Nachlauf nimmt die Zuordnung zurück; die Antwort auf das Hochladen nennt die Frage."""
    ohne, _, con, _ = bauen(None, False)
    assert hochladen(ohne, *_erstes_paket())["von_selbst"] == {"depot": 1, "konto": 1}
    r = hochladen(ohne, *_zweites_paket())
    assert db.einstellung(con, "verrechnungskonten", {}) == {} and r["von_selbst"] == {} and r["von_selbst_getan"] == []
    fragen = [f["id"] for f in r["fragen_neu"]]
    assert sorted(u for (u,) in con.execute(f"SELECT unterart FROM pruefpunkt WHERE status = 'offen' AND id IN ({','.join(map(str, fragen))})")) == ["neues_depot", "neues_konto"]
    assert {x[1] for x in bild(con)["buchungen"]} == {"kauf"}


def test_dauert_der_nachlauf_zu_lange_sagt_es_die_antwort(bauen, monkeypatch):
    from lotwise.ki import schreiben
    from lotwise.web import nachlauf
    ohne, _, con, _ = bauen(None, False)
    monkeypatch.setattr(schreiben, "NACHLAUF_WARTEN_S", 0.1)
    monkeypatch.setattr(nachlauf, "anstossen", lambda *a, **k: None)
    r = hochladen(ohne, m.abrechnung(depot="05"))
    assert r["von_selbst"] == {} and "läuft noch im Hintergrund" in r["hinweis"] and r["belege_wartend"] == 1


def test_ein_kauf_im_depot_des_kontos_zieht_die_zeile_auch_hier_um(bauen):
    """Die Zeile hatte Lotwise in das andere Depot gebucht, solange das Papier nur dort lag. Dafür braucht der Kauf kein weiteres Recht."""
    def fuellen(con):
        con.execute("INSERT INTO depot(id, name, bank_nummern) VALUES ('zwei', 'Zweites', ?)", (json.dumps([depots.nummer(m.voll("02"))]),))
        _vorher(kauf(depot="02", konto="9999999 02"), STEUER, konto=True)(con)
    ohne, _, con, _ = bauen(fuellen)
    depot = lambda: [d for (d,) in con.execute("SELECT depot_id FROM buchung WHERE art = 'steuer' AND aktiv = 1")]        # noqa: E731
    assert depot() == ["zwei"]
    r = hochladen(ohne, kauf(konto="9999999 01", beleg="7400502"))
    assert depot() == ["eigen"] and r["von_selbst"] == {"kontozeile": 1} and r["endgueltig"] is False


def test_schluesselnummer_aus_einem_export_gilt_hier_nicht(tmp_path, bauen):
    """In der Quelle hatte ein anderer Schlüssel mit derselben Nummer die Belege hochgeladen. Der Name bleibt für die Anzeige."""
    quelle = m.leer(tmp_path / "q.sqlite", depot=False)
    quelle.ordner = tmp_path / "q"
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(selbst_zuordnen, "zuordnen", lambda c: False)
        annahme.einreichen(quelle, [("a.pdf", m.datei(kauf(depot="05")))], quelle.ordner, lesen=m.lesen)
    for nr in (1, 2, 3):
        v = quelle.execute("INSERT INTO ki_vorgang(zugang, name, werkzeug, datenstand, umfang) VALUES (?, 'Von dort', 'beleg_hochladen', 1, '{}')", (nr,)).lastrowid
        quelle.execute("INSERT INTO ki_ziel(vorgang_id, art, ziel_id, neu) VALUES (?, 'dokument', 1, 1)", (v,))
    quelle.commit()
    inhalt = b"".join(export_gesamt.strom(quelle))
    quelle.close()

    def fuellen(con):
        con.execute("DELETE FROM papier")
        con.commit()
        datei_gesamt.einspielen(con, inhalt)
        assert [tuple(r) for r in con.execute("SELECT DISTINCT zugang, name FROM ki_vorgang")] == [(0, "Von dort")]
    bauen(fuellen, False)


@pytest.mark.parametrize("art", ["kontozeile", "papier"])
def test_rueckweg_der_uebrigen_arten_verliert_nichts_von_hand(bauen, tmp_path, art):
    """Der Mensch hat daran korrigiert und eine Buchung dazugetragen; der Schlüssel geht den genannten Rückweg und nimmt ihn wieder zurück."""
    fuellen, depot, belege = FAELLE[art]
    ohne, _, con, _ = bauen(fuellen, depot)
    (g,) = [x for x in hochladen(ohne, *belege)["von_selbst_getan"] if x["art"] == art]
    bid = con.execute("SELECT max(id) FROM buchung WHERE aktiv = 1").fetchone()[0]
    buchen.korrigieren(con, bid, {"notiz": "geprüft"})
    isin = con.execute("SELECT isin FROM papier WHERE id = (SELECT papier_id FROM buchung WHERE id = ?)", (bid,)).fetchone()[0]
    buchen.anlegen(con, {"art": "kauf", "depot": "eigen", "isin": isin, "datum": "2026-04-02", "stueck": 3, "brutto": 12, "netto": 12})
    lage = lambda: ([tuple(r) for r in con.execute("SELECT * FROM buchung ORDER BY id")], sorted(tuple(r) for r in con.execute("SELECT buchung_id, dokument_id, position, rolle FROM beleg_bezug")),        # noqa: E731
                    [tuple(r) for r in con.execute("SELECT * FROM papier ORDER BY id")], sorted(tuple(r) for r in con.execute("SELECT typ, kennung, papier_id FROM papier_kennung")),
                    [tuple(r) for r in con.execute("SELECT id, status, loesung FROM pruefpunkt")])
    vorher = lage()
    r = _gehen(ohne, g["rueckweg"], **({"mit": WELT} if art == "papier" else {}))
    assert r["endgueltig"] is False and lage() != vorher
    (z,) = r["zuruecknehmen"]
    ohne(z["werkzeug"], **z["eingaben"], **({"grund": "doch"} if art == "kontozeile" else {}))
    assert lage() == vorher


def test_wartende_uploads_bremsen_andere_konten_nicht(bauen, monkeypatch):
    """Acht Uploads eines Kontos, deren Nachlauf nicht fertig wird: Einer wartet, die übrigen antworten sofort, und ein anderes Konto merkt nichts davon."""
    from concurrent.futures import ThreadPoolExecutor

    from lotwise.ki import schreiben
    from lotwise.web import nachlauf
    ohne, alles, con, app = bauen(None, False)
    anderes = h.Ki(ohne.c, h.schluessel(app, konto=2))
    anderes("zustand")
    monkeypatch.setattr(schreiben, "NACHLAUF_WARTEN_S", 6)
    monkeypatch.setattr(nachlauf, "anstossen", lambda *a, **k: None)
    dauer = []

    def laden(i):
        while True:                       # gelesen werden nur wenige zugleich, dann sagt die Antwort „gleich noch einmal“
            beginn = time.monotonic()
            try:
                r = hochladen((ohne, alles)[i % 2], m.abrechnung(depot="05", beleg=f"74006{i:02}"))
            except AssertionError as f:
                assert "bremse" in str(f)
                time.sleep(0.3)
                continue
            dauer.append(time.monotonic() - beginn)
            return r
    with ThreadPoolExecutor(8) as faeden:
        laufend = [faeden.submit(laden, i) for i in range(8)]
        ende = time.monotonic() + 5
        while con.execute("SELECT count(*) FROM dokument").fetchone()[0] < 4 and time.monotonic() < ende:
            time.sleep(0.02)
        zeiten = []
        while not all(x.done() for x in laufend):
            beginn = time.monotonic()
            anderes("zustand")
            zeiten.append(time.monotonic() - beginn)
            time.sleep(0.05)
        antworten_ = [x.result() for x in laufend]
    assert max(zeiten) < 2, zeiten
    assert all("läuft noch im Hintergrund" in r["hinweis"] and "von_selbst" in r["hinweis"] for r in antworten_)
    assert sum(d < 6 for d in dauer) >= 6, dauer
    # der Platz ist wieder frei: Der nächste wartet
    beginn = time.monotonic()
    hochladen(ohne, m.abrechnung(depot="05", beleg="7400699"))
    assert time.monotonic() - beginn >= 6


def test_acht_konten_die_warten_bremsen_ein_neuntes_nicht(bauen, monkeypatch):
    """Je Konto ein Upload, dessen Nachlauf nicht fertig wird: Über alle Konten warten höchstens vier, die übrigen antworten sofort mit dem Weg."""
    from concurrent.futures import ThreadPoolExecutor

    from lotwise.ki import schreiben, zugang
    from lotwise.web import nachlauf
    ohne, _, _, app = bauen(None, False)
    konten = [1, 2]
    for i in range(7):
        k = app.state.konten.anlegen(f"nutzer{i}", f"muster-passwort-{i}")
        m.leer(app.state.konten.nutzer_ordner(k) / "depot.sqlite", depot=False).close()
        zugang.einstellen(app.state.konten, k, erlaubt=True)
        konten.append(k)
    kis = [h.Ki(ohne.c, h.schluessel(app, "schreiben", konto=k)) for k in konten]
    for ki in kis:
        ki("zustand")
    monkeypatch.setattr(schreiben, "NACHLAUF_WARTEN_S", 12)
    monkeypatch.setattr(nachlauf, "anstossen", lambda *a, **k: None)

    def laden(ki):
        while True:                       # gelesen werden nur wenige zugleich, dann sagt die Antwort „gleich noch einmal“
            beginn = time.monotonic()
            try:
                return hochladen(ki, m.abrechnung(depot="05", beleg="7400641")), time.monotonic() - beginn
            except AssertionError as f:
                assert "bremse" in str(f)
                time.sleep(0.2)
    zeiten = []
    with ThreadPoolExecutor(8) as faeden:
        laufend = [faeden.submit(laden, ki) for ki in kis[:8]]
        while not all(x.done() for x in laufend):
            beginn = time.monotonic()
            kis[8]("zustand")
            zeiten.append(time.monotonic() - beginn)
            time.sleep(0.5)                 # unter der Grenze für Aufrufe je Minute
        ergebnisse = [x.result() for x in laufend]
    assert max(zeiten) < 3, zeiten
    assert sum(d >= 12 for _, d in ergebnisse) == 4, [d for _, d in ergebnisse]
    assert all("läuft noch im Hintergrund" in r["hinweis"] and "von_selbst" in r["hinweis"] for r, _ in ergebnisse)
    assert app.state.ki_wartet == set()


@pytest.mark.parametrize("art", ["depot", "konto"])
def test_ignorierte_nummer_oeffnet_nur_der_mensch_oder_das_recht(bauen, art):
    """Danach ist nichts zugeordnet und nichts gebucht, auch nicht nach einem weiteren Beleg; und kein Hinweis nennt einen Rückweg."""
    def fuellen(con):
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(selbst_zuordnen, "zuordnen", lambda c: False)
            _vorher(m.abrechnung(depot="05") if art == "depot" else STEUER)(con)
            antworten.antworten(con, con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND unterart = ?", (f"neues_{art}",)).fetchone()[0], "ignorieren")
    ohne, alles, con, _ = bauen(fuellen, art == "konto")
    p = con.execute("SELECT id FROM pruefpunkt WHERE loesung = 'ignorieren'").fetchone()[0]
    vorher = bild(con)
    satz = f"Die Nummer dieses {art.capitalize()}s wird nicht verwendet; zurücknehmen kann es der Mensch in der Oberfläche oder ein Schlüssel mit dem Recht für Schritte ohne Rückweg."
    f = ohne.fehler("frage_wieder_oeffnen", frage_ids=[p])
    assert f["grund"] == "nur_oberflaeche" and satz in f["text"] and bild(con) == vorher
    assert ohne("frage_wieder_oeffnen", frage_ids=[p], probe=True)["endgueltig"] is True and bild(con) == vorher
    beleg = m.abrechnung(depot="05", beleg="7400533", stueck="3") if art == "depot" else kauf(konto=KONTO)
    hochladen(ohne, beleg)
    zuordnung_ = lambda: ([d for (d,) in con.execute("SELECT bank_nummern FROM depot")], [d for d in db.einstellung(con, "verrechnungskonten", {}).values() if d])        # noqa: E731
    stand = zuordnung_()
    assert {x[1] for x in bild(con)["buchungen"]} == ({"kauf"} if art == "konto" else set())
    alles("frage_wieder_oeffnen", frage_ids=[p])
    hochladen(ohne, m.abrechnung(depot="05" if art == "depot" else "01", beleg="7400534", stueck="4"))
    assert zuordnung_() == stand and con.execute("SELECT status FROM pruefpunkt WHERE id = ?", (p,)).fetchone()[0] == "offen"
    assert "steuer" not in {x[1] for x in bild(con)["buchungen"]}
    # selbst ignorieren kann dieser Schlüssel darum auch nicht: Er käme nicht mehr zurück
    for ki, geht in ((ohne, False), (alles, True)):
        w = {"zuordnungen": [{"frage_id": p, "antwort": "ignorieren"}], "bestaetigt": True}
        schau = ki("nummern_zuordnen", **{**w, "probe": True})
        assert ("frage_wieder_oeffnen" in json.dumps(schau)) == geht and schau["endgueltig"] is not geht
        if not geht:
            assert ki.fehler("nummern_zuordnen", **w)["grund"] == "nur_oberflaeche"
        else:
            assert [z["werkzeug"] for z in ki("nummern_zuordnen", **w)["zuruecknehmen"]] == ["frage_wieder_oeffnen"]
