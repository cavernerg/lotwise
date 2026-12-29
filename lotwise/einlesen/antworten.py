"""Antworten auf Prüfpunkte (api_formate 6). Jede Antwort wirkt über Buchungen, Korrekturen oder Zuordnungen und
läuft in einer Transaktion; danach versuchen die wartenden Belege es erneut (Papier angelegt, Depot zugeordnet …).

Ergänzung des Einlesens: `unbekanntes_layout` mit Unterart `neues_depot`/`neues_konto` hat die Antworten `depot_neu`
({name?}), `depot_zu` ({depot}) und `ignorieren`."""
import json
import sqlite3
from decimal import Decimal as D

from lotwise import db
from lotwise.einlesen import (annahme, buchen_aus_extrakt as bx, depots, fragliche, gegenwerte, konto, kontobuchungen, pruefliste, selbst, selbst_zuordnen,
                              uebertraege, von_hand, von_selbst, zweimal)
from lotwise.kern import buchen, verknuepfen
from lotwise.kern.ableitung import bestand
from lotwise.kern.buchen import Konflikt, Regelverstoss, Ungueltig, zitat
from lotwise.kern.regeln import zu_lang
from lotwise.kurse import festlegung, herkunft, regeln, rueckweg, splits, stammdaten
from lotwise.zahlen import geld_text

PAPIERFELDER = ("isin", "wkn", "bankname", "name", "land", "art", "anlageklasse", "branche", "basiswert", "waehrung", "kursquelle",
                "symbol", "boerse", "notiz")
KENNUNG_TYPEN = ("isin", "wkn", "symbol", "anrecht", "name")


def _objekt(werte, name):
    v = (werte or {}).get(name)
    if not isinstance(v, dict):
        raise Regelverstoss(f"{name} fehlt.", {name: "Pflichtfeld"})
    return v


def _bid(werte, name="buchung_id"):
    v = (werte or {}).get(name)
    if isinstance(v, bool) or not isinstance(v, int):
        raise Regelverstoss("Buchung fehlt.", {name: "Pflichtfeld"})
    return v


TEILSTORNO_FELDER = ("stueck", "brutto", "stueckzinsen", "gebuehren", "steuern", "netto", "betrag_fw_brutto", "betrag_fw_netto")


def _storno_gleich(c, b, bid):
    """„gehört zu“ hebt die ganze Buchung auf: nur bei gleicher Stückzahl und gleichem Betrag."""
    o = buchen.als_api(c, bid)
    if b is None or any(D(str(o.get(f) or 0)).copy_abs() != D(str(b.get(f) or 0)).copy_abs() for f in ("stueck", "netto")):
        raise Regelverstoss("Storno und Buchung haben andere Stückzahl oder Beträge; für einen Teil „Teil storniert“ wählen.",
                            {"buchung_id": "passt nicht"})


def _teil_storniert(c, dok, extrakt_id, position, b, bid, grund, trotzdem=False):
    """Storno eines Teils (z. B. einer Teilausführung in einer gesammelten Buchung): die Buchung wird um genau die Werte des
    Stornos verringert, in jedem Feld, als Korrektur mit Verlauf; der Stornobeleg bestätigt sie."""
    o = buchen.als_api(c, bid)
    if b is None or any(o.get(k) != b.get(k) for k in ("art", "depot", "isin")):
        raise Regelverstoss("Storno und Buchung passen nicht zusammen (Art, Depot oder Papier).", {"buchung_id": "passt nicht"})
    # Ein zweites Storno mit gleichem Datum, gleicher Stückzahl und gleichem Betrag auf dieselbe Buchung
    # ist ein Verdacht auf denselben Beleg, nie still angerechnet
    ich = bx.jungster_extrakt(c, dok)[1] or {}
    iv = (ich.get("vorgaenge") or [{}])[0]
    merkmal = lambda e_, v_: (e_.get("belegdatum") or v_.get("datum"), D(str(v_.get("stueck") or 0)),
                              D(str(v_.get("endbetrag") or v_.get("netto") or 0)).copy_abs())
    for (ander,) in c.execute("SELECT dokument_id FROM beleg_bezug WHERE buchung_id = ? AND rolle = 'bestaetigung' AND dokument_id <> ?",
                              (bid, dok)).fetchall():
        x = bx.jungster_extrakt(c, ander)[1] or {}
        xv = (x.get("vorgaenge") or [{}])[0]
        if xv.get("storno") and not trotzdem and merkmal(x, xv) == merkmal(ich, iv):
            raise Konflikt(f"Dasselbe Storno (Datum, Stück, Betrag) ist schon angerechnet (Dokument {ander}). Ist es nur eine weitere "
                           "Fassung: diesen Beleg ignorieren; wirklich ein zweites Storno: mit „trotzdem“.",
                           grund="doppelt_verdacht", dokument_id=ander)
    # Regel: verringert wird, was Buchung und Storno beide haben; Stück und Netto in EUR sind Pflicht.
    # Nennt der Storno ein Feld, das die Buchung nicht hat, bleibt es leer und steht im Verlauf; hat die Buchung ein Feld,
    # das der Storno nicht nennt, wird gefragt statt geraten. Nie negativ.
    leer = lambda x: x is None or D(str(x)) == 0
    for f in ("stueck", "netto"):
        if leer(b.get(f)) or leer(o.get(f)):
            raise Regelverstoss("Für „Teil storniert“ brauchen Buchung und Storno Stückzahl und Netto in EUR.", {f: "fehlt"})
    offen_ = [f for f in TEILSTORNO_FELDER if not leer(o.get(f)) and leer(b.get(f))]
    if offen_:
        raise Konflikt("Die Buchung hat Werte, die das Storno nicht nennt (" + ", ".join(offen_) + "); bitte von Hand verringern "
                       "oder die Buchung korrigieren.", grund="storno_ohne_feld", felder_offen=offen_)
    neu, ohne = {}, []
    for f in TEILSTORNO_FELDER:
        if leer(b.get(f)):
            continue
        if leer(o.get(f)):
            ohne.append(f)                         # nennt nur das Storno: bleibt leer, steht im Verlauf
            continue
        alt, weg = D(str(o[f])), D(str(b[f])).copy_abs()
        rest = alt - weg if alt >= 0 else alt + weg
        if (rest < 0 <= alt) or (rest > 0 >= alt) or (f == "stueck" and rest <= 0):
            raise Regelverstoss("Das Storno ist größer als die Buchung; dann „gehört zu“ oder von Hand.", {f: "zu groß"})
        neu[f] = bx._txt(rest)
    if ohne:
        text = "Teil storniert; nur im Storno, in der Buchung leer: " + ", ".join(ohne)
        neu["notiz"] = buchen.notiz_dazu(o.get("notiz"), text)
    buchen.korrigieren(c, bid, neu, grund)
    c.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, extrakt_id, position, rolle) VALUES (?,?,?,?, 'bestaetigung')",
              (bid, dok, extrakt_id, position))
    c.execute("UPDATE dokument SET zustand = 'gebucht' WHERE id = ?", (dok,))
    return [bid]


def _beleg(c, p):
    """(dokument_id, extrakt_id, position, buchung in API-Form) des Prüfpunkts."""
    daten = json.loads(p["daten"]) if p["daten"] else {}
    dok = p["dokument_id"]
    extrakt_id, e = bx.jungster_extrakt(c, dok) if dok else (None, None)
    b = daten.get("buchung")
    if b is None and e and e.get("vorgaenge") and dok:
        try:
            b = bx.buchung_aus(c, e, e["vorgaenge"][0], depots.depot_zu(c, e.get("depot_nummer")))
        except (bx.Problem, bx.Ignoriert, KeyError):
            b = None          # Papier noch unbekannt u. Ä.; Antworten, die Belegwerte brauchen, scheitern dann mit 422
    return dok, extrakt_id, daten.get("position"), b, daten


def _eigener_tag(c, p, werte):
    """Ein Tag, den der Nutzer selbst nennt: nicht in der Zukunft und nicht vor dem ersten Kauf des Papiers."""
    import datetime as dt
    tag = (werte or {}).get("datum")
    if not tag:
        raise Regelverstoss("Bitte einen Tag wählen.", {"datum": "Pflichtfeld"})
    try:
        buchen._datum(tag)
    except ValueError as e:
        raise Regelverstoss("Bitte einen Tag wählen.", {"datum": str(e)}) from None
    if tag > dt.date.today().isoformat():
        raise Regelverstoss("Der Tag liegt in der Zukunft.", {"datum": "liegt in der Zukunft"})
    if tag < "1900":
        raise Regelverstoss("Der Tag liegt vor 1900.", {"datum": "liegt vor 1900"})
    b = buchen.als_api(c, p["buchung_id"])
    erster = c.execute("""SELECT min(datum) FROM buchung WHERE aktiv = 1 AND papier_id = ? AND depot_id = ? AND id <> ?
                          AND art IN ('kauf','einlieferung','wahldividende','bezug','abspaltung')""", (p["papier_id"], b["depot"], b["id"])).fetchone()[0]
    if erster and erster <= b["datum"] and tag < erster:        # neue Stücke auf ein Papier, das es im Depot noch nicht gab
        raise Regelverstoss("An dem Tag hattest du das Papier noch nicht.", {"datum": "vor dem ersten Kauf am " + dt.date.fromisoformat(erster).strftime("%d.%m.%Y")})
    return {"datum": tag}


def _eigener_betrag(c, bid, werte):
    """Betrag aus einem Betragsfeld (ohne Vorzeichen) mit dem Vorzeichen, das die Buchung hat."""
    v = (werte or {}).get("netto")
    if v is None:
        raise Regelverstoss("Wert fehlt.", {"netto": "Pflichtfeld"})
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not v > 0:
        raise Regelverstoss("Der Betrag muss größer als 0 sein.", {"netto": "Zahl größer 0"})
    return {"netto": -v if (buchen.als_api(c, bid)["netto"] or 0) < 0 else v}


def _betrag(c, p, daten, dok, extrakt_id, position, werte, grund):
    """Konto und Buchung nennen verschiedene Beträge: Es gilt der genannte, als Korrektur; die Kontobewegung bestätigt die Buchung."""
    from lotwise.einlesen import quelle
    bid = next(iter(quelle.buchungen(c, p, daten)), None)
    if bid is None:
        raise Konflikt("Zu dieser Zahlung gibt es keine Buchung mehr.", grund="keine_buchung")
    buchen.korrigieren(c, bid, _eigener_betrag(c, bid, werte), grund)
    if dok and position is not None:
        c.execute("""INSERT OR IGNORE INTO beleg_bezug(buchung_id, dokument_id, extrakt_id, position, rolle)
                     VALUES (?,?,?,?, 'bestaetigung')""", (bid, dok, extrakt_id, position))
    return [bid]


def _hand(c, buchung, kurs_eur=None):
    if not isinstance(buchung, dict):
        raise Regelverstoss("buchung fehlt.", {"buchung": "Pflichtfeld"})
    return buchen.anlegen(c, {**buchung, "quelle": "hand"}, kurs_eur=kurs_eur)


def _ergebnis_buchungen(r):
    """Keine Sackgasse: entsteht dabei eine neue Frage (passende Buchung gefunden), ist sie die Antwort."""
    return r["buchungen"]


def _vorschlag_buchung(c, p, daten):
    """Vorschlag des Kontoauszugs (leser_kontoauszug._vorschlag) als Buchung; unvollständig -> 422 (andere Art wählen)."""
    v, u = daten.get("vorschlag") or {}, daten.get("umsatz") or {}
    from lotwise.einlesen.vorschlaege import unklare_gutschrift
    if unklare_gutschrift(daten):
        raise Regelverstoss("Der Auszug nennt die Art der Gutschrift nicht; bitte die Art selbst wählen.", {"antwort": "andere_art"})
    pid = p["papier_id"] or konto._papier_der_zeile(c, u)   # Papier erst nach der Frage angelegt: aus ISIN/WKN der Zeile
    if v.get("art") == "barausgleich":       # Spitze bar ausgeglichen: Ertrag des Stammpapiers, nie ein eigenes Papier
        from lotwise.einlesen import papiervorschlag
        zugeordnet = c.execute("SELECT 1 FROM papier_kennung WHERE typ = 'anrecht' AND papier_id = ? AND kennung IN (?, ?)",
                               (pid, u.get("isin"), u.get("wkn"))).fetchone()     # die Kennung geht dem Namen vor
        if not zugeordnet and (pid is None or papiervorschlag.recht(c, u.get("name") or "")["recht"]):
            stamm = papiervorschlag.stammpapier(c, u.get("name") or "")
            pid = buchen.papier_id(c, stamm) if stamm else None
    isin = c.execute("SELECT isin FROM papier WHERE id = ?", (pid,)).fetchone()[0] if pid else None
    tag, betrag, depot = u.get("buchungstag") or daten.get("tag"), u.get("betrag"), daten.get("depot")
    stueck = v.get("stueck") or u.get("stueck")
    art = {"knock_out": "knockout", "barausgleich": "dividende", "kapitalrueckzahlung": "kapitalrueckzahlung",
           "rueckzahlung": "rueckzahlung", "bezug": "bezug", "entgelt": "gebuehr", "steuer": "steuer"}.get(v.get("art"))
    if stueck is None and art in ("knockout", "rueckzahlung") and pid and depot and tag:   # nur hier ist es der ganze Bestand
        n = bestand(c, depot, pid, tag)
        stueck = str(D(n) / 10**6) if n else None
    if betrag is not None:          # Konto in Fremdwährung: in Euro zum EZB-Kurs des Tages
        waehrung = konto.waehrung_der_zeile(c, p["dokument_id"], daten)
        if waehrung is None:
            raise Konflikt("Die Währung der Zahlung ist nicht bekannt; bitte die Art und den Betrag in Euro selbst angeben.", grund="keine_waehrung")
        try:
            betrag = format(konto.in_euro(c, betrag, waehrung, tag), "f")
            if v.get("restwert"):
                v = {**v, "restwert": format(konto.in_euro(c, v["restwert"], waehrung, tag), "f")}
        except bx.Problem:
            raise Konflikt("Für die Währung des Kontos fehlt der EZB-Kurs dieses Tages.", grund="kein_kurs") from None
    b = {"art": art, "depot": depot, "isin": isin, "datum": tag}
    if art in ("knockout", "verkauf", "rueckzahlung"):
        b.update(stueck=stueck, netto=v.get("restwert") or betrag)
    elif art == "bezug":
        b.update(stueck=stueck, netto=str(abs(D(betrag))) if betrag else None, kurs=float(v["kurs"]) if v.get("kurs") else None)
    else:
        b.update(netto=betrag)
    b = {k: x for k, x in b.items() if x is not None}
    if art is None or not isin or buchen.aus_api(c, {**b, "quelle": "import"})[1]:
        raise Regelverstoss("Der Vorschlag reicht zum Buchen nicht; bitte die Art und Werte selbst angeben.", {"antwort": "andere_art"})
    return b


def _gegen_vorhandene(c, b, dok, extrakt_id, position):
    """Vor „wie Vorschlag buchen“ auf vorhandene Buchungen prüfen."""
    if dok:
        return _ergebnis_buchungen(bx.beleg_buchen(c, b, dok, extrakt_id, position, gegen="alle"))
    zeile, fehler = buchen.aus_api(c, {**b, "quelle": "hand"})
    if fehler:
        raise Regelverstoss("Buchung unvollständig oder falsch.", fehler)
    from lotwise.kern import kandidaten
    if [t for t in kandidaten.suche(c, {**zeile, "id": None}, "alle") if t["stufe"] == "passt"]:
        raise Konflikt("Es gibt schon eine passende Buchung.", grund="doppelt")
    return [_hand(c, b)]


def _papier_anlegen(c, p, daten, werte):
    neu = _objekt(werte, "papier")
    fehler = {k: "unbekanntes Feld" for k in neu if k not in PAPIERFELDER}
    fehler.update({k: "Text erwartet" for k, x in neu.items() if x is not None and not isinstance(x, str)})
    fehler.update(zu_lang({k: x for k, x in neu.items() if k not in fehler}))
    fehler.update(stammdaten.pruefe({k: v for k, v in neu.items() if k not in fehler and k in ("art", "anlageklasse", "waehrung", "symbol")}))
    isin = neu.get("isin") or daten.get("isin") or daten.get("wkn")
    if "isin" not in fehler:
        fehler.update(stammdaten.kennung_fehler(isin))
    if fehler:
        raise Regelverstoss("Papier unvollständig oder falsch.", fehler)
    w = {"name": daten.get("bankname") or isin, "kursquelle": "yahoo" if neu.get("symbol") else "bank",
         "bankname": daten.get("bankname"), "wkn": daten.get("wkn"), **{k: x for k, x in neu.items() if x is not None}, "isin": isin}
    if buchen.papier_id(c, isin, index=True) is not None:
        raise Konflikt("Papier gibt es schon.")
    pid = c.execute(f"INSERT INTO papier({','.join(w)}) VALUES ({','.join('?' * len(w))})", list(w.values())).lastrowid
    for k in {daten.get("isin"), daten.get("wkn")} - {None, isin}:
        c.execute("INSERT OR IGNORE INTO papier_kennung(kennung, typ, papier_id) VALUES (?,?,?)",
                  (k, "wkn" if k == daten.get("wkn") else "isin", pid))
    return pid


def _kennung_von(c, daten, werte):
    ziel, typ = (werte or {}).get("isin"), (werte or {}).get("typ", "isin")
    pid = buchen.papier_id(c, ziel) if isinstance(ziel, str) else None
    if pid is None or typ not in KENNUNG_TYPEN:
        raise Regelverstoss("Papier oder Typ unbekannt.", {"isin": "unbekannt"} if pid is None else {"typ": "unbekannt"})
    for k in (daten.get("isin"), daten.get("wkn")):
        if k:
            c.execute("INSERT OR IGNORE INTO papier_kennung(kennung, typ, papier_id) VALUES (?,?,?)",
                      (k, typ if k == daten.get("isin") else "wkn", pid))
    return pid


def _abgleich_quittieren(c, p):
    """Quittiert alle Stichtage, die die Frage umfasst (zusammengefasste Frage), sonst den einen."""
    _, depot, stichtag, pid = p["schluessel"].split(":")
    tage = json.loads(p["daten"] or "{}").get("stichtage") or [stichtag]
    for tag in tage:
        c.execute("UPDATE abgleich SET status = 'quittiert' WHERE depot_id = ? AND stichtag = ? AND papier_id = ? AND status = 'abweichung'",
                  (depot, tag, int(pid)))


def _kurstag(tag):
    """Tag eines Kurses von Hand: frühestens 1970, höchstens heute (wie POST /api/kurse)."""
    import datetime as dt
    try:
        ok = isinstance(tag, str) and "1970-01-01" <= dt.date.fromisoformat(tag).isoformat() == tag <= dt.date.today().isoformat()
    except ValueError:
        ok = False
    if not ok:
        raise Regelverstoss("Diesen Tag gibt es für einen Kurs nicht.", {"tag": "frühestens 1970, höchstens heute"})
    return tag


def _kurs(c, p, daten, antwort, werte):
    if antwort in festlegung.ANTWORTEN:
        return festlegung.wirken(c, p, daten, antwort)
    tag = daten.get("tag") or daten.get("stichtag")
    if antwort == "handkurs" and (werte or {}).get("tag") is not None:       # der Nutzer nennt den Tag selbst
        tag = _kurstag(werte["tag"])
    if not tag or not p["papier_id"]:
        raise Regelverstoss("Zu dieser Frage gehört kein Kurstag.", {"antwort": "nicht möglich"})
    if antwort == "handkurs" and (werte or {}).get("bankkurse") is True:
        # die Kurse der Bank an allen genannten Stichtagen als Handkurse (gehen der Quelle vor)
        n = 0
        for t in daten.get("stichtage") or [tag]:
            r = c.execute("""SELECT kurs, kurs_waehrung FROM bestand_bank WHERE papier_id = ? AND stichtag = ? AND kurs > 0
                             AND kurs_waehrung IS NOT NULL ORDER BY dokument_id DESC LIMIT 1""", (p["papier_id"], t)).fetchone()
            if r:
                c.execute("""INSERT OR REPLACE INTO kurs(papier_id, datum, quelle, kurs, waehrung, status, grund)
                             VALUES (?,?, 'hand', ?,?, 'ok', 'Bankkurs, Antwort Prüfliste')""", (p["papier_id"], t, float(r[0]), r[1]))
                n += 1
        if not n:
            raise Regelverstoss("An diesen Tagen nennt kein Depotauszug einen Kurs.", {"bankkurse": "nicht möglich"})
        from lotwise.abgleich import bank      # dazwischen die Kurse der Quelle je Zeitraum auf Bankniveau, ohne Sprünge
        bank.faktor_je_zeitraum(c, p["papier_id"], daten.get("stichtage") or [tag])
        return
    if antwort == "handkurs":
        k = (werte or {}).get("kurs")
        if not regeln.handkurs_ok(k):
            raise Regelverstoss("Kurs fehlt.", {"kurs": "Zahl größer 0"})
        w = c.execute("SELECT waehrung FROM papier WHERE id = ?", (p["papier_id"],)).fetchone()[0]
        c.execute("INSERT OR REPLACE INTO kurs(papier_id, datum, quelle, kurs, waehrung, status, grund) VALUES (?,?, 'hand', ?,?, 'ok', ?)",
                  (p["papier_id"], tag, float(k), w, "Antwort Prüfliste"))
    elif p["unterart"] == herkunft.UNTERART:      # die fraglichen Kurse sind nicht gespeichert; die vorhandenen bleiben, wie sie sind
        herkunft.beantwortet(c, p["papier_id"], daten, antwort)
    else:                         # zusammengefasste Frage: für alle genannten Stichtage; bleibt auch beim nächsten Kurslauf
        tage, getroffen = daten.get("stichtage") or [tag], 0
        ohne = [t for t in tage if not _hat_kurs(c, p["papier_id"], t)]
        for t in tage:
            getroffen += c.execute("UPDATE kurs SET status = ?, grund = 'pruefliste' WHERE papier_id = ? AND datum = ? AND quelle <> 'hand'",
                                   ("ok" if antwort == "kurs_ok" else "gesperrt", p["papier_id"], t)).rowcount
        # nach dem Zurücknehmen einer Währung: Der nächste Abruf brächte den Kurs ungesperrt
        if (antwort == "sperren" and (ohne or not getroffen)) or (antwort == "kurs_ok" and len(ohne) == len(tage)):
            raise Konflikt("Der Kurs ist noch nicht wieder da. Es ist nichts geschehen. Antworte nach dem nächsten Abruf.", grund="kurs_fehlt")


def _hat_kurs(c, pid, tag) -> bool:
    """Ein Kurs am Tag selbst, oder der Tag hatte keinen Handel: Kurse gibt es kurz davor und kurz danach."""
    return bool(c.execute("""SELECT EXISTS (SELECT 1 FROM kurs WHERE papier_id = :p AND datum = :t)
                             OR (EXISTS (SELECT 1 FROM kurs WHERE papier_id = :p AND datum < :t AND datum >= date(:t, '-7 days'))
                                 AND EXISTS (SELECT 1 FROM kurs WHERE papier_id = :p AND datum > :t AND datum <= date(:t, '+7 days')))""",
                          {"p": pid, "t": tag}).fetchone()[0])


def _dokument(c, dok, zustand, grund=None):
    if dok:
        c.execute("UPDATE dokument SET zustand = ?, grund = ? WHERE id = ? AND fassung_von IS NULL", (zustand, grund, dok))


class _TeilBeantwortet(Exception):
    """Antwort galt nur einem Teil der Zeilen: die Frage bleibt offen."""


def _ohne_papier(c, p, antwort, werte):
    werte = werte or {}
    nur = werte.get("zeilen")
    if nur is not None and (not isinstance(nur, list) or not all(isinstance(x, list) and len(x) == 2 for x in nur)):
        raise Regelverstoss("zeilen als Liste von [dokument_id, position] erwartet.", {"zeilen": "Liste"})
    if antwort == "depot_zu":
        depot = werte.get("depot")
        if not isinstance(depot, str) or not c.execute("SELECT 1 FROM depot WHERE id = ?", (depot,)).fetchone():
            raise Regelverstoss("Depot fehlt oder unbekannt.", {"depot": "Pflichtfeld"})
    else:
        depot = "ignoriert"
    zeilen, rest = konto.entscheiden_ohne_papier(c, p, depot, nur)
    ids = []
    for dok, pos in zeilen:                         # die Zeilen sofort buchen bzw. ignorieren
        extrakt_id, e = bx.jungster_extrakt(c, dok)
        u = next((x for x in (e or {}).get("konto_umsaetze") or [] if x["position"] == pos), None)
        if u is not None and not c.execute("SELECT 1 FROM beleg_bezug WHERE dokument_id = ? AND position = ?", (dok, pos)).fetchone():
            r = konto._umsatz(c, dok, extrakt_id, e, u, depots.konto_zu(c, (e.get("auszug") or {}).get("konto")))
            ids += r.get("buchungen") or []
    if rest:
        raise _TeilBeantwortet(ids)
    return ids


def _nur_aenderbares(c, bid, neu):
    """Art und Depot einer Buchung stehen fest. Schickt ein Formular sie unverändert mit, ist das keine Korrektur; anders ist es ein Fehler."""
    jetzt = buchen.als_api(c, bid)
    for feld, name in (("art", "Die Art"), ("depot", "Das Depot")):
        if neu.get(feld) not in (None, jetzt[feld]):
            raise Regelverstoss(f"{name} lässt sich hier nicht ändern. Nimm die Buchung zurück und trag sie neu ein.", {feld: "steht fest"})
    return {k: v for k, v in neu.items() if k not in ("art", "depot")}


def _wirken(c, p, antwort, werte, grund):
    """Gibt die Buchungs-IDs, die die Antwort angelegt oder verknüpft hat."""
    art, unterart = p["art"], p["unterart"]
    dok, extrakt_id, position, b, daten = _beleg(c, p)
    if unterart not in ("neues_depot", "neues_konto") and art != "unbekanntes_papier":
        von_hand.vergessen(c, dok, position)
    nummer = p["schluessel"].split(":", 1)[1].split("#", 1)[0]          # volle Nummer steht nur im Schlüssel
    if b is None and art == "doppelt_verdacht" and antwort in ("gleich", "teil") or (antwort == "weiterer" and b is None
                                                                                    and unterart != "fassung"):
        raise Regelverstoss("Aus dem Beleg lassen sich keine Werte lesen.", {"antwort": "nicht möglich"})
    if unterart in fragliche.FRAGEN.values():    # fragliche vorhandene Buchung
        return fragliche.antworten(c, p, antwort, werte, grund)
    if unterart == zweimal.UNTERART:             # Beleg, der zweimal gebucht ist
        return zweimal.antworten(c, p, antwort, grund)
    if antwort in gegenwerte.ANTWORTEN:          # Werte des Belegs nehmen oder die gebuchten behalten
        return gegenwerte.wirken(c, p, antwort, grund, werte)
    if antwort == "ablegen":                     # Schreiben ohne Buchungsinhalt: abgelegt, bleibt auffindbar, wieder zu öffnen
        _dokument(c, dok, "ignoriert", bx.ABGELEGT)
        return []
    if unterart == "ohne_papier":                # Erstattungen ohne Papierangabe: Depot für alle oder nur die genannten
        return _ohne_papier(c, p, antwort, werte)
    if antwort == "ignorieren":
        if unterart == "neues_depot":
            depots.depot_zuordnen(c, nummer, "ignorieren")
        elif unterart == "neues_konto":
            depots.konto_antwort(c, nummer, "ignorieren")
        elif daten.get("position") is not None:
            pass                                 # nur diese Zeile (zählt als ausdrücklich ignoriert), nie der ganze Auszug
        elif unterart == "ueberverkauf":         # gemeinsame Frage: alle Belege, die auf sie warten
            for d in daten.get("belege") or [dok]:
                _dokument(c, d, "ignoriert", "ignoriert (Prüfliste)")
        elif art not in ("unbekanntes_papier", "bestand_abweichung", "beleg_fehlt", "kapitalmassnahme"):
            _dokument(c, dok, "ignoriert", "ignoriert (Prüfliste)")
        return []
    if art == "unbekanntes_layout" and unterart == "neu_gelesen":     # Umsatz fehlt im neu gelesenen Auszug
        if antwort == "faellt_weg":
            return konto.umsatz_faellt_weg(c, dok, -daten["position_alt"], grund)
        return []                                                       # bleibt: wie gebucht
    if unterart == "derselbe_umsatz":            # Kontoauszug neu gelesen, Umsatz nicht eindeutig zuzuordnen
        if antwort == "ist_derselbe":
            alt_pos = (werte or {}).get("position_alt", daten["positionen_alt"][0] if len(daten["positionen_alt"]) == 1 else None)
            if alt_pos not in daten["positionen_alt"]:
                raise Regelverstoss("Welche frühere Kontobewegung?", {"position_alt": "eine von " + ", ".join(map(str, daten["positionen_alt"]))})
            konto.derselbe(c, dok, position, alt_pos)
            return [r[0] for r in c.execute("SELECT buchung_id FROM beleg_bezug WHERE dokument_id = ? AND position = ?", (dok, position))]
        return konto.ist_neu(c, dok, position).get("buchungen") or []
    if unterart == "mehrere_belege" and antwort == "ein_beleg":    # Fehlalarm: als ein Beleg lesen, Werte in die Prüfliste
        _, e = bx.jungster_extrakt(c, dok)
        if e is None or not e.get("belegart"):
            raise Regelverstoss("Aus der Datei lässt sich kein Beleg lesen.", {"antwort": "nicht möglich"})
        c.execute("UPDATE dokument SET belegart = ?, zustand = 'pruefung' WHERE id = ?", (e["belegart"], dok))
        return bx.verarbeiten(c, dok).get("buchungen") or []
    if unterart == "mehrere_belege":           # antwort erledigt: die Einzeldateien sind hochgeladen
        _dokument(c, dok, "ignoriert", "mehrere Belege, einzeln hochgeladen")
        return []
    if unterart == "neues_depot":
        depots.depot_zuordnen(c, nummer, antwort, werte)
        return []
    if unterart == "neues_konto":
        depots.konto_antwort(c, nummer, antwort, werte)
        return []
    if art == "doppelt_verdacht":
        if antwort == "gleich":
            ids = (werte or {}).get("buchung_ids")
            if ids is None:          # nicht genannt: bei genau einem Kandidaten ist er gemeint, sonst nennen, welche es gibt
                kand = list(dict.fromkeys(t["buchung_id"] for t in daten.get("kandidaten") or []
                                          if isinstance(t, dict) and isinstance(t.get("buchung_id"), int)))
                if len(kand) != 1:
                    raise Regelverstoss("Welche Buchung ist derselbe Vorgang?", {"buchung_ids": (
                        "Pflichtfeld: eine oder mehrere von " + ", ".join(map(str, kand))) if kand else "Pflichtfeld"})
                ids = kand
            if not isinstance(ids, list) or not ids or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
                raise Regelverstoss("Buchungen fehlen.", {"buchung_ids": "Liste von Buchungsnummern"})
            if unterart == "anderes_depot":
                raise Regelverstoss("Deine Buchung steht in einem anderen Depot: dort korrigieren oder „weiterer“ wählen.",
                                    {"antwort": "anderes Depot"})
            ziel = buchen._zeile(c, ids[0])
            if ziel["quelle"] not in ("hand", "datei", "altbestand") or c.execute(
                    "SELECT 1 FROM beleg_bezug WHERE buchung_id = ? AND rolle = 'haupt'", (ids[0],)).fetchone():
                if len(ids) > 1 or not ziel["aktiv"]:
                    raise Regelverstoss("Mit einer Belegbuchung lässt sich nur einzeln bestätigen.", {"buchung_ids": "eine Buchung"})
                c.execute("""INSERT OR IGNORE INTO beleg_bezug(buchung_id, dokument_id, extrakt_id, position, rolle)
                             VALUES (?,?,?,?, 'bestaetigung')""", (ids[0], dok, extrakt_id, position))
                if position is None:            # der ganze Beleg ist damit entschieden (eine Kontozeile nur für sich)
                    c.execute("UPDATE dokument SET zustand = 'gebucht', grund = NULL WHERE id = ?", (dok,))
                return [ids[0]]                 # schon aus einem Beleg gebucht: dieser bestätigt sie nur
            if len(ids) == 1 and c.execute("SELECT 1 FROM beleg_bezug WHERE buchung_id = ? AND rolle = 'teil'", (ids[0],)).fetchone():
                # gesammelte Handeingabe, an der schon Teile hängen: der Beleg bestätigt sie, nur bei gleicher Stückzahl
                if b is None or D(str(b.get("stueck") or 0)) != D(str(buchen.als_api(c, ids[0])["stueck"] or 0)):
                    raise Regelverstoss("Deine Buchung hat eine andere Stückzahl als der Beleg.", {"buchung_ids": "passt nicht"})
                c.execute("""INSERT OR IGNORE INTO beleg_bezug(buchung_id, dokument_id, extrakt_id, position, rolle)
                             VALUES (?,?,?,?, 'bestaetigung')""", (ids[0], dok, extrakt_id, position))
                c.execute("UPDATE dokument SET zustand = 'gebucht' WHERE id = ?", (dok,))
                return [ids[0]]
            treffer = {t["buchung_id"]: t.get("stufe") for t in daten.get("kandidaten") or []}
            wechsel = b is not None and buchen.papier_id(c, b.get("isin")) != ziel["papier_id"]
            verknuepfen.verknuepfen(c, ids[0], dok, bx._werte(b), extrakt_id=extrakt_id, position=position, weitere_hand=ids[1:],
                                    grund=grund, papier_wechsel=wechsel, art_wechsel=treffer.get(ids[0]) == "andere_art"
                                    or (b is not None and b.get("art") != ziel["art"]))
            return [ids[0]]
        if antwort == "teil":
            bid = _bid(werte)
            verknuepfen.verknuepfen(c, bid, dok, bx._werte(b), rolle="teil", extrakt_id=extrakt_id, position=position, grund=grund)
            return [bid]
        if antwort == "weiterer":
            if unterart == "fassung":
                if daten.get("ausser_kraft") and not bx.noch_ausser_kraft(c, daten):
                    raise Konflikt("Die Buchung zu diesem Beleg zählt wieder mit. Noch einmal gebucht wäre sie doppelt, darum ist nichts geschehen.",
                                   grund="wieder_in_kraft")
                c.execute("DELETE FROM beleg_schluessel WHERE dokument_id = ?", (dok,))   # Nummer gehört dem anderen Beleg
                _, e = bx.jungster_extrakt(c, dok)
                for k in bx.eigene_schluessel(c, e):     # eigener Schlüssel: Nummer plus Inhalt
                    c.execute("INSERT OR IGNORE INTO beleg_schluessel(schluessel, dokument_id) VALUES (?, ?)", (k, dok))
                return bx.verarbeiten(c, dok, trotz_fassung=True)["buchungen"]
            weiter = "neuabrechnung" if unterart == "neuabrechnung" else True    # nur dort ist die Neuabrechnung entschieden
            if position is None:       # neu entscheiden ohne Kandidaten: Ebene 2, Zusammenfassung, Überverkauf gelten weiter
                c.execute("UPDATE pruefpunkt SET status = 'erledigt', loesung = ? WHERE id = ?", (antwort, p["id"]))
                r = bx.verarbeiten(c, dok, ohne_kandidaten=weiter)
                if unterart == "geloest" and r["buchungen"]:      # eine Kontozeile an der Handeingabe sucht neu: der Beleg geht vor
                    buchen._bestaetigungen_loesen(c, buchen._von_selbst_bestaetigt(c, p["buchung_id"]))
                return r["buchungen"]
            return bx.beleg_buchen(c, b, dok, extrakt_id, position, ohne_kandidaten=weiter)["buchungen"]
        if antwort == "fassung":
            ziel = (werte or {}).get("dokument_id", daten.get("dokument_id"))
            ziel = bx.wurzel(c, ziel) if isinstance(ziel, int) and not isinstance(ziel, bool) else None
            r = c.execute("SELECT fassung_von, zustand FROM dokument WHERE id = ?", (ziel,)).fetchone() if ziel else None
            if r is None or ziel == dok:
                raise Regelverstoss("Dokument unbekannt.", {"dokument_id": "unbekannt"})
            if c.execute("SELECT 1 FROM beleg_bezug WHERE dokument_id = ?", (dok,)).fetchone():
                raise Regelverstoss("Der Beleg hängt an einer Buchung und kann keine Fassung werden.", {"antwort": "nicht möglich"})
            from lotwise.einlesen.offen import _buchungswerte
            _, alt = bx.jungster_extrakt(c, ziel)
            _, e = bx.jungster_extrakt(c, dok)
            gleich = daten.get("ausser_kraft") and ziel == bx.wurzel(c, daten.get("dokument_id"))     # schon verglichen, auch als Teil einer Zusammenfassung
            if alt is None or e is None or not gleich and _buchungswerte(alt) != _buchungswerte(e):
                raise Regelverstoss("Die Werte weichen ab; eine Fassung hat dieselben Buchungswerte. „weiterer“ wählen oder die "
                                    "Buchung korrigieren.", {"dokument_id": "andere Werte"})
            gegenwerte.dazulegen(c, p, dok, ziel)
            return []
    if art == "unbekanntes_papier":
        pid = _papier_anlegen(c, p, daten, werte) if antwort == "anlegen" else _kennung_von(c, daten, werte)
        c.execute("UPDATE bestand_bank SET papier_id = ? WHERE papier_id IS NULL AND kennung_roh IN (?, ?)",
                  (pid, daten.get("isin") or "", daten.get("wkn") or ""))
        return []
    if unterart == "neu_gelesen":     # neu gelesener Beleg: geänderte Werte als Korrektur übernehmen
        zweimal._wieder_verbinden(c, p)
        werte_neu = {a["feld"]: a["neu"] for a in daten["aenderungen"] if a["feld"] not in ("isin", "art", "gegen_isin")}
        if antwort == "beleg_stimmt" and werte_neu:
            buchen.korrigieren(c, p["buchung_id"], werte_neu, grund)
        elif antwort == "korrigieren":
            buchen.korrigieren(c, p["buchung_id"], _nur_aenderbares(c, p["buchung_id"], _objekt(werte, "buchung")), grund)
        return [p["buchung_id"]]
    if antwort == "betrag":
        return _betrag(c, p, daten, dok, extrakt_id, position, werte, grund)
    if art in ("unbekanntes_layout", "rechenprobe"):
        if antwort == "spaeter":
            return []
        if unterart == "luecke" and position is None and daten.get("grund") == "abweichung" and not daten.get("ausser_kraft") and (
                antwort == "werte_buchen" or antwort == "so_buchen" and not daten.get("bleibt")) and c.execute(
                "SELECT 1 FROM beleg_bezug z JOIN buchung b ON b.id = z.buchung_id WHERE z.dokument_id = ? AND b.aktiv = 1", (dok,)).fetchone():
            raise Konflikt("Zu diesem Beleg gibt es schon eine Buchung. Korrigier sie, statt eine zweite daneben einzutragen.", grund="schon_gebucht")
        if antwort == "so_buchen" and unterart == "luecke" and position is None:
            tot, gebucht = bx.unwirksam(c, dok, nur_gebucht=True)
            if gebucht:                          # gebucht ist der Beleg schon: wieder in Kraft setzen, sonst bleibt die Buchung, wie sie ist
                bx.wieder_in_kraft(c, tot, grund)
                bx.verarbeiten(c, dok, trotz_urteil=True)          # nur noch der Zustand des Belegs
                return tot
        if antwort in ("so_buchen", "beleg_stimmt"):
            _, e = bx.jungster_extrakt(c, dok)
            trotzdem = (werte or {}).get("trotzdem", False)
            if not isinstance(trotzdem, bool):
                raise Regelverstoss("trotzdem als ja/nein.", {"trotzdem": "ja oder nein"})
            offen_ = [x for x in (e or {}).get("proben") or [] if not x.get("ok")]
            fehlend = list((e or {}).get("fehlend") or [])
            doppelt = list((e or {}).get("mehrere") or [])
            if doppelt and not trotzdem and not fehlend:
                # „ein_beleg“: was doppelt gefunden wurde, steht im Hinweis; buchen nur mit trotzdem
                raise Konflikt("Die Datei sieht nach mehreren Belegen aus (" + "; ".join(map(zitat, doppelt)) + "); buchen nur mit „trotzdem“.",
                               grund="mehrere_belege", merkmale=doppelt, proben=offen_, fehlend=fehlend)
            if fehlend or (offen_ and not trotzdem):
                # Nie still buchen: fehlende Pflichtfelder lassen sich auch mit trotzdem nicht übergehen
                raise Konflikt("Eine Probe geht nicht auf oder ein Pflichtfeld fehlt; buchen nur mit „trotzdem“, fehlende Felder nie.",
                               grund="probe_offen", proben=offen_, fehlend=fehlend)
            if unterart == "anrecht_dividende":     # der Nutzer bestätigt: Dividende des Stammpapiers, auch ohne passenden Bestand
                with bx.anrecht_dividende_trotzdem():
                    r = bx.verarbeiten(c, dok, trotz_urteil=True)
            else:
                r = bx.verarbeiten(c, dok, trotz_urteil=True)
            if r["ergebnis"] == "pruefliste" and not r.get("buchungen") and p["id"] in r["pruefpunkte"]:
                # dieselbe Frage käme wieder: nie stumm wieder öffnen, sondern sagen, was fehlt
                texte = [pruefliste.zeile(c, x)["text"] for x in r["pruefpunkte"]]
                raise Konflikt("„So buchen“ bucht diesen Beleg nicht: " + " ".join(map(zitat, dict.fromkeys(texte))),
                               grund="nicht_gebucht", pruefpunkte=r["pruefpunkte"])
            ids = _ergebnis_buchungen(r)
            if offen_ or doppelt:   # gebucht sind die Werte des Belegs; die Abweichung steht im Verlauf von Buchung und Dokument
                text = "; ".join([f"Summe im PDF, {x['name']}: soll {_probenwert(x.get('soll'))}, ist {_probenwert(x.get('ist'))}" for x in offen_]
                                 + [f"trotz Hinweis auf mehrere Belege: {x}" for x in doppelt])
                for bid in ids:
                    alt = c.execute("SELECT notiz FROM buchung WHERE id = ?", (bid,)).fetchone()[0]
                    buchen.korrigieren(c, bid, {"notiz": buchen.notiz_dazu(alt, text)}, grund)
                c.execute("UPDATE pruefpunkt SET daten = json_set(coalesce(daten, '{}'), '$.bestaetigte_proben', json(?)) WHERE id = ?",
                          (json.dumps(offen_), p["id"]))
            return ids
        return _ergebnis_buchungen(bx.beleg_buchen(c, _objekt(werte, "buchung"), dok, extrakt_id, position))
    if art == "kapitalmassnahme" and unterart == "split" and antwort == "wie_vorschlag":   # Split laut Kurslauf
        neu = splits.buchung(c, p)
        if neu is None:
            raise Regelverstoss("Der Split passt nicht genau zu den Depotauszügen der Bank. Trag ihn selbst ein.",
                                {"antwort": "andere_art"})
        return [_hand(c, neu)]
    if art == "kapitalmassnahme" and unterart == "tag_pruefen":      # Tag der Wahldividende auf das Anschaffungsdatum
        buchen.korrigieren(c, p["buchung_id"], _eigener_tag(c, p, werte) if antwort == "anderer_tag" else {"datum": daten["anschaffung"]}, grund)
        return [p["buchung_id"]]
    if art == "kapitalmassnahme":
        neu = _vorschlag_buchung(c, p, daten) if antwort == "wie_vorschlag" else _objekt(werte, "buchung")
        return _gegen_vorhandene(c, neu, dok, extrakt_id, position)
    if art in ("eingang_ohne_beleg", "beleg_fehlt"):
        if antwort == "von_hand":
            ids = [_hand(c, _objekt(werte, "buchung"))]
        elif antwort == "gehoert_zu":
            ids = [_bid(werte)]
            if unterart in ("storno_ohne_original", "teilstorno"):
                _storno_gleich(c, b, ids[0])
                return bx.storno_zu(c, dok, extrakt_id, b, ids[0])["buchungen"]
        elif antwort == "teil_storniert":
            return _teil_storniert(c, dok, extrakt_id, position, b, _bid(werte), grund, (werte or {}).get("trotzdem") is True)
        else:   # kommt_nicht
            if p["buchung_id"]:
                buchen.korrigieren(c, p["buchung_id"], {"beleg_erwartet": False}, grund)
            return []
        if dok and position is not None:   # Kontoumsatz: Bestätigung der Buchung
            c.execute("INSERT OR IGNORE INTO beleg_bezug(buchung_id, dokument_id, extrakt_id, position, rolle) VALUES (?,?,?,?, 'bestaetigung')",
                      (ids[0], dok, extrakt_id, position))
        return ids
    if unterart == "uebertrag_abweichung":
        if antwort == "wert":
            uebertraege.entschieden(c, p, _eigener_betrag(c, p["buchung_id"], werte), grund)
            return [p["buchung_id"]]
        return uebertraege.antworten(c, p, antwort, grund)
    if art == "einstand_offen":
        bid = p["buchung_id"]
        if antwort == "marktwert":
            from lotwise.kurse import reihen
            if unterart == "pruefen":        # es steht schon ein Betrag da: der Börsenwert vom Tag tritt an seine Stelle
                neu = buchen._marktwert(c, dict(buchen._zeile(c, bid)), reihen.kurs_eur(c))
                if neu is None:
                    raise Konflikt("Für den Tag gibt es noch keinen Kurs.", grund="kein_kurs")
                buchen.korrigieren(c, bid, {"netto": f"{D(neu) / 100:.2f}"}, grund)
                buchen.korrigieren(c, bid, {"einstand_quelle": "marktwert"}, grund)      # ein neuer Betrag allein gilt als eigener
                return [bid]
            buchen.marktwert_festschreiben(c, reihen.kurs_eur(c))
            if c.execute("SELECT netto_ct FROM buchung WHERE id = ?", (bid,)).fetchone()[0] is None:
                raise Konflikt("Für den Tag gibt es noch keinen Kurs.", grund="kein_kurs")
            return [bid]
        netto = (werte or {}).get("netto")
        if netto is None:
            raise Regelverstoss("Wert fehlt.", {"netto": "Pflichtfeld"})
        buchen.korrigieren(c, bid, {"netto": netto, **({"einstand_quelle": "steuer"} if antwort == "wert_ea" else {})}, grund)
        return [bid]
    if art == "bestand_abweichung":
        if antwort == "von_hand":
            return [_hand(c, _objekt(werte, "buchung"))]
        if unterart == "ueberverkauf":
            raise Regelverstoss("Quittieren geht nur bei einer Abweichung beim Vergleich mit der Bank.", {"antwort": "nicht möglich"})
        _abgleich_quittieren(c, p)
        return []
    if art == "kurs_unplausibel":
        alt = rueckweg.vorher(c, p) if antwort in rueckweg.ANTWORTEN else None
        _kurs(c, p, daten, antwort, werte)
        if alt:
            rueckweg.merken(c, p, alt)
        return []
    raise Regelverstoss("Antwort passt nicht zu dieser Frage.", {"antwort": "unbekannt"})


def _probenwert(w):
    """Wert einer Rechenprobe („1029.9000“) als deutscher Text; ohne Währung, denn sie kann in Fremdwährung gerechnet sein."""
    return "unbekannt" if w is None else geld_text(D(str(w)) * 100)


def _verbindungen(c, dok) -> set:
    """Woran der Beleg hängt: {(Buchung, Position)}."""
    return {tuple(r) for r in c.execute("SELECT buchung_id, position FROM beleg_bezug WHERE dokument_id = ?", (dok,))}


def antworten(con, pruefpunkt_id, antwort, werte=None, grund=None, datenstand=None, danach=None) -> dict:
    """POST /api/pruefliste/{id}. Antwort außerhalb der Liste: 422; beantworteter Prüfpunkt: 409; datenstand veraltet: 409.
    Belege, die auf die Antwort gewartet haben, laufen danach in Abschnitten weiter (danach: eigener Ablauf dafür)."""
    if werte is not None and not isinstance(werte, dict):
        raise Ungueltig("werte als Objekt erwartet")
    if grund is not None and not isinstance(grund, str):
        raise Ungueltig("grund als Text erwartet")
    grund = buchen.grund_text(grund, f"Prüfliste: {antwort}")
    ergebnis = {}

    verschachtelt = db.in_schreibvorgang(con)
    def fn(c):
        if datenstand is not None and datenstand != db.datenstand(c):
            raise Konflikt("Inzwischen hat sich etwas geändert; bitte neu laden.", grund="veraltet")
        p = pruefliste.zeile(c, pruefpunkt_id)
        erlaubt = pruefliste.antworten_zu(p["art"], p["unterart"]) + gegenwerte.zusatz(c, p) + [e["antwort"] for e in pruefliste.eigene_zu(p)]
        if antwort not in erlaubt:
            raise Regelverstoss("Antwort passt nicht zu dieser Frage.", {"antwort": "erlaubt: " + ", ".join(erlaubt)})
        if p["status"] != "offen":
            raise Konflikt("Diese Frage hat sich inzwischen von selbst erledigt. Es ist nichts geschehen." if p["loesung"] == "von selbst"
                           else "Diese Frage ist schon beantwortet.", grund="schon_beantwortet")
        k0 = c.execute("SELECT coalesce(max(id), 0) FROM korrektur").fetchone()[0]
        b0 = c.execute("SELECT coalesce(max(id), 0) FROM buchung").fetchone()[0]
        verbunden = _verbindungen(c, p["dokument_id"])
        from lotwise.einlesen import formular
        werte_ = formular.mit_depot(c, p, werte)     # Buchung ohne Depot: Depot der Frage, sonst 422 mit den möglichen
        teil = False
        if p["unterart"] == kontobuchungen.FRAGE:         # Einzahlung oder Auszahlung von Hand: kein Beleg und keine Buchung im Depot
            nummer, v, weitere = kontobuchungen.antworten(c, pruefpunkt_id, antwort, werte, grund)
            ergebnis.update(buchungen=[], korrekturen=[], neu=[], verbunden=[],
                            kontobuchung={"id": nummer, "verlauf": v, **({"weitere": [{"id": i, "verlauf": w} for i, w in weitere]} if weitere else {})})
            return
        try:
            ergebnis["buchungen"] = _wirken(c, p, antwort, werte_, grund)
        except _TeilBeantwortet as t:
            ergebnis["buchungen"], teil = t.args[0], True
        except bx.Problem as pr:
            if (pr.daten or {}).get("felder") and (werte_ or {}).get("buchung"):      # eigene Werte: der Fehler gehört ans Feld
                raise Regelverstoss("Buchung unvollständig oder falsch.", pr.daten["felder"]) from None
            raise Konflikt(pr.text or "Antwort lässt sich so nicht buchen.", grund=pr.unterart or pr.art) from None
        except bx.UNVERWERTBAR + (sqlite3.IntegrityError,):
            raise Regelverstoss("Antwort unvollständig oder falsch.", {"werte": "nicht verwertbar"}) from None
        loesung = antwort
        if antwort == "so_buchen" and p["unterart"] == "luecke":
            wieder = [r[0] for r in c.execute("SELECT buchung_id FROM korrektur WHERE id > ? AND feld = 'aktiv' AND wert_neu = '1' ORDER BY id", (k0,))]
            if wieder:                           # die Lücke ist damit weg und käme nach „Rückgängig“ wieder; weichen Werte ab, bleibt sie offen
                from lotwise.einlesen import offen
                ergebnis["wieder_in_kraft"], loesung = wieder, "von selbst"
                teil = bool(offen.offene_vorgaenge(c, nur={p["dokument_id"]}))
        if antwort != "spaeter" and not teil:
            pruefliste.erledigen(c, pruefpunkt_id, loesung, "verworfen" if antwort == "ignorieren" else "erledigt")
        dok = p["dokument_id"]
        annahme.wartende(c, nur=[dok] if dok else [])    # der eigene Beleg sofort, die übrigen danach in Abschnitten
        if not verschachtelt:        # in einem Sammelaufruf merkt der Aufrufer einmal am Ende vor
            annahme.vormerken(c)
        gemeinsam = p["unterart"] in ("neues_depot", "neues_konto") or p["art"] == "unbekanntes_papier"
        # eine gemeinsame Frage ist erledigt, sobald entschieden ist, wonach sie fragt; was ihr Beleg sonst noch braucht,
        # steht in dessen eigenen Fragen
        # (eine Fassung ist entschieden; sie trägt nur den Zustand ihres ersten Belegs)
        if dok and not gemeinsam and antwort not in ("ignorieren", "spaeter") \
                and c.execute("SELECT 1 FROM dokument WHERE id = ? AND zustand = 'pruefung' AND fassung_von IS NULL", (dok,)).fetchone() \
                and not c.execute("SELECT 1 FROM pruefpunkt WHERE dokument_id = ? AND status = 'offen'", (dok,)).fetchone():
            # die Antwort hat den Beleg nicht erledigt (z. B. Werte von Hand passen nicht): die Frage bleibt offen
            c.execute("UPDATE pruefpunkt SET status = 'offen', loesung = NULL, erledigt = NULL WHERE id = ?", (pruefpunkt_id,))
        ergebnis["korrekturen"] = [r[0] for r in c.execute("SELECT id FROM korrektur WHERE id > ? ORDER BY id", (k0,))]
        wieder = {r[0] for r in c.execute("SELECT buchung_id FROM korrektur WHERE id > ? AND feld = 'aktiv' AND wert_neu = '1'", (k0,))}
        # erst durch diese Antwort in Kraft (für rueckgaengig); wieder in Kraft gesetzte gehen über ihre Korrektur zurück
        ergebnis["neu"] = [i for i in ergebnis["buchungen"] if i > b0 and i not in wieder]
        # erst durch diese Antwort am Beleg: nur das löst „Rückgängig“ wieder. Hinge die Buchung schon vorher an ihm und verlöre das,
        # wäre er für den Nachlauf ungebucht, und er buchte ihn ein zweites Mal
        ergebnis["verbunden"] = sorted((list(x) for x in _verbindungen(c, dok) - verbunden), key=lambda x: (x[0], x[1] or 0))
        if ergebnis["neu"] or ergebnis["korrekturen"]:
            pruefliste.antwort_merken(c, pruefpunkt_id, _nummern(ergebnis["neu"], ergebnis["korrekturen"], ergebnis["verbunden"]))
    db.schreibe(con, fn)
    if danach is None:
        annahme.wartende(con, abschnitt="auto")
    else:
        danach()
    pp = pruefliste.als_api(con, pruefliste.zeile(con, pruefpunkt_id))
    return {"pruefpunkt": pp, **ergebnis, "hinweis": _hinweis(con, pp, antwort, ergebnis), "datenstand": db.datenstand(con)}


BUCHEND = ("so_buchen", "werte_buchen", "von_hand", "wie_vorschlag", "andere_art", "korrigieren", "beleg_stimmt")


def _hinweis(con, pp, antwort, ergebnis):
    """Satz für den Nutzer, wenn die Frage offen bleibt oder eine buchende Antwort nichts gebucht hat, sonst None."""
    if ergebnis.get("wieder_in_kraft"):
        return "Die Buchung zählt wieder mit." + (
            " Ihre Werte weichen aber vom Beleg ab: Lass sie so oder korrigiere sie." if pp["status"] == "offen" else "")
    if pp["status"] == "offen":
        if pp["unterart"] == "ohne_papier":
            return f"Die übrigen {(pp['daten'] or {}).get('anzahl', 0)} Zeilen warten noch auf ein Depot."
        andere = [r[0] for r in con.execute("SELECT text FROM pruefpunkt WHERE dokument_id = ? AND status = 'offen' AND id <> ?",
                                            (pp["dokument_id"], pp["id"]))] if pp["dokument_id"] else []
        return "Die Frage bleibt offen: der Beleg ist noch nicht fertig." + (f" Offen ist noch: {zitat(andere[0])}" if andere else "")
    if antwort in BUCHEND and not ergebnis.get("buchungen") and not ergebnis.get("korrekturen"):
        if pp["unterart"] == "luecke" and (pp["daten"] or {}).get("bleibt"):
            return "Die Buchung bleibt, wie sie ist."
        return "Die Antwort hat nichts gebucht und nichts geändert."
    return None


def _nummern(neu, korrekturen, verbunden) -> list:
    return [sorted(set(neu)), sorted(set(korrekturen)), sorted({tuple(x) for x in verbunden}, key=lambda x: (x[0], x[1] or 0))]


def _schon_zurueck(c, neu, korrekturen) -> bool:
    """Ist von einer Antwort nichts mehr übrig? Dann gälte ihr „Rückgängig“ (aus einem zweiten Fenster, ein zweites Mal gedrückt) der
    Antwort, die inzwischen an ihrer Stelle steht. Unbekannte Buchungen und Korrekturen: NichtGefunden."""
    stand = []
    for bid in neu:
        r = c.execute("SELECT aktiv FROM buchung WHERE id = ?", (bid,)).fetchone()
        if r is None:
            raise pruefliste.NichtGefunden("Buchung nicht gefunden")
        stand.append(not r[0])
    for kid in korrekturen:
        k = c.execute("SELECT * FROM korrektur WHERE id = ?", (kid,)).fetchone()
        if k is None:
            raise pruefliste.NichtGefunden("Korrektur nicht gefunden")
        if k["zu_korrektur"] is not None or k["feld"] == "ersetzt_durch" or k["buchung_id"] in neu:
            continue                              # geht mit einer anderen zurück
        if k["feld"] == "kennung":                # nennt nicht, was sie zurücknimmt: Danach wurde dieselbe Kennung noch einmal zugeordnet
            kennung = (json.loads(k["wert_neu"] or "null") or json.loads(k["wert_alt"]))["kennung"]
            stand.append(c.execute("""SELECT 1 FROM korrektur WHERE feld = 'kennung' AND id > ?
                                      AND ? IN (json_extract(wert_neu, '$.kennung'), json_extract(wert_alt, '$.kennung'))""",
                                   (max(korrekturen), kennung)).fetchone() is not None)
        else:
            stand.append(c.execute("SELECT 1 FROM korrektur WHERE nimmt_zurueck = ?", (kid,)).fetchone() is not None)
    return bool(stand) and all(stand)


def rueckgaengig(con, pruefpunkt_id, neu=(), korrekturen=(), verbunden=None, grund=None) -> dict:
    """Eine Antwort zurücknehmen, wie sie eben gegeben wurde (alles oder nichts): `korrekturen`, `neu` und `verbunden` aus ihrer Antwort.
    Die Korrekturen und Verknüpfungen sind zurückgenommen, neue Buchungen außer Kraft, der Beleg hängt nur noch an dem, woran er vorher
    hing, die Frage ist wieder offen.
    Hat sich inzwischen etwas geändert, das darauf aufbaut, sagt es der Konflikt der einzelnen Rücknahme; dann bleibt alles."""
    for name, ids in (("neu", neu), ("korrekturen", korrekturen)):
        if not isinstance(ids, (list, tuple)) or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
            raise Ungueltig(f"{name} als Liste von Zahlen erwartet")
    if not neu and not korrekturen:
        raise Ungueltig("neu oder korrekturen fehlt")
    zahl = lambda x: isinstance(x, int) and not isinstance(x, bool)        # noqa: E731
    if not isinstance(verbunden, (list, tuple)) or not all(isinstance(x, (list, tuple)) and len(x) == 2 and zahl(x[0]) and (x[1] is None or zahl(x[1]))
                                                           for x in verbunden):
        raise Ungueltig("verbunden als Liste von [Buchung, Position] erwartet; bitte die Seite neu laden")

    def fn(c):
        p = pruefliste.zeile(c, pruefpunkt_id)
        dok, daten = p["dokument_id"], json.loads(p["daten"] or "{}")
        if _schon_zurueck(c, neu, korrekturen):
            raise Konflikt("Das wurde schon zurückgenommen.", grund="schon_zurueckgenommen")
        pruefliste.antwort_pruefen(c, json.loads(json.dumps(_nummern(neu, korrekturen, verbunden))), pruefpunkt_id)
        if p["unterart"] == "ueberverkauf" and neu:           # Verkäufe, die auf diesen Zugang gewartet haben, warten wieder
            for d in daten.get("belege") or []:
                for (bid,) in c.execute("""SELECT b.id FROM buchung b JOIN beleg_bezug z ON z.buchung_id = b.id AND z.rolle = 'haupt'
                                           WHERE z.dokument_id = ? AND b.aktiv = 1 AND b.quelle = 'import' AND b.id > ?""", (d, max(neu))).fetchall():
                    buchen.ausser_kraft(c, bid, grund)
                    c.execute("DELETE FROM beleg_bezug WHERE buchung_id = ? AND dokument_id = ?", (bid, d))
                    c.execute("UPDATE dokument SET zustand = 'pruefung', grund = NULL WHERE id = ?", (d,))
        for kid in sorted(set(korrekturen), reverse=True):
            k = c.execute("SELECT * FROM korrektur WHERE id = ?", (kid,)).fetchone()
            if k["zu_korrektur"] is not None or k["feld"] == "ersetzt_durch" or k["buchung_id"] in neu:
                continue                          # geht mit seiner Hauptzeile, mit der Verknüpfung oder mit der ganzen Buchung zurück
            if c.execute("SELECT 1 FROM korrektur WHERE nimmt_zurueck = ?", (kid,)).fetchone():
                continue
            if k["feld"] == "beleg_verknuepft":
                verknuepfen.loesen(c, k["buchung_id"], dok, grund)
                pruefliste.erledigen(c, c.execute("SELECT id FROM pruefpunkt WHERE schluessel = ?", (f"geloest:{kid}:{dok}",)).fetchone()[0])
            elif k["feld"] == "kennung":           # Zuordnung eines Anrechts: zurück an das Papier der Frage
                if json.loads(k["wert_neu"] or "null"):
                    fragliche.zuordnen(c, daten.get("kennung"), k["papier_id"], p["papier_id"], grund)
            else:
                buchen.ruecknehmen(c, kid, grund)
        for bid in sorted(neu, reverse=True):
            if c.execute("SELECT aktiv FROM buchung WHERE id = ?", (bid,)).fetchone()[0]:
                buchen.ausser_kraft(c, bid, grund)
            buchen._bestaetigungen_loesen(c, buchen._von_selbst_bestaetigt(c, bid))       # eine Kontozeile daran sucht wieder
        if p["unterart"] == zweimal.UNTERART:
            zweimal.zurueck(c, p)
        gegenwerte.zurueck(c, p)
        if dok:                                   # was die Antwort an den Beleg gehängt hat, hängt nicht mehr daran
            for bid, pos in verbunden:
                c.execute("DELETE FROM beleg_bezug WHERE buchung_id = ? AND dokument_id = ? AND position IS ?", (bid, dok, pos))
            # Ist er schon gebucht, gilt er als gebucht: Dann prüft ihn die Kontrolle noch in diesem Schreibvorgang (offen.nachbewerten) und
            # stellt die Frage passend zum jetzigen Stand; „in Prüfung“ überließe sie ihn dem Nachlauf
            c.execute("""UPDATE dokument SET grund = NULL, zustand = CASE WHEN EXISTS (SELECT 1 FROM beleg_bezug WHERE dokument_id = dokument.id
                         AND position IS NULL AND rolle IN ('haupt', 'teil')) THEN 'gebucht' ELSE 'pruefung' END
                         WHERE id = ? AND zustand IN ('gebucht', 'gelesen', 'pruefung')""", (dok,))
        c.execute("UPDATE pruefpunkt SET status = 'offen', loesung = NULL, erledigt = NULL WHERE id = ?", (pruefpunkt_id,))
        annahme.vormerken(c)
    db.schreibe(con, fn)
    return {"pruefpunkt": pruefliste.als_api(con, pruefliste.zeile(con, pruefpunkt_id)), "datenstand": db.datenstand(con)}


WIEDER_OEFFENBAR = ("ignorieren", "erledigt", "ablegen", "behalten", "fassung_alt", "auszug_neu", *festlegung.ANTWORTEN, *rueckweg.ANTWORTEN,
                    splits.SELBST)   # was nichts gebucht hat, dazu der von selbst gebuchte Split; alles andere geht über die Korrektur der Buchung


def wieder_oeffnen(con, ids) -> dict:
    """Ignorierte oder als erledigt markierte Prüfpunkte wieder öffnen (auch mehrere, alles oder nichts): die Frage ist wieder
    offen, das Ignorieren ist zurückgenommen, der Beleg wird neu entschieden wie beim ersten Einlesen. Ein von selbst gebuchter
    Split ist danach zurückgenommen. Hat die Antwort zu einer Buchung geführt (jede andere Lösung), 409 `gebucht`."""
    if not isinstance(ids, list) or not ids or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        raise Ungueltig("ids als Liste von Fragenummern erwartet")

    verworfen = []

    def fn(c):
        doks, fragen = [], [pruefliste.zeile(c, pid) for pid in dict.fromkeys(ids)]
        for p in fragen:
            if p["status"] != "offen" and "#" in p["schluessel"]:      # über die Zuordnungen schon zurückgenommen; es gibt dafür eine neue Frage
                raise Konflikt("Diese Frage ist schon über die Zuordnungen zurückgenommen; es gibt eine neue.", grund="zurueckgenommen")
        for pid in dict.fromkeys(ids):
            p = pruefliste.zeile(c, pid)
            if p["status"] == "offen" or "#" in p["schluessel"]:       # „#“: eben mit seinem Depot zurückgenommen
                continue
            art = (von_selbst.getan(c, p) or {}).get("art")
            if art in ("depot", "konto"):                              # die neue Frage stellt der Nachlauf
                selbst_zuordnen.zuruecknehmen(c, p)
                continue
            if art == "papier":
                raise Konflikt("Dieses Papier hat Lotwise von selbst angelegt. Ist es dasselbe wie ein anderes, führ die beiden zusammen.", grund="papier_angelegt")
            if art == "kontozeile":
                selbst.zurueck(c, p)
                continue
            if p["loesung"] not in WIEDER_OEFFENBAR:
                raise Konflikt("Diese Frage hat zu einer Buchung oder Zuordnung geführt; bitte die Buchung korrigieren.",
                               grund="gebucht")
            nummer = p["schluessel"].split(":", 1)[1]
            betroffen = {p["dokument_id"]} - {None} if p["unterart"] != zweimal.UNTERART and (p["loesung"] != "behalten" or p["art"] == "doppelt_verdacht") else set()      # dort ist der Beleg entschieden
            gegenwerte.zurueck(c, p)
            verworfen.append(festlegung.zurueck(c, p))
            rueckweg.zurueck(c, p)
            splits.zurueck(c, p)
            if p["unterart"] in ("neues_depot", "neues_konto") or p["art"] == "unbekanntes_papier":
                if p["unterart"] == "neues_depot":
                    rest = [x for x in depots._ignoriert(c) if x != nummer]
                    if rest:
                        depots._setze_einstellung(c, "depot_ignoriert", rest)
                    else:
                        c.execute("DELETE FROM einstellung WHERE schluessel = 'depot_ignoriert'")
                elif p["unterart"] == "neues_konto":
                    konten = db.einstellung(c, "verrechnungskonten", {})
                    if konten.get(nummer, "") is None:
                        del konten[nummer]
                        depots._setze_einstellung(c, "verrechnungskonten", konten)
                for dok, daten in c.execute("""SELECT d.id, x.daten FROM dokument d JOIN extrakt x ON x.dokument_id = d.id
                                               AND x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = d.id)
                                               WHERE d.fassung_von IS NULL""").fetchall():
                    x = json.loads(daten)
                    if nummer in depots._nummern(x) or nummer in {k for v in x.get("vorgaenge") or [] for k in (v.get("isin"), v.get("wkn"))}:
                        betroffen.add(dok)
            if p["unterart"] in ("neues_depot", "neues_konto"):          # „nicht meins“: Lotwise ordnet sie nie von selbst zu (selbst_zuordnen.py)
                c.execute("UPDATE pruefpunkt SET daten = json_set(coalesce(daten, '{}'), '$.war_ignoriert', 1) WHERE id = ?", (pid,))
            c.execute("UPDATE pruefpunkt SET status = 'offen', loesung = NULL, erledigt = NULL WHERE id = ?", (pid,))
            for dok in betroffen:
                # auch Auszüge und Berichte mit Bezügen: entschieden wird dort nur, was noch offen ist
                c.execute("UPDATE dokument SET zustand = 'pruefung', grund = NULL WHERE id = ? AND zustand IN ('ignoriert', 'gebucht') "
                          "AND fassung_von IS NULL", (dok,))
            # „meine Werte behalten“ und „der vorhandene Beleg gilt“ haben nichts entschieden, was neu zu prüfen wäre: Die Frage steht wieder
            # da. Ein neuer Versuch buchte den Beleg ungefragt als weiteren Vorgang, wenn die Buchung inzwischen ihren eigenen hat
            doks += [] if p["art"] == "doppelt_verdacht" and p["loesung"] in ("behalten", "fassung_alt") else sorted(betroffen)
        for dok in dict.fromkeys(doks):
            if c.execute("SELECT zustand FROM dokument WHERE id = ?", (dok,)).fetchone()[0] == "pruefung":
                annahme.versuchen(c, dok)
    db.schreibe(con, fn)
    return {**({"verworfen": True} if any(verworfen) else {}),        # eine spätere Entscheidung zu einem Kurs ging dabei mit
            "pruefpunkte": [pruefliste.als_api(con, pruefliste.zeile(con, i)) for i in dict.fromkeys(ids)],
            "datenstand": db.datenstand(con)}
