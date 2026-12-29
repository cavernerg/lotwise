"""Meldungen (api_formate.md, Abschnitt Meldungen): Meldewege, Regeln, Vorschau, Verlauf, Einstellungen, erlaubte Server.

Alle Routen schreiben nur in meldungen.sqlite des angemeldeten Kontos, unter deren eigener Sperre, nie über `schreibend`:
Datenstand und ETag von GET /api/depot bleiben. Die Adresse eines Meldewegs (mit Zugangsdaten) kommt nie in eine Antwort,
nur die kurze Anzeige. Mit LOTWISE_MELDUNGEN=aus antwortet jede Route 404. Fehler wie überall (kern.buchen.Fehler)."""
import datetime as dt
import json
import math
import re
import unicodedata
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Query, Request
from fastapi.responses import JSONResponse

from lotwise.kern.buchen import Fehler, NichtGefunden, Ungueltig
from lotwise.meldungen import bote, db as mdb, dienste, geheim, melder, texte
from lotwise.web import routen_kurse_tag
from lotwise.web.app import nutzer
from lotwise.web.eingaben import Nummer

router = APIRouter()
SEITE = 50
MAX_SEITE = 1_000_000
MAX_NR = 2**63 - 1                      # größte Nummer, die SQLite kennt
STUFEN = ("betraege", "prozente", "hinweis")
PAUSEN = {"1d": 1, "1w": 7}
FEHLER_WORTE = {"ZugangAbgelehnt": "zugang_abgelehnt", "NichtErreichbar": "nicht_erreichbar", "ZielNichtErlaubt": "ziel_nicht_erlaubt",
                "Zugangsdaten": "zugangsdaten", "Umgeleitet": "umgeleitet", "Zertifikat": "zertifikat", "Unklar": "unklar",
                "ListeUnlesbar": "liste_unlesbar", "trocken": "trocken", "Abgestellt": "abgestellt"}
VERFALLEN = {"Abgestellt": "abgestellt", "Gestoert": "gestoert", "Zurueckgespielt": "zurueckgespielt"}   # nie versucht
_UHR = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


class ZielFehler(Fehler):
    code, status = "ziel_nicht_erlaubt", 422


class Verboten(Fehler):
    code, status = "verboten", 403


class SchluesselUnlesbar(Fehler):
    code, status = "schluessel_unlesbar", 409


def _schluessel(m):
    try:
        return m.schluessel()
    except geheim.SchluesselFehler as e:
        raise SchluesselUnlesbar(f"{e}.") from None


def _melder(request: Request) -> melder.Melder:
    m = melder.von_app(request.app)
    if m.aus:
        raise NichtGefunden("Meldungen sind abgeschaltet.")
    return m


def _verwalter(m, n):
    if not m.ist_verwalter(n):
        raise Verboten("Nur für Verwalter.")


def _hat_datei(n):
    return (n.ordner / mdb.DATEI).is_file()


def _schreiben(request, n, fn):
    """fn(con) in einer Transaktion der meldungen.sqlite unter deren Sperre."""
    con = mdb.oeffnen(n)
    try:
        with mdb.sperre(request.app, n):
            return mdb.schreibe(con, fn)
    finally:
        con.close()


def _lesen(n, fn, leer):
    """fn(con) lesend; ohne Datei (nichts eingerichtet) `leer`, ohne die Datei anzulegen."""
    if not _hat_datei(n):
        return leer
    con = mdb.oeffnen(n)
    try:
        return fn(con)
    finally:
        con.close()


# --- Formen ---
def _weg_json(m, n, w):
    if not w["aktiv"]:
        zustand = "aus"
    elif melder.weg_adresse(_schluessel(m), n.id, w) is None:
        zustand = "zugang_neu"
    elif w["gestoert_seit"]:
        zustand = "gestoert"
    else:
        zustand = "ok"
    return {"id": w["id"], "name": w["name"], "dienst": w["dienst"], "anzeige": w["anzeige"], "stufe": w["stufe"],
            "aktiv": bool(w["aktiv"]), "zustand": zustand, "gestoert_seit": w["gestoert_seit"], "zuletzt_ok": w["zuletzt_ok"],
            "angelegt": w["angelegt"]}


def _regel_json(con, r):
    return {"id": r["id"], "art": r["art"], "gruppe": r["gruppe"], "ziel": r["ziel"], "ziel_id": r["ziel_id"],
            "parameter": json.loads(r["parameter"]), "name": r["name"], "zustand": r["zustand"], "pause_bis": r["pause_bis"],
            "einmalig": bool(r["einmalig"]), "ausloesungen": r["ausloesungen"], "ausgewertet": r["ausgewertet"], "angelegt": r["angelegt"],
            "wege": [x[0] for x in con.execute("SELECT weg_id FROM regel_weg WHERE regel_id = ? ORDER BY weg_id", (r["id"],))]}


def _ziel(art, fakten):
    """Wohin die Meldung in der App führt (Frage, Dokument, Papier), ohne Text."""
    for schluessel, name in (("pruefpunkt_id", "pruefpunkt"), ("dokument_id", "dokument"), ("buchung_id", "buchung"), ("isin", "papier")):
        if fakten.get(schluessel) is not None:
            return {"art": name, "id": fakten[schluessel]}
    if fakten.get("selbst"):
        return {"art": "von_selbst", "id": None}
    return {"art": "abgleich", "id": fakten.get("stichtag")} if art == "abgleich" else None


def _eintrag_json(con, m, a):
    fakten = json.loads(a["fakten"])
    if a["name"]:
        fakten["regelname"] = a["name"]
    titel, text = texte.text(a["art"], fakten, "betraege", f"{m.basis}/#meldung/{a['id']}")
    wege = [{"id": w["id"], "name": w["name"], "zustand": "verfallen" if w["verfallen"] else w["zustand"] or "wartet",
             "grund": VERFALLEN.get(w["fehlerklasse"]) if w["verfallen"] else None}
            for w in con.execute("""SELECT z.weg_id id, w.name, s.zustand, s.fehlerklasse,
                                    s.zustand = 'fehler' AND s.versuche = 0 verfallen FROM zustellung z JOIN meldeweg w ON w.id = z.weg_id
                                    LEFT JOIN sendung s ON s.id = z.sendung_id WHERE z.ausgang_id = ? ORDER BY z.weg_id""", (a["id"],))]
    return {"id": a["id"], "zeit": a["erstellt"], "art": a["art"], "gruppe": a["gruppe"], "regel_id": a["regel_id"], "regel": a["name"],
            "zustand": a["zustand"], "gelesen": bool(a["gelesen"]), "titel": titel, "text": text.rsplit("\n", 1)[0],
            "verspaetet": bool(fakten.get("verspaetet")), "ziel": _ziel(a["art"], fakten), "wege": wege}


_VERLAUF = """SELECT a.*, g.name FROM ausgang a LEFT JOIN regel g ON g.id = a.regel_id WHERE a.zustand != 'grundstand'"""


def _ungelesen(con):
    return con.execute("SELECT count(*) FROM ausgang WHERE gelesen = 0 AND zustand IN ('wartet','gebuendelt')").fetchone()[0]


# --- Übersicht ---
@router.get("/api/meldungen")
def uebersicht(request: Request, n=Depends(nutzer)):
    m = _melder(request)

    def lesen(con):
        return {"meldewege": [_weg_json(m, n, w) for w in con.execute("SELECT * FROM meldeweg ORDER BY id")],
                "regeln": [_regel_json(con, r) for r in con.execute("SELECT * FROM regel ORDER BY id")],
                "einstellungen": mdb.einstellungen(con), "ungelesen": _ungelesen(con)}
    aus = _lesen(n, lesen, {"meldewege": [], "regeln": [], "einstellungen": dict(mdb.VORGABEN), "ungelesen": 0})
    aus.update(dienste=dienste.liste(), server=m.erlaubte_server(), liste_unlesbar=m.liste_unlesbar(),
               verwalter=m.ist_verwalter(n),
               arten=[{"art": art, "gruppe": a.gruppe, "einmalig": a.einmalig, "ziele": list(a.ziele)} for art, a in melder.AUSLOESER.items()])
    return aus


# --- Meldewege ---
def _stufe(daten, vorgabe="prozente"):
    s = daten.get("stufe", vorgabe)
    if s not in STUFEN:
        raise Ungueltig("Stufe unbekannt.", felder={"stufe": "ungueltig"})
    return s


def _druckbar(name):
    """Ohne Steuerzeichen und ohne halbe Zeichenpaare, die sich nicht speichern lassen."""
    return not any(unicodedata.category(z) in ("Cc", "Cs") for z in name)


def _regelname(name):
    if name is not None and (not isinstance(name, str) or len(name) > 80 or not _druckbar(name)):
        raise Ungueltig("Name zu lang oder mit ungültigen Zeichen.", felder={"name": "ungueltig"})
    return (name or "").strip() or None


def _name(daten, vorgabe=None):
    name = daten.get("name", vorgabe)
    if not isinstance(name, str) or not name.strip() or len(name) > 80 or not _druckbar(name):
        raise Ungueltig("Name fehlt.", felder={"name": "fehlt"})
    return name.strip()


def _adresse(m, n, dienst, felder):
    adresse = dienste.adresse_bauen(dienst, felder)
    try:
        bote.pruefen(adresse, m.erlaubte_server(), None if m.trocken else m.aufloesen, dienst=dienst, verwalter=m.ist_verwalter(n))
    except bote.ZielNichtErlaubt as e:
        if e.grund in bote.LISTE and m.liste_unlesbar():
            raise ZielFehler("Die Liste erlaubter Server ist nicht lesbar.", grund="liste") from None
        # server: der Eintrag, der genau dieses Ziel erlauben würde (Name:Port und Dienst), nie mehr aus der Adresse;
        # ohne_tls: die Adresse ist unverschlüsselt, der Eintrag braucht dazu die Angabe eines Verwalters
        mehr = {"server": dienste.eintrag_text(e.ziel.host, e.ziel.port, dienst), "ohne_tls": e.ziel.offen} if e.ziel else {}
        raise ZielFehler("Dieses Ziel ist nicht erlaubt.", grund=e.grund, **mehr) from None
    return adresse


@router.post("/api/meldungen/wege", status_code=201)
def weg_neu(request: Request, daten: dict = Body(...), n=Depends(nutzer)):
    m = _melder(request)
    dienst = daten.get("dienst")
    if not isinstance(dienst, str) or dienst not in dienste.DIENSTE:
        raise Ungueltig("Dienst unbekannt.", felder={"dienst": "ungueltig"})
    name, stufe = _name(daten), _stufe(daten)
    adresse = _adresse(m, n, dienst, daten.get("felder"))
    s = _schluessel(m)
    wid = _schreiben(request, n, lambda c: melder.weg_anlegen(c, n.id, s, dienst, adresse, name, stufe, m.jetzt_text()))
    return {"meldeweg": _lesen(n, lambda c: _weg_json(m, n, c.execute("SELECT * FROM meldeweg WHERE id = ?", (wid,)).fetchone()), None)}


def _weg(c, wid):
    w = c.execute("SELECT * FROM meldeweg WHERE id = ?", (wid,)).fetchone()
    if w is None:
        raise NichtGefunden("Empfänger nicht gefunden.")
    return w


@router.put("/api/meldungen/wege/{wid}")
def weg_aendern(request: Request, wid: Nummer, daten: dict = Body(...), n=Depends(nutzer)):
    m = _melder(request)
    if not _hat_datei(n):
        raise NichtGefunden("Empfänger nicht gefunden.")
    alt = _lesen(n, lambda c: _weg(c, wid), None)
    name = _name(daten, alt["name"])
    stufe = _stufe(daten, alt["stufe"])
    aktiv = daten.get("aktiv", bool(alt["aktiv"]))
    if not isinstance(aktiv, bool):
        raise Ungueltig("aktiv ist ja oder nein.", felder={"aktiv": "ungueltig"})
    adresse = _adresse(m, n, alt["dienst"], daten["felder"]) if daten.get("felder") is not None else None
    s = _schluessel(m)

    def aendern(c):
        _weg(c, wid)
        c.execute("UPDATE meldeweg SET name = ?, stufe = ?, aktiv = ? WHERE id = ?", (name, stufe, int(aktiv), wid))
        if adresse is not None:            # neu eingegeben: neue Zugangsdaten, Störung und Fehlerfolge beginnen neu
            c.execute("UPDATE meldeweg SET adresse = ?, anzeige = ?, gestoert_seit = NULL, fehler_folge = 0, fehler_seit = NULL, fehler_zuletzt = NULL "
                      "WHERE id = ?", (geheim.verschluesseln(s, adresse, geheim.kennung(n.id, wid)), geheim.anzeige(alt["dienst"], adresse), wid))
        mdb.abgestelltes_verfallen(c)
        return _weg_json(m, n, _weg(c, wid))
    return {"meldeweg": _schreiben(request, n, aendern)}


@router.delete("/api/meldungen/wege/{wid}")
def weg_loeschen(request: Request, wid: Nummer, n=Depends(nutzer)):
    _melder(request)
    if not _hat_datei(n):
        raise NichtGefunden("Empfänger nicht gefunden.")

    def loeschen(c):
        _weg(c, wid)
        c.execute("DELETE FROM meldeweg WHERE id = ?", (wid,))
    _schreiben(request, n, loeschen)
    return {"geloescht": wid}


@router.post("/api/meldungen/wege/{wid}/test")
def weg_test(request: Request, wid: Nummer, n=Depends(nutzer)):
    m = _melder(request)
    if not _hat_datei(n):
        raise NichtGefunden("Empfänger nicht gefunden.")
    if not m.trocken:
        _schluessel(m)                     # kaputt: sagen, was los ist
    erg = m.testmeldung(n, wid)
    return {"ok": erg.ok, "fehler": None if erg.ok else FEHLER_WORTE.get(erg.fehlerklasse, "dienst_fehler")}


# --- Regeln ---
def _wege_liste(daten):
    wege = daten.get("wege") or []
    if not isinstance(wege, list) or not all(isinstance(w, int) and not isinstance(w, bool) and 0 < w <= MAX_NR for w in wege):
        raise Ungueltig("Empfänger als Liste von Nummern.", felder={"wege": "ungueltig"})
    return wege


def _regel(c, rid):
    r = c.execute("SELECT * FROM regel WHERE id = ?", (rid,)).fetchone()
    if r is None:
        raise NichtGefunden("Regel nicht gefunden.")
    return r


def _worauf(daten):
    """Ziel und Parameter einer Regel, wie sie kommen; geprüft werden sie je Art (Melder.regel_pruefen)."""
    return {"ziel": daten.get("ziel", "alle"), "ziel_id": daten.get("ziel_id"), "parameter": daten.get("parameter")}


@router.post("/api/meldungen/regeln", status_code=201)
def regel_neu(request: Request, daten: dict = Body(...), n=Depends(nutzer)):
    m = _melder(request)
    name = _regelname(daten.get("name"))
    einmalig = daten.get("einmalig", False)
    if not isinstance(einmalig, bool):
        raise Ungueltig("einmalig ist ja oder nein.", felder={"einmalig": "ungueltig"})
    rid = m.regel_anlegen(n, daten.get("art"), name=name, **_worauf(daten),
                          einmalig=einmalig, wege=_wege_liste(daten))
    return {"regel": _lesen(n, lambda c: _regel_json(c, _regel(c, rid)), None)}


def _pause_bis(m, pause):
    if not isinstance(pause, str):
        raise Ungueltig("Pause: 1d, 1w, dauerhaft, ein Datum oder null.", felder={"pause": "ungueltig"})
    if pause in PAUSEN:
        return mdb.jetzt_utc(m.uhr() + PAUSEN[pause] * 86400)
    if pause == "dauerhaft":
        return None
    try:
        tag = dt.date.fromisoformat(pause)
        return mdb.jetzt_utc(dt.datetime.combine(tag + dt.timedelta(days=1), dt.time(), tzinfo=m.zone))
    except (ValueError, OverflowError):
        raise Ungueltig("Pause: 1d, 1w, dauerhaft, ein Datum oder null.", felder={"pause": "ungueltig"}) from None


@router.put("/api/meldungen/regeln/{rid}")
def regel_aendern(request: Request, rid: Nummer, daten: dict = Body(...), n=Depends(nutzer)):
    m = _melder(request)
    if not _hat_datei(n):
        raise NichtGefunden("Regel nicht gefunden.")
    wege = _wege_liste(daten) if "wege" in daten else None
    bis = _pause_bis(m, daten["pause"]) if daten.get("pause") is not None else None

    def aendern(c):
        r = _regel(c, rid)
        if "name" in daten:
            c.execute("UPDATE regel SET name = ? WHERE id = ?", (_regelname(daten["name"]), rid))
        if wege is not None:
            for w in wege:
                _weg(c, w)
            c.execute("DELETE FROM regel_weg WHERE regel_id = ?", (rid,))
            c.executemany("INSERT OR IGNORE INTO regel_weg(regel_id, weg_id) VALUES (?, ?)", [(rid, w) for w in wege])
        if "pause" in daten and r["zustand"] != "verwaist":
            if daten["pause"] is None and r["zustand"] == "pausiert":
                c.execute("UPDATE regel SET zustand = coalesce(zustand_vor, 'scharf'), zustand_vor = NULL, pause_bis = NULL WHERE id = ?", (rid,))
            elif daten["pause"] is not None:
                vor = r["zustand_vor"] if r["zustand"] == "pausiert" else r["zustand"]
                c.execute("UPDATE regel SET zustand = 'pausiert', zustand_vor = ?, pause_bis = ? WHERE id = ?", (vor, bis, rid))
        if daten.get("scharf") is True and r["zustand"] == "erledigt":      # einmalige Regel von Hand wieder scharf
            c.execute("UPDATE regel SET zustand = 'scharf', merk = '{}' WHERE id = ?", (rid,))      # es zählt der letzte Kurs, nicht die Zeit davor
        mdb.abgestelltes_verfallen(c)
        return _regel_json(c, _regel(c, rid))
    return {"regel": _schreiben(request, n, aendern)}


@router.delete("/api/meldungen/regeln/{rid}")
def regel_loeschen(request: Request, rid: Nummer, n=Depends(nutzer)):
    _melder(request)
    if not _hat_datei(n):
        raise NichtGefunden("Regel nicht gefunden.")

    def loeschen(c):
        _regel(c, rid)
        mdb.regel_loeschen(c, rid)
        mdb.abgestelltes_verfallen(c)
    _schreiben(request, n, loeschen)
    return {"geloescht": rid}


@router.post("/api/meldungen/regeln/{rid}/wieder")
def regel_wieder(request: Request, rid: Nummer, n=Depends(nutzer)):
    """„Rückgängig“ nach dem Löschen: die zuletzt gelöschte Regel mit allem, was sie sich gemerkt hat."""
    _melder(request)
    if not _hat_datei(n):
        raise NichtGefunden("Regel nicht gefunden.")

    def wieder(c):
        neu = mdb.regel_wieder(c, rid)
        if neu is None:
            raise NichtGefunden("Diese Regel lässt sich nicht mehr zurückholen.")
        return _regel_json(c, _regel(c, neu))
    return {"regel": _schreiben(request, n, wieder)}


# Beispiele für die Vorschau der Gruppe Daten (sie hat keine Werte, die sich vorab rechnen ließen)
_BEISPIEL = {"beleg_gebucht": {"beleg": "kauf"}, "pruefpunkt_neu": {}, "abgleich": {"abweichungen": 0}, "kurse_veraltet": {"anzahl": 1},
             "kurslauf_fehler": {}, "sicherung_fehler": {"datei": "depot"}}


@router.post("/api/meldungen/vorschau")
def vorschau(request: Request, daten: dict = Body(...), n=Depends(nutzer)):
    """Titel und Text je Stufe, ohne zu senden; schreibt nichts. parameter: geprüft und ergänzt, wie die Regel sie bekäme."""
    m = _melder(request)
    art = daten.get("art")
    if not isinstance(art, str) or art not in melder.AUSLOESER:
        raise Ungueltig("Unbekannte Art der Regel.", felder={"art": "unbekannt"})
    _, parameter, _ = m.regel_pruefen(n, art, **_worauf(daten))
    tag, a = dt.datetime.fromtimestamp(m.uhr(), m.zone).date(), melder.AUSLOESER[art]
    heute = tag.isoformat()
    fakten = {"datum": heute, "stichtag": heute, "papier": parameter.get("papier"),
              **(a.beispiel(parameter, tag) if a.beispiel else _BEISPIEL.get(art, {}))}
    if name := _regelname(daten.get("name")):
        fakten["regelname"] = name
    link = f"{m.basis}/#meldungen"
    return {"vorschau": {s: dict(zip(("titel", "text"), texte.text(art, fakten, s, link))) for s in STUFEN},
            "parameter": parameter}


# --- Verlauf ---
@router.get("/api/meldungen/verlauf")
def verlauf(request: Request, seite: Annotated[int, Query(le=MAX_SEITE)] = 1, n=Depends(nutzer)):
    m = _melder(request)
    seite = max(1, seite)

    def lesen(con):
        anzahl = con.execute(f"SELECT count(*) FROM ({_VERLAUF})").fetchone()[0]
        zeilen = con.execute(f"{_VERLAUF} ORDER BY a.erstellt DESC, a.id DESC LIMIT ? OFFSET ?", (SEITE, (seite - 1) * SEITE)).fetchall()
        return {"meldungen": [_eintrag_json(con, m, a) for a in zeilen], "anzahl": anzahl, "seite": seite,
                "seiten": max(1, math.ceil(anzahl / SEITE))}
    return _lesen(n, lesen, {"meldungen": [], "anzahl": 0, "seite": 1, "seiten": 1})


@router.get("/api/meldungen/verlauf/{aid}")
def meldung(request: Request, aid: Nummer, n=Depends(nutzer)):
    """Eine Meldung (Seite #meldung/<id>); gilt danach als gelesen."""
    m = _melder(request)
    if not _hat_datei(n):
        raise NichtGefunden("Meldung nicht gefunden.")

    def lesen(c):
        a = c.execute(f"{_VERLAUF} AND a.id = ?", (aid,)).fetchone()
        if a is None:
            raise NichtGefunden("Meldung nicht gefunden.")
        c.execute("UPDATE ausgang SET gelesen = 1 WHERE id = ?", (aid,))
        return _eintrag_json(c, m, a)
    return {"meldung": _schreiben(request, n, lesen)}


# --- Einstellungen ---
@router.put("/api/meldungen/einstellungen")
def einstellungen(request: Request, daten: dict = Body(...), n=Depends(nutzer)):
    _melder(request)
    for k, w in daten.items():
        ok = (k in ("ruhe_von", "ruhe_bis") and isinstance(w, str) and _UHR.fullmatch(w)) \
            or (k == "sammel_min" and isinstance(w, int) and not isinstance(w, bool) and 0 <= w <= 120) \
            or (k == "max_tag" and isinstance(w, int) and not isinstance(w, bool) and 1 <= w <= 1000) \
            or (k in ("aus", "kurse_tag") and isinstance(w, bool))
        if not ok:
            raise Ungueltig("Einstellung ungültig.", felder={k: "ungueltig"})
    if daten.get("kurse_tag"):
        routen_kurse_tag.einschalten_pruefen(request.app)

    def setzen(c):
        for k, w in daten.items():
            mdb.setze_einstellung(c, k, w)
        mdb.abgestelltes_verfallen(c)
        return mdb.einstellungen(c)
    return {"einstellungen": _schreiben(request, n, setzen)}


# --- erlaubte eigene Server (Verwalter) ---
@router.get("/api/meldungen/server")
def server(request: Request, n=Depends(nutzer)):
    m = _melder(request)
    _verwalter(m, n)
    return {"server": m.server_der_app(), "umgebung": m.env_server, "unlesbar": m.liste_unlesbar()}


@router.post("/api/meldungen/server", status_code=201)
def server_erlauben(request: Request, daten: dict = Body(...), n=Depends(nutzer)):
    """Genau einen Eintrag ergänzen (der Dialog eines Meldewegs bietet Verwaltern den abgelehnten Server an)."""
    m = _melder(request)
    _verwalter(m, n)
    e = daten.get("server")
    e = dienste.eintrag(e) if isinstance(e, str) else None
    if e is None:
        raise Ungueltig("Server als Name oder Name:Port, dahinter auf Wunsch der Dienst.", felder={"server": "ungueltig"})
    for name in ("ohne_tls", "zertifikat_ungeprueft"):
        if not isinstance(daten.get(name, False), bool):
            raise Ungueltig(f"{name} ist ja oder nein.", felder={name: "ungueltig"})
    m.server_erlauben(dienste.eintrag_text(*e[:3], e.ohne_tls or daten.get("ohne_tls", False),
                                           e.ungeprueft or daten.get("zertifikat_ungeprueft", False)))
    return {"server": m.server_der_app(), "umgebung": m.env_server, "unlesbar": False}


@router.put("/api/meldungen/server")
def server_setzen(request: Request, daten: dict = Body(...), n=Depends(nutzer)):
    m = _melder(request)
    _verwalter(m, n)
    liste = daten.get("server")
    if not isinstance(liste, list) or len(liste) > melder.MAX_SERVER or not all(isinstance(x, str) for x in liste):
        raise Ungueltig("Liste von Servern erwartet.", felder={"server": "ungueltig"})
    sauber = bote.server_liste(",".join(liste))
    if len(sauber) != len([x for x in liste if x.strip()]):
        raise Ungueltig("Server als Name oder Name:Port, dahinter auf Wunsch der Dienst.", felder={"server": "ungueltig"})
    m.setze_server(sauber)
    return JSONResponse({"server": m.server_der_app(), "umgebung": m.env_server, "unlesbar": False})
