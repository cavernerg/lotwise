"""Eine Frage zeigt dem KI-Programm Quelle und Eintrag wie der Oberfläche, aber nur über Positivlisten: Ohne sichtbare Beträge fehlt jeder
Betrag und jede Stückzahl, private Zahlungen bleiben privat, und ein unbekanntes Feld geht nicht hinaus."""
import json
import sqlite3
import threading
import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from lotwise import db
from lotwise.einlesen import annahme, pruefliste, quelle
from lotwise.web import nachlauf
from lotwise.web.schutz import Nutzer
from tests import fragen_muster as F
from tests import ki_hilfe as h


@pytest.fixture(scope="module")
def welt(tmp_path_factory):
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("lotwise.ki.rahmen.JE_MINUTE", 10**6)
        app = h.bauen(tmp_path_factory.mktemp("ki_quelle"), mp)
        with TestClient(app, base_url=h.BASIS) as c:
            yield app, c, app.state.konten.nutzer_ordner(1) / "depot.sqlite"


def _nutzer(app):
    return Nutzer("1", "erika", True, app.state.konten.nutzer_ordner(1))


def _je_fall(welt, nur=None):
    """Wie F.je_fall. Was ein Fall im Hintergrund angestoßen hat, endet mit ihm: Sonst schriebe es in den Bestand des nächsten."""
    for fall in F.je_fall(welt[2], nur, bilder=False):
        yield fall
        _ruhe(welt[0])


def _ruhe(app):
    ende = time.monotonic() + 60
    while nachlauf.laeuft(app, _nutzer(app)):
        assert time.monotonic() < ende
        time.sleep(0.02)


def _teile(f):
    return [*f["quelle"]["angaben"], *[a for e in f["eintrag"]["eintraege"] for a in e["angaben"]]]


def test_jede_frage_mit_quelle_und_eintrag(welt):
    """Sichtbar: jeder Wert steht da, unter dem Namen seiner Sorte. Verborgen: dieselben Angaben ohne einen Betrag, eine Stückzahl."""
    app, c, pfad = welt
    offen, zu = (h.Ki(c, h.schluessel(app, betraege=b)) for b in ("sichtbar", "verborgen"))
    for name, pid in _je_fall(welt):
        con = db.oeffnen(pfad)
        soll = pruefliste.als_api(con, pruefliste.zeile(con, pid))
        con.close()
        a, b = offen("frage", frage_id=pid)["frage"], zu("frage", frage_id=pid)["frage"]
        assert a["quelle"]["art"] == soll["quelle"]["art"] and a["eigene"] == soll["eigene"], name
        teile = _teile(soll)
        assert [(x["feld"], x["typ"]) for x in _teile(a)] == [(x["feld"], x["typ"]) for x in teile] == [(x["feld"], x["typ"]) for x in _teile(b)], name
        for x, s in zip(_teile(a), teile):
            werte = [x[k] for k in ("wert", "betrag", "name", "vorgang", "text") if x.get(k) is not None]
            assert (len(werte) == 1) == (s["wert"] is not None and not s.get("privat")), (name, x)      # private Texte sieht nur der angemeldete Nutzer
            assert werte or x["grund"], (name, x)
        for x in _teile(b):
            assert x["typ"] not in ("betrag", "stueck") or x["betrag"] is None and x.get("wert") is None, (name, x)
        for d in a["quelle"]["dokumente"]:
            assert set(d) == {"id", "dateiname"} and set(d["dateiname"]) == {"inhalt_aus_dokument"}


NEU = [("doppelt_verdacht/fassung", "fassung_neu", None), ("doppelt_verdacht/fassung", "fassung_alt", None), ("unbekanntes_layout/luecke/abweichung", "laut_beleg", None),
       ("unbekanntes_layout/luecke/abweichung", "behalten", None), ("kurs_unplausibel/einheitenwechsel", "prozent", None), ("kurs_unplausibel/einheitenwechsel", "je_stueck", None),
       ("kurs_unplausibel/waehrungswechsel", "waehrung_neu", None), ("kurs_unplausibel/waehrungswechsel", "waehrung_alt", None),
       ("kurs_unplausibel/keine_kurse", "handkurs", {"kurs": 12.5, "tag": "2026-11-18"}),
       ("kurs_unplausibel", "kurs_ok", None), ("kurs_unplausibel", "sperren", None), ("kurs_unplausibel/anderes_papier", "kurs_ok", None)]


@pytest.mark.parametrize("fall, antwort, werte", NEU, ids=lambda x: x if isinstance(x, str) else "")
def test_antwort_mit_probe_und_rueckweg(welt, fall, antwort, werte):
    """Jede Antwort, die einen Wert nimmt oder behält, geht auch hier: die Probe ändert nichts, der genannte Rückweg stellt die Frage wieder her."""
    app, c, pfad = welt
    ki = h.Ki(c, h.schluessel(app, recht="schreiben"))
    for _, pid in _je_fall(welt, [fall]):
        with closing(sqlite3.connect(pfad)) as con:
            stand = lambda: (con.execute("SELECT status FROM pruefpunkt WHERE id = ?", (pid,)).fetchone(),                                   # noqa: E731
                             con.execute("SELECT id, netto_ct, stueck_e6 FROM buchung WHERE aktiv = 1 ORDER BY id").fetchall(),
                             con.execute("SELECT papier_id, datum, kurs FROM kurs ORDER BY 1, 2, quelle").fetchall())
            vorher = stand()
            assert antwort in ki("frage", frage_id=pid)["frage"]["antworten"]
            w = {"frage_id": pid, "antwort": antwort, "grund": "laut Mensch", **({"werte": werte} if werte else {})}
            probe = ki("frage_beantworten", **w, probe=True)
            assert stand() == vorher
            r = ki("frage_beantworten", **w, bestaetigt=True)
            assert probe["umfang"] == r["umfang"] and stand()[0] == ("erledigt",)
            if werte:
                assert con.execute("SELECT kurs FROM kurs WHERE quelle = 'hand' AND datum = ?", (werte["tag"],)).fetchall() == [(12.5,)]
            assert bool(r["endgueltig"]) == (antwort == "fassung_neu") and r["zuruecknehmen"]      # als weitere Fassung bleibt der neue Beleg liegen
            for z in r["zuruecknehmen"]:
                ki(z["werkzeug"], **z["eingaben"], **({"grund": "wieder zurück"} if z["werkzeug"] != "frage_wieder_oeffnen" else {}))
            nachher = stand()
            assert nachher[1] == vorher[1] and set(nachher[2]) ^ set(vorher[2]) == set()


FASSUNG = ("doppelt_verdacht/fassung", "fassung_alt")


@pytest.fixture
def halt(monkeypatch):
    """Ein Nachlauf, der erst weitergeht, wenn der Test es sagt."""
    los, echt = threading.Event(), annahme.wartende

    def wartende(*a, **kw):
        assert not threading.current_thread().name.startswith("nachlauf") or los.wait(60)       # der Aufruf selbst wartet hier nicht
        return echt(*a, **kw)
    monkeypatch.setattr(annahme, "wartende", wartende)
    yield los
    los.set()


def test_probe_sagt_auch_neben_dem_nachlauf_was_die_antwort_tut(welt, halt):
    """Der Nachlauf entscheidet Belege und stellt Fragen, auch zwischen Probe und Antwort: Die Probe wartet, bis er fertig ist."""
    app, c, pfad = welt
    ki, n = h.Ki(c, h.schluessel(app, recht="schreiben")), _nutzer(app)
    for _, pid in _je_fall(welt, [FASSUNG[0]]):
        w, aus = {"frage_id": pid, "antwort": FASSUNG[1], "grund": "laut Mensch"}, []
        assert nachlauf.anstossen(app, n)
        t = threading.Thread(target=lambda: aus.append(ki("frage_beantworten", **w, probe=True)))
        t.start()
        t.join(0.5)
        frueh = list(aus)
        halt.set()
        t.join(60)
        _ruhe(app)
        r = ki("frage_beantworten", **w, bestaetigt=True, datenstand=aus[0]["datenstand"])
        assert aus[0]["umfang"] == r["umfang"] and not frueh and "Hintergrund" not in aus[0].get("hinweis", "")


def test_probe_sagt_wenn_im_hintergrund_noch_belege_laufen(welt, halt, monkeypatch):
    app, c, pfad = welt
    monkeypatch.setattr("lotwise.ki.rahmen.RUHE_WARTEN_S", 0.2)
    ki = h.Ki(c, h.schluessel(app, recht="schreiben"))
    for _, pid in _je_fall(welt, [FASSUNG[0]]):
        assert nachlauf.anstossen(app, _nutzer(app))
        r = ki("frage_beantworten", frage_id=pid, antwort=FASSUNG[1], grund="laut Mensch", probe=True)
        assert "Im Hintergrund entscheidet Lotwise gerade noch Belege" in r["hinweis"]
        halt.set()


def test_unbekanntes_geht_nicht_hinaus(welt, monkeypatch):
    app, c, pfad = welt
    echt = quelle.fuer

    def mehr(con, p):
        r = echt(con, p)
        r["quelle"]["geheim"] = r["eintrag"]["geheim"] = "GEHEIM-1"
        for a in r["quelle"]["angaben"]:
            a["geheim"] = "GEHEIM-2"
        return r
    monkeypatch.setattr(quelle, "fuer", mehr)
    ki = h.Ki(c, h.schluessel(app))
    for _, pid in _je_fall(welt, ["eingang_ohne_beleg/betrag"]):
        assert "GEHEIM" not in ki.roh("frage", frage_id=pid)[1]


def test_private_zahlung_bleibt_privat(welt):
    """Der Text der eigenen Kontozeile steht in der Oberfläche, im KI-Zugang weiter nicht."""
    app, c, pfad = welt
    for _, pid in _je_fall(welt, ["eingang_ohne_beleg/betrag"]):
        with closing(sqlite3.connect(pfad)) as con, con:
            dok = con.execute("SELECT dokument_id FROM pruefpunkt WHERE id = ?", (pid,)).fetchone()[0]
            e = json.loads(con.execute("SELECT daten FROM extrakt WHERE dokument_id = ? ORDER BY id DESC", (dok,)).fetchone()[0])
            for u in e["konto_umsaetze"]:
                u.update(kategorie="zahlungsverkehr", text="Miete an Erika Beispielfrau", name="Erika Beispielfrau")
            con.execute("INSERT INTO extrakt (dokument_id, parser, parser_version, daten) SELECT dokument_id, parser, parser_version || '.1', ? FROM extrakt WHERE dokument_id = ? LIMIT 1", (json.dumps(e), dok))
        text = h.Ki(c, h.schluessel(app)).roh("frage", frage_id=pid)[1]
        assert "nur auf dem Kontoauszug zu lesen" in text and "Beispielfrau" not in text and "Miete" not in text
        with closing(db.oeffnen(pfad)) as con:
            assert "Miete an Erika" in json.dumps(pruefliste.als_api(con, pruefliste.zeile(con, pid))["quelle"])       # die eigene Kontozeile im eigenen Konto


@pytest.mark.parametrize("name", ["kapitalmassnahme/tag_pruefen", "eingang_ohne_beleg/betrag", "unbekanntes_layout/luecke/abweichung"])
def test_eigene_antworten_und_schon_gebucht(tmp_path, monkeypatch, name):
    """Jeder Fall in einem eigenen Konto: Nach dem Schreiben arbeitet Lotwise im Hintergrund an der Datei weiter."""
    app = h.bauen(tmp_path, monkeypatch)
    pid = F.in_datei(app.state.konten.nutzer_ordner(1) / "depot.sqlite", [name], False)[name]
    with TestClient(app, base_url=h.BASIS) as c:
        ki, blind = h.Ki(c, h.schluessel(app, "schreiben")), h.Ki(c, h.schluessel(app, "schreiben", "verborgen"))
        antwort = lambda zugang, a, **werte: ("frage_beantworten", {"frage_id": pid, "antwort": a, "grund": "laut Nutzer", **({"werte": werte} if werte else {})}, zugang)       # noqa: E731
        ok = lambda t: t[2](t[0], **t[1])                                # noqa: E731
        fehler = lambda t: t[2].fehler(t[0], **t[1])                     # noqa: E731
        if name.endswith("tag_pruefen"):
            assert fehler(antwort(ki, "anderer_tag", datum="1890-01-01"))["felder"]["datum"]
            r = ok(antwort(ki, "anderer_tag", datum="2023-09-15"))
            assert r["endgueltig"] is False and r["frage"]["status"] == "erledigt"
        elif name.endswith("betrag"):
            assert fehler(antwort(blind, "betrag", netto=134.9))["grund"] == "betraege_verborgen"
            assert fehler(antwort(ki, "betrag", netto=134.9))["grund"] == "bestaetigung_fehlt"       # die Verbindung mit der Kontozeile löst kein Werkzeug
        else:
            f = fehler(antwort(ki, "so_buchen"))
            assert f["grund"] == "schon_gebucht" and "buchung_korrigieren" in f["hilfe"]
