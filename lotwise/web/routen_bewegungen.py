"""Kontobewegungen und Bankkonten (api_formate.md 17): Liste mit Filtern, Summen und Marke, CSV, Einordnung (Art von Hand,
Vorschläge bestätigen, Regeln), Bankkonten, Ausblenden.

Alles Filtern im Server über die Indizes (Bankkonto, Buchungstag, Id); je Anfrage eine feste Zahl von Abfragen, gleich wie groß
die Seite ist. Ein Bankkonto heißt nach außen nur über seine Kennung und gekürzt; Texte gehen mit gekürzten IBAN und Nummern
hinaus (bewegungen.kurz). Ausgeblendete Bankkonten liefern in Liste und CSV nichts."""
import csv
import io
import json
import re

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import StreamingResponse

from lotwise import db, lesestand
from lotwise.ausgabe.export_pp import BOM, zelle
from lotwise.einlesen import annahme, bewegungen, depots, einordnung, kontoabgleich, kontobuchungen, nachtragen, saldenkette
from lotwise.kern.buchen import Konflikt, NichtGefunden, Regelverstoss, Ungueltig
from lotwise.web import suche
from lotwise.web.app import belege, lesend, nutzer, oeffne, schreibend
from lotwise.web.eingaben import Nummer

router = APIRouter()
JE_SEITE, HOECHSTENS = 80, 500          # 80 Zeilen mit Text und Fundstelle bleiben unter 50 KB, mit Buchung und Abrechnung unter 53 KB
TAG = re.compile(r"[12]\d{3}-[01]\d-[0-3]\d")
MARKE = re.compile(r"([12]\d{3}-[01]\d-[0-3]\d)\.(\d{1,18})")
ZUSTAND = {"vorschlag": "b.art_quelle = 'vorschlag'",
           "ohne_buchung": "b.wertpapier = 1 AND NOT EXISTS (SELECT 1 FROM kontobewegung_buchung v WHERE v.bewegung_id = b.id)"}
SEITE_SQL = "SELECT b.* FROM kontobewegung b WHERE {wo} ORDER BY b.buchungstag {folge}, b.id {folge} LIMIT ?"
FILTER = ("konto", "depot", "von", "bis", "q", "min", "max", "richtung", "art", "zustand", "folge", "ab", "je_seite")


def _konten(con):
    """{Kennung: Bankkonto (id, nummer, waehrung, umfang, name, anzeige)} aller Bankkonten; ein Bankkonto ist Nummer und Währung."""
    return {bewegungen.kennung(r["id"]): {**dict(r), "anzeige": depots.anzeige(r["nummer"], r["name"])}
            for r in con.execute("SELECT id, nummer, waehrung, umfang, name FROM bankkonto")}


def _fehler(feld, text):
    return Regelverstoss(text, {feld: text})


# Bewegungen zu Papieren und zu Belegen (?: JSON-Liste der Ids); je Anfrage einmal ausgewertet, nicht je Zeile
ZU_PAPIEREN = """b.id IN (SELECT v.bewegung_id FROM buchung u JOIN kontobewegung_buchung v ON v.buchung_id = u.id
                 WHERE u.papier_id IN (SELECT value FROM json_each(?)) OR u.gegen_papier_id IN (SELECT value FROM json_each(?)))"""
ZU_BELEGEN = """b.id IN (SELECT v.bewegung_id FROM beleg_bezug z JOIN kontobewegung_buchung v ON v.buchung_id = z.buchung_id
                WHERE z.rolle IN ('haupt', 'teil') AND z.dokument_id IN (SELECT value FROM json_each(?)))"""


def _suchform_in_sql(con):
    """Notizen vergleicht die Datenbank in der Form der Suche; gilt je Verbindung."""
    con.create_function("suchform", 1, bewegungen.suchform, deterministic=True)


def _worte(con, q) -> tuple[list, list]:
    """Bedingungen und Argumente der Suchwörter (alle müssen treffen). Ein Wort trifft Text und Gegenseite, Notiz, Papier (Name, ISIN,
    WKN), Dateinamen der Abrechnung, Betrag oder Buchungstag. Der Dateiname des Kontoauszugs zählt nicht, auch wenn er selbst gebucht hat:
    „konto“ oder eine Jahreszahl träfe sonst fast jede Zeile. Immer gleich viele Abfragen."""
    worte = suche.worte(q)
    if not worte:
        return [], []
    _suchform_in_sql(con)
    papiere = suche.papiere(con)
    dateien = [(d, bewegungen.suchform(n)) for d, n in con.execute("SELECT coalesce(fassung_von, id), dateiname FROM dokument WHERE belegart IS NOT 'kontoauszug'")]
    notizen = [(b, bewegungen.suchform(n)) for b, n in      # von Hand eingetragen und von einem Auszug bestätigt
               con.execute("SELECT bewegung_id, notiz FROM kontobuchung WHERE bewegung_id IS NOT NULL AND notiz IS NOT NULL")]
    wo, args = [], []
    for w in worte:
        oder, a = ["instr(b.suchtext, ?)", "b.notiz IS NOT NULL AND instr(suchform(b.notiz), ?)"], [w.text, w.text]
        for sql, ids in ((ZU_PAPIEREN, [p for p, form in papiere.items() if w.text in form]), (ZU_BELEGEN, [d for d, form in dateien if w.text in form]),
                         ("b.id IN (SELECT value FROM json_each(?))", [b for b, form in notizen if w.text in form])):
            if ids:
                oder.append(sql)
                a += [json.dumps(ids)] * sql.count("?")
        if w.betrag is not None:
            oder.append("b.betrag_kw IN (?, ?)")
            a += [w.betrag, w.betrag if w.vorzeichen else -w.betrag]
        if w.tage:
            oder.append("b.buchungstag BETWEEN ? AND ?")
            a += w.tage
        if w.jahrestag:
            oder.append("substr(b.buchungstag, 5) = ?")
            a.append(w.jahrestag)
        wo.append("(" + " OR ".join(oder) + ")")
        args += a
    return wo, args


def _bedingung(con, p, alle=None) -> tuple[str, list] | None:
    """WHERE-Teil und Argumente aus den Filtern; None, wenn kein Bankkonto in Frage kommt (leere Antwort ohne Abfrage). Ein Depot
    umfasst alle Währungskonten seiner Verrechnungskonten (die Zuordnung hängt an der Nummer)."""
    alle = alle if alle is not None else _konten(con)
    if p.get("konto"):
        gew = []
        for k in str(p["konto"]).split(","):
            if k.strip() not in alle:
                raise NichtGefunden("Bankkonto nicht gefunden")
            gew.append(alle[k.strip()])
    elif p.get("depot"):
        if not con.execute("SELECT 1 FROM depot WHERE id = ?", (p["depot"],)).fetchone():
            raise NichtGefunden("Depot nicht gefunden")
        zu = db.einstellung(con, "verrechnungskonten", {}) or {}
        gew = [b for b in alle.values() if zu.get(b["nummer"]) == p["depot"]]
    else:
        gew = list(alle.values())
    ids = sorted(b["id"] for b in gew if b["umfang"] == "alle")
    if not ids:
        return None
    wo, args = [f"b.konto IN ({','.join('?' * len(ids))})"], list(ids)
    for feld, op in (("von", ">="), ("bis", "<=")):
        if p.get(feld):
            if not TAG.fullmatch(str(p[feld])):
                raise _fehler(feld, "Datum als JJJJ-MM-TT.")
            wo.append(f"b.buchungstag {op} ?")
            args.append(p[feld])
    worte, zu_worten = _worte(con, p.get("q"))
    wo += worte
    args += zu_worten
    for feld, op in (("min", ">="), ("max", "<=")):
        if p.get(feld) not in (None, ""):
            try:
                x = float(str(p[feld]).replace(",", "."))
            except ValueError:
                x = -1
            if not 0 <= x < 1e13:
                raise _fehler(feld, "Betrag ohne Vorzeichen.")
            wo.append(f"abs(b.betrag_kw) {op} ?")
            args.append(round(x * 100))
    if p.get("richtung"):
        if p["richtung"] not in ("ein", "aus"):
            raise _fehler("richtung", "ein oder aus.")
        wo.append("b.betrag_kw > 0" if p["richtung"] == "ein" else "b.betrag_kw < 0")
    if p.get("art"):
        arten = str(p["art"]).split(",")
        if not set(arten) <= set(bewegungen.ARTEN):
            raise _fehler("art", "Art unbekannt.")
        wo.append(f"b.art IN ({','.join('?' * len(arten))})")
        args += arten
    if p.get("zustand"):
        if p["zustand"] not in ZUSTAND:
            raise _fehler("zustand", "vorschlag oder ohne_buchung.")
        wo.append(ZUSTAND[p["zustand"]])
    return " AND ".join(wo), args


def seite(p):
    """(Folge, Zeilen je Seite, Marke) aus den Angaben der Anfrage; auch für /api/kontobuchungen."""
    folge = p.get("folge") or "neu"
    if folge not in ("neu", "alt"):
        raise _fehler("folge", "neu oder alt.")
    try:
        je = int(p.get("je_seite") or JE_SEITE)
    except ValueError:
        je = 0
    if not 1 <= je <= HOECHSTENS:
        raise _fehler("je_seite", f"1 bis {HOECHSTENS}.")
    marke = None
    if p.get("ab"):
        marke = MARKE.fullmatch(str(p["ab"]))
        if not marke:
            raise Ungueltig("Marke ungültig")
    return folge, je, marke


def _geld(kw):
    return None if kw is None else kw / 100


def _fundstellen(con, ids):
    """{Bewegung: (erste Fundstelle mit Seite und Rechteck, Zahl der Fundstellen, Dokumente)} in zwei Abfragen."""
    if not ids:
        return {}
    platz = ",".join("?" * len(ids))
    roh = {}
    for bid, dok, pos, ext in con.execute(f"""SELECT bewegung_id, dokument_id, position, extrakt_id FROM kontobewegung_fundstelle
                                              WHERE bewegung_id IN ({platz}) ORDER BY bewegung_id, dokument_id, position""", ids):
        roh.setdefault(bid, []).append((dok, pos, ext))
    extrakte = sorted({v[0][2] for v in roh.values() if v[0][2] is not None})
    ort, datei = {}, {}                             # die Datei, aus der gelesen wurde: nach „Neue Fassung nehmen“ die neue
    if extrakte:
        for eid, daten, datei[eid] in con.execute(f"SELECT id, daten, dokument_id FROM extrakt WHERE id IN ({','.join('?' * len(extrakte))})", extrakte):
            e = json.loads(daten)
            rechtecke = e.get("rechtecke") or {}
            for u in e.get("konto_umsaetze") or []:
                q = u.get("quelle") or {}
                ort[(eid, u.get("position"))] = (q.get("seite"), rechtecke.get(f"{q.get('seite')}/{q.get('zeile')}"))
    aus = {}
    for bid, liste in roh.items():
        dok, pos, ext = liste[0]
        seite, rechteck = ort.get((ext, pos), (None, None))
        aus[bid] = ({"dokument_id": datei.get(ext, dok), "position": pos, "seite": seite, "rechteck": rechteck}, len(liste), {(d, p_) for d, p_, _ in liste})
    return aus


def liste(con, p) -> dict:
    """GET /api/bewegungen als Funktion (p: Filter als Texte). Feste Zahl von Abfragen je Anfrage, alle zum selben Stand."""
    with lesestand.abschnitt(con):
        return _liste(con, p)


def _liste(con, p):
    folge, je, marke = seite(p)
    alle = _konten(con)
    nach_id = {b["id"]: b for b in alle.values()}
    bed = _bedingung(con, p, alle)
    if bed is None:
        return {"bewegungen": [], "anzahl": 0, "summen": [], "weiter": None}
    wo, args = bed
    summen, anzahl = [], 0
    for w, n, ein, aus in con.execute(f"""SELECT b.waehrung, count(*), sum(CASE WHEN b.betrag_kw > 0 THEN b.betrag_kw ELSE 0 END),
                                          sum(CASE WHEN b.betrag_kw < 0 THEN b.betrag_kw ELSE 0 END) FROM kontobewegung b
                                          WHERE {wo} GROUP BY b.waehrung ORDER BY b.waehrung""", args):
        summen.append({"waehrung": w, "ein": _geld(ein), "aus": _geld(aus), "summe": _geld(ein + aus), "anzahl": n})
        anzahl += n
    seite_wo, seite_args = wo, list(args)
    if marke:
        seite_wo += f" AND (b.buchungstag, b.id) {'<' if folge == 'neu' else '>'} (?, ?)"
        seite_args += [marke.group(1), int(marke.group(2))]
    rows = con.execute(SEITE_SQL.format(wo=seite_wo, folge="DESC" if folge == "neu" else "ASC"), seite_args + [je + 1]).fetchall()
    weiter = f"{rows[je - 1]['buchungstag']}.{rows[je - 1]['id']}" if len(rows) > je else None
    rows = rows[:je]
    return {"bewegungen": _zeilen(con, rows, nach_id), "anzahl": anzahl, "summen": summen, "weiter": weiter}


def monate(con, p) -> dict:
    """GET /api/bewegungen/monate: dieselben Filter wie die Liste, je Monat und Währung Eingänge, Ausgänge und Summe, neueste zuerst."""
    with lesestand.abschnitt(con):
        return _monate(con, p)


def _monate(con, p):
    bed = _bedingung(con, p)
    if bed is None:
        return {"monate": []}
    wo, args = bed
    return {"monate": [{"monat": m, "waehrung": w, "ein": _geld(ein), "aus": _geld(aus), "summe": _geld(ein + aus), "anzahl": n}
                       for m, w, n, ein, aus in con.execute(f"""SELECT substr(b.buchungstag, 1, 7) m, b.waehrung, count(*),
                           sum(CASE WHEN b.betrag_kw > 0 THEN b.betrag_kw ELSE 0 END), sum(CASE WHEN b.betrag_kw < 0 THEN b.betrag_kw ELSE 0 END)
                           FROM kontobewegung b WHERE {wo} GROUP BY m, b.waehrung ORDER BY m DESC, b.waehrung""", args)]}


def _zeilen(con, rows, nach_id) -> list[dict]:
    """Die Zeilen für die Antwort, mit Fundstelle, Buchungen und offener Frage (feste Zahl von Abfragen)."""
    ids = [r["id"] for r in rows]
    platz = ",".join("?" * len(ids))
    fund = _fundstellen(con, ids)
    buchungen, fragen, hand = {}, set(), {}
    if ids:
        hand = {r["bewegung"]: r for r in con.execute(
            f"SELECT id, notiz, bewegung_id bewegung FROM kontobuchung WHERE bewegung_id IN ({platz})", ids)}
        for bid, buchung, rolle in con.execute(f"SELECT DISTINCT bewegung_id, buchung_id, rolle FROM kontobewegung_buchung WHERE bewegung_id IN ({platz})"
                                               " ORDER BY buchung_id", ids):
            buchungen.setdefault(bid, []).append({"id": buchung, "rolle": rolle, "beleg": None})
        eintraege = [x for l in buchungen.values() for x in l]
        if eintraege:                                        # die Abrechnung der Buchung; hat der Kontoauszug selbst gebucht, gibt es keine
            belege_ = dict(con.execute(f"""SELECT z.buchung_id, min(z.dokument_id) FROM beleg_bezug z JOIN dokument d ON d.id = z.dokument_id
                WHERE z.buchung_id IN ({','.join('?' * len(eintraege))}) AND z.rolle IN ('haupt', 'teil') AND d.belegart IS NOT 'kontoauszug'
                GROUP BY z.buchung_id""", [x["id"] for x in eintraege]).fetchall())
            for x in eintraege:
                x["beleg"] = belege_.get(x["id"])
        doks = sorted({d for v in fund.values() for d, _ in v[2]})
        if doks:
            fragen = {(d, pos) for d, pos in con.execute(
                f"""SELECT dokument_id, json_extract(daten, '$.position') FROM pruefpunkt WHERE status = 'offen'
                    AND dokument_id IN ({','.join('?' * len(doks))})""", doks)}
    return [_zeile(r, nach_id[r["konto"]], fund.get(r["id"]), buchungen.get(r["id"], []), fragen, hand.get(r["id"])) for r in rows]


def _zeile(r, konto, fund, buchungen, fragen, hand=None):
    eigene = r["schluessel"].startswith("hand:")             # von Hand eingetragen und noch von keinem Auszug bestätigt
    if not r["wertpapier"]:
        zustand = None
    elif buchungen:
        zustand = "buchung"
    elif fund and fund[2] & fragen:
        zustand = "frage"
    else:
        zustand = "ohne_buchung"
    return {"id": r["id"], "bankkonto": bewegungen.kennung(konto["id"]), "konto": konto["anzeige"],
            "buchungstag": r["buchungstag"], "valuta": r["valuta"], "betrag": _geld(r["betrag_kw"]), "waehrung": r["waehrung"],
            "betrag_eur": _geld(r["betrag_ct"]), "saldo": _geld(r["saldo_kw"]), "vorgang": bewegungen.kurz(r["vorgang"]),
            "vorgang_allgemein": bewegungen.vorgang_allgemein(r),
            "text": bewegungen.kurz(r["text"]), "gegenpartei": bewegungen.kurz(r["gegenpartei"]), "bankkategorie": r["bankkategorie"],
            "wertpapier": bool(r["wertpapier"]), "art": r["art"], "art_quelle": r["art_quelle"], "bestaetigt_als": r["bestaetigt_als"], "zustand": zustand,
            "fundstelle": fund[0] if fund else None, "fundstellen": fund[1] if fund else 0, "buchungen": buchungen,
            "notiz": r["notiz"] or (hand["notiz"] if hand else None),
            **({"von_hand": eigene, "kontobuchung": int(r["schluessel"][5:]) if eigene else hand["id"]} if eigene or hand else {})}


def _filter(request):
    return {k: v for k, v in request.query_params.items() if k in FILTER}


@router.get("/api/bewegungen")
def bewegungen_liste(request: Request, con=Depends(lesend)):
    return liste(con, _filter(request))


SPALTEN = {"de": ("Bankkonto", "Buchungstag", "Wertstellung", "Vorgang", "Text", "Gegenpartei", "Betrag", "Währung", "Betrag in EUR",
                  "Saldo", "Art", "Bestätigt", "Dokument", "Position", "Buchung", "Notiz"),
           "en": ("Bank account", "Booking date", "Value date", "Transaction", "Text", "Counterparty", "Amount", "Currency",
                  "Amount in EUR", "Balance", "Type", "Confirmed", "Document", "Position", "Booking", "Note")}
JA = {"de": ("ja", "nein"), "en": ("yes", "no")}
CSV_SQL = """SELECT b.*, (SELECT coalesce((SELECT e.dokument_id FROM extrakt e WHERE e.id = f.extrakt_id), f.dokument_id) FROM kontobewegung_fundstelle f
              WHERE f.bewegung_id = b.id ORDER BY f.dokument_id, f.position LIMIT 1) dok,
             (SELECT position FROM kontobewegung_fundstelle f WHERE f.bewegung_id = b.id ORDER BY dokument_id, position LIMIT 1) pos,
             (SELECT group_concat(buchung_id, ' ') FROM (SELECT DISTINCT buchung_id FROM kontobewegung_buchung v WHERE v.bewegung_id = b.id)) buchung,
             (SELECT notiz FROM kontobuchung k WHERE k.bewegung_id = b.id) notiz_hand
             FROM kontobewegung b WHERE {wo} ORDER BY b.buchungstag DESC, b.id DESC"""


def _csv_zahl(kw, sprache):
    if kw is None:
        return ""
    s = f"{'-' if kw < 0 else ''}{abs(kw) // 100}.{abs(kw) % 100:02d}"
    return s.replace(".", ",") if sprache == "de" else s


def _csv(app, nutzer_, wo, args, sprache, nummern):
    con = oeffne(app, nutzer_)
    try:
        _suchform_in_sql(con)
        con.execute("BEGIN")                       # ein Lese-Schnappschuss für die ganze Datei
        puffer = io.StringIO()
        w = csv.writer(puffer, delimiter=";" if sprache == "de" else ",", lineterminator="\r\n")
        w.writerow(SPALTEN[sprache])
        yield (BOM + puffer.getvalue()).encode("utf-8")
        cur = con.execute(CSV_SQL.format(wo=wo), args)
        while zeilen := cur.fetchmany(500):
            puffer.seek(0)
            puffer.truncate()
            for r in zeilen:
                w.writerow([zelle(x) for x in (
                    nummern[r["konto"]], r["buchungstag"], r["valuta"] or "", bewegungen.kurz(r["vorgang"]) or "",
                    bewegungen.kurz(r["text"]) or "", bewegungen.kurz(r["gegenpartei"]) or "", _csv_zahl(r["betrag_kw"], sprache), r["waehrung"], _csv_zahl(r["betrag_ct"], sprache),
                    _csv_zahl(r["saldo_kw"], sprache), r["art"], JA[sprache][r["art_quelle"] == "vorschlag"], r["dok"] or "",
                    r["pos"] or "", r["buchung"] or "", r["notiz"] or r["notiz_hand"] or "")])
            yield puffer.getvalue().encode("utf-8")
    finally:
        con.close()


@router.get("/api/bewegungen.csv")
def bewegungen_csv(request: Request, sprache: str = "de", con=Depends(lesend), nutzer_=Depends(nutzer)):
    if sprache not in ("de", "en"):
        raise _fehler("sprache", "de oder en.")
    with lesestand.abschnitt(con):
        alle = _konten(con)
        bed = _bedingung(con, _filter(request), alle) or ("0", [])
    return StreamingResponse(_csv(request.app, nutzer_, *bed, sprache, {b["id"]: b["anzeige"] for b in alle.values()}), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": 'attachment; filename="umsaetze.csv"'})


# --- Einordnung ---

def _nur(daten, erlaubt):
    if not isinstance(daten, dict) or not daten or set(daten) - set(erlaubt):
        raise Ungueltig("Erwartet: " + ", ".join(erlaubt))


def _text(daten, feld, laenge):
    w = daten.get(feld)
    if w is not None and not (isinstance(w, str) and len(w) <= laenge):
        raise _fehler(feld, f"Text bis {laenge} Zeichen.")
    return (w or "").strip() or None


@router.get("/api/bewegungen/monate")
def bewegungen_monate(request: Request, con=Depends(lesend)):
    """Je Monat und Währung, was ein- und ausging (Seite „Konten“)."""
    return monate(con, _filter(request))


@router.get("/api/bewegungen/vorschlaege")
def vorschlaege(konto: str, ab: str | None = None, con=Depends(lesend)):
    """Zeilen eines Bankkontos, deren Art nur vorgeschlagen ist (bis 500 je Seite), Zahl je Art und Zahl der bestätigten."""
    alle = _konten(con)
    if konto not in alle:
        raise NichtGefunden("Bankkonto nicht gefunden")
    aus = liste(con, {"konto": konto, "zustand": "vorschlag", "je_seite": HOECHSTENS, "ab": ab})
    n = alle[konto]["id"]
    return {**{k: aus[k] for k in ("bewegungen", "anzahl", "weiter")},
            "arten": dict(con.execute("""SELECT art, count(*) FROM kontobewegung WHERE konto = ? AND art_quelle = 'vorschlag' GROUP BY art
                                         ORDER BY art""", (n,)).fetchall()),
            "bestaetigt": con.execute("SELECT count(*) FROM kontobewegung WHERE konto = ? AND art_quelle = 'bestaetigt'", (n,)).fetchone()[0]}


def _ganz(x):
    return isinstance(x, int) and not isinstance(x, bool) and 0 < x < 2**53


@router.post("/api/bewegungen/bestaetigen")
def bestaetigen(daten: dict = Body(...), con=Depends(schreibend)):
    _nur(daten, ("ids", "arten", "neu", "von_hand", "zuruecknehmen", "konto"))
    ids, arten, neu, hand = daten.get("ids"), daten.get("arten"), daten.get("neu", {}), daten.get("von_hand", [])
    zurueck = daten.get("zuruecknehmen", False)
    if not isinstance(zurueck, bool):
        raise _fehler("zuruecknehmen", "ja oder nein.")
    if zurueck and ids is None and "konto" in daten:          # alle Bestätigungen eines Bankkontos
        alle = _konten(con)
        if not isinstance(daten["konto"], str) or daten["konto"] not in alle:
            raise NichtGefunden("Bankkonto nicht gefunden")
        ids = [r[0] for r in con.execute("SELECT id FROM kontobewegung WHERE konto = ? AND art_quelle = 'bestaetigt' LIMIT ?",
                                         (alle[daten["konto"]]["id"], HOECHSTENS))]
    if not (isinstance(ids, list) and len(ids) <= HOECHSTENS and all(map(_ganz, ids))):
        raise _fehler("ids", f"Liste mit höchstens {HOECHSTENS} Nummern.")
    for feld, je in (("arten", {} if arten is None else arten), ("neu", neu)):
        if not (isinstance(je, dict) and all(re.fullmatch("[0-9]{1,15}", k) and v in bewegungen.ARTEN for k, v in je.items())):
            raise _fehler(feld, "Je Kontobewegung eine bekannte Art.")
    if not (isinstance(hand, list) and all(map(_ganz, hand)) and len(ids) + len(neu) + len(hand) <= HOECHSTENS):
        raise _fehler("von_hand", f"Liste von Nummern, zusammen höchstens {HOECHSTENS}.")
    neu = {int(k): v for k, v in neu.items()}
    if neu.keys() & set(ids):
        raise _fehler("neu", "Eine Kontobewegung steht entweder in ids oder in neu.")
    if zurueck:
        aus = db.schreibe(con, lambda c: einordnung.zuruecknehmen(c, ids, hand))
    else:
        aus = db.schreibe(con, lambda c: einordnung.sammeln(c, ids, arten and {int(k): v for k, v in arten.items()}, neu))
    return {**aus, "datenstand": db.datenstand(con)}


@router.put("/api/bewegungen/{nummer}")
def bewegung_aendern(nummer: Nummer, daten: dict = Body(...), con=Depends(schreibend)):
    _nur(daten, ("art", "notiz", "grund"))
    if daten.get("art") is not None and daten["art"] not in bewegungen.ARTEN:
        raise _fehler("art", "Art unbekannt.")
    notiz, grund = _text(daten, "notiz", 1000), _text(daten, "grund", 200)

    def fn(c):
        z = c.execute("SELECT schluessel FROM kontobewegung WHERE id = ?", (nummer,)).fetchone()
        if z is None:
            raise NichtGefunden("Kontobewegung nicht gefunden")
        if "art" in daten:
            einordnung.von_hand(c, nummer, daten["art"], grund)
        if "notiz" in daten and z[0].startswith("hand:"):         # von Hand eingetragen: Die Notiz gehört zur Buchung, mit Verlauf
            kontobuchungen.aendern(c, int(z[0][5:]), {"notiz": notiz}, grund)
        elif "notiz" in daten:
            c.execute("UPDATE kontobewegung SET notiz = ? WHERE id = ?", (notiz, nummer))
    db.schreibe(con, fn)
    r = con.execute("SELECT * FROM kontobewegung WHERE id = ?", (nummer,)).fetchall()
    return {"bewegung": _zeilen(con, r, {b["id"]: b for b in _konten(con).values()})[0], "datenstand": db.datenstand(con)}


@router.get("/api/bewegungen/{nummer}/verlauf")
def bewegung_verlauf(nummer: Nummer, con=Depends(lesend)):
    if not con.execute("SELECT 1 FROM kontobewegung WHERE id = ?", (nummer,)).fetchone():
        raise NichtGefunden("Kontobewegung nicht gefunden")
    return {"verlauf": [{**dict(r), "erstellt": r["erstellt"] + "Z"} for r in con.execute(
        """SELECT art_alt, quelle_alt, art_neu, quelle_neu, grund, erstellt FROM kontobewegung_verlauf WHERE bewegung_id = ?
           ORDER BY id DESC LIMIT 50""", (nummer,))]}


@router.get("/api/kontoregeln")
def regeln(con=Depends(lesend)):
    return {"regeln": [{"id": r["id"], "muster": r["muster"], "konto": r["konto"] and bewegungen.kennung(r["konto"]), "richtung": r["richtung"],
                        "art": r["art"], "treffer": r["treffer"], "angelegt": r["angelegt"] + "Z"} for r in con.execute(
        """SELECT r.*, (SELECT count(*) FROM kontobewegung b WHERE b.regel_id = r.id) treffer FROM kontoregel r ORDER BY r.id DESC""")]}


@router.post("/api/kontoregeln")
def regel_anlegen(daten: dict = Body(...), vorschau: Nummer = 0, con=Depends(schreibend)):
    _nur(daten, ("muster", "konto", "richtung", "art"))
    muster = _text(daten, "muster", 100)
    if len(bewegungen.suchform(muster)) < 3:
        raise _fehler("muster", "Mindestens drei Zeichen.")
    if daten.get("art") not in bewegungen.ARTEN:
        raise _fehler("art", "Art unbekannt.")
    if daten.get("richtung") not in (None, "ein", "aus"):
        raise _fehler("richtung", "ein oder aus.")
    alle, konto = _konten(con), daten.get("konto")
    if konto is not None and (not isinstance(konto, str) or alle.get(konto, {}).get("umfang") != "alle"):
        raise NichtGefunden("Bankkonto nicht gefunden")
    regel = {"muster": muster, "konto": alle[konto]["id"] if konto else None, "richtung": daten.get("richtung"), "art": daten["art"]}
    n = einordnung.treffer(con, regel)
    if vorschau:
        return {"treffer": n, "datenstand": db.datenstand(con)}
    rid = db.schreibe(con, lambda c: einordnung.regel_anlegen(c, regel))
    return {"id": rid, "treffer": n, "datenstand": db.datenstand(con)}


@router.delete("/api/kontoregeln/{nummer}")
def regel_loeschen(nummer: Nummer, con=Depends(schreibend)):
    db.schreibe(con, lambda c: einordnung.regel_loeschen(c, nummer))
    return {"datenstand": db.datenstand(con)}


# --- Bankkonten ---

def _bankkonto(con, konto, zeilen=None, vorschlaege=None):
    """Ein Bankkonto (Id) für die API; das Depot kommt aus der Zuordnung seiner Nummer (alle Währungskonten einer Nummer
    gehören demselben Depot)."""
    r = con.execute("SELECT * FROM bankkonto WHERE id = ?", (konto,)).fetchone()
    zu = (db.einstellung(con, "verrechnungskonten", {}) or {}).get(r["nummer"])
    k = saldenkette.kette(con, konto)
    if zeilen is None:
        zeilen, vorschlaege = con.execute("SELECT count(*), coalesce(sum(art_quelle = 'vorschlag'), 0) FROM kontobewegung WHERE konto = ?",
                                          (konto,)).fetchone()
    return {"id": bewegungen.kennung(konto), "nummer": depots.anzeige(r["nummer"], r["name"]), "waehrung": r["waehrung"], "name": r["name"],
            "ohne_nummer": depots.ohne_nummer(r["nummer"]),
            "von_hand": con.execute("SELECT count(*) FROM kontobuchung WHERE konto = ? AND aktiv = 1", (konto,)).fetchone()[0],
            "depot": zu or None, "zuordnung": depots.zuordnung_kennung(con, r["nummer"]), "umfang": r["umfang"], "ausgeblendet": r["ausgeblendet"] and r["ausgeblendet"] + "Z", "zeilen": zeilen,
            "auszuege": con.execute("SELECT count(*) FROM kontoauszug WHERE konto = ?", (konto,)).fetchone()[0],
            "abdeckung": {"von": k["von"], "bis": k["bis"]}, "bereiche": k["bereiche"],
            "luecken": [{"art": lu["art"], "von": lu["von"], "bis": lu["bis"], "sprung": _geld(lu["sprung_kw"]),
                         "dokument_id": lu.get("dokument")} for lu in k["luecken"]],
            "hinweise": [{"art": v["art"], "von": v["von"], "bis": v["bis"], "dokumente": v["dokumente"]} for v in k["vermerke"]],
            "vorschlaege": vorschlaege,
            "bestaetigt": con.execute("SELECT count(*) FROM kontobewegung WHERE konto = ? AND art_quelle = 'bestaetigt'", (konto,)).fetchone()[0]}


@router.get("/api/bankkonten")
def bankkonten(con=Depends(lesend)):
    je = {n: (z, v) for n, z, v in con.execute("""SELECT konto, count(*), coalesce(sum(art_quelle = 'vorschlag'), 0) FROM kontobewegung
                                                  GROUP BY konto""")}
    liste_ = [_bankkonto(con, n, *je.get(n, (0, 0))) for (n,) in con.execute("SELECT id FROM bankkonto ORDER BY nummer, waehrung")]
    return {"bankkonten": liste_, "anzahl": len(liste_), "fehlende_auszuege": _fehlende(con)}


def _fehlende(con):
    """Auszüge, deren Umsätze fehlen und die in keiner Kette stehen (während eines Laufs ohne die, die noch drankommen); die
    eines ausgeblendeten Bankkontos nicht."""
    konten = {(b["nummer"], b["waehrung"]): b for b in _konten(con).values()}
    laeuft = nachtragen.faellig(con)
    aus = []
    for x in bewegungen.nicht_erfasst(con):
        b = konten.get((x["nummer"], x["waehrung"]))
        if (b and b["umfang"] == "aus") or (laeuft and x["grund"] == "steht_aus"):
            continue
        aus.append({"dokument_id": x["dokument_id"], "grund": x["grund"], "nummer": x["nummer"] and depots.maskiert(x["nummer"]),
                    "waehrung": x["waehrung"], "bankkonto": bewegungen.kennung(b["id"]) if b else None, "von": x["von"], "bis": x["bis"],
                    "frage": con.execute("""SELECT min(id) FROM pruefpunkt WHERE dokument_id = ? AND status = 'offen'
                                            AND art IN ('unbekanntes_layout', 'rechenprobe', 'doppelt_verdacht')""", (x["dokument_id"],)).fetchone()[0]})
    return aus


def _auszuege(c, konto):
    """(Dokumente der Auszüge dieses Kontos, auch der nicht erfassten, Zahl derer mit Buchungsbezug, auch über eine Fassung, Zahl
    der Auszüge dieser Nummer ohne gelesene Währung, die bleiben). Ein Auszug ohne Währung gehört nur dann dazu, wenn kein anderes
    sichtbares Bankkonto dieselbe Nummer hat."""
    nummer, waehrung = c.execute("SELECT nummer, waehrung FROM bankkonto WHERE id = ?", (konto,)).fetchone()
    allein = not c.execute("SELECT 1 FROM bankkonto WHERE nummer = ? AND id <> ? AND umfang = 'alle'", (nummer, konto)).fetchone()
    fehlend = [x for x in bewegungen.nicht_erfasst(c) if x["nummer"] == nummer]
    ohne = [x["dokument_id"] for x in fehlend if x["waehrung"] is None]
    doks = sorted({d for (d,) in c.execute("SELECT dokument_id FROM kontoauszug WHERE konto = ?", (konto,))}
                  | {x["dokument_id"] for x in fehlend if x["waehrung"] == waehrung} | set(ohne if allein else ()))
    gebucht = sum(1 for d in doks if c.execute("""SELECT 1 FROM beleg_bezug WHERE dokument_id = ? OR dokument_id IN
                                                  (SELECT id FROM dokument WHERE fassung_von = ?) LIMIT 1""", (d, d)).fetchone())
    return doks, gebucht, 0 if allein else len(ohne)


HOECHSTENS_ABGLEICH = 200          # so viele Einträge je Liste nennt der Abgleich einzeln, die Anzahl gilt für alle


@router.get("/api/bankkonten/{kennung}/abgleich")
def bankkonto_abgleich(kennung: str, con=Depends(lesend)):
    """Buchungen ohne Kontozeile, Wertpapierzeilen ohne Buchung und abweichende Beträge eines Bankkontos; nur Anzeige."""
    alle = _konten(con)
    if kennung not in alle or alle[kennung]["umfang"] != "alle":
        raise NichtGefunden("Bankkonto nicht gefunden")
    k = alle[kennung]
    a = kontoabgleich.abgleich(con, k["id"])
    ohne, zeilen, abw = (a[x][:HOECHSTENS_ABGLEICH] for x in ("ohne_zeile", "zeilen_ohne_buchung", "abweichungen"))
    ids = sorted({*ohne, *(b for x in abw for b in x["buchungen"])})
    buchungen = {r["id"]: r for r in con.execute(f"""SELECT u.id, u.art, u.datum, u.netto_ct, u.depot_id, p.isin, p.name FROM buchung u
        LEFT JOIN papier p ON p.id = u.papier_id WHERE u.id IN ({','.join('?' * len(ids))})""", ids)}

    def buchung(b):
        r = buchungen[b]
        kauf = r["art"] in kontoabgleich.ZUGANG
        return {"buchung_id": b, "art": r["art"], "datum": r["datum"], "valuta": a["valuta"].get(b), "depot": r["depot_id"], "isin": r["isin"],
                "name": r["name"], "betrag": (-1 if kauf else 1) * r["netto_ct"] / 100, "waehrung": "EUR"}
    alle_z = sorted({*zeilen, *(z for x in abw for z in x["bewegungen"])})
    rows = con.execute(f"SELECT * FROM kontobewegung WHERE id IN ({','.join('?' * len(alle_z))})", alle_z).fetchall()
    je_zeile = {z["id"]: z for z in _zeilen(con, rows, {k["id"]: k})}
    return {"bankkonto": kennung, "waehrung": k["waehrung"], "mit_zeile": a["mit_zeile"],
            "anzahl": {x: len(a[x]) for x in ("ohne_zeile", "zeilen_ohne_buchung", "abweichungen")},
            "ohne_zeile": [buchung(b) for b in ohne],
            "zeilen_ohne_buchung": [je_zeile[i] for i in zeilen],
            "abweichungen": [{"buchungen": [buchung(b) for b in x["buchungen"]], "bewegungen": [je_zeile[z] for z in x["bewegungen"]],
                              "betrag_buchung": _geld(x["betrag_buchung_kw"]), "betrag_zeilen": _geld(x["betrag_zeilen_kw"]),
                              "differenz": _geld(x["differenz_kw"])} for x in abw]}


@router.put("/api/bankkonten/{kennung}")
def bankkonto_aendern(kennung: str, request: Request, daten: dict = Body(...), vorschau: Nummer = 0, con=Depends(schreibend)):
    if not isinstance(daten, dict) or set(daten) - {"name", "umfang", "auszuege_loeschen"}:
        raise Ungueltig("Erwartet: name, umfang, auszuege_loeschen")
    if "umfang" in daten and daten["umfang"] not in ("alle", "aus"):
        raise _fehler("umfang", "alle oder aus.")
    if "name" in daten and not (daten["name"] is None or (isinstance(daten["name"], str) and len(daten["name"].strip()) <= 60)):
        raise _fehler("name", "Text bis 60 Zeichen.")
    if "auszuege_loeschen" in daten and not isinstance(daten["auszuege_loeschen"], bool):
        raise _fehler("auszuege_loeschen", "ja oder nein.")
    alle = _konten(con)
    if kennung not in alle:
        raise NichtGefunden("Bankkonto nicht gefunden")
    konto, umfang = alle[kennung]["id"], alle[kennung]["umfang"]
    if "name" in daten and depots.ohne_nummer(alle[kennung]["nummer"]) and not (daten["name"] or "").strip():
        raise _fehler("name", "Ein Bankkonto ohne Nummer braucht einen Namen.")
    ziel = daten.get("umfang", umfang)
    loeschen = bool(daten.get("auszuege_loeschen"))
    if loeschen and ziel != "aus":
        raise _fehler("auszuege_loeschen", "Nur für ein ausgeblendetes Bankkonto.")
    if vorschau:
        geloescht = bewegungen.ausblenden(con, konto, vorschau=True) if ziel == "aus" and umfang == "alle" else \
            {"zeilen": 0, "eigene_angaben": 0, "regeln": 0}
        doks, gebucht, ohne = _auszuege(con, konto)
        return {"bankkonto": _bankkonto(con, konto), "geloescht": {**geloescht, "dokumente": len(doks) if loeschen else 0},
                "auszuege": {"anzahl": len(doks), "loeschbar": not gebucht, "gebucht": gebucht, "ohne_waehrung": ohne}, "datenstand": db.datenstand(con)}

    def fn(c):
        if "name" in daten:
            c.execute("UPDATE bankkonto SET name = ? WHERE id = ?", ((daten["name"] or "").strip() or None, konto))
        geloescht = {"zeilen": 0, "eigene_angaben": 0, "regeln": 0, "dokumente": 0}
        if ziel == "aus" and umfang == "alle":
            geloescht.update(bewegungen.ausblenden(c, konto))
        elif ziel == "alle" and umfang == "aus":
            bewegungen.einblenden(c, konto)
        pfade = []
        if loeschen:
            doks, gebucht, _ = _auszuege(c, konto)
            if gebucht:
                raise Konflikt(f"{gebucht} Auszüge dieses Bankkontos hängen an Buchungen und werden nicht gelöscht.",
                               grund="dokument_gebucht", anzahl=gebucht)
            for d in doks:
                ids, p = annahme.loeschen_in(c, d)
                geloescht["dokumente"] += 1
                pfade += p
        return geloescht, pfade
    geloescht, pfade = db.schreibe(con, fn)
    for p in pfade:
        (belege(nutzer(request)) / p).unlink(missing_ok=True)
    return {"bankkonto": _bankkonto(con, konto), "geloescht": geloescht, "datenstand": db.datenstand(con)}
