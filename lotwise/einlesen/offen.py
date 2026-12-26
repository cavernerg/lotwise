"""Grundsatz des Einlesens: Zu jeder Zeit ist jeder gelesene Vorgang jedes Dokuments gebucht, einer Buchung als
Beleg zugeordnet, ausdrücklich ignoriert (mit Grund), als offener Prüfpunkt sichtbar oder befristet wartend (Kontoumsatz bis
14 Tage auf seinen Beleg). `offene_vorgaenge` findet Lücken; die Nachbewertung macht aus jeder Lücke einen Prüfpunkt, so fällt
auch ein unbekannter Fehler dieser Art auf."""
import datetime as dt
import json

from lotwise import db
from lotwise.einlesen import depots, gegenwerte, pruefliste, schluessel
from lotwise.kern.ableitung import NEUPRUEFUNG

TEILBAR = ("wertpapierabrechnung", *schluessel.ERTRAG)
FRIST_TAGE = 14


def _vorgaenge(e, belegart):
    """Positionen der Vorgänge eines Extrakts: None = der Beleg als Ganzes."""
    if belegart == "kontoauszug":
        return [u["position"] for u in e.get("konto_umsaetze") or [] if schluessel.relevant(u)]
    if belegart in schluessel.BESTAND:
        return [p["zeile"] for p in e.get("bestand") or []]
    if belegart in TEILBAR:
        return [None]
    if belegart in ("kapitalmassnahme",) and ((e.get("vorgaenge") or [{}])[0].get("art") in ("stockdividende", "bezug")):
        return [None]
    return []


UEBERVERKAUF = "bestand_abweichung:ueberverkauf:papier:"   # gemeinsame Überverkauf-Frage je Depot und Papier
EXPLIZIT = ("ignorieren", "kommt_nicht")      # ausdrücklich, aber nur für die Position, zu der es gegeben wurde
# Fragen, die das Einlesen selbst stellt (nur sie decken einen Vorgang; Fragen des Abgleichs oder der Kurse nie)
EIGENE_ARTEN = ("unbekanntes_layout", "rechenprobe", "unbekanntes_papier", "doppelt_verdacht", "eingang_ohne_beleg", "beleg_fehlt",
                "kapitalmassnahme")
VERGLEICH = ("depot_id", "papier_id", "art", "datum", "stueck_e6", "brutto_ct", "gebuehren_ct", "steuern_ct", "netto_ct")


def _eigen(p):
    dok = p["dokument_id"]
    if dok is None:
        return False
    if p["schluessel"].startswith("geloest:"):
        return True                        # „gelöst“ stellt der Kern für den Beleg
    return f"dok:{dok}" in p["schluessel"] and (p["art"] in EIGENE_ARTEN or (p["art"] == "bestand_abweichung" and p["unterart"] == "ueberverkauf"))


def _korrigiert(con, bid):
    """Der Nutzer hat die Buchung geändert (wirksame Korrektur außer Verknüpfung) oder eine Abweichung bestätigt."""
    from lotwise.kern.buchen import ZUM_BEZUG
    return bool(con.execute(f"""SELECT 1 FROM korrektur k WHERE buchung_id = ? AND grund NOT IN ({','.join('?' * len(NEUPRUEFUNG))}) AND feld NOT IN ('beleg_verknuepft', 'ersetzt_durch')
                               AND NOT (feld = 'gehoert_zu' AND grund = ?)
                               AND nimmt_zurueck IS NULL AND NOT EXISTS (SELECT 1 FROM korrektur r WHERE r.nimmt_zurueck = k.id)""",
                            (bid, *NEUPRUEFUNG, ZUM_BEZUG)).fetchone())


def _wirksam(con, bid):
    """Buchung zählt: aktiv und nicht durch ein Storno ohne eigenen Beleg aufgehoben, oder ausdrücklich außer Kraft gesetzt."""
    r = con.execute("SELECT aktiv FROM buchung WHERE id = ?", (bid,)).fetchone()
    if r is None:
        return False
    if not r[0]:
        return bool(con.execute("SELECT 1 FROM korrektur WHERE buchung_id = ? AND feld IN ('aktiv', 'ersetzt_durch')", (bid,)).fetchone())
    s = con.execute("SELECT id FROM buchung WHERE storno_von = ? AND aktiv = 1", (bid,)).fetchone()
    return s is None or bool(con.execute("SELECT 1 FROM beleg_bezug WHERE buchung_id = ? AND rolle = 'haupt'", (s[0],)).fetchone())


def _passt_zum_beleg(con, bid, dok, e):
    """Eine Buchung mit diesem Beleg als Hauptbeleg hat seine Werte (Depot, Papier, Art, Datum, Stück, Beträge), außer der Nutzer hat
    sie korrigiert. Belegwerte, die sich nicht mehr ausrechnen lassen, prüfen nichts."""
    from lotwise.einlesen import buchen_aus_extrakt as bx
    from lotwise.kern import buchen
    if _korrigiert(con, bid) or (e.get("vorgaenge") or [{}])[0].get("zusammenfassung") and \
            con.execute("SELECT 1 FROM beleg_bezug WHERE dokument_id = ? AND rolle = 'bestaetigung'", (dok,)).fetchone():
        return True                         # Rest einer Zusammenfassung: geprüft über die Stückzahl
    try:
        v = e["vorgaenge"][0]
        depot = depots.depot_zu(con, e.get("depot_nummer"))
        b = bx.buchung_aus(con, e, v, depot)
        if v.get("storno"):
            return True                     # Storno: Werte des Originals, geprüft beim Buchen
        fassungen = [b]
        if v.get("fx_quelle") == "ezb" and v.get("valuta") and e["belegart"] == "wertpapierabrechnung":
            # bis Regelfassung 22 zum Kurs der Wertstellung gebucht: bleibt so, ist aber keine Abweichung vom Beleg
            fassungen.append(bx.buchung_aus(con, e, {**v, "kurstag": v["valuta"]}, depot))
        gelesen = [buchen.aus_api(con, {**x, "quelle": "import"}) for x in fassungen]
    except Exception:
        return True
    ist = con.execute("SELECT * FROM buchung WHERE id = ?", (bid,)).fetchone()
    return any(not fehler and all(soll.get(f) == ist[f] for f in VERGLEICH if f in soll) for soll, fehler in gelesen)


def offene_vorgaenge(con, heute=None, nur=None, im_versuch=False) -> list[tuple]:
    """[(dokument_id, position)] ohne Entscheidung, Zuordnung, Grund oder sichtbare Frage. nur: diese Dokumente prüfen.
    im_versuch: sie werden gerade entschieden und gelten nicht als wartend.
    Regeln: ein Bezug zählt nur zu einer wirksamen Buchung, die die Werte des Belegs hat (oder vom Nutzer
    korrigiert ist); ein Teil deckt nur seine Stückzahl; eine beantwortete Frage zählt nur als ausdrückliches Ignorieren ihrer
    Position, sonst über den Bezug, den sie erzeugt hat; nur Fragen des Einlesens decken; Fassung und Ignorieren müssen
    begründet sein; Teile einer Zusammenfassung werden über die Stückzahl gezählt; Bestandszeilen haben die Stück des Berichts."""
    heute = heute or dt.date.today()
    punkte = [dict(r) for r in con.execute("SELECT id, art, unterart, schluessel, dokument_id, status, loesung, daten FROM pruefpunkt")]
    offen_schluessel = {p["schluessel"] for p in punkte if p["status"] == "offen"}
    je_dok, je_pos, behalten, wie_gebucht = set(), set(), set(), set()
    for p in punkte:
        if p["status"] == "offen" and p["schluessel"].startswith(UEBERVERKAUF):     # gemeinsame Frage: deckt alle ihre Belege
            je_dok |= set((json.loads(p["daten"] or "{}")).get("belege") or [])
            continue
        if p["status"] == "offen" and p["unterart"] == "ohne_papier":            # gemeinsame Frage: deckt ihre Zeilen
            je_pos |= {(z["dokument_id"], z["position"]) for z in (json.loads(p["daten"] or "{}")).get("zeilen") or []}
            continue
        if not _eigen(p) or (p["unterart"] == "luecke" and p["status"] == "offen"):
            continue                       # eine offene Lücke ist das Ergebnis der Kontrolle, nicht ihre Deckung
        dok, pos = p["dokument_id"], (json.loads(p["daten"]) if p["daten"] else {}).get("position")
        if p["status"] == "offen":
            (je_pos.add((dok, pos)) if pos is not None else je_dok.add(dok))
        elif p["loesung"] in EXPLIZIT and pos is not None:
            je_pos.add((dok, pos))
        elif p["loesung"] == "behalten" and p["unterart"] == "zusammenfassung":
            wie_gebucht.add(dok)           # der Nutzer behält seine Stückzahl, auch wenn der Beleg mehr nennt
        elif p["loesung"] == "behalten":
            behalten.add(p["schluessel"])  # neu gelesen: nur zu diesem Leseergebnis; ein späteres stellt eine neue Frage
    sql = "SELECT * FROM dokument" + (f" WHERE id IN ({','.join('?' * len(nur))})" if nur is not None else "") + " ORDER BY id"
    luecken = []
    # Nach einer Antwort laufen wartende Belege in Abschnitten weiter (annahme.wartende_bis, nach einem Neustart der Zeitplan);
    # bis ein Lauf fertig ist, ist ein Beleg, der noch einen Versuch bekommt, wartend und keine Lücke
    if not im_versuch and db.einstellung(con, "wartende_bis", None):
        from lotwise.einlesen import annahme
        im_lauf = set(annahme._warten_auf(con, None if nur is None else list(nur)))
    else:
        im_lauf = set()
    from lotwise.einlesen import konto as _k
    _schl, index = {}, _k._einmal(con)

    def schl_alle(e):            # Umsatzschlüssel je Auszug einmal (sonst je Zeile alle Zeilen: quadratisch)
        if id(e) not in _schl:
            _schl[id(e)] = (e, _k.umsatz_schluessel_alle(con, e))
        return _schl[id(e)][1]
    for d in [dict(r) for r in con.execute(sql, list(nur or []))]:
        dok = d["id"]
        if dok in im_lauf:
            continue
        r = con.execute("SELECT daten, id FROM extrakt WHERE dokument_id = ? ORDER BY id DESC LIMIT 1", (dok,)).fetchone()
        e = json.loads(r[0]) if r else None
        if d["fassung_von"] is not None:
            if not _fassung_begruendet(con, d, e, punkte):
                luecken.append((dok, None))
            continue
        if d["zustand"] == "ignoriert":
            if not _ignoriert_begruendet(con, d, e, punkte):
                luecken.append((dok, None))
            continue
        if e is None and d["zustand"] != "fehler" and d["belegart"] not in (None, "mehrere"):
            luecken.append((dok, None))    # gelesen, aber kein Extrakt: darf es nicht geben
            continue
        if dok in je_dok or r and f"rechenprobe:neu_gelesen:dok:{dok}:{r[1]}" in behalten:
            continue
        if e is None:
            luecken.append((dok, None))
            continue
        bezug = {}
        for bid, pos, rolle in con.execute("SELECT buchung_id, position, rolle FROM beleg_bezug WHERE dokument_id = ?", (dok,)):
            if _wirksam(con, bid):
                bezug.setdefault(pos, []).append((bid, rolle))
        positionen = _vorgaenge(e, d["belegart"])
        if any(pos is not None and pos not in positionen and pos >= 0 for pos in bezug) and d["belegart"] == "kontoauszug":
            luecken.append((dok, None))    # Bezug auf eine Position, die der Auszug nicht hat
            continue
        wartet = _wartet_gemeinsam(con, e, offen_schluessel)
        frist = (heute - dt.date.fromisoformat(d["eingang"][:10])).days < FRIST_TAGE
        for pos in positionen:
            if wartet or (dok, pos) in je_pos:
                continue
            if pos is None:
                if bezug and (f"luecke:dok:{dok}:0" in behalten or dok in wie_gebucht) or _ganz_gedeckt(con, dok, e, [x for v in bezug.values() for x in v]):   # Positionen = Teile
                    continue
            elif d["belegart"] == "kontoauszug":
                if (pos in bezug and _umsatz_passt(con, e, pos, bezug[pos])) or \
                        (pos not in bezug and _konto_gedeckt(con, dok, e, pos, frist, index, je_pos, schl_alle)):
                    continue
            elif d["belegart"] in schluessel.BESTAND:
                if _bestandszeile_passt(con, dok, e, pos) or _bestand_ignoriert(con, e, pos):
                    continue
            luecken.append((dok, pos))
    return luecken


def _ganz_gedeckt(con, dok, e, bezuege):
    from decimal import Decimal as D
    haupt = [b for b, rolle in bezuege if rolle == "haupt"]
    teile = [b for b, rolle in bezuege if rolle == "teil"]
    bestaetigt = [b for b, rolle in bezuege if rolle == "bestaetigung"]
    v = (e.get("vorgaenge") or [{}])[0]
    if haupt:
        if not all(_passt_zum_beleg(con, b, dok, e) for b in haupt):
            return False
        return _zusammenfassung_vollstaendig(con, dok, e)
    if teile:   # ein Teil deckt nur seine Stückzahl: die verknüpften Teilwerte müssen die Stück des Belegs sein
        st = 0
        for b in teile:
            for (neu,) in con.execute("""SELECT wert_neu FROM korrektur k WHERE buchung_id = ? AND feld = 'beleg_verknuepft'
                    AND nimmt_zurueck IS NULL AND NOT EXISTS (SELECT 1 FROM korrektur r WHERE r.nimmt_zurueck = k.id)""", (b,)):
                w = json.loads(neu)
                if dok in w.get("dokumente", []) and w.get("rolle") == "teil":
                    st += (w.get("werte") or {}).get("stueck_e6") or 0
        if v.get("zusammenfassung"):      # Rest einer Zusammenfassung als Teil: dazu die bestätigten Einzelbuchungen
            st += sum(con.execute("SELECT coalesce(stueck_e6, 0) FROM buchung WHERE id = ? AND aktiv = 1", (b,)).fetchone()[0]
                      for b in bestaetigt)
        return bool(v.get("stueck")) and st == int(D(v["stueck"]) * 10**6)
    return bool(bestaetigt) and _zusammenfassung_vollstaendig(con, dok, e)


def _umsatz_passt(con, e, pos, bezuege):
    """Die bestätigte bzw. gebuchte Buchung passt zum Umsatz: Betrag in Toleranz (EUR-Konto), Richtung passend."""
    from decimal import Decimal as D
    from lotwise.kern import kandidaten
    u = next(x for x in e["konto_umsaetze"] if x["position"] == pos)
    if (e.get("auszug") or {}).get("waehrung") not in (None, "EUR"):
        return True
    betrag = int(abs(D(u["betrag"])) * 100)
    for bid, _ in bezuege:
        n = con.execute("SELECT netto_ct FROM buchung WHERE id = ?", (bid,)).fetchone()[0]
        if con.execute("SELECT 1 FROM beleg_bezug WHERE buchung_id = ? AND rolle = 'teil'", (bid,)).fetchone():
            if betrag <= abs(n or 0) * 1.01:
                continue                  # gesammelte Handeingabe: der Umsatz zahlt einen ihrer Teile
            return False
        if not kandidaten._nah(abs(n or 0), betrag) and not _teil_oder_steuer(con, bid, u, betrag, n):
            return False
    return True


def _teil_oder_steuer(con, bid, u, betrag, netto_ct):
    """Kontozeile passt trotz anderem Betrag: (a) Teilausführung: alle mit dieser Buchung verknüpften Kontozeilen (auch aus
    anderen Auszügen und Tagen) ergeben zusammen höchstens ihren Betrag, und die Zeile nennt ihre Belegnummer bzw. es sind
    mehrere Zeilen; (b) Steuer oder Zuzahlung eines Zugangs ohne Betrag (Bezug, Abspaltung, Wahldividende, Eingang): die
    Zeile ist eine Belastung in Höhe der Steuern der Buchung oder die Buchung hat keinen Betrag."""
    from decimal import Decimal as D
    from lotwise.kern import kandidaten
    from lotwise.kern.ableitung import ZUGANG
    r = con.execute("SELECT art, steuern_ct FROM buchung WHERE id = ?", (bid,)).fetchone()
    if r and r[0] in ZUGANG and r[0] != "kauf" and D(u["betrag"]) < 0 and \
            (not netto_ct or (r[1] and kandidaten._nah(abs(r[1]), betrag))):
        return True
    zeilen = []
    for dok, pos, daten in con.execute("""SELECT z.dokument_id, z.position, x.daten FROM beleg_bezug z JOIN dokument d ON d.id = z.dokument_id
            JOIN extrakt x ON x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = z.dokument_id)
            WHERE z.buchung_id = ? AND z.position IS NOT NULL AND d.belegart = 'kontoauszug'""", (bid,)):
        x = next((y for y in json.loads(daten).get("konto_umsaetze") or [] if y["position"] == pos), None)
        if x:
            zeilen.append(x)
    summe = sum(int(abs(D(x["betrag"])) * 100) for x in zeilen)
    belegnr = u.get("belegnummer") and con.execute("""SELECT 1 FROM beleg_schluessel k JOIN beleg_bezug z ON z.dokument_id = k.dokument_id
            WHERE z.buchung_id = ? AND z.rolle IN ('haupt','teil') AND k.schluessel IN (?, ?)""",
                                                   (bid, f"abr:{u['belegnummer']}", f"teil:{u['belegnummer']}")).fetchone()
    return (len(zeilen) > 1 or bool(belegnr)) and 0 < summe <= abs(netto_ct or 0) * 1.01


def _bestandszeile_passt(con, dok, e, zeile):
    from decimal import Decimal as D
    r = con.execute("SELECT stueck_e6 FROM bestand_bank WHERE dokument_id = ? AND zeile = ?", (dok, zeile)).fetchone()
    p = next(x for x in e["bestand"] if x["zeile"] == zeile)
    return r is not None and r[0] == int(D(p["stueck"]) * 10**6)


def _zusammenfassung_vollstaendig(con, dok, e):
    """Eine Zusammenfassung ist ganz gedeckt, wenn die Stück aller wirksamen Buchungen mit Bezug zu ihr ihre Stück ergeben."""
    v = (e.get("vorgaenge") or [{}])[0]
    if not v.get("zusammenfassung") or not v.get("stueck"):
        return True
    if con.execute("SELECT 1 FROM beleg_bezug WHERE dokument_id = ? AND rolle = 'teil'", (dok,)).fetchone():
        return True                        # Teil einer gesammelten Handeingabe: dort gezählt
    summe = con.execute("""SELECT coalesce(sum(b.stueck_e6), 0) FROM buchung b WHERE b.aktiv = 1 AND b.id IN
                           (SELECT buchung_id FROM beleg_bezug WHERE dokument_id = ?)""", (dok,)).fetchone()[0]
    # Teil storniert (Antwort teil_storniert): die Stück des Stornobelegs fehlen der Buchung zu Recht
    for (daten,) in con.execute("""SELECT x.daten FROM beleg_bezug z JOIN extrakt x ON x.dokument_id = z.dokument_id
            WHERE z.rolle = 'bestaetigung' AND z.dokument_id <> ? AND z.buchung_id IN (SELECT buchung_id FROM beleg_bezug WHERE dokument_id = ?)
            AND x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = z.dokument_id)""", (dok, dok)):
        sv = (json.loads(daten).get("vorgaenge") or [{}])[0]
        if sv.get("storno") and sv.get("stueck"):
            from decimal import Decimal
            summe += int(Decimal(sv["stueck"]) * 10**6)
    from decimal import Decimal
    return summe == int(Decimal(v["stueck"]) * 10**6)


def _buchungswerte(e):
    """Was eine Fassung mit ihrem Beleg gemeinsam haben muss, damit nichts anders gebucht wäre."""
    return [{k: v.get(k) for k in ("art", "storno", "isin", "datum", "zahltag", "stueck", "kurswert", "endbetrag", "endbetrag_eur",
                                   "brutto", "netto", "netto_eur")} for v in e.get("vorgaenge") or []] + \
        [(u.get("buchungstag"), u.get("betrag")) for u in e.get("konto_umsaetze") or []] + \
        [(p.get("isin"), p.get("stueck")) for p in e.get("bestand") or []]


def _fassung_begruendet(con, d, e, punkte):
    """Eine Fassung hat dieselben Werte wie ihr Beleg, ist ein passender Teil einer Zusammenfassung oder wurde vom Nutzer so
    beantwortet."""
    r = con.execute("SELECT daten FROM extrakt WHERE dokument_id = ? ORDER BY id DESC LIMIT 1", (d["fassung_von"],)).fetchone()
    if e is None or r is None:
        return False
    alt = json.loads(r[0])
    if schluessel.inhalt(alt) == schluessel.inhalt(e) and set(schluessel.schluessel(e, con)) & set(schluessel.schluessel(alt, con)):
        return True                        # gleicher Schlüssel und gleiche Werte
    antworten = {p["loesung"] for p in punkte if p["dokument_id"] == d["id"] and p["unterart"] == "fassung" and p["status"] != "offen"}
    if antworten & set(gegenwerte.FASSUNG) or "fassung" in antworten and _buchungswerte(alt) == _buchungswerte(e):
        return True                        # vom Nutzer so beantwortet: dieselben Buchungswerte, oder er hat gewählt, welche gelten
    nr, v = (e.get("schluessel") or {}).get("belegnummer"), (e.get("vorgaenge") or [{}])[0]
    teil = next((t for t in ((alt.get("vorgaenge") or [{}])[0].get("teilausfuehrungen") or []) if t.get("beleg") == nr), None)
    from decimal import Decimal as D
    return bool(teil) and D(teil["stueck"]) == D(v.get("stueck") or "0") and D(teil["kurswert"]) == D(v.get("kurswert") or "0")


def _ignoriert_begruendet(con, d, e, punkte):
    from lotwise.einlesen import buchen_aus_extrakt as bx
    from lotwise.lesen.erkennung import OHNE_BUCHUNGSINHALT
    grund, art, dok = d["grund"], d["belegart"], d["id"]
    eigene = [p for p in punkte if p["dokument_id"] == dok or p["schluessel"].startswith(UEBERVERKAUF)
              and dok in (json.loads(p["daten"] or "{}")).get("belege", [])]
    if grund == "ohne Buchungsinhalt":
        return art in OHNE_BUCHUNGSINHALT or art in bx.NUR_VORSCHLAG
    if grund == "Ankündigung ohne Buchung":
        return art in bx.ANKUENDIGUNG
    if grund == bx.ABGELEGT:
        return any(p["loesung"] == "ablegen" and p["status"] != "offen" for p in eigene)
    if grund in ("ignoriert (Prüfliste)", "mehrere Belege, einzeln hochgeladen"):
        return any(p["loesung"] in ("ignorieren", "erledigt") and p["status"] != "offen" for p in eigene)
    if e is None:
        return False
    if grund == "Depot ignoriert":
        nummern = {depots.nummer(e.get("depot_nummer"))} | {depots.nummer(p.get("depot_nummer")) for p in e.get("bestand") or []}
        return any(depots.depot_zu(con, n) == depots.IGNORIERT for n in nummern if n)
    if grund == "Konto ignoriert":
        return depots.konto_zu(con, (e.get("auszug") or {}).get("konto")) == depots.IGNORIERT
    if grund == "ohne Wertpapierumsatz":
        return not any(schluessel.relevant(u) for u in e.get("konto_umsaetze") or [])
    if grund == "Papier ignoriert":
        return any(p["art"] == "unbekanntes_papier" and p["status"] == "verworfen" and p["schluessel"].split(":", 1)[1] in
                   {k for v in e.get("vorgaenge") or [] for k in (v.get("isin"), v.get("wkn"))} for p in punkte)
    return False


def _wartet_gemeinsam(con, e, offen_schluessel):
    """Der Beleg wartet auf eine gemeinsame Frage (neues Depot oder Konto, unbekanntes Papier)."""
    teile = [e]
    nummern = set()
    kennungen = set()
    for x in teile:
        nummern |= {depots.nummer(x.get("depot_nummer"))} | {depots.nummer(u.get("depot_nummer")) for u in x.get("konto_umsaetze") or []}
        nummern |= {depots.nummer(p.get("depot_nummer")) for p in x.get("bestand") or []}
        kennungen |= {v.get("isin") or v.get("wkn") for v in x.get("vorgaenge") or []}
        kennungen |= {p.get("isin") or p.get("wkn") for p in x.get("bestand") or []}
    konto = depots.nummer((e.get("auszug") or {}).get("konto"))
    return any(f"neues_depot:{n}" in offen_schluessel for n in nummern if n) or f"neues_konto:{konto}" in offen_schluessel or \
        any(f"unbekanntes_papier:{k}" in offen_schluessel for k in kennungen if k)


def _konto_gedeckt(con, dok, e, pos, frist, index, je_pos, schl_alle=None):
    from lotwise.einlesen import konto as k
    u = next(x for x in e["konto_umsaetze"] if x["position"] == pos)
    schl = (schl_alle(e) if schl_alle else k.umsatz_schluessel_alle(con, e))[pos]
    r = con.execute("SELECT dokument_id FROM beleg_schluessel WHERE schluessel = ?", (schl,)).fetchone()
    if r and r[0] != dok:
        # derselbe Umsatz steht in einem anderen Auszug: nur, wenn er dort wirklich steht und dort gedeckt ist
        x = con.execute("SELECT daten FROM extrakt WHERE dokument_id = ? ORDER BY id DESC LIMIT 1", (r[0],)).fetchone()
        ander = json.loads(x[0]) if x else {}
        pos2 = next((p for p, s in k.umsatz_schluessel_alle(con, ander).items() if s == schl), None)
        u2 = next((y for y in ander.get("konto_umsaetze") or [] if y["position"] == pos2), None)
        if u2 is None:
            return False
        return bool(con.execute("SELECT 1 FROM beleg_bezug WHERE dokument_id = ? AND position = ?", (r[0], u2["position"])).fetchone()) \
            or (r[0], u2["position"]) in je_pos or \
            (u2["kategorie"] in k.PARTNER and u2["kategorie"] not in k.FRAGEN)
    if depots.konto_zu(con, (e.get("auszug") or {}).get("konto")) == depots.IGNORIERT:
        return True
    if u.get("depot_nummer") and depots.depot_zu(con, u["depot_nummer"]) == depots.IGNORIERT:
        return True
    if u.get("kategorie") in k.ZU_PAPIER and not u.get("depot_nummer") and \
            k._depot_der_erstattung(con, u, depots.konto_zu(con, (e.get("auszug") or {}).get("konto")), index) == k.WARTET:
        return True                        # Erstattung wartet auf den Beleg oder die Depotfrage, die ihr Depot nennen
    return frist and u["kategorie"] in k.PARTNER and u["kategorie"] not in k.FRAGEN


def _bestand_ignoriert(con, e, zeile):
    p = next(x for x in e["bestand"] if x["zeile"] == zeile)
    return depots.depot_zu(con, p.get("depot_nummer")) == depots.IGNORIERT


VOLL_ALLE_S = 3600      # so oft (Sekunden) prüft ein Schreibvorgang alle Dokumente
STAND = ("dokument", "beleg_bezug", "buchung", "korrektur", "pruefpunkt", "extrakt", "bestand_bank")


def _betroffen(con):
    """Dokumente, an denen sich seit der letzten Nachbewertung etwas geändert haben kann (neue Zeilen in einer der Tabellen,
    beantwortete Fragen), dazu alle noch nicht abgeschlossenen. So bleibt die Selbstkontrolle je Schreibvorgang klein."""
    alt = db.einstellung(con, "selbstkontrolle", None)
    jetzt = {t: con.execute(f"SELECT coalesce(max(id), 0) FROM {t}").fetchone()[0] for t in STAND}
    if alt is None:
        return None, jetzt                                   # erstes Mal: alles
    # Auszüge in `gelesen` (Zeilen warten bis zu 14 Tage auf ihren Beleg) nur, wenn sich bei ihnen etwas getan hat (unten)
    # oder seit der letzten Prüfung ein Tag vergangen ist (Frist); sonst wäre jeder Schreibvorgang linear in ihrer Zahl
    neuer_tag = (alt.get("zeit") or "")[:10] != con.execute("SELECT date('now')").fetchone()[0]
    doks = {r[0] for r in con.execute(f"""SELECT id FROM dokument WHERE id > ? OR zustand = 'fehler'
                                          {"OR zustand = 'gelesen'" if neuer_tag else "OR (zustand = 'gelesen' AND belegart <> 'kontoauszug')"}
                                          OR id IN (SELECT dokument_id FROM pruefpunkt WHERE unterart = 'luecke' AND status = 'offen')""",
                                      (alt["dokument"],))}
    # Belege in `pruefung` ohne eigene Änderung warten meist auf eine gemeinsame Frage: alle nur, wenn sich eine solche
    # Frage geändert hat (sonst wäre jeder Schreibvorgang linear in der Zahl der Wartenden)
    if con.execute("""SELECT 1 FROM pruefpunkt WHERE (schluessel LIKE 'neues_%' OR schluessel LIKE 'unbekanntes_papier:%')
                      AND (id > ? OR erledigt >= ?)""", (alt["pruefpunkt"], alt.get("zeit", ""))).fetchone():
        doks |= {r[0] for r in con.execute("SELECT id FROM dokument WHERE zustand = 'pruefung'")}
    doks |= {r[0] for r in con.execute("SELECT dokument_id FROM beleg_bezug WHERE id > ?", (alt["beleg_bezug"],))}
    doks |= {r[0] for r in con.execute("SELECT dokument_id FROM extrakt WHERE id > ?", (alt["extrakt"],))}
    doks |= {r[0] for r in con.execute("SELECT dokument_id FROM bestand_bank WHERE id > ?", (alt["bestand_bank"],))}
    doks |= {r[0] for r in con.execute("""SELECT dokument_id FROM pruefpunkt WHERE dokument_id IS NOT NULL AND (id > ?
                                          OR erledigt >= ? OR status = 'offen')""", (alt["pruefpunkt"], alt.get("zeit", "")))}
    doks |= {r[0] for r in con.execute("""SELECT z.dokument_id FROM beleg_bezug z WHERE z.buchung_id IN
                                          (SELECT id FROM buchung WHERE id > ? UNION SELECT buchung_id FROM korrektur WHERE id > ?
                                           UNION SELECT storno_von FROM buchung WHERE id > ?)""",
                                       (alt["buchung"], alt["korrektur"], alt["buchung"]))}
    doks |= {r[0] for r in con.execute("SELECT id FROM dokument WHERE fassung_von IN (SELECT id FROM dokument WHERE id > ?)", (alt["dokument"],))}
    return doks - {None}, jetzt


def luecke_grund(con, dok, pos) -> dict:
    """Warum hat diese Position keine Entscheidung? {"art", "text", "daten"} für den Nutzer (die Frage sagt, was fehlt)."""
    from decimal import Decimal as D
    d = con.execute("SELECT belegart, zustand FROM dokument WHERE id = ?", (dok,)).fetchone()
    r = con.execute("SELECT daten FROM extrakt WHERE dokument_id = ? ORDER BY id DESC LIMIT 1", (dok,)).fetchone()
    e = json.loads(r[0]) if r else {}
    bezug = [b for (b,) in con.execute("SELECT buchung_id FROM beleg_bezug WHERE dokument_id = ? AND position IS ?", (dok, pos))
             if _wirksam(con, b)]
    if d and d[0] == "kontoauszug" and pos is not None:
        u = next((x for x in e.get("konto_umsaetze") or [] if x["position"] == pos), {})
        zeile = f"Die Zahlung vom {u.get('buchungstag')} über {u.get('betrag')} {u.get('waehrung') or 'EUR'}"
        if bezug:
            n = con.execute("SELECT netto_ct FROM buchung WHERE id = ?", (bezug[0],)).fetchone()[0]
            return {"art": "betrag", "text": f"{zeile} ist mit einer Buchung über {D(n or 0) / 100} EUR verbunden; die Beträge passen "
                                             "nicht. Buchung korrigieren oder diese Zeile ignorieren.", "daten": {"buchung_id": bezug[0]}}
        return {"art": "ohne_buchung", "text": f"{zeile} ({u.get('kategorie')}) hat weder Beleg noch Buchung. Buchen oder ignorieren.",
                "daten": {"umsatz": {k: u.get(k) for k in ("buchungstag", "valuta", "betrag", "waehrung", "kategorie", "isin", "wkn",
                                                            "stueck")}}}
    if bezug:
        from lotwise.einlesen import buchen_aus_extrakt as bx
        tot, gebucht = bx.unwirksam(con, dok, nur_gebucht=True)
        if tot:
            return {"art": "abweichung", "text": "Die Buchung zu diesem Beleg ist zurückgenommen und zählt nicht mit. Wieder mitzählen "
                                                 "oder den Beleg ignorieren.", "daten": {"ausser_kraft": tot}}
        return {"art": "abweichung", "text": "Die gebuchten Werte decken den Beleg nicht ganz (Stück oder Beträge weichen ab). "
                                             "Buchung korrigieren oder so lassen.", "daten": {"bleibt": True} if gebucht else {}}
    if d and d[1] == "ignoriert":
        return {"art": "ignoriert", "text": "Der Beleg ist ohne passenden Grund beiseitegelegt. Buchen oder ausdrücklich ignorieren."}
    return {"art": "ungebucht", "text": "Der Beleg ist gelesen, aber nicht gebucht und hat keine offene Frage. So buchen oder ignorieren."}


def annahme_wartend(con, doks):
    from lotwise.einlesen import annahme
    return annahme._warten_auf(con, None if doks is None else list(doks))


def _ueberverkauf_belege(con):
    """Gemeinsame Überverkauf-Fragen: nur Belege, die noch in Prüfung sind, warten; ohne sie erledigt sich die Frage."""
    from lotwise.einlesen import buchen_aus_extrakt as bx
    for pid, daten in con.execute("SELECT id, daten FROM pruefpunkt WHERE status = 'offen' AND schluessel LIKE ?",
                                  (UEBERVERKAUF + "%",)).fetchall():
        for dok in (json.loads(daten or "{}")).get("belege") or []:
            r = con.execute("SELECT zustand FROM dokument WHERE id = ?", (dok,)).fetchone()
            if r is None or r[0] != "pruefung":
                bx.ueberverkauf_aufraeumen(con, dok)


def _ausser_kraft_fragen(con):
    """„Schon da, aber außer Kraft: jetzt buchen?“ gilt nur, solange das stimmt. Sonst wird der Beleg neu entschieden: Zählt die alte
    Buchung wieder, liegt er als weitere Fassung dabei, und die Frage erledigt sich."""
    from lotwise.einlesen import annahme, buchen_aus_extrakt as bx
    for dok, daten in con.execute("""SELECT dokument_id, daten FROM pruefpunkt WHERE status = 'offen' AND unterart = 'fassung'
                                     AND json_extract(daten, '$.ausser_kraft') IS NOT NULL""").fetchall():
        if not bx.noch_ausser_kraft(con, json.loads(daten)):
            annahme.versuchen(con, dok)


def nachbewerten(con, alle=False):
    """Haken nach jedem Schreibvorgang: jede Lücke wird ein Prüfpunkt, eine überholte Lücke erledigt sich. Geprüft werden die
    betroffenen Dokumente; alle=True prüft alles (Zeitplan, einmal am Tag)."""
    _ueberverkauf_belege(con)
    _ausser_kraft_fragen(con)
    from lotwise.einlesen import zweimal
    zweimal.nachfuehren(con)
    letzte = (db.einstellung(con, "selbstkontrolle", None) or {}).get("voll", "")
    jetzt_ = dt.datetime.now(dt.timezone.utc)
    alle = alle or letzte < (jetzt_ - dt.timedelta(seconds=VOLL_ALLE_S)).isoformat()   # ab und zu alles: so fällt auch
    doks, jetzt = (None, None) if alle else _betroffen(con)                              # ein unbekannter Fehler auf
    # eine Fassung hat immer den Zustand ihres ersten Dokuments (nie eine eigene Prüfung)
    con.execute("""UPDATE dokument SET zustand = (SELECT w.zustand FROM dokument w WHERE w.id = dokument.fassung_von)
                   WHERE fassung_von IS NOT NULL AND zustand IS NOT (SELECT w.zustand FROM dokument w WHERE w.id = dokument.fassung_von)""")
    luecken = offene_vorgaenge(con, nur=doks)
    gefunden = {f"luecke:dok:{dok}:{pos or 0}" for dok, pos in luecken}
    for dok, pos in luecken:
        grund = luecke_grund(con, dok, pos)
        pid = pruefliste.anlegen(con, "unbekanntes_layout", f"luecke:dok:{dok}:{pos or 0}", "Beleg ohne Entscheidung: " + grund["text"],
                           unterart="luecke", dokument_id=dok,
                           daten={**({"position": pos} if pos is not None else {}), "grund": grund["art"], **grund.get("daten", {})})
        if grund["art"] == "abweichung" and not pruefliste.offen(con, pid):
            continue                       # gebucht, und der Nutzer hat die Abweichung schon beantwortet: dabei bleibt es
        con.execute("UPDATE dokument SET zustand = 'pruefung' WHERE id = ? AND zustand IN ('gelesen', 'gebucht')", (dok,))
    # Belege, die im laufenden Nachlauf noch ihren Versuch bekommen, prüft die Kontrolle nicht: ihre offene Lücke bleibt,
    # wie sie ist (sonst schlösse sie sich während des Nachlaufs und öffnete sich danach wieder)
    im_lauf = set(annahme_wartend(con, doks)) if db.einstellung(con, "wartende_bis", None) else set()
    for pid, s, dok in con.execute("SELECT id, schluessel, dokument_id FROM pruefpunkt WHERE unterart = 'luecke' AND status = 'offen'").fetchall():
        if s not in gefunden and (doks is None or dok in doks) and dok not in im_lauf:
            pruefliste.erledigen(con, pid)          # überholt: die Lücke gibt es nicht mehr
    if jetzt is not None or alle:
        jetzt = jetzt or {t: con.execute(f"SELECT coalesce(max(id), 0) FROM {t}").fetchone()[0] for t in STAND}
        jetzt["zeit"] = con.execute("SELECT strftime('%Y-%m-%dT%H:%M:%S','now')").fetchone()[0]
        jetzt["voll"] = jetzt_.isoformat() if alle else letzte
        con.execute("INSERT INTO einstellung(schluessel, wert) VALUES ('selbstkontrolle', ?) ON CONFLICT(schluessel) DO UPDATE SET wert = excluded.wert",
                    (json.dumps(jetzt),))
