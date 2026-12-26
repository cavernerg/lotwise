"""Grundsatz als Zufallstest: Nach jedem Schritt ist jeder gelesene Vorgang jedes Dokuments gebucht, zugeordnet,
ausdrücklich ignoriert oder als offene Frage bzw. befristet wartend sichtbar (offen.offene_vorgaenge ist leer), kein Beleg
steht in Prüfung ohne offene Frage, kein Vorgang ist doppelt wirksam, und Unsinn als Antwort ist immer 4xx ohne Wirkung."""
import datetime as dt
import random

import pytest

from lotwise import db
from lotwise.einlesen import annahme, antworten, depots, konto, offen
from lotwise.kern import buchen, verknuepfen
from lotwise.kern.buchen import Fehler
from tests import test_einlesen_muster as m

PAP = [m.ISIN["nord"], m.ISIN["welt"]]
NEU = "ZZ00GRND0011"


def _belege(rnd):
    tag = lambda n: (dt.date(2026, 2, 1) + dt.timedelta(n)).isoformat()
    aus, konto_ = [], []
    for k in range(rnd.randint(3, 8)):
        t, isin = rnd.randrange(60), rnd.choice(PAP + [NEU] * (rnd.random() < .3))
        typ = rnd.choice(("kauf", "kauf", "div", "storno", "teil", "zus"))
        dep = rnd.choice(("01", "01", "00", "07"))
        if typ == "kauf":
            e = m.abrechnung(isin=isin, datum=tag(t), stueck=str(rnd.choice((10, 20, 40))), beleg=str(100 + k), depot=dep,
                             konto="9999999 03")
            aus.append(e)
            konto_.append(m.umsatz(tag(t), "-" + e["vorgaenge"][0]["endbetrag"], "kauf", belegnummer=str(100 + k)))
        elif typ in ("div", "storno"):
            e = m.ertrag(isin=isin, zahltag=tag(t), brutto=f"{rnd.randrange(20, 90)}.00", steuern="5.00", depot=dep,
                         belegdatum=tag(t))
            aus.append(e)
            if typ == "storno":
                aus.append(m.ertrag(isin=isin, zahltag=tag(t), brutto=e["vorgaenge"][0]["brutto"], steuern="5.00", depot=dep,
                                    storno=True, belegdatum=tag(t + 9)))
        elif typ == "zus":     # Zusammenfassung mit Einzelabrechnungen
            n = [(str(300 + k * 2), "10", "255.00"), (str(301 + k * 2), "20", "510.00")]
            aus.append(m.abrechnung(isin=isin, datum=tag(t), stueck="30", kurs="25.50", gebuehren=("3.00",), zusammenfassung=True,
                                    ordernummer=str(900 + k), teile=n, depot=dep))
            aus += [m.abrechnung(isin=isin, datum=tag(t), stueck=st, kurs="25.50", gebuehren=(g,), beleg=nr, depot=dep)
                    for (nr, st, _), g in zip(n, ("1.00", "2.00")) if rnd.random() < .6]
        else:
            aus += [m.abrechnung(isin=isin, datum=tag(t), stueck=s, beleg=str(200 + k * 2 + j), depot=dep, zeit=f"10:0{j}:00")
                    for j, s in enumerate(("5", "12"))]
    konto_ += [m.umsatz(tag(rnd.randrange(60)), rnd.choice(("-12.34", "7.00")), "depotentgelt") for _ in range(rnd.randint(0, 2))]
    if rnd.random() < .5:
        konto_.append(m.umsatz(tag(30), "50.00", "kapitaltransaktion", isin=PAP[0], depot=rnd.choice(("01", "07")),
                               vorschlag={"art": "kapitalrueckzahlung", "betrag": "50.00"}))
    if konto_:
        konto_.sort(key=lambda u: u["buchungstag"])
        aus.append(m.kontoauszug(konto_, von=konto_[0]["buchungstag"], bis=konto_[-1]["buchungstag"]))
    if rnd.random() < .3:
        aus.append(m.bestandsbericht([m.position(PAP[0], "10"), m.position(PAP[1], "5", depot="07")], stichtag="2026-04-30"))
    return aus


UNSINN = [None, {}, {"buchung_ids": [99999]}, {"buchung_id": "x"}, {"dokument_id": 99999}, {"depot": "nix"},
          {"papier": {"isin": "x" * 50, "art": "Quatsch"}}, {"buchung": {"art": "kauf"}}, {"feld": "netto", "wert": "x"}]


def _antwort(rnd, con, p):
    if p["unterart"] in ("neues_depot", "neues_konto"):
        return rnd.choice((("depot_zu", {"depot": "eigen"}), ("ignorieren", None)))
    if p["art"] == "unbekanntes_papier":
        return "anlegen", {"papier": {"name": "Neu"}}
    if p["art"] == "kapitalmassnahme":
        return rnd.choice((("wie_vorschlag", None), ("ignorieren", None)))
    if p["art"] == "doppelt_verdacht" and p["unterart"] in ("kandidat", "locker") and rnd.random() < .5:
        import json
        k = (json.loads(p["daten"] or "{}").get("kandidaten") or [{}])[0].get("buchung_id")
        if k:
            return rnd.choice((("gleich", {"buchung_ids": [k]}), ("teil", {"buchung_id": k})))
    if p["art"] == "doppelt_verdacht":
        return rnd.choice((("weiterer", None), ("ignorieren", None))) if p["unterart"] != "fassung" else ("weiterer", None)
    return rnd.choice((("ignorieren", None), ("so_buchen", None), ("spaeter", None)))


def _wirksam_doppelt(con):
    """Ein Dokument (bzw. eine Position) darf höchstens eine wirksame Buchung als Haupt- oder Teilbeleg tragen."""
    return con.execute("""SELECT z.dokument_id, z.position, count(*) FROM beleg_bezug z JOIN buchung b ON b.id = z.buchung_id
                          WHERE z.rolle IN ('haupt','teil') AND b.aktiv = 1 GROUP BY z.dokument_id, ifnull(z.position, 0)
                          HAVING count(*) > 1""").fetchall()


def _pruefen(con):
    assert offen.offene_vorgaenge(con) == []
    assert not con.execute("""SELECT id FROM dokument d WHERE zustand = 'pruefung' AND fassung_von IS NULL
                              AND NOT EXISTS (SELECT 1 FROM pruefpunkt p WHERE p.dokument_id = d.id AND p.status = 'offen')
                              AND NOT EXISTS (SELECT 1 FROM pruefpunkt p WHERE p.status = 'offen'
                                              AND (p.schluessel LIKE 'neues%' OR p.schluessel LIKE 'unbekanntes_papier:%'))""").fetchall()
    assert _wirksam_doppelt(con) == []
    assert not con.execute("SELECT 1 FROM pruefpunkt WHERE unterart = 'luecke'").fetchone()


@pytest.mark.parametrize("seed", range(25))
def test_grundsatz_zufall(tmp_path, seed, monkeypatch):
    rnd = random.Random(seed)
    con, ordner = m.leer(tmp_path / "x.sqlite"), tmp_path / "b"
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    belege = [m.datei(e) for e in _belege(rnd)]
    rest = list(belege)
    rnd.shuffle(rest)
    for schritt in range(40):
        x = rnd.random()
        if rest and x < .4:
            n = rnd.randint(1, 3)
            annahme.einreichen(con, [(f"{schritt}.pdf", d) for d in rest[:n]], ordner, lesen=m.lesen)
            rest = rest[n:]
        elif x < .5:
            annahme.einreichen(con, [("f.pdf", rnd.choice(belege) + b" " * rnd.randint(1, 3))], ordner, lesen=m.lesen)
        elif x < .58:
            isin = rnd.choice(PAP)
            try:
                if rnd.random() < .5:
                    buchen.anlegen(con, {"art": rnd.choice(("kauf", "dividende")), "isin": isin, "datum": "2026-02-15", "stueck": 10,
                                         "netto": 300, "quelle": "hand"})
                else:     # Handeingabe passend zu einem Beleg (Datum, Stück): Kandidat für gleich/teil
                    v = m.lesen(rnd.choice(belege))["extrakt"].get("vorgaenge") or [{}]
                    if v[0].get("art") == "kauf":
                        buchen.anlegen(con, {"art": "kauf", "isin": v[0]["isin"], "datum": v[0]["datum"], "stueck": 30,
                                             "netto": 768, "quelle": "hand"})
            except Fehler:
                pass
        elif x < .85:
            punkte = [dict(r) for r in con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen' ORDER BY id")]
            if punkte:
                p = rnd.choice(punkte)
                if rnd.random() < .3:
                    stand = db.datenstand(con)
                    try:
                        antworten.antworten(con, p["id"], rnd.choice(("gleich", "teil", "fassung", "depot_zu", "anlegen", "werte_buchen")),
                                            rnd.choice(UNSINN))
                    except Fehler as f:
                        assert 400 <= f.status < 500 and db.datenstand(con) == stand
                else:
                    try:
                        antworten.antworten(con, p["id"], *_antwort(rnd, con, p))
                    except Fehler as f:
                        assert 400 <= f.status < 500
        elif x < .87:     # gesammelt ignoriert und wieder geöffnet
            erledigt = [r[0] for r in con.execute("SELECT id FROM pruefpunkt WHERE status <> 'offen' AND unterart IS NOT 'luecke'")]
            if erledigt:
                try:
                    antworten.wieder_oeffnen(con, rnd.sample(erledigt, min(len(erledigt), rnd.randint(1, 3))))
                except Fehler as f:
                    assert f.status == 409
        elif x < .9:
            frei = [r[0] for r in con.execute("SELECT id FROM dokument WHERE id NOT IN (SELECT dokument_id FROM beleg_bezug)")]
            if frei:
                annahme.loeschen(con, rnd.choice(frei), ordner)
        elif x < .95:
            paare = con.execute("""SELECT z.buchung_id, z.dokument_id FROM beleg_bezug z JOIN buchung b ON b.id = z.buchung_id
                                   WHERE b.quelle = 'hand'""").fetchall()
            if paare:
                try:
                    verknuepfen.loesen(con, *rnd.choice(paare))
                except Fehler as f:
                    assert f.status in (404, 409)
        else:
            doks = [r[0] for r in con.execute("SELECT id FROM dokument")]
            if doks:
                annahme.neu_lesen(con, rnd.choice(doks), ordner, lesen=m.lesen)
        _pruefen(con)
    annahme.einreichen(con, [("alle.pdf", d) for d in belege], ordner, lesen=m.lesen)
    monkeypatch.setattr(konto, "heute", lambda: dt.date.today() + dt.timedelta(30))
    db.schreibe(con, lambda c: None)
    _pruefen(con)
