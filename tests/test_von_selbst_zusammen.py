"""Alles, was Lotwise von selbst tut, in einem Konto: Depot, Bankkonto, Papiere, Split und Kontozeilen aus Belegen und Kurslauf, in jeder
Reihenfolge des Hochladens mit demselben Ergebnis, und die Wege zurück. Über die Web-Routen, dazwischen läuft der Zeitplan. Alle Daten erfunden."""
import json

import pytest
from fastapi.testclient import TestClient

from lotwise import db
from lotwise.ausgabe import export_gesamt
from lotwise.einlesen import annahme, antworten, datei_gesamt, papier_selbst, selbst, selbst_zuordnen, von_selbst
from lotwise.einlesen import konto as abrechnung_fehlt
from lotwise.kern import buchen
from lotwise.kern.ableitung import bestand
from lotwise.kurse import quellen, splits
from tests import ki_hilfe as h
from tests import test_einlesen_muster as m
from tests.muster.depot import papier as papier_anlegen
from tests.test_kurse_quellen import chart
from tests.test_kurse_splits_selbst import auszug, eigen, kauf as roh_kauf, lauf, meldung
from tests.test_kurse_stammdaten import suche_antwort
from tests.test_web_grosser_upload import _hochladen, _minuten, _wechsel_mitschreiben, c, versuche  # noqa: F401

TEIL, FEST, RECHT, TURBO = "ZZ00TEIL0001", "ZZ00FEST0002", "ZZ00RECH0003", "ZZ00TURB0004"
NAMEN = {TEIL: ("TEILWERK AG", "ZZT001"), FEST: ("FESTBAU AG", "ZZF002"), RECHT: ("ANDERSWO AG BEZUGSRECHTE", "ZZR003"),
         TURBO: ("KLIPPENRAND TURBO", "ZZT004")}
SPLIT = "2026-05-11"


def _abr(isin, beleg, datum, stueck, kurs, art="kauf"):
    return m.abrechnung(art=art, isin=isin, name=NAMEN[isin][0], wkn=NAMEN[isin][1], beleg=beleg, datum=datum, stueck=stueck, kurs=kurs,
                        depot="05", konto="9999999 05")


def _pos(isin, stueck, kurs):
    return {**m.position(isin, stueck, "05", f"{float(stueck) * float(kurs):.2f}"), "name": NAMEN[isin][0], "wkn": NAMEN[isin][1], "kurs": kurs}


def _abrechnungen():
    return [("teil.pdf", _abr(TEIL, "3000001", "2026-01-12", "10", "100.00")), ("fest.pdf", _abr(FEST, "3000002", "2026-01-13", "7", "50.00")),
            ("verkauf.pdf", _abr(TEIL, "3000003", "2026-08-10", "15", "25.00", "verkauf")),       # geht erst nach dem Split auf
            ("recht.pdf", _abr(RECHT, "3000004", "2026-07-06", "3", "1.00")), ("turbo.pdf", _abr(TURBO, "3000005", "2026-01-14", "80", "2.10"))]


def _zeile(art, tag, betrag, isin, **mehr):
    return m.umsatz(tag, betrag, "kapitaltransaktion", isin=isin, stueck=mehr.get("stueck"), vorschlag={"art": art, "grund": "Laut Auszug", **mehr})


def _auszuege():
    return [("maerz.pdf", m.bestandsbericht([_pos(TEIL, "10", "100.00"), _pos(FEST, "7", "50.00")], "2026-03-31")),
            ("juni.pdf", m.bestandsbericht([_pos(TEIL, "40", "25.00"), _pos(FEST, "7", "50.00")], "2026-06-30")),
            ("konto.pdf", m.kontoauszug([m.umsatz("2026-03-28", "-12.34", "depotentgelt")], konto="9999999 05")),
            ("juli.pdf", m.kontoauszug([_zeile("steuer", "2026-07-13", "-6.45", FEST), _zeile("barausgleich", "2026-07-15", "2.85", TEIL),
                                        _zeile("knock_out", "2026-02-19", "0.80", TURBO, stueck="80", restwert="0.80"),
                                        m.umsatz("2026-07-06", "-3.00", "kauf", isin=RECHT, stueck="3", belegnummer="3000004")],      # sein Beleg ist da, wartet aber
                                       konto="9999999 05", von="2026-02-01", bis="2026-07-31", nummer="7"))]


def _netz(url):
    """Kursquelle: kennt beide Papiere und meldet für eines den Split; die Kurse davor sind schon umgerechnet."""
    for isin, symbol, kurs, teilung in ((TEIL, "TEIL.DE", 25.0, [(SPLIT, 4, 1)]), (FEST, "FEST.DE", 50.0, [])):
        if "/v1/finance/search" in url and isin in url:
            return suche_antwort((symbol, "GER", "EQUITY", NAMEN[isin][0], "Industrials"))
        if f"/chart/{symbol}" in url:
            ab = "2026-11-16" if "range=1mo" in url else ""                   # der tägliche Abruf nennt nur den letzten Monat
            return chart(symbol, [(t, kurs) for t in ("2026-01-12", "2026-01-13", "2026-03-31", "2026-05-08", SPLIT, "2026-06-30", "2026-08-10",
                                                      "2026-12-14", "2026-12-15") if t >= ab], splits=[x for x in teilung if x[0] >= ab])
    raise quellen.Abruffehler(404)


@pytest.fixture
def konto(c):  # noqa: F811
    c.plan.netz = _netz
    c.con.execute("DELETE FROM depot")                                        # das Muster bringt eines mit; hier ist das Konto ganz leer
    c.con.commit()
    return c


def _stand(con):
    """Was gilt, ohne Nummern, die von der Reihenfolge abhängen."""
    pap = dict(con.execute("SELECT id, isin FROM papier").fetchall())
    return {"depots": [(r[0], json.loads(r[1])) for r in con.execute("SELECT name, bank_nummern FROM depot ORDER BY id")],
            "konten": db.einstellung(con, "verrechnungskonten", {}),
            "papiere": sorted(tuple(r) for r in con.execute("SELECT isin, name, wkn, symbol FROM papier WHERE ist_index = 0")),
            "buchungen": sorted((r[0], r[1], pap.get(r[2], ""), r[3] or 0, r[4] or 0, r[5] or 0)
                                for r in con.execute("SELECT art, datum, papier_id, stueck_e6, netto_ct, verh_z FROM buchung WHERE aktiv = 1")),
            "bestand": {i: bestand(con, d, p, "2026-12-16") for p, i in pap.items() for (d,) in con.execute("SELECT id FROM depot")
                        if bestand(con, d, p, "2026-12-16")},
            "offen": _offen(con)}


def _offen(con):
    return sorted((r[0], r[1]) for r in con.execute("SELECT art, coalesce(unterart, '') FROM pruefpunkt WHERE status = 'offen'"))


def _alles(c, reihenfolge="alles"):  # noqa: F811
    teile = {"alles": [_abrechnungen() + _auszuege()], "auszuege": [_auszuege(), _abrechnungen()], "abrechnungen": [_abrechnungen(), _auszuege()]}
    for belege in teile[reihenfolge]:
        _hochladen(c, belege)
        _minuten(c, 2)
    c.uhr.t += 7200
    _minuten(c, 4)


def _frage(con, was):
    return con.execute("""SELECT id FROM pruefpunkt WHERE status = 'erledigt' AND unterart = ? AND schluessel NOT LIKE '%#%'
                          AND json_extract(daten, '$.selbst') IS NOT NULL""", (was,)).fetchone()[0]


def _zurueck(c, *ids):  # noqa: F811
    r = c.post("/api/pruefliste/wieder_oeffnen", json={"ids": list(ids)})
    assert r.status_code == 200, r.text
    _minuten(c, 3)


FERTIG = {(TEIL, 25_000_000), (FEST, 7_000_000)}
ALLES = {"depot": 1, "konto": 1, "papier": 3, "split": 1, "kontozeile": 3}


@pytest.mark.parametrize("reihenfolge", ["alles", "auszuege", "abrechnungen"])
def test_leeres_konto_wird_ohne_antwort_fertig(konto, versuche, reihenfolge):  # noqa: F811
    con = konto.con
    _alles(konto, reihenfolge)
    s = _stand(con)
    assert s["offen"] == [("unbekanntes_papier", "")]                         # nur das Bezugsrecht braucht eine Antwort
    assert set(s["bestand"].items()) == FERTIG
    assert [n for _, n in s["depots"]] == [["999999999905"]] and list(s["konten"].values()) == ["eigen"]
    assert [b[:3] for b in s["buchungen"]] == [("dividende", "2026-07-15", TEIL), ("gebuehr", "2026-03-28", ""), ("kauf", "2026-01-12", TEIL), ("kauf", "2026-01-13", FEST),
                                               ("kauf", "2026-01-14", TURBO), ("knockout", "2026-02-19", TURBO), ("split", SPLIT, TEIL), ("steuer", "2026-07-13", FEST),
                                               ("verkauf", "2026-08-10", TEIL)]
    assert {r[0] for r in con.execute("SELECT status FROM abgleich")} == {"ok"}
    assert max(max(z.values(), default=0) for z in versuche) <= 4
    # an jeder Frage steht gleich, was von selbst geschah und wie es zurückgeht; dieselben Zahlen nennt der Status
    assert konto.get("/api/status").json()["pruefliste"]["von_selbst"] == ALLES
    getan = [p["selbst"] for p in konto.get("/api/pruefliste?status=alle").json()["pruefpunkte"] if p["selbst"]]
    assert {a: sum(g["art"] == a for g in getan) for a in ALLES} == ALLES and {g["rueckweg"] for g in getan if g["art"] != "papier"} == {"wieder_oeffnen"}
    selbst = {r[0]: set(json.loads(r[1])) for r in con.execute("SELECT unterart, json_extract(daten, '$.selbst') FROM pruefpunkt WHERE json_extract(daten, '$.selbst') IS NOT NULL")}
    assert selbst == {None: {"papier"}, "konto": {"buchung", "ersetzt"}, "neues_depot": {"depot"}, "neues_konto": {"depot"}, "split": {"buchung", "davor", "danach", "dokument"}}
    assert {p["isin"] for p in konto.get("/api/papiere").json()["papiere"] if p["ungeprueft"]} == {TEIL, FEST, TURBO}
    _wechsel_mitschreiben(con)
    vorher = con.execute("SELECT count(*), max(id) FROM korrektur").fetchone()[:]
    _minuten(konto, 3)
    assert _stand(con) == s and not con.execute("SELECT 1 FROM test_wechsel").fetchone()
    assert con.execute("SELECT count(*), max(id) FROM korrektur").fetchone()[:] == vorher


def test_nach_der_frist_wartet_die_zeile_auf_den_beleg_der_da_ist(konto):
    """Die Kontozeile zum Bezugsrecht fragt nicht nach dem Beleg, der schon da ist; sie nennt die Frage, die ihn aufhält."""
    _alles(konto)
    konto.con.execute("UPDATE dokument SET eingang = strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-20 days')")
    konto.con.execute("DELETE FROM einstellung WHERE schluessel = ?", (abrechnung_fehlt.STAND,))
    konto.con.commit()
    db.schreibe(konto.con, lambda c: None)
    offen = {(p["art"], p["unterart"]): p for p in konto.get("/api/pruefliste").json()["pruefpunkte"]}
    assert set(offen) == {("beleg_fehlt", "beleg_wartet"), ("unbekanntes_papier", None)}
    w = offen["beleg_fehlt", "beleg_wartet"]["wartet_beleg"]
    assert w["frage_id"] == offen["unbekanntes_papier", None]["id"] and w["antwort_noetig"] is True


def test_reihenfolge_des_hochladens_aendert_das_ergebnis_nicht(tmp_path, konto):
    _alles(konto)
    a = _stand(konto.con)
    for name, teile in (("a", [_auszuege(), _abrechnungen()]), ("b", [_abrechnungen(), _auszuege()])):
        con = db.oeffnen(tmp_path / f"{name}.sqlite")
        for belege in teile:
            annahme.einreichen(con, [(n, m.datei(e)) for n, e in belege], tmp_path / name, lesen=m.lesen)
            annahme.wartende(con)
        import datetime as dt
        for _ in range(2):
            quellen.lauf(con, _netz, schlafen=lambda s: None, heute=dt.date(2026, 12, 16))
            annahme.wartende(con)
        assert _stand(con) == a
        con.close()


def test_zurueck_in_umgekehrter_reihenfolge(konto):
    con = konto.con
    _alles(konto)
    _hochladen(konto, [("nachkauf.pdf", _abr(FEST, "3000009", "2026-09-07", "2", "50.00"))])
    _minuten(konto)
    # Split: Der Verkauf danach steht im Weg; ohne ihn ist die Buchung weg, die Frage da, und kein Durchgang bucht ihn neu
    split = _frage(con, "split")
    # Kontozeilen zuerst, jede einzeln: nur ihre Buchung geht, ihre Frage steht wieder da, und kein Durchgang bucht sie neu
    for art in ("dividende", "knockout", "steuer"):
        vorher, bid = _stand(con)["buchungen"], con.execute("SELECT id FROM buchung WHERE art = ? AND aktiv = 1", (art,)).fetchone()[0]
        frage = con.execute("SELECT id FROM pruefpunkt WHERE json_extract(daten, '$.selbst.buchung') = ?", (bid,)).fetchone()[0]
        _zurueck(konto, frage)
        assert _stand(con)["buchungen"] == [b for b in vorher if b[0] != art]
        assert con.execute("SELECT status FROM pruefpunkt WHERE id = ?", (frage,)).fetchone()[0] == "offen"
    r = konto.post("/api/pruefliste/wieder_oeffnen", json={"ids": [split]})
    assert r.status_code == 409 and _stand(con)["bestand"][TEIL] == 25_000_000        # alles oder nichts
    verkauf = con.execute("SELECT id FROM buchung WHERE art = 'verkauf' AND aktiv = 1").fetchone()[0]
    f = r.json()["fehler"]                                                    # der Fehler sagt, was zuerst zu tun ist
    assert f["grund"] == "ueberverkauf" and f["zuerst"] == [{"buchung_id": verkauf, "art": "verkauf", "datum": "2026-08-10"}] and "10.08.2026" in f["text"]
    db.schreibe(con, lambda c: buchen.ausser_kraft(c, verkauf))
    _zurueck(konto, split)
    assert ("kapitalmassnahme", "split") in _offen(con) and not [b for b in _stand(con)["buchungen"] if b[0] == "split"]
    # Papier zusammenführen und trennen: Buchungen und die offene Splitfrage gehen mit und kommen zurück
    vorher = _stand(con)
    assert konto.post(f"/api/papiere/{TEIL}/zusammenfuehren", json={"mit": FEST}).status_code == 200
    _minuten(konto, 2)
    assert {b[2] for b in _stand(con)["buchungen"]} == {"", FEST, TURBO} and ("kapitalmassnahme", "split") in _offen(con)
    assert konto.post(f"/api/papiere/{TEIL}/trennen").status_code == 200
    _minuten(konto, 2)
    assert _stand(con) == vorher
    # Konto, dann Depot: nichts bleibt gebucht, beide Fragen stehen da, und so bleibt es
    _zurueck(konto, _frage(con, "neues_konto"))
    assert ("bestandsabweichung", "") not in _offen(con) and not _stand(con)["konten"]
    _zurueck(konto, _frage(con, "neues_depot"))
    s = _stand(con)
    assert s["buchungen"] == [] and s["bestand"] == {} and not any(n for _, n in s["depots"])
    arten = {u for _, u in s["offen"]}
    assert {"neues_depot", "neues_konto"} <= arten
    _minuten(konto, 3)
    assert _stand(con) == s
    # wieder zugeordnet: alles genau einmal, der Split bleibt eine Frage, denn ihn hat der Nutzer verworfen
    p = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND unterart = 'neues_depot'").fetchone()[0]
    assert konto.post(f"/api/pruefliste/{p}", json={"antwort": "depot_neu", "werte": {"name": "Meins"}}).status_code == 200
    _minuten(konto, 4)
    b = [x[:3] for x in _stand(con)["buchungen"]]
    assert len(b) == len(set(b)) and ("kauf", "2026-01-12", TEIL) in b and not [x for x in b if x[0] == "split"]
    assert ("kapitalmassnahme", "split") in _offen(con)


def test_depot_zurueck_nimmt_den_split_mit_und_die_zuordnung_bringt_ihn_wieder(konto):
    con = konto.con
    _alles(konto)
    fertig = _stand(con)
    _zurueck(konto, _frage(con, "neues_depot"), _frage(con, "neues_konto"))            # beide in einem Aufruf
    s = _stand(con)
    assert s["buchungen"] == [] and s["bestand"] == {} and {"neues_depot", "neues_konto"} <= {u for _, u in s["offen"]}
    assert splits.von_selbst(con) == {}
    p = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND unterart = 'neues_depot'").fetchone()[0]
    assert konto.post(f"/api/pruefliste/{p}", json={"antwort": "depot_neu", "werte": {"name": "Eigenes Depot"}}).status_code == 200
    _minuten(konto, 4)
    neu = _stand(con)
    assert {k: neu[k] for k in ("buchungen", "bestand", "offen", "papiere")} == {k: fertig[k] for k in ("buchungen", "bestand", "offen", "papiere")}


def test_export_loest_nichts_noch_einmal_aus(konto, tmp_path):
    con = konto.con
    _alles(konto)
    ziel = db.oeffnen(tmp_path / "ziel.sqlite")
    datei_gesamt.einspielen(ziel, b"".join(export_gesamt.strom(con)))
    fragen = lambda x: [tuple(r) for r in x.execute("SELECT id, status, loesung, json_extract(daten, '$.selbst') FROM pruefpunkt ORDER BY id")]  # noqa: E731
    annahme.wartende(ziel)
    db.schreibe(ziel, lambda c: None)
    assert _stand(ziel) == _stand(con) and fragen(ziel) == fragen(con)
    assert von_selbst.stand(ziel) == von_selbst.stand(con) == ALLES
    assert papier_selbst.ungeprueft(ziel) == papier_selbst.ungeprueft(con) != set() and len(splits.von_selbst(ziel)) == 1
    ziel.close()


def test_export_behaelt_was_zurueckgenommen_ist(konto, tmp_path):
    """Kontozeilen, Konto und Depot zurückgenommen: Auch im eingespielten Konto tut Lotwise das nicht wieder von selbst."""
    con = konto.con
    _alles(konto)
    for art in ("dividende", "knockout", "steuer"):
        _zurueck(konto, con.execute("""SELECT p.id FROM pruefpunkt p JOIN buchung b ON b.id = json_extract(p.daten, '$.selbst.buchung')
                                       WHERE b.art = ? AND b.aktiv = 1""", (art,)).fetchone()[0])
    for stufe in ("zeilen", "nummern"):
        if stufe == "nummern":
            _zurueck(konto, _frage(con, "neues_depot"), _frage(con, "neues_konto"))
        ziel = db.oeffnen(tmp_path / f"{stufe}.sqlite")
        datei_gesamt.einspielen(ziel, b"".join(export_gesamt.strom(con)))
        annahme.wartende(ziel)
        db.schreibe(ziel, lambda c: None)
        annahme.wartende(ziel)
        assert _stand(ziel) == _stand(con) and von_selbst.stand(ziel) == von_selbst.stand(con) == konto.get("/api/status").json()["pruefliste"]["von_selbst"]
        assert "kontozeile" not in von_selbst.stand(ziel) and (stufe == "zeilen" or not {"depot", "konto"} & set(von_selbst.stand(ziel)))
        ziel.close()


def test_ki_programm_nimmt_jede_art_mit_dem_genannten_aufruf_zurueck(konto, tmp_path, monkeypatch):
    """An jeder Frage steht der Aufruf, und danach ist sie wieder offen. Eine Zuordnung, die nicht durch das Hochladen mit diesem Schlüssel entstand,
    hebt er nur mit dem Recht für Schritte ohne Rückweg auf; ohne das Recht steht dort, dass nur der Mensch es kann."""
    _alles(konto)
    inhalt = b"".join(export_gesamt.strom(konto.con))

    def fuellen(datei):
        con = db.oeffnen(datei)
        datei_gesamt.einspielen(con, inhalt)
        con.close()
    (tmp_path / "ki").mkdir()
    app = h.bauen(tmp_path / "ki", monkeypatch, muster=(fuellen, False))
    app.state.lesen, app.state.netz = m.lesen, lambda *a, **k: None
    with TestClient(app, base_url=h.BASIS) as client:
        ki, alles = (h.Ki(client, h.schluessel(app, "schreiben", name=name, ohne_rueckweg=darf)) for name, darf in (("Ohne", False), ("Alles", True)))
        con = db.oeffnen(app.state.konten.nutzer_ordner(1) / "depot.sqlite")
        assert ki("zustand")["pruefliste"]["von_selbst"] == ALLES
        getan = {(s["art"], s.get("papier") or f["id"]): (f["id"], s["rueckweg"]) for f in ki("pruefliste", bereich="von_selbst")["fragen"] for s in [f["selbst"]]}
        assert len(getan) == sum(ALLES.values())
        verkauf = con.execute("SELECT id FROM buchung WHERE art = 'verkauf' AND aktiv = 1").fetchone()[0]
        fehlt = {"grund": "stimmt nicht", "mit": FEST}
        buchen.korrigieren(con, con.execute("SELECT id FROM buchung WHERE art = 'split'").fetchone()[0], {"notiz": "geprüft"})
        for art in ("kontozeile", "split", "papier", "konto", "depot"):
            for (_, was), (frage, weg) in [x for x in getan.items() if x[0][0] == art and (art != "papier" or x[0][1] == TEIL)]:
                werte = {**weg["eingaben"], **{k: fehlt[k] for k in weg["fehlt"]}, **({"bestaetigt": True} if weg["werkzeug"] == "buchung_ausser_kraft" else {})}
                if art == "split":                        # der Verkauf danach braucht die Stücke: Die Ablehnung nennt ihn, nichts geschieht
                    f = ki.fehler(weg["werkzeug"], **werte)
                    assert f["zuerst"] == [{"buchung_id": verkauf, "art": "verkauf", "datum": "2026-08-10"}] and "10.08.2026" in f["text"] and con.execute("SELECT status FROM pruefpunkt WHERE id = ?", (frage,)).fetchone()[0] == "erledigt"
                    ki("buchung_ausser_kraft", buchung_id=verkauf, grund="zuerst", bestaetigt=True)
                if art in ("konto", "depot"):
                    assert weg["werkzeug"] is None and "ein Schlüssel mit dem Recht" in weg["hinweis"]
                    weg, vorher = alles("frage", frage_id=frage)["frage"]["selbst"]["rueckweg"], _stand(con)
                    werte = weg["eingaben"]
                    assert ki.fehler(weg["werkzeug"], **werte)["grund"] == "nur_oberflaeche" and _stand(con) == vorher
                    alles(weg["werkzeug"], **werte)
                else:
                    vorher = _stand(con), von_selbst.stand(con)
                    r = ki(weg["werkzeug"], **werte)
                    assert r["endgueltig"] is False, art
                    if art in ("kontozeile", "split"):    # auch die Rücknahme der Rücknahme geht, und dann steht alles wie zuvor, samt dem, was der Mensch daran geändert hat
                        (z,) = r["zuruecknehmen"]
                        assert ki(z["werkzeug"], **z["eingaben"], grund="doch richtig")["endgueltig"] is False and (_stand(con), von_selbst.stand(con)) == vorher
                        assert art == "kontozeile" or con.execute("SELECT notiz FROM buchung WHERE art = 'split' AND aktiv = 1").fetchone()[0] == "geprüft"
                        ki(weg["werkzeug"], **werte)
                if art == "papier":
                    ki("papier_trennen", papier=was)
                elif art in ("kontozeile", "split"):
                    assert con.execute("SELECT status FROM pruefpunkt WHERE id = ?", (frage,)).fetchone()[0] == "offen"
                else:
                    assert ("unbekanntes_layout", "neues_" + art) in _offen(con)
        assert set(ki("zustand")["pruefliste"]["von_selbst"]) == {"papier"}
        con.close()


def _frueher(mp):
    """Wie eine Fassung, die von selbst nichts davon tut."""
    mp.setattr(selbst_zuordnen, "zuordnen", lambda con: False)
    mp.setattr(papier_selbst, "anlegen", lambda *a, **k: None)
    mp.setattr(papier_selbst, "offene_loesen", lambda *a: False)
    mp.setattr(db, "NACHBEWERTUNG", [h for h in db.NACHBEWERTUNG if h is not splits.selbst_buchen])
    mp.setattr(splits, "selbst_buchen", lambda c: None)
    mp.setattr(selbst, "ARTEN", {"keine": "keine"})


def _ablauf(con):
    """Schreibt mit, in welcher Reihenfolge etwas entsteht."""
    con.execute("CREATE TABLE test_ablauf(nr INTEGER PRIMARY KEY, was TEXT)")
    for name, wann, was in (("depot", "INSERT ON depot", "'depot'"), ("papier", "INSERT ON papier", "'papier ' || new.isin"),
                            ("konto", "UPDATE ON pruefpunkt WHEN new.unterart = 'neues_konto' AND new.status = 'erledigt' AND old.status = 'offen'", "'konto'"),
                            ("buchung", "INSERT ON buchung", """CASE WHEN new.art = 'kauf' THEN 'beleg ' || (SELECT isin FROM papier WHERE id = new.papier_id)
                                WHEN new.art IN ('dividende', 'knockout', 'steuer') THEN 'kontozeile' ELSE new.art END""")):
        con.execute(f"CREATE TRIGGER test_{name} AFTER {wann} BEGIN INSERT INTO test_ablauf(was) VALUES ({was}); END")
    con.commit()
    return lambda: [r[0] for r in con.execute("SELECT was FROM test_ablauf ORDER BY nr")]


def test_reihenfolge_im_nachlauf(konto, monkeypatch):
    """Alles wartet auf das Depot; ein einziger Nachlauf legt es an, dann Konto und Papiere, bucht dann die Belege und zuletzt die Kontozeilen."""
    con = konto.con
    with monkeypatch.context() as mp:
        _frueher(mp)
        _hochladen(konto, _abrechnungen() + _auszuege())
        _minuten(konto, 3)
    assert _stand(con)["buchungen"] == []
    ablauf = _ablauf(con)
    annahme.wartende(con, abschnitt="auto")
    wo, alle = {w: ablauf().index(w) for w in ablauf()}, ablauf()
    assert wo["depot"] < wo["konto"] < min(wo["papier " + i] for i in (TEIL, FEST, TURBO))
    assert all(wo["papier " + i] < wo["beleg " + i] for i in (TEIL, FEST, TURBO))
    assert alle[-3:] == ["kontozeile"] * 3 and alle.count("kontozeile") == 3, alle          # erst, wenn alles andere entschieden ist


ZWEITES = "9999999 06"


def test_vorhandener_bestand_holt_offene_fragen_nach(konto, monkeypatch):
    """Ein Bestand mit offenen und beantworteten Fragen: Konto, Papier, Split und Kontozeile gehen beim nächsten Kurslauf auf, Beantwortetes und Gebuchtes bleibt.
    Ein weiteres Depot legt Lotwise nicht an, wenn es schon eines gibt: Diese Frage bleibt."""
    con = konto.con

    def antworte(was, antwort, **werte):
        p = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND schluessel LIKE ? ORDER BY id", (was,)).fetchone()[0]
        assert konto.post(f"/api/pruefliste/{p}", json={"antwort": antwort, "werte": werte}).status_code == 200
        _minuten(konto)
    with monkeypatch.context() as mp:
        _frueher(mp)
        nachkauf = m.abrechnung(isin=TEIL, name=NAMEN[TEIL][0], wkn=NAMEN[TEIL][1], beleg="3000011", datum="2026-09-08", stueck="1", kurs="26.00", depot="05", konto=ZWEITES)
        zweites = m.kontoauszug([_zeile("steuer", "2026-09-24", "-7.37", TEIL)], konto=ZWEITES, von="2026-09-01", bis="2026-09-30", nummer="9")
        _hochladen(konto, _abrechnungen() + _auszuege() + [("nachkauf.pdf", nachkauf), ("zweites.pdf", zweites),
                                                                    ("fremd.pdf", m.abrechnung(isin=TEIL, name=NAMEN[TEIL][0], wkn=NAMEN[TEIL][1], beleg="3000012", datum="2026-09-09", stueck="4", kurs="26.50", depot="77", konto="9999999 77"))])
        _minuten(konto)
        antworte("neues_depot:%05", "depot_neu", name="Meins")
        antworte("neues_konto:%05", "depot_zu", depot=con.execute("SELECT id FROM depot").fetchone()[0])
        antworte(f"unbekanntes_papier:{TEIL}", "anlegen", papier={"name": "Teilwerk", "kursquelle": "yahoo", "symbol": "TEIL.DE"})
        konto.uhr.t += 86400
        _minuten(konto, 4)
    offen = {(r["art"], r["unterart"]) for r in con.execute("SELECT art, unterart FROM pruefpunkt WHERE status = 'offen'")}
    assert {("unbekanntes_layout", "neues_depot"), ("unbekanntes_layout", "neues_konto"), ("unbekanntes_papier", None), ("kapitalmassnahme", "split"), ("kapitalmassnahme", "konto")} <= offen, offen
    antworten_ = lambda: [tuple(r) for r in con.execute("SELECT id, status, loesung, daten FROM pruefpunkt WHERE loesung <> 'von selbst' AND id <= ? ORDER BY id", (bis,))]  # noqa: E731
    bis = con.execute("SELECT max(id) FROM pruefpunkt").fetchone()[0]
    beantwortet, gebucht = antworten_(), [tuple(r) for r in con.execute("SELECT * FROM buchung ORDER BY id")]
    assert beantwortet and gebucht and von_selbst.stand(con) == {}
    ablauf = _ablauf(con)
    konto.uhr.t += 86400
    _minuten(konto, 4)
    assert von_selbst.stand(con) == {"konto": 1, "papier": 2, "split": 1, "kontozeile": 4} == konto.get("/api/status").json()["pruefliste"]["von_selbst"]
    assert _offen(con) == [("unbekanntes_layout", "neues_depot"), ("unbekanntes_papier", "")] and dict(_stand(con)["bestand"]) == {TEIL: 26_000_000, FEST: 7_000_000}
    alle = ablauf()
    assert "depot" not in alle and alle.index("split") < alle.index("kontozeile"), alle
    assert [x for x in antworten_() if x[2] != "selbst_gebucht"] == beantwortet
    assert [tuple(r) for r in con.execute("SELECT * FROM buchung ORDER BY id")][:len(gebucht)] == gebucht


# ---------- Zusammengeführte Papiere und ihre Splits ----------
def _zwei(con, beide=False):
    """Zwei Papiere mit Kauf und Auszügen, an einem (oder beiden) ein bestätigter Split."""
    for pid, isin in ((1, "ZZ00SELB0001"), (2, "ZZ00SELB0002")):
        papier_anlegen(con, isin, pid=pid, kursquelle="yahoo", symbol=f"S{pid}.DE", art="Aktie", name=f"Selbst {pid} AG")
        con.execute("INSERT OR IGNORE INTO papier_kennung(kennung, typ, papier_id) VALUES (?, 'isin', ?)", (isin, pid))
        roh_kauf(con, 10, pid=pid, nr=700 + pid)
    for pid, isin in ((1, "ZZ00SELB0001"), (2, "ZZ00SELB0002"))[:2 if beide else 1]:
        auszug(con, 901, "2026-03-31", 10, pid, isin)
        auszug(con, 902, "2026-06-30", 40, pid, isin)
        meldung(con, pid=pid)
    lauf(con)


@pytest.fixture
def db_con(tmp_path):
    con = m.leer(tmp_path / "z.sqlite", papiere=())
    yield con
    con.close()


def test_von_selbst_gebuchter_split_geht_beim_zusammenfuehren_mit(db_con):
    con = db_con
    _zwei(con)
    vorher = splits.von_selbst(con)
    papier_selbst.zusammenfuehren(con, "ZZ00SELB0001", "ZZ00SELB0002")
    assert splits.von_selbst(con) == vorher and len(vorher) == 1
    papier_selbst.trennen(con, "ZZ00SELB0001")
    assert splits.von_selbst(con) == vorher
    papier_selbst.zusammenfuehren(con, "ZZ00SELB0001", "ZZ00SELB0002")
    antworten.wieder_oeffnen(con, [next(iter(vorher.values()))["frage_id"]])                 # auch zusammengeführt mit einem Klick zurück
    lauf(con)
    assert splits.von_selbst(con) == {} and ("kapitalmassnahme", "split") in _offen(con)
    papier_selbst.trennen(con, "ZZ00SELB0001")
    lauf(con)
    assert splits.von_selbst(con) == {} and ("kapitalmassnahme", "split") in _offen(con)
    assert con.execute("SELECT papier_id FROM pruefpunkt WHERE unterart = 'split' AND status = 'offen'").fetchone()[0] == 1


def test_derselbe_split_an_beiden_papieren_zaehlt_nie_doppelt(db_con):
    con = db_con
    _zwei(con, beide=True)
    assert len(splits.von_selbst(con)) == 2
    with pytest.raises(buchen.Konflikt) as e:
        papier_selbst.zusammenfuehren(con, "ZZ00SELB0001", "ZZ00SELB0002")
    assert e.value.grund == "split_doppelt" and eigen(con)
    antworten.wieder_oeffnen(con, [next(s["frage_id"] for b, s in splits.von_selbst(con).items()
                                        if con.execute("SELECT papier_id FROM buchung WHERE id = ?", (b,)).fetchone()[0] == 1)])
    papier_selbst.zusammenfuehren(con, "ZZ00SELB0001", "ZZ00SELB0002")
    lauf(con)
    assert ("kapitalmassnahme", "split") not in _offen(con) and len(splits.von_selbst(con)) == 1       # gebucht ist er ja schon
    papier_selbst.trennen(con, "ZZ00SELB0001")
    lauf(con)
    assert ("kapitalmassnahme", "split") in _offen(con) and len(splits.von_selbst(con)) == 1
