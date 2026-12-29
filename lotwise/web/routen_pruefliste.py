"""Prüfliste (api_formate 6). Antworten wirken über lotwise.einlesen.antworten (Buchungen, Korrekturen, Zuordnungen).
Ergänzung zu Abschnitt 6: unbekanntes_layout mit Unterart neues_depot/neues_konto antwortet mit depot_neu {name?},
depot_zu {depot} oder ignorieren; das Feld `antworten` jedes Prüfpunkts nennt die erlaubten."""
import hashlib
import json
import logging
import os
import sqlite3
import threading
import time

from fastapi import APIRouter, Body, Depends, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from lotwise import db, lesestand
from lotwise.ausgabe import depot_json
from lotwise.einlesen import annahme, antworten, depots, gruppen, papiervorschlag, pruefliste
from lotwise.einlesen import buchen_aus_extrakt as bx
from lotwise.kern import buchen
from lotwise.kurse import splits
from lotwise.kern.buchen import Fehler, Regelverstoss, Ungueltig
from lotwise.web.app import konfiguration, lesend, nutzer, schreibend
from lotwise.web.eingaben import Nummer
from lotwise.web.routen_depot import _passt

log = logging.getLogger("lotwise.web")
SOFORT_S = 2.0          # so lange laufen wartende Belege noch in der Anfrage, der Rest danach in Abschnitten

router = APIRouter()
STATUS = ("offen", "erledigt", "verworfen", "alle")


@router.get("/api/pruefliste")
def liste(request: Request, status: str = "offen", art: str | None = None, con=Depends(lesend), konfig=Depends(konfiguration),
          nutzer_=Depends(nutzer)):
    """Offene Fragen aus dem gemeinsamen Zwischenstand (_offene), 304 bei gleichem ETag."""
    if status not in STATUS:
        raise Regelverstoss("Status unbekannt.", {"status": "erlaubt: " + ", ".join(STATUS)})
    sql, args = "SELECT * FROM pruefpunkt WHERE 1", []
    if status != "alle":
        sql, args = sql + " AND status = ?", args + [status]
    if art:
        sql, args = sql + " AND art = ?", args + [art]
    marke = _marke(request, nutzer_)
    with lesestand.abschnitt(con):
        etag = _etag(marke, db.datenstand(con), konfig, nutzer_, "liste", status, art)
        if etag and _passt(request.headers.get("if-none-match"), etag):
            return Response(status_code=304, headers=_kopf(etag))
        geordnet = gruppen.offene(con, _offene(request, con, nutzer_, etag)) if status in ("offen", "alle") else []
        offen = {p["id"]: p for p in geordnet}
        punkte = [offen.get(r["id"]) or pruefliste.als_api(con, r)
                  for r in con.execute(sql + " ORDER BY status <> 'offen', art, erstellt, id", args)]
    je_art = {}
    for p in punkte:
        je_art[p["art"]] = je_art.get(p["art"], 0) + 1
    return JSONResponse({"pruefpunkte": punkte, "anzahl": len(punkte), "je_art": je_art, "naechster_schritt": gruppen.naechster_schritt(geordnet)},
                        headers=_kopf(etag))


# Zwischenstand der offenen Fragen je Konto. Gültig, solange niemand in die Datei geschrieben hat: dafür reicht der Datenstand
# allein nicht (Schreibwege ohne db.schreibe, etwa Tests, die Fragen direkt anlegen); eine eigene Verbindung je Konto merkt
# über PRAGMA data_version jeden Commit jeder anderen Verbindung, auch anderer Prozesse, und wird bei einer ersetzten Datei
# neu geöffnet (Kennung der Datei). Neustart: neue Startkennung, alte ETags passen nie.
_START = os.urandom(6).hex()


def _marke(request, nutzer_) -> str | None:
    """Kennung des geschriebenen Stands der Datei des Kontos: gleich, solange seit dem letzten Aufruf nichts committet wurde;
    None, wenn sie sich nicht bestimmen lässt (dann ohne Zwischenstand und ohne 304)."""
    st, datei = request.app.state, nutzer_.ordner / "depot.sqlite"
    with st.pruefliste_sperre:
        w = st.pruefliste_waechter.setdefault(nutzer_.id, {"con": None, "datei": None, "folge": 0, "sperre": threading.Lock()})
    with w["sperre"]:
        try:
            kennung = (os.stat(datei).st_dev, os.stat(datei).st_ino)
            if w["con"] is None or w["datei"] != kennung:
                if w["con"] is not None:
                    w["con"].close()
                w["con"], w["datei"], w["folge"] = None, kennung, w["folge"] + 1
                w["con"] = sqlite3.connect(datei, isolation_level=None, check_same_thread=False)
            return f"{_START}.{w['folge']}.{w['con'].execute('PRAGMA data_version').fetchone()[0]}"
        except (OSError, sqlite3.Error):
            if w["con"] is not None:
                w["con"].close()
            w["con"] = None
            return None


def _offene(request, con, nutzer_, etag) -> list[dict]:
    """als_api aller offenen Prüfpunkte (nach id) im laufenden Lese-Abschnitt; je Konto und Stand der Datei (etag ohne die
    Route) nur einmal gerechnet: GET /api/pruefliste und GET /api/pruefliste/sicher teilen es (die Oberfläche ruft beide
    zugleich, der zweite wartet auf den ersten). als_api liest nur die Datenbank. Gespeichert als JSON-Text: jede Anfrage
    bekommt eigene Objekte."""
    st = request.app.state
    schluessel = etag and etag.rsplit("-", 1)[0]
    with st.pruefliste_sperre:
        sperre = st.pruefliste_sperren.setdefault(nutzer_.id, threading.Lock())
    with sperre:
        fertig = st.pruefliste.get(nutzer_.id)
        if schluessel and fertig is not None and fertig[0] == schluessel:
            return json.loads(fertig[1])
        punkte = [pruefliste.als_api(con, r) for r in con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen' ORDER BY id")]
        text = json.dumps(punkte, ensure_ascii=False, default=jsonable_encoder)   # andere Typen wie FastAPI selbst
        if schluessel:
            st.pruefliste[nutzer_.id] = (schluessel, text)
        return json.loads(text)


def _etag(marke, stand, konfig, nutzer_, *route):
    """Datenstand, Version, Nutzer (gehasht, wie GET /api/depot), Stand der Datei, zuletzt Route und Filter; None ohne Marke."""
    if marke is None:
        return None
    teil = hashlib.sha256(json.dumps(route).encode()).hexdigest()[:8]
    return depot_json.etag(stand, konfig.version, nutzer_.id, konfig.heute)[:-1] + f"-{marke}-{teil}\""


def _kopf(etag):
    return {**({"ETag": etag} if etag else {}), "Cache-Control": "no-store", "Vary": "Cookie"}


@router.get("/api/pruefliste/papiere")
def papiere_offen(con=Depends(lesend)):
    """Offene Fragen `unbekanntes_papier` zum gesammelten Anlegen: je Papier die gelesenen Kennungen und die Zahl der Belege,
    die darauf warten. Papiere, die nur in ignorierten Depots vorkommen, fehlen in der Liste."""
    punkte = [r for r in con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen' AND art = 'unbekanntes_papier' ORDER BY id")]
    if not punkte:
        return {"papiere": [], "anzahl": 0}
    zaehler, ignoriert, depot = {}, {}, {}

    def zu(nr):
        if nr not in depot:
            depot[nr] = depots.depot_zu(con, nr) if nr else None
        return depot[nr]

    for (dok,) in con.execute("SELECT id FROM dokument WHERE zustand = 'pruefung' AND fassung_von IS NULL").fetchall():
        e = bx.jungster_extrakt(con, dok)[1] or {}
        gesehen = {}
        for v in e.get("vorgaenge") or []:
            gesehen.setdefault(v.get("isin") or v.get("wkn"), set()).add(e.get("depot_nummer"))
        for b in e.get("bestand") or []:
            gesehen.setdefault(b.get("isin") or b.get("wkn"), set()).add(b.get("depot_nummer"))
        for k, nummern in gesehen.items():
            if not k:
                continue
            if all(zu(n) == depots.IGNORIERT for n in nummern):
                ignoriert[k] = ignoriert.get(k, 0) + 1
            else:
                zaehler[k] = zaehler.get(k, 0) + 1
    # Bestandsberichte sind schon eingelesen; ihre Zeilen warten ohne Papier (bestand_bank.papier_id leer)
    for k, n in con.execute("""SELECT kennung_roh, count(DISTINCT dokument_id) FROM bestand_bank b JOIN depot d ON d.id = b.depot_id
                               WHERE b.papier_id IS NULL GROUP BY kennung_roh""").fetchall():
        zaehler[k] = zaehler.get(k, 0) + n
    aus = []
    for r in punkte:
        d = json.loads(r["daten"]) if r["daten"] else {}
        k = d.get("isin") or d.get("wkn")
        if ignoriert.get(k) and not zaehler.get(k):
            continue
        aus.append({"id": r["id"], "isin": d.get("isin"), "wkn": d.get("wkn"), "bankname": d.get("bankname"), "wartend": zaehler.get(k, 0),
                    **papiervorschlag.recht(con, d.get("bankname"))})
    return {"papiere": aus, "anzahl": len(aus)}


@router.get("/api/pruefliste/zuordnungen")
def zuordnungen_offen(con=Depends(lesend)):
    """Offene Fragen zu neuen Depots und Konten (Depots zuerst, denn Konten werden Depots zugeordnet): je Frage die Nummer
    (gekürzt und, für den angemeldeten Inhaber, voll in `nummer_voll`), die Zahl der Belege, die davon abhängen, deren Zeitraum
    (Belegdatum) und Belegarten; bei einem Konto als Vorschlag das Depot, das auf seinen Belegen am häufigsten steht."""
    punkte = con.execute("""SELECT * FROM pruefpunkt WHERE status = 'offen' AND art = 'unbekanntes_layout'
                            AND unterart IN ('neues_depot', 'neues_konto') ORDER BY unterart <> 'neues_depot', id""").fetchall()
    if not punkte:
        return {"zuordnungen": [], "anzahl": 0, "belege": 0}
    je, depot_je_konto = {}, {}                # schluessel -> [(dokument, belegdatum, belegart)]; konto -> {depotnummer: n}
    for dok, tag, art in con.execute("SELECT id, belegdatum, belegart FROM dokument WHERE zustand = 'pruefung' AND fassung_von IS NULL").fetchall():
        e = bx.jungster_extrakt(con, dok)[1] or {}
        nummern = {depots.nummer(e.get("depot_nummer"))} | {depots.nummer(u.get("depot_nummer")) for u in e.get("konto_umsaetze") or []}
        nummern |= {depots.nummer(p.get("depot_nummer")) for p in e.get("bestand") or []}
        nummern.discard(None)
        schl = {f"neues_depot:{n}" for n in nummern}
        if (k := depots.nummer((e.get("auszug") or {}).get("konto") or e.get("buchungskonto"))):
            schl.add(f"neues_konto:{k}")
            for n in nummern:
                depot_je_konto.setdefault(k, {})[n] = depot_je_konto.get(k, {}).get(n, 0) + 1
        for s in schl:
            je.setdefault(s, []).append((dok, tag, art))
    aus, alle = [], set()
    for r in punkte:
        doks = je.get(r["schluessel"], [])
        alle |= {d for d, _, _ in doks}
        tage = sorted(t for _, t, _ in doks if t)
        p = pruefliste.als_api(con, r)
        voll = r["schluessel"].split(":", 1)[1].split("#", 1)[0]
        vorschlag = (p["daten"] or {}).get("vorschlag")
        if r["unterart"] == "neues_konto" and depot_je_konto.get(voll):
            haeufig = max(depot_je_konto[voll].items(), key=lambda x: x[1])[0]
            if (did := depots.depot_zu(con, haeufig)) not in (None, depots.IGNORIERT):
                vorschlag = {"antwort": "depot_zu", "depot": did}
            else:
                vorschlag = {**(vorschlag or {}), "depot_nummer": depots.maskiert(haeufig), "depot_nummer_voll": haeufig}
        aus.append({"id": r["id"], "unterart": r["unterart"], "nummer": (p["daten"] or {}).get("nummer") or (p["daten"] or {}).get("konto"), "nummer_voll": voll, "vorschlag": vorschlag,
                    "belege": len(doks), "von": tage[0] if tage else None, "bis": tage[-1] if tage else None,
                    "belegarten": sorted({a for _, _, a in doks if a}), "antworten": p["antworten"]})
    return {"zuordnungen": aus, "anzahl": len(aus), "belege": len(alle)}


@router.post("/api/pruefliste/papiere")
def papiere_anlegen(daten: dict = Body(...), con=Depends(schreibend)):
    """Mehrere unbekannte Papiere anlegen: {"papiere": [{"id": Prüfpunkt, "papier": Papier}]}, höchstens 25 je Anfrage. Je
    Eintrag genau die Antwort `anlegen` wie einzeln; alle in EINER Transaktion mit einer Nachbewertung, je Eintrag ein
    Sicherungspunkt, so hält ein fehlerhafter Eintrag die übrigen nicht auf. Wiederholen ist gefahrlos: ein schon mit „anlegen“
    erledigter Prüfpunkt, dessen Papier existiert, ergibt `ok` mit `schon: true`. Angelegt werden nur Stammdaten: die wartenden
    Belege laufen danach im Hintergrund (ein Nachlauf je Konto) und durchlaufen ihre normalen Prüfungen."""
    liste = daten.get("papiere")
    if not isinstance(liste, list) or not 1 <= len(liste) <= 25 or not all(isinstance(e, dict) for e in liste):
        raise Ungueltig("papiere als Liste von 1 bis 25 Objekten erwartet")
    aus = []

    def alle(c):
        for e in liste:
            pid = e.get("id")
            if not isinstance(pid, int) or isinstance(pid, bool):
                aus.append({"id": pid, "ok": False, "fehler": Ungueltig("id als Zahl erwartet").als_json()["fehler"]})
                continue
            try:
                p = pruefliste.zeile(c, pid)
                if p["art"] != "unbekanntes_papier":
                    raise Regelverstoss("Keine Frage zu einem unbekannten Papier.", {"id": "falsche Art"})
                if p["status"] != "offen" and p["loesung"] == "anlegen" and _papier_da(c, p):
                    aus.append({"id": pid, "ok": True, "schon": True})       # Wiederholung nach verlorener Antwort
                    continue
                antworten.antworten(c, pid, "anlegen", {"papier": e.get("papier")}, e.get("grund"), danach=lambda: None)
                aus.append({"id": pid, "ok": True})
            except Fehler as f:
                aus.append({"id": pid, "ok": False, "fehler": f.als_json()["fehler"]})
        if any(x["ok"] and not x.get("schon") for x in aus):
            annahme.vormerken(c)      # einmal für das Paket: die übrigen Belege laufen im Nachlauf (schreibend stößt ihn an)
    db.schreibe(con, alle)
    return {"ergebnisse": aus, "datenstand": db.datenstand(con)}


def _papier_da(c, p):
    d = json.loads(p["daten"]) if p["daten"] else {}
    return any(k and buchen.papier_id(c, k) is not None for k in (d.get("isin"), d.get("wkn")))


@router.get("/api/pruefliste/splits")
def splits_offen(con=Depends(lesend)):
    """Offene Splitvorschläge des Kurslaufs, je mit Prüfung gegen die Bestandsberichte (api_formate 16)."""
    liste = splits.vorschlaege(con)
    return {"splits": liste, "anzahl": len(liste), "passend": sum(s["passt"] for s in liste)}


@router.post("/api/pruefliste/splits")
def splits_buchen(daten: dict = Body(...), con=Depends(schreibend)):
    """Passende Splitvorschläge mit einem Klick buchen: {"ids": [...]} (höchstens 100), EIN Schreibvorgang, je Eintrag ein
    Sicherungspunkt. Nur Vorschläge, zu denen die Bank genau passt; Wiederholen ergibt `schon: true`."""
    ids = daten.get("ids")
    if not isinstance(ids, list) or not 1 <= len(ids) <= 100 or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        raise Ungueltig("ids als Liste von 1 bis 100 Zahlen erwartet")
    aus = []

    def datum(c, pid):
        r = c.execute("SELECT papier_id, json_extract(daten, '$.datum') FROM pruefpunkt WHERE id = ?", (pid,)).fetchone()
        return (r[1] or "", r[0] or 0, pid) if r else ("", 0, pid)

    def alle(c):
        from lotwise.abgleich import bank
        for pid in sorted(dict.fromkeys(ids), key=lambda i: datum(c, i)):     # in Datumsfolge: ein späterer Split desselben
            try:                                                              # Papiers passt erst nach dem früheren
                p = pruefliste.zeile(c, pid)
                if (p["art"], p["unterart"]) != ("kapitalmassnahme", "split"):
                    raise Regelverstoss("Kein Splitvorschlag.", {"id": "falsche Art"})
                if p["status"] != "offen" and p["loesung"] == "wie_vorschlag":
                    aus.append({"id": pid, "ok": True, "schon": True})
                    continue
                r = antworten.antworten(c, pid, "wie_vorschlag", None, "Split laut Kurslauf, passt zur Bank", danach=lambda: None)
                aus.append({"id": pid, "ok": True, "buchungen": r.get("buchungen", [])})
                bank.nachbewerten(c)          # Abgleich mit dem neuen Split, bevor der nächste geprüft wird
            except Fehler as f:
                aus.append({"id": pid, "ok": False, "fehler": f.als_json()["fehler"]})
    db.schreibe(con, alle)
    folge = {i: n for n, i in enumerate(ids)}
    return {"ergebnisse": sorted(aus, key=lambda x: folge.get(x["id"], 0)), "datenstand": db.datenstand(con)}


@router.get("/api/pruefliste/sicher")
def sicher(request: Request, con=Depends(lesend), konfig=Depends(konfiguration), nutzer_=Depends(nutzer)):
    """Offene Fragen mit genau einem Ein-Klick-Vorschlag, in Buchungsreihenfolge (api_formate 1.5); aus demselben
    Zwischenstand wie GET /api/pruefliste, 304 bei gleichem ETag."""
    from lotwise.einlesen import sammelweg
    marke = _marke(request, nutzer_)
    with lesestand.abschnitt(con):
        etag = _etag(marke, db.datenstand(con), konfig, nutzer_, "sicher")
        if etag and _passt(request.headers.get("if-none-match"), etag):
            return Response(status_code=304, headers=_kopf(etag))
        liste = sammelweg.liste(con, _offene(request, con, nutzer_, etag))
    return JSONResponse({"fragen": liste, "anzahl": len(liste)}, headers=_kopf(etag))


@router.post("/api/pruefliste/sicher")
def sicher_buchen(daten: dict = Body(...), con=Depends(schreibend)):
    """Sichere Vorschläge nacheinander buchen: {"ids": [...], "pruef": {"<id>": "<pruef>"}} (pruef optional, aus GET)."""
    from lotwise.einlesen import sammelweg
    ids = daten.get("ids")
    if not isinstance(ids, list) or not 1 <= len(ids) <= 200 or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        raise Ungueltig("ids als Liste von 1 bis 200 Zahlen erwartet")
    pruef = daten.get("pruef") or {}
    if not isinstance(pruef, dict):
        raise Ungueltig("pruef als Objekt erwartet")
    aus = sammelweg.buchen(con, ids, {int(k): v for k, v in pruef.items() if str(k).isdigit()})
    return {**aus, "datenstand": db.datenstand(con)}


@router.post("/api/pruefliste/ablegen")
def ablegen(daten: dict = Body(...), con=Depends(schreibend)):
    """Nicht erkannte Schreiben gesammelt ohne Buchungsinhalt ablegen: {"ids": [...]} (1 bis 200 Fragen
    unbekanntes_layout/unbekannt), EIN Schreibvorgang. Die Dateien bleiben auffindbar; wieder_oeffnen nimmt es zurück."""
    ids = daten.get("ids")
    if not isinstance(ids, list) or not 1 <= len(ids) <= 200 or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        raise Ungueltig("ids als Liste von 1 bis 200 Zahlen erwartet")
    aus = []

    def alle(c):
        for pid in ids:
            try:
                p = pruefliste.zeile(c, pid)
                if p["status"] != "offen" and p["loesung"] == "ablegen":
                    aus.append({"id": pid, "ok": True, "schon": True})
                    continue
                antworten.antworten(c, pid, "ablegen", None, "abgelegt (ohne Buchungsinhalt)", danach=lambda: None)
                aus.append({"id": pid, "ok": True})
            except Fehler as f:
                aus.append({"id": pid, "ok": False, "fehler": f.als_json()["fehler"]})
    db.schreibe(con, alle)
    return {"ergebnisse": aus, "datenstand": db.datenstand(con)}


@router.post("/api/pruefliste/wieder_oeffnen")
def wieder_oeffnen_(daten: dict = Body(...), con=Depends(schreibend)):
    """Ignorierte oder als erledigt markierte Prüfpunkte wieder öffnen: {"ids": [1, 2]} (api_formate 16)."""
    return antworten.wieder_oeffnen(con, daten.get("ids"))


@router.post("/api/pruefliste/{pruefpunkt_id}/rueckgaengig")
def rueckgaengig(pruefpunkt_id: Nummer, daten: dict = Body(...), con=Depends(schreibend)):
    """Die eben gegebene Antwort zurücknehmen: {"neu": [...], "korrekturen": [...], "verbunden": [...]} aus ihrer Antwort (api_formate 6)."""
    return antworten.rueckgaengig(con, pruefpunkt_id, daten.get("neu") or [], daten.get("korrekturen") or [], daten.get("verbunden"), daten.get("grund"))


@router.post("/api/pruefliste/{pruefpunkt_id}")
def antworten_(pruefpunkt_id: Nummer, daten: dict = Body(...), con=Depends(schreibend)):
    antwort, stand = daten.get("antwort"), daten.get("datenstand")
    if not isinstance(antwort, str) or not (stand is None or (isinstance(stand, int) and not isinstance(stand, bool))):
        raise Ungueltig("antwort als Text, datenstand als Zahl erwartet")

    def danach():
        # Viele wartende Belege nie in einer Transaktion; was in SOFORT_S nicht fertig ist, bleibt vorgemerkt und läuft im
        # Nachlauf in Abschnitten weiter (schreibend stößt ihn an), jeder unter der Schreibsperre des Kontos
        annahme.wartende_bis(con, abschnitt="auto", bis=time.monotonic() + SOFORT_S)
    return antworten.antworten(con, pruefpunkt_id, antwort, daten.get("werte"), daten.get("grund"), stand, danach=danach)
