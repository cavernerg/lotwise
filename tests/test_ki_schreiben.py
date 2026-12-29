"""Schreibende Werkzeuge: gleiches Ergebnis wie die Oberfläche, Probelauf ohne jede Spur, Rückweg, Rechte, verborgene Beträge,
Protokoll, Nachlauf und Hochladen. Zwei Konten mit demselben Bestand: im ersten schreibt das KI-Programm, im zweiten die Oberfläche."""
import base64
import dataclasses
import inspect
import io
import json
import re
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.abgleich import bank
from lotwise.einlesen import annahme, depots, papier_selbst, stapel
from lotwise.kern import buchen
from lotwise.ki import formen as fo, protokoll, rahmen, schreiben, zugang  # noqa: F401  (schreiben meldet die Werkzeuge an)
from lotwise.ki.filter import K
from lotwise.ki.rahmen import ANTWORT_MAX, WERKZEUGE
from lotwise.web import app as webapp
from tests import ki_hilfe as h
from tests import test_einlesen_muster as m
from tests.test_kurse_splits import _fall

NORD, LIND, WELT, NEU = m.ISIN["nord"], "ZZ00LIND0009", m.ISIN["welt"], "ZZ00KN000000"
KOPF = "Datum;Art;ISIN;Stück;Betrag;Papiername\n"
CSV = KOPF + f"2026-03-02;kauf;{NORD};7;543,21;Nord\n2026-03-03;kauf;{WELT};3;210,00;Welt\n"
KAUF = {"art": "kauf", "isin": NORD, "datum": "2026-04-07", "stueck": 7, "netto": 543.21}
EINZAHLUNG = {"art": "einzahlung", "datum": "2026-04-07", "betrag": 543.21, "bankkonto": "Tagesgeld", "waehrung": "EUR", "neues_bankkonto": True, "depot": "eigen"}
BLEIBT = ("ki_vorgang", "ki_ziel")


def _fuellen(datei):
    """Musterdepot und je eine offene Frage zu jedem Sammelfenster."""
    ms.muster_datei(datei, True)
    con = db.oeffnen(datei)
    _fall(con, "ZZ00SPLA0001", 501, 40, 700)
    db.schreibe(con, bank.nachbewerten)
    db.schreibe(con, lambda c: buchen._korrektur(c, "kennung", None, {"kennung": WELT, "typ": "isin"}, papier_selbst.GRUND, papier_id=buchen.papier_id(c, WELT)))
    belege = [m.abrechnung(isin=NEU, name=None, beleg="7000001"), m.abrechnung(depot="05", beleg="7000002"),
              m.abrechnung(beleg="7000003", urteil="pruefen", gruende=["Layout unsicher"], datum="2026-02-02")]
    annahme.einreichen(con, [(f"{i}.pdf", m.datei(b)) for i, b in enumerate(belege)] + [("w.pdf", m.datei(None, belegart="unbekannt"))],
                       datei.parent / "belege", lesen=m.lesen)
    con.close()


@pytest.fixture
def app(tmp_path, monkeypatch):
    a = h.bauen(tmp_path, monkeypatch, muster=(_fuellen, _fuellen))
    a.state.lesen, a.state.netz = m.lesen, lambda *a, **k: None
    return a


@pytest.fixture
def c(app):
    with TestClient(app, base_url=h.BASIS) as c:
        for i in (1, 2):                            # das erste Öffnen legt die Vergleichsindizes an
            webapp.oeffne(app, webapp.Nutzer(str(i), "x", False, app.state.konten.nutzer_ordner(i))).close()
        yield c


@pytest.fixture
def ki(app, c):
    return h.Ki(c, h.schluessel(app, "schreiben"))


@pytest.fixture
def con(app):
    v = db.oeffnen(app.state.konten.nutzer_ordner(1) / "depot.sqlite")
    yield v
    v.close()


def _abzug(con, ohne=()):
    """Inhalt der Datenbank als Text; ohne=Tabellen, die der Vergleich auslässt. Zeitstempel zählen nicht."""
    zeit = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d[.\d]*(?:\+00:00)?")
    wer = re.compile(', "upload": true')        # wer den Nachlauf auslöst, ist an der Oberfläche ein anderer
    return [wer.sub("", zeit.sub("ZEIT", z)) for z in con.iterdump() if not any(z.startswith(f'INSERT INTO "{t}"') for t in ohne)]


def _frage(con, art, unterart=None):
    return con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND art = ? AND unterart IS ?", (art, unterart)).fetchone()[0]


def _nachlauf_ende(ki):
    """Der Nachlauf im Hintergrund erhöht den Datenstand ebenfalls."""
    ende = time.monotonic() + 30
    while any(z["laeuft"] for z in getattr(ki.c.app.state, "nachlauf", {}).values()):
        assert time.monotonic() < ende
        time.sleep(0.02)


def _sicher(ki):
    return [{k: f[k] for k in ("frage_id", "vorschlag")} for f in ki("sammelfenster", art="sicher")["sicher"]]


def _selbst(con):
    """ISIN eines Papiers, das Lotwise selbst angelegt hat (in beiden Konten gleich)."""
    return con.execute("SELECT isin FROM papier WHERE id IN (SELECT papier_id FROM korrektur WHERE feld = 'kennung' AND grund = ?) ORDER BY id", (papier_selbst.GRUND,)).fetchone()[0]


def _aufrufe(ki, con):
    """Je schreibendem Werkzeug ein Aufruf, der etwas ändert (ohne Vorbereitung möglich)."""
    papier = {"name": "Neu AG", "waehrung": "EUR", "kursquelle": "hand"}
    bid = con.execute("SELECT id FROM buchung WHERE art = 'kauf' AND aktiv = 1 ORDER BY id LIMIT 1").fetchone()[0]
    stapel_frei = con.execute("SELECT b.id FROM buchung b WHERE art = 'dividende' AND aktiv = 1 ORDER BY id DESC LIMIT 1").fetchone()[0]
    einstand = con.execute("SELECT buchung_id FROM pruefpunkt WHERE art = 'einstand_offen' AND status = 'offen'").fetchone()[0]
    return {
        "frage_beantworten": {"frage_id": _frage(con, "einstand_offen"), "antwort": "wert", "werte": {"netto": 543.21}, "grund": "laut Unterlage"},
        "sichere_vorschlaege_buchen": {"vorschlaege": _sicher(ki)},
        "splits_buchen": {"frage_ids": [_frage(con, "kapitalmassnahme", "split")]},
        "offene_papiere_anlegen": {"papiere": [{"frage_id": _frage(con, "unbekanntes_papier"), "papier": papier}], "bestaetigt": True},
        "nummern_zuordnen": {"zuordnungen": [{"frage_id": _frage(con, "unbekanntes_layout", "neues_depot"), "antwort": "depot_neu", "name": "Zweites"}], "bestaetigt": True},
        "schreiben_ablegen": {"frage_ids": [_frage(con, "unbekanntes_layout", "unbekannt")]},
        "buchung_anlegen": {"buchung": KAUF},
        "kontobuchung_anlegen": EINZAHLUNG,
        "buchung_korrigieren": {"buchung_id": bid, "aenderungen": {"notiz": "geprüft"}, "grund": "Nachtrag"},
        "buchung_ausser_kraft": {"buchung_id": stapel_frei, "grund": "doppelt", "bestaetigt": True},
        "einstand_eintragen": {"buchung_id": einstand, "einstand": 543.21, "grund": "laut Unterlage"},
        "import_uebernehmen": {"inhalt": CSV},
        "beleg_hochladen": {"inhalt_base64": base64.b64encode(m.datei(m.abrechnung(beleg="7000009", datum="2026-06-02"))).decode(), "dateiname": "k.pdf"},
        "papier_anlegen": {"papier": {"isin": "ZZ00KN000010", **papier}, "bestaetigt": True},
        "papier_aendern": {"papier": NORD, "aenderungen": {"branche": "Energie"}, "grund": "Nachtrag"},
        "papiere_durchgesehen": {"papiere": [_selbst(con)]},
        "papier_zusammenfuehren": {"papier": LIND, "mit": NORD, "grund": "dieselbe Aktie"},
        "kurs_von_hand": {"papier": LIND, "datum": "2026-06-09", "kurs": 12.5, "grund": "Kurs der Bank", "trotz_abweichung": True, "bestaetigt": True},
    }


OHNE_VORBEREITUNG_NICHT = {"korrektur_zuruecknehmen", "kontobuchung_ausser_kraft", "import_zuruecknehmen", "frage_wieder_oeffnen", "beleg_neu_lesen", "datei_upload_anfordern",
                          "papier_trennen"}


# ohne Rückweg oder mit weitreichender Folge: immer bestätigen; bei den anderen hängt es von der Antwort oder Änderung ab
BESTAETIGEN = {"import_zuruecknehmen", "kurs_von_hand", "buchung_ausser_kraft", "kontobuchung_ausser_kraft", "papier_anlegen", "offene_papiere_anlegen",
               "nummern_zuordnen"}
JE_NACH_EINGABE = {"frage_beantworten", "papier_aendern", "buchung_anlegen", "kontobuchung_anlegen", "import_uebernehmen"}


def test_liste_der_werkzeuge(app, c, ki, con):
    alle = ki.werkzeuge()
    assert set(alle) == set(WERKZEUGE)
    schreibend = {n for n, w in WERKZEUGE.items() if w.schreibt}
    assert schreibend == set(_aufrufe(ki, con)) | OHNE_VORBEREITUNG_NICHT
    assert alle["import_vorschau"]["annotations"]["readOnlyHint"]
    for n in schreibend - {"datei_upload_anfordern"}:
        felder = alle[n]["inputSchema"]["properties"]
        assert felder["probe"]["default"] is False and "datenstand" in felder, n
        assert len(alle[n]["description"]) < 2000 and re.fullmatch("[a-z0-9_]+", n), n
        assert ("bestaetigt" in felder) == (n in BESTAETIGEN | JE_NACH_EINGABE) and WERKZEUGE[n].zerstoert == (n in BESTAETIGEN), n
    nur_lesen = h.Ki(c, h.schluessel(app, "lesen"))
    assert not schreibend & set(nur_lesen.werkzeuge())
    vorher = _abzug(con)
    for n, werte in _aufrufe(ki, con).items():
        assert nur_lesen.fehler(n, **werte)["grund"] == "nur_lesen"
    assert _abzug(con) == vorher


def test_probe_zeigt_alles_und_aendert_nichts(app, ki, con, monkeypatch):
    from lotwise.web import nachlauf
    angestossen = []
    monkeypatch.setattr(nachlauf, "anstossen", lambda *a: angestossen.append(a))
    ordner = app.state.konten.nutzer_ordner(1)
    aufrufe = _aufrufe(ki, con)
    vorher, dateien = list(con.iterdump()), sorted(p for p in ordner.rglob("*") if "sqlite" not in p.name)
    for n, werte in aufrufe.items():
        r = ki(n, **{**werte, "bestaetigt": False} if "bestaetigt" in werte else werte, probe=True)
        assert r["probe"] is True and r["datenstand"] == db.datenstand(con), n
        assert r.get("umfang") or r.get("summen"), (n, r)
        assert all(b["id"] is None for b in r.get("buchungen", []) if b["neu"]), n
        assert list(con.iterdump()) == vorher, n
    assert sorted(p for p in ordner.rglob("*") if "sqlite" not in p.name) == dateien and not angestossen


@pytest.mark.parametrize("name", sorted({n for n, w in WERKZEUGE.items() if w.schreibt} - OHNE_VORBEREITUNG_NICHT) or ["fehlt"])
def test_gleiches_ergebnis_wie_die_oberflaeche(app, c, ki, con, name, monkeypatch):
    """Werkzeug im ersten Konto, Oberfläche im zweiten: danach steht in beiden Datenbanken dasselbe."""
    from lotwise.web import nachlauf
    monkeypatch.setattr(nachlauf, "anstossen", lambda *a: None)            # die wartenden Belege prüft ein eigener Test
    w = _aufrufe(ki, con)[name]
    post, put, delete = "POST", "PUT", "DELETE"
    nr = w.get("frage_id")
    with TestClient(app, base_url=h.BASIS, headers={"Origin": h.BASIS}) as o:
        assert o.post("/api/anmeldung/lokal", json={"name": "max", "passwort": h.PW2}).status_code == 200
        if name == "sichere_vorschlaege_buchen":
            f = o.get("/api/pruefliste/sicher").json()["fragen"]
            weg = post, "/api/pruefliste/sicher", {"ids": [x["id"] for x in f], "pruef": {str(x["id"]): x["pruef"] for x in f}}
        elif name == "import_uebernehmen":
            stand = o.post("/api/import?vorschau=1", files={"datei": ("i.csv", CSV.encode())}).json()["datenstand"]
            r = o.post("/api/import", files={"datei": ("i.csv", CSV.encode())}, data={"datenstand": str(stand)})
            weg = None
        elif name == "beleg_hochladen":
            r = o.post("/api/dokumente", files=[("dateien", ("k.pdf", base64.b64decode(w["inhalt_base64"]), "application/pdf"))])
            weg = None
        else:
            weg = {
                "frage_beantworten": lambda: (post, f"/api/pruefliste/{nr}", {k: w[k] for k in ("antwort", "werte", "grund")}),
                "splits_buchen": lambda: (post, "/api/pruefliste/splits", {"ids": w["frage_ids"]}),
                "offene_papiere_anlegen": lambda: (post, "/api/pruefliste/papiere", {"papiere": [{"id": p["frage_id"], "papier": p["papier"]} for p in w["papiere"]]}),
                "nummern_zuordnen": lambda: (post, f"/api/pruefliste/{w['zuordnungen'][0]['frage_id']}", {"antwort": "depot_neu", "werte": {"name": "Zweites"}}),
                "schreiben_ablegen": lambda: (post, "/api/pruefliste/ablegen", {"ids": w["frage_ids"]}),
                "buchung_anlegen": lambda: (post, "/api/buchungen", {"buchung": w["buchung"]}),
                "kontobuchung_anlegen": lambda: (post, "/api/kontobuchungen", {"buchung": {**{k: w[k] for k in ("art", "datum", "betrag")},
                                                                                              "konto_neu": {"name": "Tagesgeld", "waehrung": "EUR", "depot": "eigen"}}}),
                "buchung_korrigieren": lambda: (post, f"/api/buchungen/{w['buchung_id']}/korrekturen", {"aenderungen": w["aenderungen"], "grund": w["grund"]}),
                "buchung_ausser_kraft": lambda: (delete, f"/api/buchungen/{w['buchung_id']}", {"grund": w["grund"]}),
                "einstand_eintragen": lambda: (post, f"/api/pruefliste/{_frage(con, 'einstand_offen')}", {"antwort": "wert", "werte": {"netto": 543.21}, "grund": w["grund"]}),
                "papier_anlegen": lambda: (post, "/api/papiere", {"papier": w["papier"]}),
                "papier_aendern": lambda: (put, f"/api/papiere/{NORD}", {"felder": w["aenderungen"], "grund": w["grund"]}),
                "papiere_durchgesehen": lambda: (post, "/api/papiere/bestaetigen", {"isins": w["papiere"]}),
                "papier_zusammenfuehren": lambda: (post, f"/api/papiere/{w['papier']}/zusammenfuehren", {"mit": w["mit"], "grund": w["grund"]}),
                "kurs_von_hand": lambda: (post, "/api/kurse", {"kurs": {"isin": LIND, "datum": w["datum"], "kurs": w["kurs"]}, "grund": w["grund"]}),
            }[name]()
        if weg:
            r = o.request(weg[0], weg[1], json=weg[2])
        assert r.status_code in (200, 201), r.text
    aus = ki(name, **w)
    assert aus["probe"] is False and (aus["zuruecknehmen"] or aus.get("hinweis")), aus
    andere = db.oeffnen(app.state.konten.nutzer_ordner(2) / "depot.sqlite")
    # nummern_zuordnen lässt die wartenden Belege im Hintergrund laufen, die Einzelantwort der Oberfläche nimmt die ersten gleich mit
    ohne = (*BLEIBT, "einstellung", "beleg_bezug", "buchung", "beleg_schluessel", "dokument", "pruefpunkt") if name == "nummern_zuordnen" else BLEIBT
    seite, dort = _abzug(con, ohne), _abzug(andere, ohne)
    if name in ("beleg_hochladen", "einstand_eintragen", "frage_beantworten", "sichere_vorschlaege_buchen"):
        # Diese Wege der Oberfläche nehmen die wartenden Belege gleich mit, hier tut es der Nachlauf danach: gleicher Inhalt, nur anders gezählt
        annahme.wartende(con, abschnitt="auto")
        seite, dort = ([z for z in x if "'datenstand'" not in z] for x in (_abzug(con, ohne), dort))
    assert seite == dort
    andere.close()
    v = protokoll.liste(con)["vorgaenge"]
    assert [(x["werkzeug"], x["zugang"]) for x in v] == [(name, "Rechner")] and v[0]["umfang"]


def test_ergebnis_nennt_den_rueckweg_und_er_wirkt(ki, con):
    """Jeder genannte Aufruf geht so, wie er dasteht, und stellt Bestand und Fragen wieder her."""
    from lotwise.web.routen_papiere import _bestaende

    def stand():
        return _bestaende(con), sorted(r[0] for r in con.execute("SELECT schluessel FROM pruefpunkt WHERE status = 'offen'"))
    aufrufe = _aufrufe(ki, con)
    for n in ("buchung_anlegen", "kontobuchung_anlegen", "buchung_korrigieren", "buchung_ausser_kraft", "import_uebernehmen", "schreiben_ablegen", "papier_aendern", "einstand_eintragen",
              "frage_beantworten"):
        vorher = stand()
        r = ki(n, **aufrufe[n])
        assert r["zuruecknehmen"], n
        for z in r["zuruecknehmen"]:
            w = dict(z["eingaben"])
            felder = ki.werkzeuge()[z["werkzeug"]]["inputSchema"]["properties"]
            w.update({k: v for k, v in (("grund", "zurück"), ("bestaetigt", True)) if k in felder})
            ki(z["werkzeug"], **w)
        assert stand() == vorher, n


def test_vermerk_im_nachbarn_nie(app, ki, con):
    """Ein Schlüssel schreibt nur im eigenen Konto."""
    andere = db.oeffnen(app.state.konten.nutzer_ordner(2) / "depot.sqlite")
    vorher = list(andere.iterdump())
    ki("buchung_anlegen", buchung=KAUF)
    assert list(andere.iterdump()) == vorher
    andere.close()


def test_eingaben_werden_nie_uebergangen(ki, con):
    vorher = list(con.iterdump())
    assert "prob" in ki.fehler("buchung_anlegen", buchung=KAUF, prob=True)["felder"]
    assert ki.fehler("buchung_anlegen", buchung={**KAUF, "probe": True})["felder"] == {"buchung.probe": "unbekanntes Feld"}
    assert "aenderungen" in ki.fehler("buchung_korrigieren", buchung_id=1, aenderungen={}, grund="leer")["felder"]
    assert "grund" in ki.fehler("buchung_korrigieren", buchung_id=1, aenderungen={"notiz": "x"})["felder"]
    assert ki.fehler("buchung_korrigieren", buchung_id=10**9, aenderungen={"notiz": "x"}, grund="gibt es nicht")["code"] == "nicht_gefunden"
    for w in (float("inf"), float("nan"), "unendlich"):
        assert ki.fehler("einstand_eintragen", buchung_id=1, einstand=str(w), grund="falsche Zahl")["felder"]
    assert ki.fehler("beleg_hochladen")["felder"] and ki.fehler("beleg_hochladen", inhalt_base64="%%%")["felder"]
    assert ki.fehler("import_uebernehmen")["felder"] and ki.fehler("import_uebernehmen", inhalt=CSV, vorschau_id="x")["felder"]
    assert list(con.iterdump()) == vorher


def test_bestaetigung_fuer_zerstoerende(ki, con):
    aufrufe, vorher = _aufrufe(ki, con), list(con.iterdump())
    for n in BESTAETIGEN - {"import_zuruecknehmen", "kontobuchung_ausser_kraft"}:
        f = ki.fehler(n, **{**aufrufe[n], "bestaetigt": False})
        assert f["grund"] == "bestaetigung_fehlt" and "nichts geschehen" in f["text"]
    assert ki.fehler("import_zuruecknehmen", stapel_id=1, grund="ganz falsch")["grund"] == "bestaetigung_fehlt"
    assert ki.fehler("kontobuchung_ausser_kraft", kontobuchung_id=1, grund="ganz falsch")["grund"] == "bestaetigung_fehlt"
    f = ki.fehler("frage_beantworten", frage_id=_frage(con, "bestand_abweichung"), antwort="quittieren", grund="stimmt so")
    assert f["grund"] == "bestaetigung_fehlt"
    for art, unterart, antwort, werte in (("unbekanntes_papier", None, "anlegen", {"papier": {"name": "Neu AG"}}),
                                          ("unbekanntes_layout", "neues_depot", "depot_neu", {"name": "Zweites"})):
        f = ki.fehler("frage_beantworten", frage_id=_frage(con, *[x for x in (art, unterart) if x]), antwort=antwort, werte=werte, grund="neu")
        assert f["grund"] == "bestaetigung_fehlt", antwort
    f = ki.fehler("papier_aendern", papier=NORD, kennungen_neu=[{"kennung": "ZZ00KN000028", "typ": "isin"}], grund="frühere ISIN")
    assert f["grund"] == "bestaetigung_fehlt"
    assert list(con.iterdump()) == vorher


# Antworten auf Fragen und ob es danach einen Rückweg gibt: abgeleitet aus dem, was geschieht, nicht aus einer Liste
def _ohne_rueckweg(con):
    neu = {"name": "Neu AG", "waehrung": "EUR", "kursquelle": "hand"}
    return {
        "offene_papiere_anlegen": {"papiere": [{"frage_id": _frage(con, "unbekanntes_papier"), "papier": neu}]},
        "nummern_zuordnen": {"zuordnungen": [{"frage_id": _frage(con, "unbekanntes_layout", "neues_depot"), "antwort": "depot_neu", "name": "Zweites"}]},
        "papier_anlegen": {"papier": {"isin": "ZZ00KN000010", **neu}},
        "papier_aendern": {"papier": NORD, "aenderungen": {"branche": "Energie"}, "kennungen_neu": [{"kennung": "ZZ00KN000028", "typ": "isin"}], "grund": "frühere ISIN"},
        "kurs_von_hand": {"papier": LIND, "datum": "2026-06-09", "kurs": 12.5, "grund": "Kurs der Bank", "trotz_abweichung": True},
        "frage_beantworten": {"frage_id": _frage(con, "bestand_abweichung"), "antwort": "quittieren", "grund": "stimmt so"},
    }


def test_ohne_das_dritte_recht_geht_nichts_ohne_rueckweg(app, c, ki, con):
    """`bestaetigt` setzt das KI-Programm selbst, auch auf eine untergeschobene Anweisung hin: Es genügt nicht."""
    ohne = h.Ki(c, h.schluessel(app, "schreiben", ohne_rueckweg=False))
    assert ohne("zustand")["zugang"]["ohne_rueckweg"] is False and ki("zustand")["zugang"]["ohne_rueckweg"] is True
    vorher = list(con.iterdump())
    for n, w in _ohne_rueckweg(con).items():
        for ja in (False, True):
            f = ohne.fehler(n, **w, bestaetigt=ja)
            assert f["grund"] == "nur_oberflaeche" and "nichts geschehen" in f["text"] and "Lotwise" in f["hilfe"], (n, f)
        r = ohne(n, **w, probe=True)                       # zeigen, was der Mensch dann selbst tut, darf es
        assert r["endgueltig"] is True and "keinen Rückweg" in r["hinweis"], n
        assert ki.fehler(n, **w)["grund"] == "bestaetigung_fehlt", n
    assert list(con.iterdump()) == vorher
    frage = {"frage_id": _frage(con, "einstand_offen"), "antwort": "wert", "werte": {"netto": 543.21}, "grund": "laut Unterlage"}
    r = ohne("frage_beantworten", **frage)                 # mit Rückweg: weder Recht noch Bestätigung nötig
    assert r["endgueltig"] is False and r["zuruecknehmen"]
    bid = ohne("buchung_anlegen", buchung=KAUF)["buchungen"][0]["id"]
    assert ohne.fehler("buchung_ausser_kraft", buchung_id=bid, grund="doppelt")["grund"] == "bestaetigung_fehlt"
    assert ohne("buchung_ausser_kraft", buchung_id=bid, grund="doppelt", bestaetigt=True)["endgueltig"] is False


def _verlaufsgruende():
    from lotwise.einlesen import papier_selbst as ps
    return [ps.GRUND, ps.BESTAETIGT, ps.WIEDER, ps.GETRENNT, ps.ZUSAMMEN, f"{ps.ZUSAMMEN}: {NORD}", f"  {ps.ZUSAMMEN}. Umbenannt"]


@pytest.mark.parametrize("sperre", [True, False])
def test_ein_grund_wie_von_lotwise_oeffnet_nichts(app, c, ki, con, monkeypatch, sperre):
    """Den Grund schreibt das KI-Programm: Auch mit dem Wortlaut, den Lotwise selbst vermerkt, setzt es ohne das Recht keine Kennung.
    sperre=False: allein durch die Prüfung des Ergebnisses, auch wenn der Text durchkäme."""
    if not sperre:
        monkeypatch.setattr(buchen, "EIGENE_GRUENDE", (), raising=False)
    ohne = h.Ki(c, h.schluessel(app, "schreiben", ohne_rueckweg=False))
    vorher = list(con.iterdump())
    for grund in _verlaufsgruende():
        f = ohne.fehler("papier_aendern", papier=NORD, kennungen_neu=[{"kennung": "ZZ00KN000028", "typ": "isin"}], grund=grund, bestaetigt=True)
        assert f["code"] == "regel" if sperre else f["grund"] == "nur_oberflaeche", (grund, f)
    assert list(con.iterdump()) == vorher


def test_dauerhaft_erkennt_zusammenfuehren_am_verlauf_und_nicht_am_grund(con):
    """Eine von Hand gesetzte Kennung zählt immer als dauerhaft, was auch als Grund dabeisteht; Zusammenführen und Trennen nicht."""
    from lotwise.einlesen import papier_selbst as ps
    from lotwise.ki import dauerhaft
    pid = buchen.papier_id(con, NORD)
    for i, grund in enumerate(_verlaufsgruende()):
        alt, k = dauerhaft.stand(con), {"kennung": f"ZZ00KN0001{i}0", "typ": "isin"}
        db.schreibe(con, lambda c: (c.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES (?, 'isin', ?)", (k["kennung"], pid)),   # noqa: B023
                                    buchen._korrektur(c, "kennung", None, k, grund, papier_id=pid)))                                               # noqa: B023
        assert dauerhaft.bleibt(con, alt, False) == ["eine Kennung an einem Papier"], grund
    for tat in (lambda: ps.zusammenfuehren(con, LIND, NORD), lambda: ps.trennen(con, LIND)):
        alt = dauerhaft.stand(con)
        tat()
        assert dauerhaft.bleibt(con, alt, False) == []


def test_dauerhaft_zaehlt_auch_entfallene_hingenommene_abweichungen(con):
    from lotwise.einlesen import papier_selbst as ps
    from lotwise.ki import dauerhaft
    pid, depot = buchen.papier_id(con, LIND), con.execute("SELECT id FROM depot ORDER BY id").fetchone()[0]
    hin = lambda: con.execute("INSERT INTO abgleich(depot_id, stichtag, papier_id, bank_e6, app_e6, status) VALUES (?, '2026-01-31', ?, 5000000, 0, 'quittiert')", (depot, pid))   # noqa: E731
    hin()
    alt = dauerhaft.stand(con)
    con.execute("DELETE FROM abgleich WHERE stichtag = '2026-01-31'")
    assert dauerhaft.bleibt(con, alt, False) == ["eine hingenommene Abweichung von der Bank"]
    hin()
    con.commit()
    for tat in (lambda: ps.zusammenfuehren(con, LIND, NORD), lambda: ps.trennen(con, LIND)):      # beides hebt sich auf
        alt = dauerhaft.stand(con)
        tat()
        assert dauerhaft.bleibt(con, alt, False) == []


def test_rueckweg_von_zusammenfuehren_und_trennen_stellt_den_stand_her(ki, con):
    from tests.test_papier_folgen import bild
    davor = bild(con)
    r = ki("papier_zusammenfuehren", papier=LIND, mit=NORD, grund="dieselbe Aktie")
    assert r["endgueltig"] is False
    zusammen, weg = bild(con), r["zuruecknehmen"][0]
    f = ki.fehler("papier_zusammenfuehren", papier=LIND, mit=NORD, grund="noch einmal")
    assert f["grund"] == "zusammengefuehrt" and bild(con) == zusammen
    r = ki(weg["werkzeug"], **weg["eingaben"])
    assert r["endgueltig"] is False and bild(con) == davor
    weg = r["zuruecknehmen"][0]
    ki(weg["werkzeug"], **{"grund": "doch", **weg["eingaben"]})
    assert bild(con) == zusammen


def test_zusammenfuehren_nennt_kurse_von_hand(ki, con):
    ki("kurs_von_hand", papier=LIND, datum="2026-06-09", kurs=12.5, grund="Kurs der Bank", trotz_abweichung=True, bestaetigt=True)
    assert "von Hand" in ki("papier_zusammenfuehren", papier=LIND, mit=NORD, grund="dieselbe Aktie")["hinweis"]


@pytest.mark.parametrize("name", ["offene_papiere_anlegen", "nummern_zuordnen", "papier_anlegen", "papier_aendern", "kurs_von_hand", "frage_beantworten"])
def test_kein_rueckweg_wird_gesagt(ki, con, name):
    r = ki(name, **_ohne_rueckweg(con)[name], bestaetigt=True)
    assert r["endgueltig"] is True and "keinen Rückweg" in r["hinweis"] and "nichts geändert" not in r["hinweis"], r


def test_gemischte_zuordnung_gilt_als_ohne_rueckweg(app, c, ki, con):
    """Mit dem Recht lässt sich eine Antwort wieder öffnen, die andere nicht; ohne das Recht geht keine von beiden."""
    db.schreibe(con, lambda c: c.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, text) VALUES
        ('unbekanntes_layout', 'neues_depot', 'depot:9999977', 'Neue Nummer')"""))
    a, b = (r[0] for r in con.execute("SELECT id FROM pruefpunkt WHERE unterart = 'neues_depot' AND status = 'offen' ORDER BY id"))
    ohne = h.Ki(c, h.schluessel(app, "schreiben", ohne_rueckweg=False))
    w = [{"frage_id": a, "antwort": "depot_neu", "name": "Zweites"}, {"frage_id": b, "antwort": "ignorieren"}]
    assert ohne.fehler("nummern_zuordnen", zuordnungen=w, bestaetigt=True)["grund"] == "nur_oberflaeche"
    assert ohne.fehler("nummern_zuordnen", zuordnungen=w[1:], bestaetigt=True)["grund"] == "nur_oberflaeche"
    assert ki("nummern_zuordnen", zuordnungen=w, probe=True)["endgueltig"] is True
    r = ki("nummern_zuordnen", zuordnungen=w[1:], bestaetigt=True)
    assert r["endgueltig"] is False and [z["werkzeug"] for z in r["zuruecknehmen"]] == ["frage_wieder_oeffnen"]


def test_veralteter_datenstand(ki, con):
    alt = db.datenstand(con)
    ki("buchung_anlegen", buchung=KAUF, datenstand=alt)
    _nachlauf_ende(ki)
    vorher = _abzug(con, BLEIBT)
    f = ki.fehler("buchung_anlegen", buchung={**KAUF, "datum": "2026-04-08"}, trotz_aehnlicher=True, bestaetigt=True, datenstand=alt)
    assert f["grund"] == "veraltet" and "zustand" in f["hilfe"] and _abzug(con, BLEIBT) == vorher


def test_aehnliche_buchung_und_kurs_weit_weg_brauchen_ein_ja(ki, con):
    bid = ki("buchung_anlegen", buchung=KAUF)["buchungen"][0]["id"]
    assert ki.fehler("buchung_anlegen", buchung=KAUF)["grund"] == "aehnliche_buchung"
    assert ki("buchung_anlegen", buchung=KAUF, probe=True)["aehnliche"][0]["buchung_id"] == bid
    assert ki("buchung_anlegen", buchung=KAUF, trotz_aehnlicher=True, bestaetigt=True)["buchungen"][0]["neu"]
    datum, kurs = con.execute("""SELECT datum, kurs FROM kurs k JOIN papier p ON p.id = k.papier_id WHERE p.isin = ? AND k.waehrung = p.waehrung
                                 ORDER BY datum DESC LIMIT 1""", (NORD,)).fetchone()
    w = {"papier": NORD, "datum": datum, "grund": "Kurs der Bank", "bestaetigt": True}
    assert ki.fehler("kurs_von_hand", **w, kurs=kurs * 2)["grund"] == "kurs_weicht_ab"
    ki("kurs_von_hand", **w, kurs=kurs * 1.01)
    r = ki("kurs_von_hand", **w, kurs=kurs * 1.02)
    assert r["kurs_vorher"]["kurs"] == pytest.approx(kurs * 1.01)
    assert r["zuruecknehmen"][0]["eingaben"]["kurs"] == pytest.approx(kurs * 1.01)


def test_vorschlag_uebernehmen_und_ergaenzen(ki, con):
    f = ki("frage", frage_id=_frage(con, "bestand_abweichung"))["frage"]
    v = next(v for v in f["vorschlaege"] if v["fehlt"])
    assert ki.fehler("frage_beantworten", frage_id=f["id"], vorschlag="falsch", grund="Test")["grund"] == "vorschlag_geaendert"
    r = ki("frage_beantworten", frage_id=f["id"], vorschlag=v["vorschlag"], werte={"buchung": {"netto": 100}}, grund="Erlös vom Menschen")
    assert r["frage"]["status"] == "erledigt" and r["buchungen"][0]["netto"] == 100 and r["buchungen"][0]["art"] == v["werte"]["buchung"]["art"]


def test_sicherer_vorschlag_mit_falschem_kennzeichen_bleibt_offen(ki, con):
    vorher = con.execute("SELECT count(*) FROM buchung").fetchone()[0]
    r = ki("sichere_vorschlaege_buchen", vorschlaege=[{**v, "vorschlag": "0" * 12} for v in _sicher(ki)])
    assert r["ergebnisse"] and all(e.get("geaendert") and not e["ok"] for e in r["ergebnisse"])
    assert con.execute("SELECT count(*) FROM buchung").fetchone()[0] == vorher


def test_kennungen_uebersteht_die_schwaerzung(app, c, ki, con, monkeypatch):
    """Lange Ziffernfolgen und der Kontoname werden in Antworten gekürzt; Kennungen, die das Programm zurückgeben muss, nie."""
    monkeypatch.setattr("secrets.token_bytes", lambda n=32: b"\x12\x34\x56\x78" * (n // 4))
    monkeypatch.setattr("secrets.token_hex", lambda n=32: "12345678" * (n // 4))
    app.state.konfig = dataclasses.replace(app.state.konfig, basis_url="https://erika.muster.test")
    v = ki("import_vorschau", inhalt=CSV)["vorschau_id"]
    assert ki("import_uebernehmen", vorschau_id=v)["stapel"]["buchungen"] == 2
    assert "//erika.muster.test/mcp/datei/" in ki("datei_upload_anfordern")["adresse"]
    from lotwise.ki.filter import Sicht, kennung
    assert Sicht(False, ("erika",)).sieb(kennung(bytes(range(32))), K) == kennung(bytes(range(32)))
    app.state.ki_geheim = b"x"
    for i in range(300):                             # Kennzeichen der Vorschläge
        k = fo.kennzeichen(app, {"titel": str(i), "antwort": "buchen", "werte": {"i": i}})
        assert Sicht(False).sieb(k, K) == k


def test_vorlaeufige_dateien_liegen_im_datenverzeichnis_und_verschwinden(tmp_path, monkeypatch):
    """Nicht unter /tmp: das ist im Container ein kleiner Speicherbereich. Reste eines Absturzes räumt der nächste Start weg."""
    a = h.bauen(tmp_path, monkeypatch)
    ordner = a.state.konfig.pfad / "ki-ablage"
    ordner.mkdir()
    (ordner / "rest").write_text("x")
    with TestClient(a, base_url=h.BASIS) as c:
        assert not ordner.exists()
        ki = h.Ki(c, h.schluessel(a, "schreiben"))
        v = ki("import_vorschau", inhalt=CSV)["vorschau_id"]
        assert [p.name for p in ordner.iterdir()] == [v]
        def voll(self, daten):
            open(self, "wb").close()
            raise OSError(28, "voll")
        with monkeypatch.context() as mp:
            mp.setattr("pathlib.Path.write_bytes", voll)
            assert ki.fehler("import_vorschau", inhalt=CSV + "\n")
        assert len(list(ordner.iterdir())) == 1 and len(a.state.ki_ablage.dateien) == 1
    assert not ordner.exists()


def test_blaettern_in_der_vorschau_fuellt_die_ablage_nicht(app, ki):
    namen = {ki("import_vorschau", inhalt=CSV, ab=i % 2, anzahl=1)["vorschau_id"] for i in range(25)}
    assert len(namen) == 1 and len(app.state.ki_ablage.dateien) == 1
    assert ki("import_vorschau", inhalt=CSV + "\n")["vorschau_id"] not in namen


def test_vorlaeufige_dateien_verschwinden_von_selbst(tmp_path, monkeypatch):
    """Auch wenn danach niemand mehr etwas aufruft."""
    from lotwise.ki import dateien
    monkeypatch.setattr(dateien, "DATEI_S", 0.2)
    ablage = dateien.Ablage(tmp_path / "ki-ablage")
    ablage.legen(1, "a.csv", b"x")
    ende = time.monotonic() + 20
    while list((tmp_path / "ki-ablage").iterdir()):
        assert time.monotonic() < ende
        time.sleep(0.05)


# --- verborgene Beträge ---

def test_verborgen_nimmt_keine_betraege_und_zeigt_keine(app, c, ki, con, monkeypatch):
    monkeypatch.setattr(rahmen, "SCHREIBEND_JE_MINUTE", 100)
    verborgen = h.Ki(c, h.schluessel(app, "schreiben", "verborgen"))
    aufrufe = _aufrufe(ki, con)
    vorher = list(con.iterdump())
    for n in ("frage_beantworten", "buchung_anlegen", "kontobuchung_anlegen", "einstand_eintragen", "import_uebernehmen"):
        assert verborgen.fehler(n, **aufrufe[n])["grund"] == "betraege_verborgen", n
        assert verborgen.fehler(n, **aufrufe[n], probe=True)["grund"] == "betraege_verborgen", n
    assert verborgen.fehler("import_vorschau", inhalt=CSV)["grund"] == "betraege_verborgen"
    bid = aufrufe["buchung_korrigieren"]["buchung_id"]
    assert verborgen.fehler("buchung_korrigieren", buchung_id=bid, aenderungen={"stueck": 5}, grund="falsch")["grund"] == "betraege_verborgen"
    assert list(con.iterdump()) == vorher
    for n, w in aufrufe.items():
        if n in ("frage_beantworten", "buchung_anlegen", "kontobuchung_anlegen", "einstand_eintragen", "import_uebernehmen"):
            continue
        if n == "beleg_hochladen":
            beleg = m.abrechnung(beleg="7000019", datum="2026-06-03", stueck="4321", kurs="1.00", kurswert="7654.32", gebuehren=())
            w = {"inhalt_base64": base64.b64encode(m.datei(beleg)).decode()}
        for probe in (True, False):
            r = verborgen(n, **w, probe=probe)
            text = json.dumps(r, ensure_ascii=False)
            assert r["betraege"] == "verborgen" and not re.search(r"7\.?654[.,]32|4321", text), (n, text)
            for b in r.get("buchungen", []):
                assert not [k for k in ("netto", "brutto", "stueck", "gebuehren", "steuern") if b.get(k) is not None], (n, b)
            assert all(x["vorher"] is None and x["nachher"] is None for x in r.get("bestand", [])), n


def test_persoenliches_nie_in_schreibenden_antworten(app, c):
    zugang.einstellen(app.state.konten, 1, geheim=["Erika Beispielfrau"])
    ki = h.Ki(c, h.schluessel(app, "schreiben"))
    r = ki("buchung_anlegen", buchung={**KAUF, "notiz": "von Erika Beispielfrau"})
    assert "Beispielfrau" not in json.dumps(r)
    konto = {**EINZAHLUNG, "bankkonto": "Konto Erika Beispielfrau"}                       # auch im Namen eines Bankkontos
    for probe in (True, False):
        assert "Beispielfrau" not in json.dumps(ki("kontobuchung_anlegen", **konto, probe=probe))
    assert "Beispielfrau" not in json.dumps(ki.fehler("kontobuchung_anlegen", **{**konto, "bankkonto": "Anderes", "neues_bankkonto": False}))
    assert "Beispielfrau" not in json.dumps(ki("import_vorschau", inhalt="Datum;Art;Konto;Betrag;Depot\n2026-04-09;Einzahlung;Erika Beispielfrau;5;eigen\n"))
    pdf = base64.b64encode(m.datei(m.abrechnung(beleg="7000029", datum="2026-06-04"))).decode()
    r = ki("beleg_hochladen", inhalt_base64=pdf, dateiname="Erika Beispielfrau.pdf")
    assert "Beispielfrau" not in json.dumps(r)


# --- Import, Belege, Hochladen ---

def test_vorschau_merkt_die_datei(ki, con):
    vorher = list(con.iterdump())
    v = ki("import_vorschau", inhalt=CSV)
    assert [z["ergebnis"] for z in v["zeilen"]] == ["neu", "neu"] and v["summen"]["neu"] == 2 and list(con.iterdump()) == vorher
    r = ki("import_uebernehmen", vorschau_id=v["vorschau_id"], auswahl=[v["zeilen"][0]["nr"]])
    assert r["stapel"]["buchungen"] == 1 and r["buchungen"][0]["stueck"] == 7
    assert ki.fehler("import_uebernehmen", vorschau_id=v["vorschau_id"])["grund"] == "veraltet"
    z = ki("import_zuruecknehmen", stapel_id=r["stapel"]["id"], grund="nur ein Versuch", bestaetigt=True)
    assert z["zuruecknehmen"] == [] and "noch einmal importiert" in z["hinweis"]


def test_import_mit_neuem_papier_nur_mit_nennung(ki, con):
    csv = KOPF + "2026-03-02;kauf;ZZ00KN000020;7;543,21;Neu AG\n"
    v = ki("import_vorschau", inhalt=csv)
    assert v["zeilen"][0]["ergebnis"] == "papier_unbekannt"
    nr = [v["zeilen"][0]["nr"]]
    assert "papiere" in ki.fehler("import_uebernehmen", vorschau_id=v["vorschau_id"], auswahl=nr)["felder"]
    r = ki("import_uebernehmen", vorschau_id=v["vorschau_id"], auswahl=nr, papiere=[{"isin": "ZZ00KN000020", "name": "Neu AG", "waehrung": "EUR"}])
    assert r["umfang"]["papiere_neu"] == 1


def test_grosser_import_nimmt_denselben_platz_wie_in_der_oberflaeche(ki, monkeypatch):
    """Vorschau und Einlesen einer großen Datei und das Lesen eines Belegs zählen für das Konto; danach ist der Platz wieder frei."""
    from lotwise import plaetze
    belegt = []
    for name in ("vorschau", "uebernehmen"):
        echt = getattr(stapel, name)
        monkeypatch.setattr(stapel, name, lambda *a, echt=echt, **kw: (belegt.append(dict(plaetze._belegt)), echt(*a, **kw))[1])
    klein = KOPF + "2026-03-02;kauf;ZZ00KN000020;7;543,21;Neu AG\n"
    gross = klein + "".join(f"2026-03-03;kauf;ZZ00KN000020;{i + 1};{i + 1};{'Neu AG' * 20}\n" for i in range(1000))
    assert len(gross) > stapel.GROSS_AB
    papiere = [{"isin": "ZZ00KN000020", "name": "Neu AG", "waehrung": "EUR"}]
    for csv, soll in ((klein, {}), (gross, {"1": plaetze.GROSS})):
        belegt.clear()
        v = ki("import_vorschau", inhalt=csv)
        ki("import_uebernehmen", vorschau_id=v["vorschau_id"], auswahl=[v["zeilen"][0]["nr"]], papiere=papiere, probe=True)
        assert belegt == [soll, soll] and not plaetze._belegt


def _post(ki, adresse, daten, name="k.pdf", kopf=True):
    return ki.c.post(adresse, files={"datei": (name, daten, "application/octet-stream")},
                     headers={"Authorization": f"Bearer {ki.klartext}"} if kopf else {})


def test_hochladen_ueber_eigenen_weg_und_einmal_adresse(app, c, ki, con):
    pdf = m.datei(m.abrechnung(beleg="7000009", datum="2026-06-02"))
    r = _post(ki, "/mcp/datei", pdf)
    assert r.status_code == 201, r.text
    nr = r.json()["datei_id"]
    fremd = h.Ki(c, h.schluessel(app, "schreiben", konto=2))
    assert fremd.fehler("beleg_hochladen", datei_id=nr)["code"] == "nicht_gefunden"           # nur im eigenen Konto
    assert ki("beleg_hochladen", datei_id=nr, probe=True)["ergebnisse"][0]["ergebnis"] == "neu_gebucht"
    assert ki("beleg_hochladen", datei_id=nr)["ergebnisse"][0]["ergebnis"] == "neu_gebucht"
    assert ki("beleg_hochladen", datei_id=nr)["ergebnisse"][0]["ergebnis"] == "schon_vorhanden"
    a = ki("datei_upload_anfordern")
    assert a["adresse"].startswith(h.BASIS + "/mcp/datei/") and a["adresse"] in a["befehl"] and ki.klartext not in json.dumps(a)
    pfad = a["adresse"][len(h.BASIS):]
    assert c.get(pfad).status_code == 404                                                     # verbraucht nichts
    r = _post(ki, pfad, CSV.encode(), "i.csv", kopf=False)
    assert r.status_code == 201, r.text
    assert _post(ki, pfad, CSV.encode(), "i.csv", kopf=False).status_code == 404              # genau einmal
    assert ki("import_vorschau", datei_id=r.json()["datei_id"])["summen"]["neu"] == 2


def test_einmal_adresse_endet_mit_dem_schluessel(app, c):
    ki = h.Ki(c, h.schluessel(app, "schreiben"))
    pfad = ki("datei_upload_anfordern")["adresse"][len(h.BASIS):]
    z = next(z for z in zugang.liste(app.state.konten, 1) if z["gueltig"])
    zugang.widerrufen(app.state.konten, 1, z["id"])
    assert _post(ki, pfad, b"x", kopf=False).status_code == 404


def test_hochladen_nur_mit_schreibrecht_und_begrenzt(app, c, ki):
    lesen = h.Ki(c, h.schluessel(app, "lesen"))
    assert _post(lesen, "/mcp/datei", b"x").status_code == 403
    assert _post(ki, "/mcp/datei", b"x", kopf=False).status_code == 401
    assert _post(ki, "/mcp/datei", b"x" * (50 * 2**20 + 1)).status_code == 413
    r = _post(ki, "/mcp/datei", b"%PDF-1.4 " + b"0" * (10 * 2**20), "gross.pdf")
    assert r.status_code == 201 and r.json()["bytes"] > 10 * 2**20


def test_zip_mit_belegen_und_kein_gesamtexport(ki, c):
    def packen(**dateien):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            for n, d in dateien.items():
                z.writestr(n, d)
        return base64.b64encode(b.getvalue()).decode()
    belege = packen(**{f"b{i}.pdf": m.datei(m.abrechnung(beleg=f"700003{i}", datum=f"2026-06-0{i}")) for i in (1, 2)})
    assert ki("beleg_hochladen", inhalt_base64=belege, probe=True)["neu"] == 2
    assert ki("beleg_hochladen", inhalt_base64=belege)["summen"]["neu_gebucht"] == 2
    from lotwise.ausgabe import export_gesamt
    f = ki.fehler("beleg_hochladen", inhalt_base64=packen(**{export_gesamt.KOPF: "{}"}))
    assert "Gesamtexport" in f["text"]


@pytest.mark.parametrize("name, werte, feld", [
    ("kurs_von_hand", {"papier": "ZZ00NORD0002", "datum": "2026-03-02", "kurs": 12.5, "trotz_abweichung": True}, "waehrung"),
    ("papier_anlegen", {"papier": {"isin": "ZZ00NEUE0055", "name": "Neu AG"}}, "waehrung"),
    ("papier_aendern", {"papier": "ZZ00NORD0002", "aenderungen": {}}, "waehrung"),
    ("buchung_anlegen", {"buchung": {"art": "kauf", "isin": "ZZ00NORD0002", "datum": "2026-03-02", "stueck": 1, "netto": 10, "kurs": 10}}, "kurs_waehrung"),
])
@pytest.mark.parametrize("falsch", ["eur", "EU", "ZAc"])
def test_falsche_waehrung_wird_abgelehnt(ki, con, name, werte, feld, falsch):
    """Ein falscher Wert hielte die Umrechnungskurse aller Konten auf; über den KI-Zugang gilt dieselbe Prüfung wie überall."""
    vorher = db.datenstand(con)
    ort = {"kurs_von_hand": None, "papier_anlegen": "papier", "papier_aendern": "aenderungen", "buchung_anlegen": "buchung"}[name]
    werte = {**werte, ort: {**werte[ort], feld: falsch}} if ort else {**werte, feld: falsch}
    grund = {"grund": "Test der Währung"} if name in ("kurs_von_hand", "papier_aendern") else {}
    f = ki.fehler(name, **werte, **grund, **({"bestaetigt": True} if name in ("kurs_von_hand", "papier_anlegen") else {}))
    assert f["code"] == "regel" and any(feld in k for k in f["felder"]) and db.datenstand(con) == vorher


def _praepariert(art):
    from lotwise.einlesen import datei_gemeinsam as g
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as z:
        for i in range(g.MAX_ZIP_DATEIEN + 1 if art == "anzahl" else 1):
            z.writestr(("n" * (g.MAX_ZIP_NAME + 1) if art == "name" else str(i)) + ".pdf", b"%PDF-1.4" + b"\0" * (g.MAX_DATEI if art in ("bombe", "gefaelscht") else 0))
    roh = bytearray(puffer.getvalue())
    if art == "gefaelscht":                                   # Größe im Verzeichnis und im Kopf der Datei auf 10 Bytes gefälscht
        for kopf, versatz in ((b"PK\x01\x02", 24), (b"PK\x03\x04", 22)):
            i = roh.find(kopf)
            roh[i + versatz:i + versatz + 4] = (10).to_bytes(4, "little")
    return bytes(roh)


@pytest.mark.parametrize("art", ["bombe", "gefaelscht", "anzahl", "name"])
def test_praepariertes_zip_wird_abgelehnt(ki, con, art):
    vorher, n = db.datenstand(con), con.execute("SELECT count(*) FROM dokument").fetchone()[0]
    nr = _post(ki, "/mcp/datei", _praepariert(art), "belege.zip").json()["datei_id"]
    for probe in (True, False):
        f = ki.fehler("beleg_hochladen", datei_id=nr, probe=probe)
        assert f["code"] == "regel" and "ZIP" in f["text"], f
    assert db.datenstand(con) == vorher and con.execute("SELECT count(*) FROM dokument").fetchone()[0] == n


def test_beleg_neu_lesen_und_grosse_antwort_nach_dem_schreiben(ki, con, monkeypatch):
    dok = con.execute("SELECT id FROM dokument WHERE pfad IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()[0]
    r = ki("beleg_neu_lesen", beleg_id=dok)
    assert r["probe"] is False and "geaendert" in r
    viele = [m.datei(m.abrechnung(beleg=str(7100000 + i), datum=f"2026-05-{i % 28 + 1:02d}", stueck=str(i + 1))) for i in range(60)]
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for i, d in enumerate(viele):
            z.writestr(f"ein recht langer Dateiname, damit die Antwort wächst {'x' * 80} {i}.pdf", d)
    nr = _post(ki, "/mcp/datei", b.getvalue(), "viele.zip").json()["datei_id"]
    fehler, text = ki.roh("beleg_hochladen", datei_id=nr)
    assert not fehler and len(text.encode()) <= ANTWORT_MAX and json.loads(text)["dateien"] == 60     # geschrieben ist geschrieben: nie ein Fehler


# --- Zusammenspiel ---

def test_wartende_belege_laufen_nach_dem_werkzeug_weiter(app, ki, con):
    """Der Beleg des neuen Papiers wartet; legt das KI-Programm das Papier an, bucht der Nachlauf ihn ohne weiteres Zutun."""
    ki("offene_papiere_anlegen", papiere=[{"frage_id": _frage(con, "unbekanntes_papier"), "papier": {"name": "Neu AG", "waehrung": "EUR", "kursquelle": "hand"}}], bestaetigt=True)
    warten = threading.Event()
    for _ in range(400):
        if con.execute("SELECT 1 FROM buchung b JOIN papier p ON p.id = b.papier_id WHERE p.isin = ?", (NEU,)).fetchone():
            break
        warten.wait(0.05)
    else:
        raise AssertionError("der wartende Beleg ist nicht gebucht")


def test_oberflaeche_und_ki_schreiben_gleichzeitig(app, c, ki, con):
    vorher, stand = con.execute("SELECT count(*) FROM buchung").fetchone()[0], db.datenstand(con)
    kopf = {"Origin": h.BASIS}
    assert c.post("/api/anmeldung/lokal", json={"name": "erika", "passwort": h.PW}, headers=kopf).status_code == 200

    def eins(i):
        b = {**KAUF, "datum": f"2026-05-{i + 1:02d}", "netto": 100 + i}
        if i % 2:
            return ki("buchung_anlegen", buchung=b, trotz_aehnlicher=True, bestaetigt=True)["buchungen"][0]["netto"]
        r = c.post("/api/buchungen", json={"buchung": b}, headers=kopf)
        assert r.status_code == 201, r.text
        return r.json()["buchung"]["netto"]
    with ThreadPoolExecutor(4) as pool:
        assert sorted(pool.map(eins, range(12))) == [100 + i for i in range(12)]
    assert con.execute("SELECT count(*) FROM buchung").fetchone()[0] == vorher + 12
    assert db.datenstand(con) >= stand + 12


def test_besetzte_sperre_ergibt_eine_antwort(app, ki, monkeypatch):
    monkeypatch.setattr(rahmen, "SPERRE_WARTEN_S", 0.05)
    nutzer = zugang.pruefen(app.state.konten, ki.klartext).nutzer
    with webapp.schreibsperre(app, nutzer):
        f = ki.fehler("buchung_anlegen", buchung=KAUF)
    assert f["grund"] == "beschaeftigt" and "nichts geschehen" in f["text"]
    ki("buchung_anlegen", buchung=KAUF)


def test_ein_schreibweg_fuer_beide():
    quelle = inspect.getsource(webapp)
    assert quelle.count("nachlauf.anstossen(") == 1 and quelle.count("_nachlauf_noetig(") + quelle.count("_nachlauf_noetig,") <= 2


def test_nur_eigene_importe_lassen_sich_loeschen(app, c, ki, con):
    """Ein Import aus der Oberfläche oder von einem anderen Schlüssel bleibt der Oberfläche vorbehalten."""
    eigen = ki("import_uebernehmen", inhalt=CSV)["stapel"]["id"]
    anderer = h.Ki(c, h.schluessel(app, "schreiben", name="Zweiter"))
    _nachlauf_ende(ki)
    vorher = list(con.iterdump())
    for probe in (False, True):
        f = anderer.fehler("import_zuruecknehmen", stapel_id=eigen, grund="ganz falsch", bestaetigt=True, probe=probe)
        assert f["grund"] == "nur_oberflaeche" and "dieser Zugang" in f["text"] and "Lotwise" in f["hilfe"]
    assert anderer.fehler("import_zuruecknehmen", stapel_id=999, grund="gibt es nicht", bestaetigt=True)["code"] == "nicht_gefunden"
    assert list(con.iterdump()) == vorher
    kopf = {"Origin": h.BASIS}
    assert c.post("/api/anmeldung/lokal", json={"name": "erika", "passwort": h.PW}, headers=kopf).status_code == 200
    csv = (KOPF + f"2026-03-09;kauf;{NORD};1;80,00;Nord\n").encode()
    _nachlauf_ende(ki)
    stand = c.post("/api/import?vorschau=1", files={"datei": ("i.csv", csv)}, headers=kopf).json()["datenstand"]
    hand = c.post("/api/import", files={"datei": ("i.csv", csv)}, data={"datenstand": str(stand)}, headers=kopf).json()["stapel"]["id"]
    assert ki.fehler("import_zuruecknehmen", stapel_id=hand, grund="ganz falsch", bestaetigt=True)["grund"] == "nur_oberflaeche"
    ki("import_zuruecknehmen", stapel_id=eigen, grund="nur ein Versuch", bestaetigt=True)


# Was vorhandene Buchungen ändert, etwas löscht, viele Buchungen auf einmal anlegt oder etwas auslöst, das niemand zurücknehmen kann.
# Ein neues schreibendes Werkzeug steht ausdrücklich in einer der beiden Listen; ohne Angabe lässt es sich gar nicht anmelden.
EINGREIFEND = {"frage_beantworten", "sichere_vorschlaege_buchen", "splits_buchen", "offene_papiere_anlegen", "nummern_zuordnen", "buchung_korrigieren",
               "buchung_ausser_kraft", "kontobuchung_ausser_kraft", "korrektur_zuruecknehmen", "einstand_eintragen", "import_uebernehmen", "import_zuruecknehmen", "beleg_hochladen",
               "beleg_neu_lesen", "papier_anlegen", "papier_aendern", "kurs_von_hand", "papier_zusammenfuehren", "papier_trennen", "frage_wieder_oeffnen"}
NICHT_EINGREIFEND = {"papiere_durchgesehen", "schreiben_ablegen", "buchung_anlegen", "kontobuchung_anlegen", "datei_upload_anfordern"}


def test_eingreifende_werkzeuge_sind_gekennzeichnet(ki):
    alle = ki.werkzeuge()
    assert {n for n, w in alle.items() if w["annotations"]["destructiveHint"]} == EINGREIFEND
    assert {n for n, w in alle.items() if not w["annotations"]["readOnlyHint"]} == EINGREIFEND | NICHT_EINGREIFEND

    def neues(ruf, probe=False, datenstand=None):
        """Neu."""
    with pytest.raises(AssertionError):
        rahmen.werkzeug("Neu", {}, schreibt=True)(neues)
    assert "neues" not in WERKZEUGE


def test_verborgen_leert_auch_keine_betraege(app, c, con):
    verborgen = h.Ki(c, h.schluessel(app, "schreiben", "verborgen"))
    bid = con.execute("SELECT id FROM buchung WHERE art = 'kauf' AND aktiv = 1 ORDER BY id LIMIT 1").fetchone()[0]
    vorher = list(con.iterdump())
    for feld in ("gebuehren", "stueck", "netto"):
        f = verborgen.fehler("buchung_korrigieren", buchung_id=bid, aenderungen={feld: None}, grund="leeren")
        assert f["grund"] == "betraege_verborgen" and feld in f["felder"]
    assert list(con.iterdump()) == vorher


def test_kaufpreis_nur_bei_zugang_und_auslieferung(ki, con):
    vorher = list(con.iterdump())
    for art in ("dividende", "verkauf"):
        bid = con.execute("SELECT id FROM buchung WHERE art = ? AND aktiv = 1 LIMIT 1", (art,)).fetchone()[0]
        f = ki.fehler("einstand_eintragen", buchung_id=bid, einstand=100, grund="laut Unterlage")
        assert "buchung_korrigieren" in f["hilfe"] and "buchung_id" in f["felder"], art
    assert ki.fehler("einstand_eintragen", buchung_id=10**9, einstand=100, grund="gibt es nicht")["code"] == "nicht_gefunden"
    assert list(con.iterdump()) == vorher


def test_lesende_antworten_nennen_den_datenstand(app, c, ki, con):
    from lotwise.ki import lesen  # noqa: F401
    ohne = {n for n, w in WERKZEUGE.items() if w.ohne_daten}
    eingaben = {"papier": {"papier": NORD}, "buchung": {"buchung_id": 1}, "beleg": {"beleg_id": con.execute("SELECT min(id) FROM dokument").fetchone()[0]},
                "frage": {"frage_id": _frage(con, "einstand_offen")}, "sammelfenster": {"art": "sicher"}, "import_vorschau": {"inhalt": CSV}}
    for n in sorted(set(WERKZEUGE) - {n for n, w in WERKZEUGE.items() if w.schreibt} - ohne):
        assert ki(n, **eingaben.get(n, {}))["datenstand"] == db.datenstand(con), n


def test_eigener_nachlauf_macht_den_naechsten_schritt_nicht_veraltet(app, c, ki, con):
    """Nach einem Schreibvorgang entscheidet Lotwise wartende Belege im Hintergrund und erhöht den Stand; das ist kein fremder Eingriff."""
    r = ki("offene_papiere_anlegen", papiere=[{"frage_id": _frage(con, "unbekanntes_papier"),
                                              "papier": {"name": "Neu AG", "waehrung": "EUR", "kursquelle": "hand"}}], bestaetigt=True)
    _nachlauf_ende(ki)
    assert db.datenstand(con) > r["datenstand"]
    r = ki("buchung_anlegen", buchung=KAUF, datenstand=r["datenstand"])
    _nachlauf_ende(ki)
    # ein anderer dazwischen: veraltet, auch wenn danach noch ein Nachlauf lief
    anderer = h.Ki(c, h.schluessel(app, "schreiben", name="Zweiter"))
    anderer("buchung_anlegen", buchung={**KAUF, "datum": "2026-05-07"}, trotz_aehnlicher=True, bestaetigt=True)
    _nachlauf_ende(ki)
    f = ki.fehler("buchung_anlegen", buchung={**KAUF, "datum": "2026-05-27"}, datenstand=r["datenstand"])
    assert f["grund"] == "veraltet" and "betroffenen" in f["hilfe"]


def test_trotz_aehnlicher_braucht_die_zustimmung(ki, con):
    ki("buchung_anlegen", buchung=KAUF)
    n = con.execute("SELECT count(*) FROM buchung").fetchone()[0]
    f = ki.fehler("buchung_anlegen", buchung=KAUF, trotz_aehnlicher=True)
    assert f["grund"] == "bestaetigung_fehlt" and con.execute("SELECT count(*) FROM buchung").fetchone()[0] == n
    assert ki.fehler("buchung_anlegen", buchung=KAUF, bestaetigt=True)["grund"] == "aehnliche_buchung"
    assert ki("buchung_anlegen", buchung=KAUF, trotz_aehnlicher=True, bestaetigt=True)["buchungen"][0]["neu"]


def test_schon_gebuchte_zeilen_einer_geaenderten_datei(ki, con):
    """Nach einer Zeitüberschreitung hat die Datei eine Zeile mehr: die alten Zeilen dürfen nicht noch einmal gebucht werden."""
    ki("import_uebernehmen", inhalt=CSV, auswahl=[2, 3])
    n = con.execute("SELECT count(*) FROM buchung").fetchone()[0]
    mehr = CSV + f"2026-03-04;kauf;{NORD};1;80,00;Nord\n"
    f = ki.fehler("import_uebernehmen", inhalt=mehr, auswahl=[2, 3, 4])
    assert f["grund"] == "schon_gebucht" and set(f["felder"]) == {"zeile 2", "zeile 3"}
    assert con.execute("SELECT count(*) FROM buchung").fetchone()[0] == n
    assert ki("import_uebernehmen", inhalt=mehr)["stapel"]["buchungen"] == 1
    assert con.execute("SELECT count(*) FROM buchung").fetchone()[0] == n + 1


def test_anweisung_nach_einer_zeitueberschreitung(ki):
    from lotwise.ki.server import ANWEISUNGEN
    satz = "Nach einer Zeitüberschreitung erst mit `buchungen` nachsehen, nie blind wiederholen."
    assert satz in ANWEISUNGEN and satz in " ".join(ki("anleitung", thema="grundlagen")["text"].split())


def test_ohne_aenderung_kein_eintrag_im_verlauf(ki, con):
    falsch = _frage(con, "einstand_offen")                 # keine Frage zu einem Split: nichts wird gebucht
    r = ki("splits_buchen", frage_ids=[falsch])
    assert r["ergebnisse"][0]["ok"] is False and "nichts geändert" in r["hinweis"] and r["endgueltig"] is False
    assert protokoll.liste(con)["gesamt"] == 0


def test_voller_speicher_wird_verstaendlich_gemeldet(ki, con, monkeypatch):
    import errno
    import sqlite3
    from lotwise.kern import buchen
    voll = sqlite3.OperationalError("database or disk is full")
    voll.sqlite_errorcode, voll.sqlite_errorname = sqlite3.SQLITE_FULL, "SQLITE_FULL"
    vorher = list(con.iterdump())
    for fehler in (voll, OSError(errno.ENOSPC, "voll")):
        def platzt(*a, _f=fehler, **k):
            raise _f
        with monkeypatch.context() as mp:
            mp.setattr(buchen, "anlegen", platzt)
            f = ki.fehler("buchung_anlegen", buchung=KAUF)
        assert f["code"] == "speicher_voll" and "Speicher des Servers ist voll" in f["text"] and "nichts gebucht" in f["text"], f
    assert list(con.iterdump()) == vorher


def test_hinweise_der_pruefung_kommen_an(ki, con, monkeypatch):
    from lotwise.kern import buchen
    echt = buchen.pruefe

    def mit_hinweis(*a, **k):
        p = echt(*a, **k)
        p.hinweise = [{"buchung_id": 0, "art": "x", "text": "Erfundener Hinweis der Prüfung."}]
        return p
    monkeypatch.setattr(buchen, "pruefe", mit_hinweis)
    for probe in (True, False):
        assert "Erfundener Hinweis der Prüfung." in ki("buchung_anlegen", buchung=KAUF, probe=probe)["hinweis"]


def _angemeldet(c):
    assert c.post("/api/anmeldung/lokal", json={"name": "erika", "passwort": h.PW}, headers={"Origin": h.BASIS}).status_code == 200


def test_nur_ein_grosser_upload_zur_zeit(app, c, ki, monkeypatch):
    """Der Zwischenspeicher im Container fasst nur eine große Datei; Oberfläche und KI-Zugang zählen gemeinsam, kleine gehen daneben."""
    from lotwise.web import schutz
    monkeypatch.setattr(schutz, "GROSS_AB", 100_000)
    monkeypatch.setattr(rahmen, "SPERRE_WARTEN_S", 0.3)
    _angemeldet(c)
    los, da = threading.Event(), threading.Event()

    def langsam(daten):
        da.set()
        assert los.wait(60)
        return m.lesen(daten.rstrip(b"\0"))
    gross = m.datei(m.abrechnung(beleg="7000020", datum="2026-06-03")) + b"\0" * 200_000
    nr = _post(ki, "/mcp/datei", gross).json()["datei_id"]
    app.state.lesen = langsam

    def oberflaeche():
        return c.post("/api/dokumente", files=[("dateien", ("k.pdf", gross, "application/pdf"))], headers={"Origin": h.BASIS})
    with ThreadPoolExecutor(1) as pool:
        erster = pool.submit(oberflaeche)
        try:
            assert da.wait(60)
            for r in (_post(ki, "/mcp/datei", gross), oberflaeche()):
                assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
                assert r.json()["fehler"]["grund"] == "grosser_upload" and "große Datei" in r.json()["fehler"]["text"]
            assert ki.fehler("beleg_hochladen", datei_id=nr)["grund"] == "beschaeftigt"           # auch das Einlesen hält die Datei im Speicher
            assert _post(ki, "/mcp/datei", b"%PDF-1.4 klein").status_code == 201
        finally:
            los.set()
        assert erster.result().status_code == 200
    assert ki("beleg_hochladen", datei_id=nr)["summen"]["schon_vorhanden"] == 1                   # danach ist der Platz wieder frei
    assert _post(ki, "/mcp/datei", gross).status_code == 201


@pytest.mark.parametrize("weg", ["oberflaeche", "ki", "ki_probe"])
def test_neu_lesen_haelt_die_schreibsperre_nicht(app, c, ki, con, monkeypatch, weg):
    """Eine große PDF zu lesen dauert Sekunden; so lange darf kein anderer Schreibvorgang des Kontos warten."""
    monkeypatch.setattr(rahmen, "SPERRE_WARTEN_S", 0.5)
    _angemeldet(c)
    dok = con.execute("SELECT id FROM dokument WHERE pfad IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()[0]
    los, da = threading.Event(), threading.Event()

    def langsam(daten):
        da.set()
        assert los.wait(60)
        return m.lesen(daten)
    app.state.lesen = langsam
    with ThreadPoolExecutor(1) as pool:
        lauf = pool.submit(lambda: c.post(f"/api/dokumente/{dok}/neu_lesen", headers={"Origin": h.BASIS}).json() if weg == "oberflaeche"
                           else ki("beleg_neu_lesen", beleg_id=dok, probe=weg == "ki_probe"))
        try:
            assert da.wait(60)
            assert ki("buchung_anlegen", buchung=KAUF)["buchungen"][0]["neu"]
        finally:
            los.set()
        assert "geaendert" in lauf.result()


def test_rueckwege_im_probelauf_ohne_spur(app, ki, con, monkeypatch):
    """Die Werkzeuge, die erst etwas zum Zurücknehmen brauchen: der Probelauf zeigt dasselbe wie der echte Lauf und ändert nichts."""
    from lotwise.web import nachlauf
    monkeypatch.setattr(nachlauf, "anstossen", lambda *a: None)
    a = _aufrufe(ki, con)
    korrektur = ki("einstand_eintragen", **a["einstand_eintragen"])["zuruecknehmen"][0]["eingaben"]
    zahlung = ki("kontobuchung_anlegen", **EINZAHLUNG)["zuruecknehmen"][0]["eingaben"]
    import_ = ki("import_uebernehmen", **a["import_uebernehmen"])["zuruecknehmen"][0]["eingaben"]
    frage = ki("schreiben_ablegen", **a["schreiben_ablegen"])["zuruecknehmen"][0]["eingaben"]
    app.state.lesen = lambda d: {**m.lesen(d), "extrakt": {**m.lesen(d)["extrakt"], "leser_version": "neuer"}} if m.lesen(d).get("extrakt") else m.lesen(d)
    dok = con.execute("SELECT d.id FROM dokument d JOIN extrakt x ON x.dokument_id = d.id WHERE d.pfad IS NOT NULL ORDER BY d.id DESC LIMIT 1").fetchone()[0]
    aufrufe = {"korrektur_zuruecknehmen": {**korrektur, "grund": "Tippfehler"}, "import_zuruecknehmen": {**import_, "grund": "falsche Datei"},
               "frage_wieder_oeffnen": frage, "beleg_neu_lesen": {"beleg_id": dok}, "kontobuchung_ausser_kraft": {**zahlung, "grund": "falsch"},
               "papier_trennen": ki("papier_zusammenfuehren", **a["papier_zusammenfuehren"])["zuruecknehmen"][0]["eingaben"]}
    assert set(aufrufe) == OHNE_VORBEREITUNG_NICHT - {"datei_upload_anfordern"}
    ordner = app.state.konten.nutzer_ordner(1)
    for n, w in aufrufe.items():
        vorher, dateien = list(con.iterdump()), sorted(p for p in ordner.rglob("*") if "sqlite" not in p.name)
        probe = ki(n, **w, probe=True)
        assert probe["probe"] is True and list(con.iterdump()) == vorher, n
        assert sorted(p for p in ordner.rglob("*") if "sqlite" not in p.name) == dateien, n
        echt = ki(n, **w, **({"bestaetigt": True} if n in BESTAETIGEN else {}))
        for feld in ("umfang", "bestand", "endgueltig", "geaendert"):
            assert probe.get(feld) == echt.get(feld), (n, feld)
        assert list(con.iterdump()) != vorher, n                                  # der Vergleich hat etwas zu vergleichen


def _lage(ki, app, con, antwort):
    """Eine offene Frage, auf die diese Antwort passt: (Nummer, Werte)."""
    def hoch(beleg):
        return ki("beleg_hochladen", inhalt_base64=base64.b64encode(m.datei(beleg)).decode())["ergebnisse"][0]["dokument_id"]
    if antwort == "so_buchen":
        return con.execute("SELECT p.id FROM pruefpunkt p JOIN dokument d ON d.id = p.dokument_id WHERE p.status = 'offen' AND d.dateiname = '2.pdf'").fetchone()[0], {}
    if antwort in ("gleich", "teil"):
        stueck, netto, je = ("40", 1030, "40") if antwort == "gleich" else ("100", 2560, "60")
        hand = ki("buchung_anlegen", buchung={"art": "kauf", "isin": NORD, "datum": "2026-06-03", "stueck": int(stueck), "netto": netto,
                                              "beleg_erwartet": antwort == "teil"})["buchungen"][0]["id"]
        hoch(m.abrechnung(beleg="7000031", datum="2026-06-03", stueck=je))
        return _frage(con, "doppelt_verdacht", "kandidat"), {"buchung_ids": [hand]} if antwort == "gleich" else {"buchung_id": hand}
    if antwort == "beleg_stimmt":
        dok = hoch(m.abrechnung(beleg="7000032", datum="2026-06-05"))
        app.state.lesen = lambda d: {**m.lesen(d), "extrakt": m.abrechnung(beleg="7000032", datum="2026-06-05", gebuehren=("9.90", "0.61"))}
        ki("beleg_neu_lesen", beleg_id=dok)
        app.state.lesen = m.lesen
        return _frage(con, "rechenprobe", "neu_gelesen"), {}
    db.schreibe(con, lambda c: c.execute("""INSERT INTO pruefpunkt(art, schluessel, buchung_id, text)
        SELECT 'beleg_fehlt', 'beleg_fehlt:buchung:' || max(id), max(id), 'Beleg fehlt' FROM buchung WHERE aktiv = 1"""))
    return _frage(con, "beleg_fehlt"), {}


@pytest.mark.parametrize("antwort", ["so_buchen", "gleich", "teil", "beleg_stimmt", "kommt_nicht"])
def test_antworten_nennen_ihren_rueckweg_richtig(app, ki, con, monkeypatch, antwort):
    """Probelauf ohne Spur und mit derselben Aussage; entweder stellt der genannte Weg Buchungen und Bestand wieder her, oder die
    Antwort sagt, dass es keinen (vollständigen) gibt."""
    from lotwise.web import nachlauf
    from lotwise.web.routen_papiere import _bestaende
    monkeypatch.setattr(nachlauf, "anstossen", lambda *a: None)
    nr, werte = _lage(ki, app, con, antwort)
    w = {"frage_id": nr, "antwort": antwort, "grund": "laut Mensch", **({"werte": werte} if werte else {})}

    def stand():
        return _bestaende(con), [tuple(r) for r in con.execute("""SELECT id, art, datum, stueck_e6, netto_ct, gebuehren_ct, einstand_quelle,
            (SELECT group_concat(dokument_id || rolle) FROM beleg_bezug WHERE buchung_id = b.id) FROM buchung b WHERE aktiv = 1 ORDER BY id""")]
    vorher, abzug = stand(), list(con.iterdump())
    probe = ki("frage_beantworten", **w, probe=True)
    assert list(con.iterdump()) == abzug
    r = ki("frage_beantworten", **w, bestaetigt=True)
    assert (probe["umfang"], probe["endgueltig"]) == (r["umfang"], r["endgueltig"])
    assert [z["werkzeug"] for z in probe["zuruecknehmen"]] == list(dict.fromkeys(z["werkzeug"] for z in r["zuruecknehmen"]))
    assert r["endgueltig"] == (antwort in ("gleich", "teil"))                    # die Verknüpfung mit dem Beleg löst nur die Oberfläche
    if r["endgueltig"]:
        assert "keinen Rückweg" in r["hinweis"]
        return
    for z in r["zuruecknehmen"]:
        ki(z["werkzeug"], **z["eingaben"], grund="zurück", **({"bestaetigt": True} if z["werkzeug"] in BESTAETIGEN else {}))
    assert r["zuruecknehmen"] and stand() == vorher


# --- Schritte ohne Rückweg: geprüft wird das Ergebnis, bei jedem schreibenden Werkzeug ---

RECHT, NEU2 = "ZZ00NORDBR02", "ZZ00KN000036"
STAMM = {"name": "Neu AG", "waehrung": "EUR", "kursquelle": "hand"}
HAND = {"art": "kauf", "isin": NORD, "datum": "2026-06-10", "stueck": 13, "netto": 340}


def _b64(beleg):
    return base64.b64encode(m.datei(beleg)).decode()


def _hand_und_beleg(ki, datum="2026-06-10"):
    """Eine Handbuchung und der Beleg dazu mit etwas anderen Werten: beim Einlesen gelten danach die des Belegs."""
    ki("buchung_anlegen", buchung={**HAND, "datum": datum, "beleg_erwartet": True, "netto": 341.40})
    return m.abrechnung(beleg="7000041", datum=datum, stueck="13")


def _zuordnung(ki, con):
    ki("beleg_hochladen", inhalt_base64=_b64(m.kontoauszug([m.umsatz("2026-03-31", "-12.34", "depotentgelt", depot="01",
                                                                      vorschlag={"art": "entgelt"})], konto="8888888 03")))
    return {"zuordnungen": [{"frage_id": _frage(con, "unbekanntes_layout", "neues_konto"), "antwort": "depot_zu", "depot": "eigen"}], "bestaetigt": True}


def _anrecht(ki, con):
    ki("beleg_hochladen", inhalt_base64=_b64(m.ertrag(isin=RECHT, name="NORD ANRECHTE", depot="01")))
    f = con.execute("SELECT id FROM pruefpunkt WHERE art = 'unbekanntes_papier' AND status = 'offen' ORDER BY id DESC").fetchone()[0]
    return {"frage_id": f, "antwort": "kennung_von", "werte": {"isin": NORD, "typ": "isin"}, "grund": "laut Beleg", "bestaetigt": True}


def _neu_gelesen(ki, con):
    ki.c.app.state.lesen = lambda d: {**m.lesen(d), "extrakt": {**m.lesen(d)["extrakt"], "leser_version": "neuer"}} if m.lesen(d).get("extrakt") else m.lesen(d)
    return {"beleg_id": con.execute("SELECT d.id FROM dokument d JOIN extrakt x ON x.dokument_id = d.id WHERE d.pfad IS NOT NULL ORDER BY d.id DESC").fetchone()[0]}


def _import_loeschen(ki, con):
    ki = h.Ki(ki.c, ki.ohne)                      # nur der eigene Import lässt sich überhaupt löschen
    return {"stapel_id": ki("import_uebernehmen", inhalt=CSV)["stapel"]["id"], "grund": "falsche Datei", "bestaetigt": True}


def _sicheres_anrecht(ki, con):
    """Der Vorschlag gilt als sicher und ordnet doch die Kennung des Anrechts dauerhaft dem Papier zu."""
    ki("beleg_hochladen", inhalt_base64=_b64(m.abrechnung(isin=RECHT, stueck="100", kurs="1.00", beleg="7000045", name="NORDLICHT ENERGIE AG BZR.")))
    f = con.execute("SELECT id FROM pruefpunkt WHERE art = 'unbekanntes_papier' AND status = 'offen' ORDER BY id DESC").fetchone()[0]
    return {"vorschlaege": [v for v in _sicher(ki) if v["frage_id"] == f]}


def _wartender_beleg(ki, con):
    """Ein Beleg wartet (mehr verkauft als im Bestand). Passt die Korrektur die Handbuchung an ihn an, überschreibt sie danach der Nachlauf."""
    ki("papier_anlegen", papier={"isin": NEU2, **STAMM}, bestaetigt=True)
    ki("buchung_anlegen", buchung={**HAND, "isin": NEU2, "datum": "2026-01-10", "stueck": 13, "netto": 300})
    hand = ki("buchung_anlegen", buchung={"art": "verkauf", "isin": NEU2, "datum": "2026-03-20", "stueck": 13, "netto": 321.60, "beleg_erwartet": True})["buchungen"][0]["id"]
    ki("beleg_hochladen", inhalt_base64=_b64(m.abrechnung(art="verkauf", isin=NEU2, beleg="7000051", datum="2026-06-20", stueck="13")))
    _nachlauf_ende(ki)
    assert con.execute("SELECT zustand FROM dokument ORDER BY id DESC").fetchone()[0] == "pruefung"
    return {"buchung_id": hand, "aenderungen": {"datum": "2026-06-20"}, "grund": "Tag laut Mensch"}


# Je Werkzeug ein Fall, der etwas Dauerhaftes auslöst: (Schlüssel mit dem Recht für die Vorbereitung, Datenbank) -> Eingaben.
DAUERHAFT = {
    "frage_beantworten": _anrecht,
    "sichere_vorschlaege_buchen": _sicheres_anrecht,
    "buchung_korrigieren": _wartender_beleg,
    "offene_papiere_anlegen": lambda ki, con: {**_ohne_rueckweg(con)["offene_papiere_anlegen"], "bestaetigt": True},
    "nummern_zuordnen": _zuordnung,
    "beleg_hochladen": lambda ki, con: {"inhalt_base64": _b64(_hand_und_beleg(ki))},
    "beleg_neu_lesen": _neu_gelesen,
    "import_uebernehmen": lambda ki, con: {"inhalt": KOPF + f"2026-03-02;kauf;{NEU2};7;543,21;Neu\n", "auswahl": [2], "papiere": [{"isin": NEU2, **STAMM}]},
    "import_zuruecknehmen": _import_loeschen,
    "papier_anlegen": lambda ki, con: {**_ohne_rueckweg(con)["papier_anlegen"], "bestaetigt": True},
    "papier_aendern": lambda ki, con: {**_ohne_rueckweg(con)["papier_aendern"], "bestaetigt": True},
    "kurs_von_hand": lambda ki, con: {**_ohne_rueckweg(con)["kurs_von_hand"], "bestaetigt": True},
}
# Diese ändern von sich aus nichts Dauerhaftes. Dass der Rahmen sie trotzdem prüft, zeigt der untergeschobene Fall unten.
VON_SICH_AUS_NIE = {"splits_buchen", "schreiben_ablegen", "frage_wieder_oeffnen", "buchung_anlegen", "buchung_ausser_kraft",
                    "korrektur_zuruecknehmen", "einstand_eintragen", "kontobuchung_anlegen", "kontobuchung_ausser_kraft",
                    "papiere_durchgesehen", "papier_zusammenfuehren", "papier_trennen"}
SCHREIBEND = sorted(n for n, w in WERKZEUGE.items() if w.schreibt and not w.ohne_daten)


def _verweigert(ohne, con, name, werte):
    """Ohne das Recht: abgelehnt, nichts gespeichert, keine Datei; der Probelauf sagt, dass etwas bleibt, und was."""
    ordner = ohne.c.app.state.konten.nutzer_ordner(1)
    dateien = lambda: sorted(p for p in ordner.rglob("*") if "sqlite" not in p.name)          # noqa: E731
    _nachlauf_ende(ohne)
    vorher, da = list(con.iterdump()), dateien()
    r = ohne(name, **{k: v for k, v in werte.items() if k != "bestaetigt"}, probe=True)
    assert r["endgueltig"] is True and "keinen Rückweg" in r["hinweis"], (name, r)
    f = ohne.fehler(name, **werte)
    assert f["grund"] == "nur_oberflaeche" and "nichts geschehen" in f["text"] and "Lotwise" in f["hilfe"], (name, f)
    assert list(con.iterdump()) == vorher and dateien() == da, name


@pytest.mark.parametrize("name", sorted(DAUERHAFT))
def test_dauerhaftes_nur_mit_dem_recht(app, c, ki, con, name):
    ohne = h.Ki(c, h.schluessel(app, "schreiben", name="Ohne", ohne_rueckweg=False))
    ki.ohne = ohne.klartext
    werte = DAUERHAFT[name](ki, con)
    _verweigert(ohne, con, name, werte)
    if name == "import_zuruecknehmen":
        return
    r = ki(name, **werte)                                                        # mit dem Recht geht es, und die Antwort verschweigt es nicht
    if name == "buchung_korrigieren":                                            # erst der Nachlauf überschreibt: hier nicht geprüft, aber gesagt
        assert r["endgueltig"] is None and "wartende Belege" in r["hinweis"], r
    elif name != "import_uebernehmen":                                           # mit dem Recht nimmt import_zuruecknehmen auch das neue Papier mit
        assert r["endgueltig"] is True and "keinen Rückweg" in r["hinweis"], r


def test_jedes_schreibende_werkzeug_hat_seinen_fall():
    """Ein neues Werkzeug gehört ausdrücklich in eine der beiden Listen; geprüft wird es in jedem Fall."""
    assert set(DAUERHAFT) | VON_SICH_AUS_NIE == set(SCHREIBEND) and not set(DAUERHAFT) & VON_SICH_AUS_NIE


@pytest.mark.parametrize("name", SCHREIBEND)
def test_kein_werkzeug_kommt_an_der_pruefung_vorbei(app, c, ki, con, name, monkeypatch):
    """Jedem schreibenden Werkzeug, auch einem künftigen, eine Kennung untergeschoben: Der Rahmen merkt es am Ergebnis."""
    ohne = h.Ki(c, h.schluessel(app, "schreiben", name="Ohne", ohne_rueckweg=False))
    a = _aufrufe(ki, con)
    if name == "korrektur_zuruecknehmen":
        werte = {**ki("einstand_eintragen", **a["einstand_eintragen"])["zuruecknehmen"][0]["eingaben"], "grund": "Tippfehler"}
    elif name == "import_zuruecknehmen":
        werte = {"stapel_id": ohne("import_uebernehmen", inhalt=CSV)["stapel"]["id"], "grund": "falsche Datei", "bestaetigt": True}
    elif name == "frage_wieder_oeffnen":
        werte = ki("schreiben_ablegen", **a["schreiben_ablegen"])["zuruecknehmen"][0]["eingaben"]
    elif name == "kontobuchung_ausser_kraft":
        werte = {**ki("kontobuchung_anlegen", **EINZAHLUNG)["zuruecknehmen"][0]["eingaben"], "grund": "falsch", "bestaetigt": True}
    elif name == "papier_trennen":
        werte = ki("papier_zusammenfuehren", **a["papier_zusammenfuehren"])["zuruecknehmen"][0]["eingaben"]
    elif name == "beleg_neu_lesen":
        werte = {"beleg_id": con.execute("SELECT max(id) FROM dokument WHERE pfad IS NOT NULL").fetchone()[0]}
    else:
        werte = a[name]
    w = WERKZEUGE[name]

    def mehr(ruf, **eingaben):
        aus = w.fn(ruf, **eingaben)
        db.schreibe(ruf.con, lambda c: c.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES ('ZZ00KN000044', 'isin', 1)"))
        return aus
    mehr.__name__ = name
    monkeypatch.setitem(WERKZEUGE, name, dataclasses.replace(w, fn=mehr))
    _verweigert(ohne, con, name, werte)


def test_ohne_das_recht_bleibt_das_alltaegliche_moeglich(app, c, ki, con):
    """Neue Belege, Importe bekannter Papiere und alles mit Rückweg gehen weiter; der Rückweg nennt nur, was dieser Zugang auch darf."""
    ohne = h.Ki(c, h.schluessel(app, "schreiben", name="Ohne", ohne_rueckweg=False))
    a = _aufrufe(ki, con)
    for n in ("beleg_hochladen", "import_uebernehmen", "sichere_vorschlaege_buchen", "schreiben_ablegen", "buchung_anlegen", "kontobuchung_anlegen", "buchung_korrigieren",
              "einstand_eintragen", "papier_aendern"):
        r = ohne(n, **(a[n] if n != "buchung_anlegen" else {"buchung": {**KAUF, "datum": "2026-06-24"}}))
        assert r["endgueltig"] is False and r["zuruecknehmen"], (n, r)
        assert "import_zuruecknehmen" not in {z["werkzeug"] for z in r["zuruecknehmen"]}, n
    r = ohne("beleg_hochladen", inhalt_base64=_b64(m.abrechnung(isin=NEU, name=None, beleg="7000061")))      # wird nur eine Frage
    assert r["endgueltig"] is False and r["summen"]["pruefliste"] == 1
    r = ohne("beleg_hochladen", inhalt_base64=_b64(m.abrechnung(isin="ZZ00KN000051", name="FERNBLICK OPTIK AG", wkn="ZZFERN", beleg="7000062")))
    assert r["endgueltig"] is False and r["von_selbst"] == {"papier": 1} and r["zuruecknehmen"]        # das Papier kam mit dem Beleg


# --- Import: nie doppelt, und gelöscht wird nur Eigenes ---

@pytest.mark.parametrize("betrag, wege", [("1029,90", "schon_gebucht"), ("1031,40", "veraltet")])
def test_import_nach_dem_nachlauf_bucht_nie_doppelt(app, ki, con, monkeypatch, betrag, wege):
    """Die Vorschau nennt den Kauf neu; danach bucht der Nachlauf denselben Kauf aus einem wartenden Beleg."""
    from lotwise.web import nachlauf
    echt = nachlauf.anstossen
    monkeypatch.setattr(nachlauf, "anstossen", lambda *a: None)
    ki("beleg_hochladen", inhalt_base64=_b64(m.abrechnung(isin=NEU, name=None, beleg="7000071", datum="2026-03-20", stueck="40")))
    ki("offene_papiere_anlegen", papiere=[{"frage_id": _frage(con, "unbekanntes_papier"), "papier": STAMM}], bestaetigt=True)
    v = ki("import_vorschau", inhalt=KOPF + f"2026-03-20;kauf;{NEU};40;{betrag};Neu\n")
    assert [z["ergebnis"] for z in v["zeilen"]] == ["neu"]
    echt(app, zugang.pruefen(app.state.konten, ki.klartext).nutzer, warten=True)
    zahl = lambda: con.execute("SELECT count(*) FROM buchung b JOIN papier p ON p.id = b.papier_id WHERE p.isin = ? AND aktiv = 1", (NEU,)).fetchone()[0]     # noqa: E731
    assert zahl() == 2                                             # der Beleg der Frage und der wartende
    for mehr in ({"probe": True}, {}, {"bestaetigt": True}):
        f = ki.fehler("import_uebernehmen", vorschau_id=v["vorschau_id"], auswahl=[2], **mehr)
        assert f["grund"] == wege and "nichts geschehen" in f["text"] and f["felder"].keys() == {"zeile 2"}, f
    assert ki.fehler("import_uebernehmen", vorschau_id=v["vorschau_id"])["code"] == "regel"            # ohne Auswahl: keine neue Zeile
    assert zahl() == 2


def test_verdaechtige_zeile_nur_mit_vorschau_und_zustimmung(ki, con):
    ki("buchung_anlegen", buchung=KAUF)
    csv = KOPF + f"2026-04-07;kauf;{NORD};7;545,00;Nord\n"
    v = ki("import_vorschau", inhalt=csv)
    assert v["zeilen"][0]["ergebnis"] == "doppelt_verdacht"
    assert ki.fehler("import_uebernehmen", inhalt=csv, auswahl=[2], bestaetigt=True)["grund"] == "veraltet"
    assert ki.fehler("import_uebernehmen", vorschau_id=v["vorschau_id"], auswahl=[2])["grund"] == "bestaetigung_fehlt"
    assert ki("import_uebernehmen", vorschau_id=v["vorschau_id"], auswahl=[2], bestaetigt=True)["umfang"]["buchungen_neu"] == 1


def test_antwort_von_hand_bucht_nicht_noch_einmal(ki, con):
    ki("buchung_anlegen", buchung=KAUF)
    n = con.execute("SELECT count(*) FROM buchung").fetchone()[0]
    f = ki.fehler("frage_beantworten", frage_id=_frage(con, "bestand_abweichung"), antwort="von_hand", werte={"buchung": {**KAUF, "depot": "eigen"}}, grund="fehlt")
    assert f["grund"] == "aehnliche_buchung" and "nichts geschehen" in f["text"]
    assert con.execute("SELECT count(*) FROM buchung").fetchone()[0] == n


@pytest.mark.parametrize("zuerst", ["ki", "mensch"])
def test_gemischter_import_bleibt_der_oberflaeche(app, c, ki, con, zuerst):
    """Zeile 2 vom KI-Programm, Zeile 3 derselben Datei vom Menschen: ein Import, und löschen darf ihn nur der Mensch."""
    _angemeldet(c)

    def mensch(zeile):
        _nachlauf_ende(ki)
        stand = c.post("/api/import?vorschau=1", files={"datei": ("i.csv", CSV.encode())}, headers={"Origin": h.BASIS}).json()["datenstand"]
        r = c.post("/api/import", files={"datei": ("i.csv", CSV.encode())}, data={"datenstand": str(stand), "auswahl": json.dumps([zeile])}, headers={"Origin": h.BASIS})
        assert r.status_code in (200, 201), r.text
        return r.json()["stapel"]["id"]
    if zuerst == "ki":
        nr = ki("import_uebernehmen", inhalt=CSV, auswahl=[2])["stapel"]["id"]
        assert mensch(3) == nr
    else:
        nr = mensch(3)
        assert ki("import_uebernehmen", inhalt=CSV, auswahl=[2])["stapel"]["id"] == nr
    _nachlauf_ende(ki)
    vorher = list(con.iterdump())
    for probe in (True, False):
        f = ki.fehler("import_zuruecknehmen", stapel_id=nr, grund="ganz falsch", bestaetigt=True, probe=probe)
        assert f["grund"] == "nur_oberflaeche" and "nichts geschehen" in f["text"] and "buchung_ausser_kraft" in f["hilfe"]
    assert list(con.iterdump()) == vorher


def test_import_nennt_ohne_das_recht_einen_gangbaren_rueckweg(app, c, ki, con):
    ohne = h.Ki(c, h.schluessel(app, "schreiben", name="Ohne", ohne_rueckweg=False))
    r = ohne("import_uebernehmen", inhalt=CSV)
    weg = r["zuruecknehmen"]
    assert [z["werkzeug"] for z in weg] == ["buchung_ausser_kraft"] * 2
    for z in weg:
        ohne("buchung_ausser_kraft", **z["eingaben"], grund="falsche Datei", bestaetigt=True)
    assert con.execute("SELECT count(*) FROM buchung WHERE stapel_id = ? AND aktiv = 1", (r["stapel"]["id"],)).fetchone()[0] == 0


@pytest.mark.parametrize("grund", ["", "ab"])
def test_zu_kurzer_grund_sagt_was_fehlt(ki, con, grund):
    f = ki.fehler("buchung_ausser_kraft", buchung_id=1, grund=grund, bestaetigt=True)
    assert f["felder"] == {"grund": "mindestens 3 Zeichen"}


# --- Wartende Belege: ein Aufruf hält das Speichern in der Oberfläche nie lange auf ---

WARTEND = 60


@pytest.fixture
def viele_warten(app, c, con):
    """Viele Belege, die auf Bestand warten (mehr verkauft als gekauft)."""
    db.schreibe(con, lambda c: c.execute("INSERT INTO papier(isin, name, waehrung, kursquelle) VALUES (?, 'Neu AG', 'EUR', 'hand')", (NEU2,)))
    belege = [m.abrechnung(art="verkauf", isin=NEU2, beleg=str(7100000 + i), datum="2026-05-20", stueck=str(20 + i)) for i in range(WARTEND)]
    annahme.einreichen(con, [(f"w{i}.pdf", m.datei(b)) for i, b in enumerate(belege)], app.state.konten.nutzer_ordner(1) / "belege", lesen=m.lesen)
    assert len(annahme._warten_auf(con)) >= WARTEND
    con.execute("DELETE FROM einstellung WHERE schluessel = 'wartende_bis'")
    con.commit()


@pytest.fixture
def versuche(monkeypatch):
    """Wie oft im Aufruf selbst ein wartender Beleg neu entschieden wird; jeder braucht künstlich 0,1 s. Der Nachlauf danach läuft hier nicht."""
    from lotwise.web import nachlauf
    monkeypatch.setattr(nachlauf, "anstossen", lambda *a, **k: None)
    zahl, echt = [], annahme.versuchen

    def langsam(c, dok):
        zahl.append(dok)
        time.sleep(0.1)
        return echt(c, dok)
    monkeypatch.setattr(annahme, "versuchen", langsam)
    return zahl


def _neuer_kauf(app):
    return {"buchung_anlegen": {"buchung": {**KAUF, "datum": "2026-06-24"}}, "beleg_hochladen": {"inhalt_base64": _b64(m.abrechnung(beleg="7000081", datum="2026-06-25"))}}


@pytest.mark.parametrize("name", ["buchung_anlegen", "beleg_hochladen"])
def test_mit_dem_recht_geht_kein_wartender_beleg_durch_den_aufruf(app, c, ki, con, viele_warten, versuche, name):
    r = ki(name, **_neuer_kauf(app)[name])
    assert versuche == [] and r["belege_wartend"] >= WARTEND                     # vorgemerkt für den Nachlauf
    assert r["endgueltig"] is None and "wartende Belege" in r["hinweis"]         # nicht geprüft, und das steht da


@pytest.mark.parametrize("name", ["buchung_anlegen", "beleg_hochladen"])
def test_ohne_das_recht_endet_die_pruefung_nach_ihrer_zeit(app, c, ki, con, viele_warten, versuche, monkeypatch, name):
    from lotwise.ki import dauerhaft
    ohne = h.Ki(c, h.schluessel(app, "schreiben", name="Ohne", ohne_rueckweg=False))
    monkeypatch.setattr(dauerhaft, "NACHLAUF_S", 0.45)
    vorher = _abzug(con)
    f = ohne.fehler(name, **_neuer_kauf(app)[name])
    assert len(versuche) <= 5                                                    # nach jedem Beleg auf die Uhr gesehen, nicht nach fünfzig
    assert f["grund"] == "belege_warten" and "warten zu viele Belege" in f["text"] and "nichts geschehen" in f["text"], f
    hilfe = f["hilfe"]                                                           # zuerst, was wirklich hilft; Warten allein hilft nicht
    assert 0 <= hilfe.index("offenen Fragen") < hilfe.index("fehlenden Belege") and "später" not in hilfe, f
    assert "zurücknehmen" not in f["text"] and _abzug(con) == vorher
    versuche.clear()
    r = ohne(name, **_neuer_kauf(app)[name], probe=True)
    assert r["endgueltig"] is None and "zu viele Belege" in r["hinweis"] and len(versuche) <= 5
    versuche.clear()
    ohne("buchung_korrigieren", buchung_id=1, aenderungen={"notiz": "x"}, grund="Nachtrag", probe=True)
    versuche.clear()
    ohne("schreiben_ablegen", frage_ids=[_frage(con, "unbekanntes_layout", "unbekannt")])                 # löst keinen Beleg aus: geht ohne Prüfung


def test_dauer_waechst_nicht_mit_den_wartenden_belegen(app, c, ki, con, versuche):
    """Verhältnis statt Sekunden: Rechenzeit desselben Aufrufs ohne und mit vielen wartenden Belegen."""
    def dauer(jahr):
        zeiten = []
        for i in range(3):
            a = time.process_time()
            ki("buchung_anlegen", buchung={**KAUF, "datum": f"{jahr}-0{2 + 3 * i}-10", "stueck": 11 + i, "netto": 600 + 90 * i})
            zeiten.append(time.process_time() - a)
        return min(zeiten)
    vorher = dauer(2024)
    db.schreibe(con, lambda c: c.execute("INSERT INTO papier(isin, name, waehrung, kursquelle) VALUES (?, 'Neu AG', 'EUR', 'hand')", (NEU2,)))
    belege = [m.abrechnung(art="verkauf", isin=NEU2, beleg=str(7200000 + i), datum="2026-05-20", stueck=str(20 + i)) for i in range(120)]
    annahme.einreichen(con, [(f"w{i}.pdf", m.datei(b)) for i, b in enumerate(belege)], app.state.konten.nutzer_ordner(1) / "belege", lesen=m.lesen)
    versuche.clear()
    assert dauer(2025) < 3 * vorher + 0.2 and versuche == []


@pytest.mark.parametrize("recht", [True, False])
def test_zip_mit_vielen_belegen_in_haeppchen(app, c, con, monkeypatch, recht):
    """Was die Zeit nicht schafft, bleibt offen und kommt mit demselben Aufruf nach; nichts geht verloren, nichts doppelt."""
    k = h.Ki(c, h.schluessel(app, "schreiben", ohne_rueckweg=recht))
    monkeypatch.setattr(schreiben, "BELEGE_S", 0)                                # je Aufruf dann genau ein neuer Beleg
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w") as z:
        for i in range(3):
            z.writestr(f"{i}.pdf", m.datei(m.abrechnung(beleg=str(7300000 + i), datum=f"2026-06-1{i}", stueck=str(31 + i))))
    werte = {"inhalt_base64": base64.b64encode(puffer.getvalue()).decode()}
    n = con.execute("SELECT count(*) FROM dokument").fetchone()[0]
    for offen in (2, 1, 0):
        assert k("beleg_hochladen", **werte, probe=True)["offen_geblieben"] == offen
        r = k("beleg_hochladen", **werte)
        assert r["offen_geblieben"] == offen and ("noch einmal" in r["hinweis"]) == bool(offen)
        _nachlauf_ende(k)
        assert con.execute("SELECT count(*) FROM dokument").fetchone()[0] == n + 3 - offen


# --- Die zweite Sperre hält auch allein ---

@pytest.mark.parametrize("name", sorted(DAUERHAFT))
def test_zweite_sperre_haelt_ohne_die_erste(app, c, ki, con, monkeypatch, name):
    ohne = h.Ki(c, h.schluessel(app, "schreiben", name="Ohne", ohne_rueckweg=False))
    ki.ohne = ohne.klartext
    werte = DAUERHAFT[name](ki, con)
    _nachlauf_ende(ki)
    ordner = app.state.konten.nutzer_ordner(1)
    dateien = lambda: sorted(p for p in ordner.rglob("*") if "sqlite" not in p.name)          # noqa: E731
    vorher, da = list(con.iterdump()), dateien()
    monkeypatch.setattr(rahmen, "_freigabe", lambda *a: None)
    fehler, text = ohne.roh(name, **werte)
    _nachlauf_ende(ohne)
    assert "nur_oberflaeche" in text and (fehler or name == "sichere_vorschlaege_buchen"), text        # im Sammelweg steht der Fehler beim Eintrag
    assert list(con.iterdump()) == vorher and dateien() == da


# --- Ein Beleg, dessen Buchung der Mensch geändert hat, sperrt niemanden aus ---

def _geaenderte_zusammenfassung(app, con, wie):
    z = m.abrechnung(stueck="60", kurs="25.50", datum="2026-04-14", zusammenfassung=True, ordernummer="779", teile=[("7000095", "60", "1530.00")])
    (r,) = annahme.einreichen(con, [("z.pdf", m.datei(z))], app.state.konten.nutzer_ordner(1) / "belege", lesen=m.lesen)["dateien"]
    if wie == "korrigiert":
        buchen.korrigieren(con, r["buchungen"][0], {"stueck": 59}, "Tippfehler")
    else:
        buchen.ausser_kraft(con, r["buchungen"][0], "falsch")
    return r["dokument_id"]


NACH_AENDERUNG = {"buchung_korrigieren": lambda app: {"buchung_id": 1, "aenderungen": {"notiz": "x"}, "grund": "Nachtrag"},
                  "buchung_anlegen": lambda app: _neuer_kauf(app)["buchung_anlegen"], "beleg_hochladen": lambda app: _neuer_kauf(app)["beleg_hochladen"]}


@pytest.mark.parametrize("wie", ["korrigiert", "ausser_kraft"])
@pytest.mark.parametrize("name", NACH_AENDERUNG)
def test_geaenderte_zusammenfassung_sperrt_niemanden_aus(app, c, ki, con, versuche, name, wie):
    dok = _geaenderte_zusammenfassung(app, con, wie)
    ohne = h.Ki(c, h.schluessel(app, "schreiben", name="Ohne", ohne_rueckweg=False))
    versuche.clear()
    r = ohne(name, **NACH_AENDERUNG[name](app))
    assert r["endgueltig"] is False and versuche.count(dok) <= 1, (r, versuche)


def test_wiederholter_stand_gilt_als_geprueft(app, c, ki, con, versuche, monkeypatch):
    """Zweite Sicherung: Kippt ein Beleg doch einmal mit jedem Versuch hin und her, endet die Prüfung, sobald sie nichts Neues mehr sieht."""
    dok = _geaenderte_zusammenfassung(app, con, "korrigiert")

    def kippen(c, d):
        versuche.append(d)
        c.execute("UPDATE dokument SET zustand = 'gebucht' WHERE id = ?", (d,))
        c.execute("UPDATE pruefpunkt SET status = 'erledigt', loesung = 'von selbst', erledigt = strftime('%Y-%m-%dT%H:%M:%S','now') WHERE unterart = 'luecke' AND dokument_id = ?", (d,))
        return {"ergebnis": "neu_gebucht", "buchungen": [], "pruefpunkte": []}
    monkeypatch.setattr(annahme, "versuchen", kippen)
    ohne = h.Ki(c, h.schluessel(app, "schreiben", name="Ohne", ohne_rueckweg=False))
    versuche.clear()
    r = ohne("buchung_anlegen", **_neuer_kauf(app)["buchung_anlegen"])
    assert r["endgueltig"] is False and 0 < versuche.count(dok) <= 3, (r, versuche)


@pytest.mark.parametrize("im_probelauf", [1, 2, 3])
def test_nur_wirklich_gepruefte_staende_gelten_als_geprueft(app, c, ki, con, monkeypatch, im_probelauf):
    """Schafft der echte Lauf weniger als der Probelauf, bleibt ein Zwischenstand stehen: Auch für ihn muss die Prüfung gelaufen sein."""
    from lotwise.ki import dauerhaft
    from lotwise.web import nachlauf
    monkeypatch.setattr(nachlauf, "anstossen", lambda *a, **k: None)
    _geaenderte_zusammenfassung(app, con, "korrigiert")
    ohne = h.Ki(c, h.schluessel(app, "schreiben", name="Ohne", ohne_rueckweg=False))
    puffer, geprueft, echt = io.BytesIO(), [], dauerhaft.im_nachlauf
    with zipfile.ZipFile(puffer, "w") as z:
        for i in range(3):
            z.writestr(f"{i}.pdf", m.datei(m.abrechnung(beleg=str(7400000 + i), datum=f"2026-06-1{i}", stueck=str(31 + i))))
    monkeypatch.setattr(dauerhaft, "im_nachlauf", lambda con, *a: geprueft.append(dauerhaft.lage(con)) or echt(con, *a))
    monkeypatch.setattr(schreiben, "_weiter", lambda ruf: lambda neu: neu < (im_probelauf if ruf.probe else 1))
    r = ohne("beleg_hochladen", inhalt_base64=base64.b64encode(puffer.getvalue()).decode())
    assert r["offen_geblieben"] == 2 and dauerhaft.lage(con) in geprueft
    assert len(geprueft) == len(set(geprueft))                                   # und keiner zweimal: jede Prüfung hält die Oberfläche auf


@pytest.mark.parametrize("grund", ["nur_oberflaeche", "belege_warten"])
def test_abgelehnt_nach_einem_teil_sagt_dass_er_gespeichert_ist(app, c, con, monkeypatch, grund):
    """Fällt erst ein Zwischenstand durch die Prüfung, ist der erste Beleg des ZIP schon gespeichert: Die Antwort darf nicht „nichts
    geschehen“ sagen."""
    from lotwise.ki import dauerhaft
    from lotwise.web import nachlauf
    monkeypatch.setattr(nachlauf, "anstossen", lambda *a, **k: None)
    ohne = h.Ki(c, h.schluessel(app, "schreiben", name="Ohne", ohne_rueckweg=False))
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w") as z:
        for i in range(4):
            z.writestr(f"{i}.pdf", m.datei(m.abrechnung(beleg=str(7500000 + i), datum=f"2026-06-1{i}", stueck=str(31 + i))))
    zahl = lambda c=con: c.execute("SELECT count(*) FROM dokument WHERE dateiname LIKE '_.pdf'").fetchone()[0]        # noqa: E731
    vorher = zahl()
    faellt_durch = {"nur_oberflaeche": (["etwas"], True), "belege_warten": ([], False)}[grund]
    # der Lauf vorher (Endstand, vier Belege) besteht; der zweite Zwischenstand des echten Laufs fällt durch
    monkeypatch.setattr(dauerhaft, "einmal_im_nachlauf", lambda ruf, alt, recht: faellt_durch if zahl(ruf.con) == vorher + 2 else ([], True))
    f = ohne.fehler("beleg_hochladen", inhalt_base64=base64.b64encode(puffer.getvalue()).decode())
    assert zahl() == vorher + 1 and f["grund"] == grund
    assert "nichts geschehen" not in f["text"] and "Ein Teil ist schon gespeichert" in f["text"]


def test_korrektur_zuruecknehmen_sagt_dass_der_beleg_doppelt_zaehlt(ki, con, monkeypatch):
    from lotwise.einlesen import buchen_aus_extrakt as bx
    bid = con.execute("SELECT id FROM buchung WHERE aktiv = 1 AND art = 'kauf' ORDER BY id DESC").fetchone()[0]
    (k,) = buchen.ausser_kraft(con, bid, "falsch")
    monkeypatch.setattr(bx, "doppelt_gebucht", lambda c, b: [bid])
    assert "zählt jetzt doppelt" in ki("korrektur_zuruecknehmen", korrektur_id=k, grund="doch richtig")["hinweis"]


# --- Einzahlungen und Auszahlungen ---

def test_einzahlung_anlegen_ausser_kraft_und_wieder_in_kraft(app, c, con):
    """Ohne das dritte Recht: Alles daran lässt sich zurücknehmen, auch wenn dabei ein Bankkonto ohne Nummer entsteht."""
    ohne = h.Ki(c, h.schluessel(app, "schreiben", ohne_rueckweg=False))
    r = ohne("kontobuchung_anlegen", **EINZAHLUNG, notiz="laut Nutzer")
    k = r["kontobuchungen"][0]
    assert r["endgueltig"] is False and r["umfang"]["kontobuchungen_neu"] == 1
    assert (k["art"], k["datum"], k["betrag"], k["waehrung"], k["aktiv"], k["neu"]) == ("einzahlung", "2026-04-07", 543.21, "EUR", True, True)
    assert r["zuruecknehmen"] == [{"werkzeug": "kontobuchung_ausser_kraft", "eingaben": {"kontobuchung_id": k["id"]}}]
    assert ohne.fehler("kontobuchung_ausser_kraft", kontobuchung_id=k["id"], grund="falsch")["grund"] == "bestaetigung_fehlt"
    aktiv = lambda: con.execute("SELECT aktiv FROM kontobuchung WHERE id = ?", (k["id"],)).fetchone()[0]        # noqa: E731
    r = ohne("kontobuchung_ausser_kraft", kontobuchung_id=k["id"], grund="falsch", bestaetigt=True)
    assert aktiv() == 0 and r["endgueltig"] is False and r["umfang"]["kontobuchungen_geaendert"] == 1
    zurueck = r["zuruecknehmen"][0]
    assert zurueck == {"werkzeug": "kontobuchung_ausser_kraft", "eingaben": {"kontobuchung_id": k["id"], "wieder_in_kraft": True}}
    r = ohne("kontobuchung_ausser_kraft", **zurueck["eingaben"], grund="doch richtig", bestaetigt=True)
    assert aktiv() == 1 and r["zuruecknehmen"][0]["eingaben"] == {"kontobuchung_id": k["id"]}
    assert ohne.fehler("kontobuchung_ausser_kraft", **zurueck["eingaben"], grund="noch einmal", bestaetigt=True)["grund"] == "in_kraft"
    ziele = protokoll.liste(con)["vorgaenge"][0]["ziele"]
    assert [(z["art"], z["id"]) for z in ziele] == [("kontobuchung", k["id"])]


def test_einzahlung_vorhandenes_bankkonto_und_vorhandene_zahlung(ki, con):
    ki("kontobuchung_anlegen", **EINZAHLUNG)
    ohne_neu = {k: v for k, v in EINZAHLUNG.items() if k not in ("neues_bankkonto", "depot", "waehrung")}
    f = ki.fehler("kontobuchung_anlegen", **ohne_neu)
    assert f["grund"] == "schon_da" and "nichts geschehen" in f["text"]
    assert ki.fehler("kontobuchung_anlegen", **ohne_neu, trotz_vorhandener=True)["grund"] == "bestaetigung_fehlt"
    assert ki("kontobuchung_anlegen", **ohne_neu, probe=True)["hinweis"]
    assert ki("kontobuchung_anlegen", **ohne_neu, trotz_vorhandener=True, bestaetigt=True)["kontobuchungen"][0]["neu"]
    f = ki.fehler("kontobuchung_anlegen", **{**ohne_neu, "bankkonto": "Tagesgled", "datum": "2026-05-07"})           # Tippfehler legt kein Konto an
    assert "bankkonto" in f["felder"] and "Vorhanden sind „[1]“ (EUR)" in f["hilfe"] and f["zitate"] == [{"inhalt_aus_dokument": "Tagesgeld"}]
    assert con.execute("SELECT count(*) FROM bankkonto WHERE name LIKE 'Tages%'").fetchone()[0] == 1
    assert "betrag" in ki.fehler("kontobuchung_anlegen", **{**ohne_neu, "betrag": -5})["felder"]


def test_verborgen_sieht_den_betrag_einer_einzahlung_nie(app, c, ki, con):
    i = ki("kontobuchung_anlegen", **EINZAHLUNG)["kontobuchungen"][0]["id"]
    verborgen = h.Ki(c, h.schluessel(app, "schreiben", "verborgen"))
    r = verborgen("kontobuchung_ausser_kraft", kontobuchung_id=i, grund="falsch", bestaetigt=True)
    assert r["kontobuchungen"][0].get("betrag") is None and "543" not in json.dumps(r)


def test_antwort_auf_die_frage_zu_einer_einzahlung_braucht_das_recht(app, c, ki, con):
    from lotwise.einlesen import kontobuchungen
    ki("kontobuchung_anlegen", **EINZAHLUNG)
    nummer = "9999999 08"
    from lotwise.einlesen import depots
    depots.konto_zuordnen(con, nummer, "eigen")
    e = m.kontoauszug([m.umsatz("2026-04-08", "543.21", "zahlungsverkehr", vorgang="SEPA Gutschrift")], von="2026-04-01", bis="2026-04-30", konto=nummer)
    annahme.einreichen(con, [("a.pdf", m.datei(e, salz="7"))], app.state.konten.nutzer_ordner(1) / "belege", lesen=m.lesen)
    nr = con.execute("SELECT id FROM pruefpunkt WHERE unterart = ? AND status = 'offen'", (kontobuchungen.FRAGE,)).fetchone()[0]
    d = ki("frage", frage_id=nr)["frage"]["daten"]
    assert d["kontobuchung"] and d["betrag"] == 543.21 and d["zeilen"][0]["betrag"] == 543.21 and d["grund"]
    ohne = h.Ki(c, h.schluessel(app, "schreiben", ohne_rueckweg=False))
    w = {"frage_id": nr, "antwort": "dieselbe", "werte": {"bewegung": d["zeilen"][0]["bewegung"]}, "grund": "laut Nutzer"}
    assert ohne.fehler("frage_beantworten", **w, bestaetigt=True)["grund"] == "nur_oberflaeche"
    assert ki.fehler("frage_beantworten", **w)["grund"] == "bestaetigung_fehlt"
    assert ki("frage_beantworten", **w, bestaetigt=True)["endgueltig"] is True


def test_import_mit_einzahlungen(app, c, con):
    ohne = h.Ki(c, h.schluessel(app, "schreiben", ohne_rueckweg=False))
    text = "Datum;Art;Konto;Betrag;Depot\n2026-04-07;Einzahlung;Tagesgeld;543,21;eigen\n2026-04-09;Auszahlung;Tagesgeld;43,21;eigen\n"
    z = ohne("import_vorschau", inhalt=text)["zeilen"][0]
    assert z["ergebnis"] == "neu" and z["buchung"]["betrag"] == 543.21 and z["buchung"]["waehrung"] == "EUR"
    r = ohne("import_uebernehmen", inhalt=text)
    assert r["endgueltig"] is False and r["umfang"]["kontobuchungen_neu"] == 2
    assert [z["werkzeug"] for z in r["zuruecknehmen"]] == ["kontobuchung_ausser_kraft"] * 2
    z = ohne("import_vorschau", inhalt=text + "\n")["zeilen"][0]
    assert z["ergebnis"] == "schon_gebucht" and z["treffer"][0]["kontobuchung"]


def test_import_mit_fremden_einzahlungen_bleibt(app, ki, con):
    """Dieselbe Datei können Mensch und KI-Programm nacheinander übernehmen: Zurücknehmen darf der Schlüssel nur ganz Eigenes."""
    text = "Datum;Art;Konto;Betrag;Depot\n2026-04-07;Einzahlung;Tagesgeld;543,21;eigen\n2026-04-09;Auszahlung;Tagesgeld;43,21;eigen\n"
    from lotwise.einlesen import stapel
    sid = ki("import_uebernehmen", inhalt=text, auswahl=[2])["stapel"]["id"]
    _nachlauf_ende(ki)
    stapel.uebernehmen(con, stapel.lesen(text.encode()), auswahl=[3], datenstand=db.datenstand(con), papiere=None)
    assert ki.fehler("import_zuruecknehmen", stapel_id=sid, grund="falsche Datei", bestaetigt=True)["grund"] == "nur_oberflaeche"


def test_ki_legt_nur_begrenzt_bankkonten_an(app, c, ki, con, monkeypatch):
    """Bankkonten bleiben nach der Rücknahme stehen; deshalb gelten die Grenzen auch hier, einzeln und je Datei."""
    from lotwise.einlesen import kontobuchungen
    datei = lambda n: "Datum;Art;Konto;Betrag;Depot\n" + "".join(f"2026-04-07;Einzahlung;Konto {i};{5 + i};eigen\n" for i in range(n))
    for name in ("import_vorschau", "import_uebernehmen"):
        assert str(kontobuchungen.NEUE_JE_DATEI) in ki.fehler(name, inhalt=datei(kontobuchungen.NEUE_JE_DATEI + 1))["text"]
    monkeypatch.setattr(kontobuchungen, "OHNE_NUMMER_MAX", 2)
    for name in "AB":
        ki("kontobuchung_anlegen", **{**EINZAHLUNG, "bankkonto": name})
    f = ki.fehler("kontobuchung_anlegen", **{**EINZAHLUNG, "bankkonto": "C"})
    assert "2 Bankkonten" in f["text"]
    assert "2 Bankkonten" in ki.fehler("import_vorschau", inhalt=datei(1))["text"]
    assert con.execute("SELECT count(*) FROM bankkonto WHERE name IN ('A', 'B', 'C')").fetchone()[0] == 2


def test_wieder_in_kraft_nur_mit_ja_wenn_die_zahlung_schon_dasteht(ki, con):
    k = ki("kontobuchung_anlegen", **EINZAHLUNG)["kontobuchungen"][0]["id"]
    ki("kontobuchung_ausser_kraft", kontobuchung_id=k, grund="falsch", bestaetigt=True)
    ki("kontobuchung_anlegen", **EINZAHLUNG)
    wieder = {"kontobuchung_id": k, "grund": "doch richtig", "wieder_in_kraft": True, "bestaetigt": True}
    aktiv = lambda: con.execute("SELECT aktiv FROM kontobuchung WHERE id = ?", (k,)).fetchone()[0]        # noqa: E731
    f = ki.fehler("kontobuchung_ausser_kraft", **wieder)
    assert f["grund"] == "schon_da" and "nichts geschehen" in f["text"] and "trotz_vorhandener" in f["text"] and aktiv() == 0
    assert ki("kontobuchung_ausser_kraft", **{**wieder, "bestaetigt": False}, probe=True)["hinweis"] and aktiv() == 0
    assert ki("kontobuchung_ausser_kraft", **wieder, trotz_vorhandener=True)["hinweis"] and aktiv() == 1


def test_zahl_ueber_64_bit_wird_erklaert(ki, con):
    """Eine Erklärung, keine Kennung eines Fehlers im Server. Halbe Zeichen weist schon das SDK ab (kein gültiges JSON)."""
    for name, werte in (("buchung", {"buchung_id": 2**63}), ("kontobuchung_ausser_kraft", {"kontobuchung_id": 10**30, "grund": "x"})):
        f = ki.fehler(name, **werte)
        assert "zu groß" in f["text"] and "kennung" not in f


def test_neu_lesen_teilt_die_plaetze_mit_der_oberflaeche(app, c, ki, con, monkeypatch):
    """Zwei Schlüssel und die Oberfläche eines Kontos zusammen: nicht mehr Plätze als die Oberfläche allein. Andere Aufrufe kommen weiter durch."""
    from lotwise.web import routen_dokumente as rd
    _angemeldet(c)
    zweiter, fremd = h.Ki(c, h.schluessel(app, "schreiben", name="Zweiter")), h.Ki(c, h.schluessel(app, "schreiben", konto=2, name="Fremd"))
    dok = con.execute("SELECT id FROM dokument WHERE pfad IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()[0]
    los, drin = threading.Event(), threading.Semaphore(0)

    def langsam(daten):
        drin.release()
        assert los.wait(60)
        return m.lesen(daten)
    app.state.lesen = langsam
    oberflaeche = lambda: c.post(f"/api/dokumente/{dok}/neu_lesen", headers={"Origin": h.BASIS})      # noqa: E731
    with ThreadPoolExecutor(4) as pool:
        try:
            laufend = [pool.submit(oberflaeche), pool.submit(ki, "beleg_neu_lesen", beleg_id=dok)]
            assert all(drin.acquire(timeout=60) for _ in laufend) and rd.LESEN_JE_KONTO == 2
            for probe in (False, True):
                f = zweiter.fehler("beleg_neu_lesen", beleg_id=dok, probe=probe)
                assert (f["code"], f["grund"]) == ("bremse", "neu_lesen") and "gleich noch einmal" in f["text"] and "beleg_neu_lesen" in f["hilfe"]
            assert oberflaeche().status_code == 429
            assert fremd("zustand") and zweiter("zustand")
            laufend.append(pool.submit(fremd, "beleg_neu_lesen", beleg_id=dok))
            assert drin.acquire(timeout=60)                        # das andere Konto hat eigene Plätze
        finally:
            los.set()
        assert laufend[0].result().status_code == 200 and all("geaendert" in x.result() for x in laufend[1:])
    assert ki.fehler("beleg_neu_lesen", beleg_id=99999)["code"] == "nicht_gefunden"       # auch nach einem Fehler ist der Platz wieder frei
    assert not rd._lesen and "geaendert" in zweiter("beleg_neu_lesen", beleg_id=dok)


def test_von_selbst_gebuchtes_ist_erkennbar_und_geht_nur_bestaetigt_zurueck(app, con, ki):
    """Die Frage wieder zu öffnen nähme eine Buchung zurück; ohne Bestätigung des Menschen geht das hier nicht."""
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    con.commit()
    z = m.umsatz("2026-04-14", "-3.15", "kapitaltransaktion", isin=NORD, vorschlag={"art": "steuer", "grund": "erfunden"})
    annahme.einreichen(con, [("s.pdf", m.datei(m.kontoauszug([z], konto="9999999 03", nummer="4")))], app.state.konten.nutzer_ordner(1) / "belege", lesen=m.lesen)
    frage, bid = con.execute("SELECT id, json_extract(daten, '$.selbst.buchung') FROM pruefpunkt WHERE json_extract(daten, '$.selbst.buchung') IS NOT NULL").fetchone()
    (b,) = [b for b in ki("buchungen", papier=NORD, art="steuer")["buchungen"] if b["id"] == bid]
    assert b["selbst_gebucht"] == frage
    assert ki.fehler("frage_wieder_oeffnen", frage_ids=[frage])["grund"] == "gebucht"
    weg = {"werkzeug": "buchung_ausser_kraft", "eingaben": {"buchung_id": bid}, "fehlt": ["grund"]}
    assert ki("frage", frage_id=frage)["frage"]["selbst"] == {"art": "kontozeile", "buchung": bid, "rueckweg": weg}
    assert [(p["id"], p["selbst"]["rueckweg"]) for p in ki("pruefliste", bereich="von_selbst")["fragen"]] == [(frage, weg)] and ki("zustand")["pruefliste"]["von_selbst"] == {"kontozeile": 1}
    aktiv = lambda: con.execute("SELECT aktiv FROM buchung WHERE id = ?", (bid,)).fetchone()[0]        # noqa: E731
    assert aktiv() == 1
    ki("buchung_ausser_kraft", buchung_id=bid, grund="falsch", bestaetigt=True)
    assert aktiv() == 0 and con.execute("SELECT status FROM pruefpunkt WHERE id = ?", (frage,)).fetchone()[0] == "offen"


@pytest.mark.parametrize("weg", ["inhalt", "grosse_datei"])
def test_hochladen_teilt_die_plaetze_mit_neu_lesen(app, c, ki, con, monkeypatch, weg):
    """Mehrere Schlüssel und die Oberfläche eines Kontos: Hochladen und „Neu lesen“ zählen zusammen."""
    from lotwise.web import routen_dokumente as rd, schutz
    _angemeldet(c)
    zweiter, fremd = h.Ki(c, h.schluessel(app, "schreiben", name="Zweiter")), h.Ki(c, h.schluessel(app, "schreiben", konto=2, name="Fremd"))
    dok = con.execute("SELECT id FROM dokument WHERE pfad IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()[0]
    pdf = m.datei(m.abrechnung(beleg="7000009", datum="2026-06-02"))
    if weg == "grosse_datei":           # belegt zusätzlich den Platz für große Dateien: beide müssen wieder frei werden
        monkeypatch.setattr(schutz, "GROSS_AB", 0)
        werte = {"datei_id": _post(ki, "/mcp/datei", pdf).json()["datei_id"]}
    else:
        werte = {"inhalt_base64": base64.b64encode(pdf).decode(), "dateiname": "k.pdf"}
    los, drin = threading.Event(), threading.Semaphore(0)

    def langsam(daten):
        drin.release()
        assert los.wait(60)
        return m.lesen(daten)
    app.state.lesen = langsam
    with ThreadPoolExecutor(4) as pool:
        try:
            laufend = [pool.submit(c.post, f"/api/dokumente/{dok}/neu_lesen", headers={"Origin": h.BASIS}), pool.submit(ki, "beleg_hochladen", **werte, probe=True)]
            assert all(drin.acquire(timeout=60) for _ in laufend)
            for name, mehr in (("beleg_hochladen", {"inhalt_base64": base64.b64encode(pdf).decode()}), ("beleg_neu_lesen", {"beleg_id": dok})):
                f = zweiter.fehler(name, **mehr)
                assert (f["code"], f["grund"]) == ("bremse", "neu_lesen") and "gleich noch einmal" in f["text"]
                assert "nichts geschehen" in f["hilfe"] and "beleg_hochladen" in f["hilfe"]
            assert fremd("zustand") and zweiter("zustand")
        finally:
            los.set()
        assert laufend[0].result().status_code == 200 and "ergebnisse" in laufend[1].result()
    app.state.lesen = m.lesen
    assert not rd._lesen and app.state.schutz.gross.acquire(blocking=False)
    app.state.schutz.gross.release()

    def kaputt(daten):
        raise RuntimeError("kaputt")
    app.state.lesen = kaputt
    ki.roh("beleg_hochladen", **werte)
    assert not rd._lesen and app.state.schutz.gross.acquire(blocking=False)
    app.state.schutz.gross.release()
    assert ki.fehler("beleg_hochladen", datei_id="fehlt")["code"] == "nicht_gefunden" and not rd._lesen


def test_wieder_oeffnen_sagt_wenn_eine_entscheidung_verworfen_wird(ki, con):
    pid = con.execute("SELECT id FROM papier WHERE ist_index = 0 ORDER BY id LIMIT 1").fetchone()[0]
    nr = con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, status, loesung, erledigt)
                        VALUES ('kurs_unplausibel', 'waehrungswechsel', ?, ?, 'x', 'erledigt', 'waehrung_alt', '2026-01-01 00:00:00')""",
                     (f"kurs_unplausibel:waehrungswechsel:{pid}:USD", pid)).lastrowid
    con.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES ('kurs_waehrung', ?)", (json.dumps({str(pid): {"USD": "EUR"}}),))
    con.execute("""INSERT OR REPLACE INTO kurs(papier_id, datum, quelle, kurs, waehrung, status, grund, abgerufen)
                   VALUES (?, '2026-05-04', 'yahoo', 10, 'EUR', 'gesperrt', 'pruefliste', '2026-05-05T10:00:00')""", (pid,))
    con.commit()
    assert "verworfen" in ki("frage_wieder_oeffnen", frage_ids=[nr])["hinweis"]


def test_wartende_grosse_importe_halten_andere_konten_nicht_auf(app, c, ki, monkeypatch):
    """Ein Konto schickt viele große Dateien zugleich: Einer rechnet, einer wartet, die übrigen erfahren sofort, dass es gerade nicht geht. Die Threads
    bleiben für alle anderen frei."""
    from lotwise import plaetze
    monkeypatch.setattr(rahmen, "SPERRE_WARTEN_S", 60)
    los, da, echt = threading.Event(), threading.Event(), stapel.vorschau

    def langsam(*a, **k):
        da.set()
        assert los.wait(60)
        return echt(*a, **k)
    monkeypatch.setattr(stapel, "vorschau", langsam)
    gross = KOPF + "".join(f"2026-03-02;kauf;{NORD};{i + 1};{i + 5},21;Nord {'x' * 60}\n" for i in range(1500))
    assert len(gross) > stapel.GROSS_AB
    zweiter, max_ = h.Ki(c, h.schluessel(app, "schreiben", name="Zweiter")), h.Ki(c, h.schluessel(app, konto=2))
    with ThreadPoolExecutor(8) as pool:
        try:
            erster = pool.submit(ki.roh, "import_vorschau", inhalt=gross)
            assert da.wait(60)
            offen = [pool.submit(x.roh, "import_vorschau", inhalt=gross) for x in (ki, ki, ki, zweiter, zweiter, zweiter, zweiter)]
            ende = time.monotonic() + 60
            while sum(x.done() for x in offen) < 6 and time.monotonic() < ende:
                time.sleep(0.05)
            fertig = [json.loads(x.result()[1])["fehler"]["grund"] for x in offen if x.done()]
            assert fertig == ["beschaeftigt"] * 6
            assert max_("zustand")["zugang"]["recht"] == "lesen"
        finally:
            los.set()
        assert not erster.result()[0] and not next(x for x in offen if json.loads(x.result()[1]).get("zeilen")).result()[0]
    assert not plaetze._belegt
