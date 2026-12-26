"""Kurse tagsüber (api_formate.md, Abschnitt Meldungen): Quelle, Bestätigung ihrer Bedingungen durch einen Verwalter, Zustand je
Kursregel und letzter Kurs des angemeldeten Kontos. Keine Route fragt die Quelle ab; das tut nur der Zeitplan.
Eingeschaltet wird je Konto mit PUT /api/meldungen/einstellungen (kurse_tag)."""
import datetime as dt

from fastapi import APIRouter, Body, Depends, Request

from lotwise.kern.buchen import Fehler, NichtGefunden, Ungueltig
from lotwise.kurse.tag import handelszeiten, zustimmung
from lotwise.meldungen import db as mdb
from lotwise.web.app import nutzer, oeffne

router = APIRouter()


class Verboten(Fehler):
    code, status = "verboten", 403


class NichtBestaetigt(Fehler):
    code, status = "nicht_bestaetigt", 409


def tageskurse(app):
    """Der Baustein aus dem Zeitplan; None: vom Betreiber verboten, Meldungen aus oder keine Kontenverwaltung."""
    return getattr(app.state, "kurse_tag", None) if getattr(app.state, "konten", None) is not None else None


def einschalten_pruefen(app):
    t = tageskurse(app)
    if t is None or t.zugestimmt() is None:
        raise NichtBestaetigt("Zuerst muss ein Verwalter die Bedingungen der Kursquelle bestätigen.")


def _an(n) -> bool:
    if not (n.ordner / mdb.DATEI).is_file():
        return False
    con = mdb.oeffnen(n)
    try:
        return mdb.einstellungen(con)["kurse_tag"]
    finally:
        con.close()


def status(app, n) -> dict | None:
    """Für GET /api/status: ob eingeschaltet, warum heute nichts mehr kommt, ob dieses Konto bestätigen darf."""
    t = tageskurse(app)
    if t is None:
        return None
    an = _an(n)
    return {"an": an, "grund": t.stand()["grund"] if an else None, "bestaetigen": t.m.ist_verwalter(n)}


def _kurse(app, n) -> dict:
    """{ISIN: letzter Kurs}, nur bis zum Kurslauf am Abend seines Handelstags; fiel der aus, bis der Schlusskurs da ist."""
    t = tageskurse(app)
    heute, mcon, dcon = t.m.jetzt().astimezone(handelszeiten.ZONE).date().isoformat(), mdb.oeffnen(n), oeffne(app, n)
    try:
        aus = {}
        for r in mcon.execute("SELECT * FROM kurs_tag"):
            tag = dt.datetime.fromisoformat(r["zeit"]).astimezone(handelszeiten.ZONE).date().isoformat()
            if not t.abgeschlossen(tag) and (tag == heute or not dcon.execute("SELECT 1 FROM kurs k JOIN papier p ON p.id = k.papier_id WHERE p.isin = ? AND k.datum >= ? "
                                "AND k.quelle != 'beleg' AND k.status IN ('ok','korrigiert','vorlaeufig') LIMIT 1", (r["isin"], tag)).fetchone()):
                aus[r["isin"]] = {x: r[x] for x in ("preis", "waehrung", "zeit", "platz")}
        return aus
    finally:
        dcon.close()
        mcon.close()


def _json(app, n) -> dict:
    t = tageskurse(app)
    if t is None:
        return {"erlaubt": False}
    q, z, verwalter, an = t.quelle, t.zugestimmt(), t.m.ist_verwalter(n), _an(n)
    return {"erlaubt": True, "verwalter": verwalter, "an": an, "stand": t.stand(),
            "quelle": {"name": q.NAME, "link": q.BEDINGUNGEN.link, "fassung": q.BEDINGUNGEN.fassung, "satz": q.BEDINGUNGEN.satz,
                       "verzoegerung_min": q.VERZOEGERUNG_MIN, "takt_min": round(t.takt / 60), "plaetze": list(q.PLAETZE), "hosts": list(q.HOSTS)},
            "zustimmung": z and {"zeit": mdb.jetzt_utc(z["zeit"]), **({"konto": z["konto"]} if verwalter else {})},
            "regeln": t.regel_stand(n) if an and z else {}, "kurse": _kurse(app, n) if an and z else {}}


@router.get("/api/kurse-tag")
def lesen(request: Request, n=Depends(nutzer)):
    return _json(request.app, n)


@router.put("/api/kurse-tag/zustimmung")
def bestaetigen(request: Request, daten: dict = Body(...), n=Depends(nutzer)):
    """fassung: die Fassung, die der Verwalter gesehen hat; null nimmt die Bestätigung zurück."""
    t = tageskurse(request.app)
    if t is None:
        raise NichtGefunden("Kurse tagsüber sind abgeschaltet.")
    if not t.m.ist_verwalter(n):
        raise Verboten("Nur für Verwalter.")
    if set(daten) != {"fassung"} or daten["fassung"] not in (None, t.quelle.BEDINGUNGEN.fassung):
        raise Ungueltig("Die Bedingungen haben eine andere Fassung. Lade die Seite neu.", felder={"fassung": "ungueltig"})
    if daten["fassung"] is None:
        zustimmung.zuruecknehmen(request.app.state.konten, t.quelle)
    else:
        zustimmung.setzen(request.app.state.konten, t.quelle, int(n.id) if str(n.id).isdigit() else None, t.m.uhr())
    return _json(request.app, n)
