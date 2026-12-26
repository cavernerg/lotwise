"""Kontoauszüge und Bestandsberichte.

Kontoauszug: Kauf, Verkauf, Erträge bucht er nie selbst, er bestätigt sie (Rolle bestaetigung, Position = Umsatz). Partner
ist die Abrechnung bzw. der Ertragsbeleg (Belegnummer, sonst Konto, Valuta und Betrag exakt) oder eine Handbuchung.
Umsatz ohne Partner: nach 14 Tagen ab Eingang des Auszugs `beleg_fehlt`. Selbst gebucht: Depotentgelt und Erstattungen
(gebuehr, steuer ohne Papier). Kapitaltransaktionen und fällige Wertpapiere: immer Prüfpunkt mit Vorschlag.
Depot einer Zeile: gedruckte Depotnummer, sonst über das Papier, sonst das Depot des Kontos, sonst Prüfpunkt.
`nachbewerten` läuft nach jedem Schreibvorgang: Partner suchen, beleg_fehlt anlegen oder erledigen, U4 im Abgleich."""
import contextlib
import contextvars
import datetime as dt
import json
import re
from decimal import Decimal as D

from lotwise import db
from lotwise.einlesen import depots, papier_selbst, pruefliste, schluessel, wartebeleg
from lotwise.einlesen.buchen_aus_extrakt import Problem, _zusammen, beleg_buchen, ergebnis, jungster_extrakt
from lotwise.kern import buchen, kandidaten
from lotwise.kern.ableitung import ABGANG, ERTRAG, KONTO, ZUGANG, bestand as bestand_e6, je_gruppe
from lotwise.zahlen import GRENZE, cent, e6

FRIST_TAGE = 14
PARTNER = {"kauf": ZUGANG, "verkauf": ABGANG, "ertrag": ERTRAG, "vorabpauschale": ("vorabpauschale",),
           "ertrag_storno": ERTRAG, "storno_sonst": ZUGANG + ABGANG + ERTRAG, "faellig": ("rueckzahlung",)}
SELBST = {"depotentgelt": "gebuehr", "entgelt_erstattung_depot": "gebuehr", "depotwechselpraemie": "gebuehr",
          "steuererstattung_wertpapier": "steuer", "quellensteuer_erstattung": "steuer", "steuererstattung_sonst": "steuer"}
FRAGEN = ("kapitaltransaktion", "faellig")
heute = dt.date.today        # Tests setzen den Tag


def _auszug(e):
    return e.get("auszug") or {}


# Erstattungen zu einem Wertpapier: das Depot kommt aus dem Papier oder der Abrechnung, nie still aus dem Konto
ZU_PAPIER = ("steuererstattung_wertpapier", "quellensteuer_erstattung")
WP_BELEG = re.compile(r"\bzu:\s*WP(\d{10})\b")


def _papier_der_zeile(c, u):
    for k in (u.get("isin"), u.get("wkn")):
        if k and (p := buchen.papier_id(c, k)) is not None:
            return p
        if k and (r := c.execute("SELECT id FROM papier WHERE wkn = ? AND ist_index = 0", (k,)).fetchone()):
            return r[0]                    # WKN steht nur als Stammdatum am Papier
    return None


WARTET = "wartet"            # Depot einer Erstattung kann noch aus einem wartenden Beleg kommen: die Zeile wartet
BERICHTIGT = "Depot der Erstattung aus den Belegen berichtigt"
UNKLAR = "Depot der Erstattung nicht mehr eindeutig: Frage gestellt"
MIT_IGNORIERT = "Erstattung zu einem Papier eines ignorierten Depots: mit ignoriert"


def erstattung_index(c) -> dict:
    """Was die Belege über Papiere und Depots wissen, auch noch nicht gebuchte (wartende) Belege: {"kennung": {ISIN/WKN:
    {Depotnummer}}, "beleg": {Belegnummer: {Depotnummer}}}. Einmal je Durchlauf gelesen (SQLite liest das JSON)."""
    aus = {"kennung": {}, "beleg": {}}
    for nr, isin, wkn, beleg in c.execute(
            """SELECT json_extract(x.daten, '$.depot_nummer'), json_extract(v.value, '$.isin'), json_extract(v.value, '$.wkn'),
                      json_extract(x.daten, '$.schluessel.belegnummer')
               FROM dokument d JOIN extrakt x ON x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = d.id),
                    json_each(x.daten, '$.vorgaenge') v
               WHERE d.fassung_von IS NULL AND d.belegart <> 'kontoauszug'
               UNION ALL
               SELECT json_extract(v.value, '$.depot_nummer'), json_extract(v.value, '$.isin'), json_extract(v.value, '$.wkn'), NULL
               FROM dokument d JOIN extrakt x ON x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = d.id),
                    json_each(x.daten, '$.bestand') v
               WHERE d.fassung_von IS NULL"""):
        n = depots.nummer(nr)
        if not n:
            continue
        for k in (isin, wkn):
            if k:
                aus["kennung"].setdefault(k, set()).add(n)
        if beleg:
            aus["beleg"].setdefault(str(beleg), set()).add(n)
    return aus


OHNE_PAPIER = "eingang_ohne_beleg:ohne_papier"     # gemeinsame Frage: Erstattungen ohne jede Papierangabe, welches Depot?
ENTSCHIEDEN = "erstattung_depot"                    # Einstellung {"<dok>:<pos>": Depot-ID | "ignoriert"}: Antworten darauf


def ohne_papier(c, u) -> bool:
    """Erstattung ohne ISIN, WKN und ohne Belegnummer einer Abrechnung: nichts, woraus das Depot folgen könnte."""
    return not (u.get("isin") or u.get("wkn") or WP_BELEG.search(u.get("text") or ""))


def _entschieden(c, dok, pos):
    return (db.einstellung(c, ENTSCHIEDEN, None) or {}).get(f"{dok}:{pos}")


def _ohne_papier_frage(c, dok, u):
    """Zeile in die gemeinsame Frage aufnehmen (eine offene je Konto-Datenbank); daten.zeilen ist die Einzelansicht."""
    s = OHNE_PAPIER
    n = 1
    while (r := c.execute("SELECT status, loesung FROM pruefpunkt WHERE schluessel = ?", (s,)).fetchone()) and \
            r[0] != "offen" and r[1] != "von selbst":
        n += 1
        s = f"{OHNE_PAPIER}:{n}"                       # die frühere ist beantwortet: neue Frage für neue Zeilen
    alt = c.execute("SELECT id, daten FROM pruefpunkt WHERE schluessel = ? AND status = 'offen'", (s,)).fetchone()
    zeile = {"dokument_id": dok, "position": u["position"], "umsatz": _kurz(u), "text": (u.get("text") or "")[:160]}
    vorhanden = (json.loads(alt[1] or "{}").get("zeilen") if alt else []) or []
    if zeile in vorhanden:                             # steht schon so darin: nichts zu schreiben
        _frage_ohne_depot_schliessen(c, dok, u["position"])
        return alt[0]
    zeilen = [z for z in vorhanden if (z["dokument_id"], z["position"]) != (dok, u["position"])] + [zeile]
    zeilen.sort(key=lambda z: (z["umsatz"].get("buchungstag") or "", z["dokument_id"], z["position"]))
    text = f"{len(zeilen)} Erstattung{'en' if len(zeilen) != 1 else ''} ohne Papierangabe: welches Depot?"
    pid = pruefliste.anlegen(c, "eingang_ohne_beleg", s, text, unterart="ohne_papier", dokument_id=zeilen[0]["dokument_id"],
                             daten={"zeilen": zeilen, "anzahl": len(zeilen)})
    _frage_ohne_depot_schliessen(c, dok, u["position"])   # eine frühere Einzelfrage geht darin auf
    return pid


def entscheiden_ohne_papier(c, p, depot, nur=None):
    """Antwort auf die gemeinsame Frage: depot (Depot-ID oder "ignoriert") für alle Zeilen oder nur die genannten
    [[dokument_id, position], …]; die übrigen bleiben in der Frage."""
    daten = json.loads(p["daten"] or "{}")
    zeilen = daten.get("zeilen") or []
    wahl = {(z["dokument_id"], z["position"]) for z in zeilen} if nur is None else {tuple(x) for x in nur}
    karte = dict(db.einstellung(c, ENTSCHIEDEN, None) or {})
    for z in zeilen:
        if (z["dokument_id"], z["position"]) in wahl:
            karte[f"{z['dokument_id']}:{z['position']}"] = depot
    c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES (?, ?)", (ENTSCHIEDEN, json.dumps(karte)))
    rest = [z for z in zeilen if (z["dokument_id"], z["position"]) not in wahl]
    if rest and nur is not None:
        c.execute("UPDATE pruefpunkt SET daten = ?, text = ?, dokument_id = ? WHERE id = ?",
                  (json.dumps({**daten, "zeilen": rest, "anzahl": len(rest)}),
                   f"{len(rest)} Erstattung{'en' if len(rest) != 1 else ''} ohne Papierangabe: welches Depot?", rest[0]["dokument_id"], p["id"]))
    return [(z["dokument_id"], z["position"]) for z in zeilen if (z["dokument_id"], z["position"]) in wahl], bool(rest and nur is not None)


def _depot_der_erstattung(c, u, konto_depot, holen=None):
    """Depot einer Erstattung zu einem Wertpapier ohne gedruckte Depotnummer, aus allen Belegen (auch wartenden) und Buchungen:
    die Abrechnung „zu: WP<Belegnummer>“, sonst alle Depots, in denen das Papier vorkommt. Ergebnis: Depot-ID; IGNORIERT
    (gehört nur zu ignorierten Depots); WARTET (ein Beleg dazu steht in einem noch nicht zugeordneten Depot); None (mehrere
    Depots: Frage). Ohne jeden Hinweis: das Depot des Kontos, wenn es nur ein Depot gibt, sonst None. Spätere Belege können
    das ändern; nachbewerten berichtigt dann automatisch gebuchte Zeilen."""
    idx = holen("erstattung") if holen is not None else erstattung_index(c)
    nummern, ziele = set(), set()
    m = WP_BELEG.search(u.get("text") or "")
    if m and m.group(1) in idx["beleg"]:
        nummern = idx["beleg"][m.group(1)]
    else:
        pid = _papier_der_zeile(c, u)
        kennungen = {u.get("isin"), u.get("wkn")}
        if pid is not None:
            kennungen |= {r[0] for r in c.execute("SELECT isin FROM papier WHERE id = ? UNION SELECT wkn FROM papier WHERE id = ? "
                                                  "UNION SELECT kennung FROM papier_kennung WHERE papier_id = ?", (pid, pid, pid))}
            ziele |= {r[0] for r in c.execute("SELECT DISTINCT depot_id FROM buchung WHERE papier_id = ? AND aktiv = 1", (pid,))}
        for k in kennungen - {None}:
            nummern = nummern | idx["kennung"].get(k, set())
    ziele |= {depots.depot_zu(c, n) for n in nummern}
    if None in ziele:
        return WARTET
    echte = ziele - {depots.IGNORIERT}
    if len(echte) == 1 and depots.IGNORIERT not in ziele:
        return echte.pop()
    if ziele == {depots.IGNORIERT}:
        return depots.IGNORIERT
    if ziele:
        return _verkauf_am_tag(c, u, echte)    # mehrere Depots: am Tag eines Verkaufs in genau einem Depot dieses, sonst None
    return konto_depot if c.execute("SELECT count(*) FROM depot").fetchone()[0] == 1 else None


VERKAUF_TAGE = 3     # Erstattung zu einem Verkauf: Buchungstag der Zeile höchstens so weit vom Verkauf entfernt


def _verkauf_am_tag(c, u, depots_):
    """Erstattung zu einem Papier in mehreren Depots: gab es am Tag (±VERKAUF_TAGE) einen Abgang des Papiers in genau einem
    dieser Depots, gehört sie dorthin (die Bank erstattet die Steuer des Verkaufs); sonst None (Frage)."""
    pid = _papier_der_zeile(c, u)
    tag = u.get("valuta") or u.get("buchungstag")
    if pid is None or not tag:
        return None
    platz = ",".join("?" * len(ABGANG))
    mit = {r[0] for r in c.execute(f"""SELECT DISTINCT depot_id FROM buchung WHERE papier_id = ? AND aktiv = 1 AND art IN ({platz})
                                       AND abs(julianday(datum) - julianday(?)) <= ?""", (pid, *ABGANG, tag, VERKAUF_TAGE))}
    mit &= set(depots_)
    return mit.pop() if len(mit) == 1 else None


def _depot_der_zeile(c, u, konto_depot, holen=None):
    """Gedruckte Depotnummer, sonst das einzige Depot mit Bestand des Papiers, sonst das Depot des Kontos. Erstattungen zu
    einem Wertpapier: _depot_der_erstattung (kann auch WARTET sein)."""
    if u.get("depot_nummer"):
        return depots.depot_zu(c, u["depot_nummer"]) or None
    if u.get("kategorie") in ZU_PAPIER:
        return _depot_der_erstattung(c, u, konto_depot, holen)
    pid = next((p for k in (u.get("isin"), u.get("wkn")) if k and (p := buchen.papier_id(c, k)) is not None), None)
    if pid is not None:
        holen = holen or _einmal(c)
        (pap, gruppen), selbst_ = holen("bestand"), holen("selbst")
        # ohne die von selbst gebuchten Kontozeilen: Welche schon gebucht ist, darf nicht entscheiden, wohin die nächste gehört
        ohne = {k: [b for b in g if b["id"] not in selbst_] for k, g in gruppen.items() if k[1] == pap.heute(pid)}
        mit = [d for (d,) in c.execute("SELECT id FROM depot") if bestand_e6(c, d, pid, u["buchungstag"], (pap, ohne)) > 0]
        if len(mit) == 1:
            return mit[0]
    return konto_depot


def _ignoriert_vermerken(c, dok, u, text="Erstattung zu einem Papier eines ignorierten Depots: mit ignoriert."):
    """Erstattung zu einem Papier, das nur in ignorierten Depots vorkommt: mit ignoriert, sichtbar in der Prüfliste."""
    pid = pruefliste.anlegen(c, "eingang_ohne_beleg", f"eingang_ohne_beleg:ignoriertes_depot:dok:{dok}:{u['position']}",
                             text, unterart="ignoriertes_depot",
                             dokument_id=dok, daten={"position": u["position"], "umsatz": _kurz(u)})
    pruefliste.erledigen(c, pid, "ignorieren", "verworfen")
    return pid


def umsatz_schluessel(c, e, u):
    """Schlüssel eines Umsatzes, mit Zähler für gleiche Umsätze im selben Auszug; das Konto nur als Hash."""
    return umsatz_schluessel_alle(c, e)[u["position"]]


def umsatz_schluessel_alle(c, e) -> dict:
    """{Position: Schlüssel} aller relevanten Umsätze eines Auszugs in einem Durchgang (gleich umsatz_schluessel je Zeile)."""
    konto = depots.konto_kennung(c, _auszug(e).get("konto"))
    aus, gesehen = {}, {}
    for x in e.get("konto_umsaetze") or []:
        if schluessel.relevant(x):
            k = schluessel.umsatz(konto, x)
            aus[x["position"]] = f"{k}#{gesehen.get(k, 0)}"
            gesehen[k] = gesehen.get(k, 0) + 1
    return aus


def _hat_bezug(c, dok, pos):
    return c.execute("SELECT 1 FROM beleg_bezug WHERE dokument_id = ? AND position = ?", (dok, pos)).fetchone() is not None


def _offene_fragen(c, dok, muster) -> list[int]:
    """Offene Fragen dieses Belegs nach dem Muster ihres Schlüssels, ohne Lücken (über sie entscheidet die Selbstkontrolle)."""
    return [p for (p,) in c.execute("""SELECT id FROM pruefpunkt WHERE dokument_id = ? AND status = 'offen' AND schluessel LIKE ?
                                       AND coalesce(unterart, '') <> 'luecke'""", (dok, muster))]


def _erledigt(c, dok, pos, frage_offen_wartet=False):
    """Position schon entschieden: Bezug, beantworteter oder offener (nicht wartender) Prüfpunkt dieser Position.
    frage_offen_wartet: eine offene Frage „ohne Depot“ zählt nicht (Erstattungen: sie schließt sich, sobald es eindeutig ist).
    Eine offene Lücke zählt nicht, wenn sie nur an der Stelle einer von selbst geschlossenen Frage „Beleg fehlt“ steht."""
    if _hat_bezug(c, dok, pos):
        return True
    fragen = c.execute("SELECT status, loesung, unterart, art FROM pruefpunkt WHERE dokument_id = ? AND schluessel LIKE ?",
                       (dok, f"%dok:{dok}:{pos}")).fetchall()
    beleg_fehlte = any(art == "beleg_fehlt" and loesung == "von selbst" for _, loesung, _, art in fragen)
    for status, loesung, unterart, art in fragen:
        if status == "offen" and unterart == "luecke" and beleg_fehlte:
            continue
        if status == "offen" and unterart in pruefliste.WARTEN or status == "offen" and art == "beleg_fehlt" \
                or frage_offen_wartet and status == "offen" and unterart == "ohne_depot":
            continue                       # wartet bzw. sucht weiter seinen Beleg
        if status == "offen" or loesung != "von selbst":
            return True
    return False


def verbuchen(c, dok, extrakt_id, e):
    """Kontoauszug. Erst werden Konto und alle gedruckten Depots geklärt, dann wird gebucht; jede Position
    für sich, eine erledigte Position läuft nie zweimal, eine wartende beim nächsten Mal weiter. Das Ergebnis nennt jede Frage, die
    weiter gilt, auch die übersprungener Zeilen: Was es nicht nennt, hält der Aufrufer für überholt."""
    umsaetze = [u for u in e.get("konto_umsaetze") or [] if schluessel.relevant(u)]
    if not umsaetze:      # Konten ohne Wertpapierumsatz bleiben außen vor
        return ergebnis("ohne_buchungsinhalt", belegart="kontoauszug", grund="ohne Wertpapierumsatz")
    konto = _auszug(e).get("konto")
    konto_depot = depots.konto_zu(c, konto) if konto else None
    if konto_depot is None:
        vorschlag = _konto_vorschlag(c, konto)
        raise Problem("unbekanntes_layout", "neues_konto", "", pid=depots.frage_konto(c, konto or "?", dok, vorschlag))
    if konto_depot == depots.IGNORIERT:
        return ergebnis("ohne_buchungsinhalt", belegart="kontoauszug", grund="Konto ignoriert")
    unbekannt = sorted({u["depot_nummer"] for u in umsaetze if u.get("depot_nummer") and depots.depot_zu(c, u["depot_nummer"]) is None})
    if unbekannt:
        return ergebnis("pruefliste", pruefpunkte=[depots.frage_depot(c, n, dok) for n in unbekannt])
    aus = ergebnis("bestaetigt")
    # über Zeilen, die beim neuen Lesen verschwanden, entscheidet nur der Nutzer
    bleibt = _offene_fragen(c, dok, f"unbekanntes_layout:neu_gelesen:dok:{dok}:%")
    index = _einmal(c)           # Kontozeilen buchen nur mit Position: der Index bleibt für diesen Auszug gültig
    alle_schl = umsatz_schluessel_alle(c, e)
    for u in umsaetze:
        k = alle_schl[u["position"]]
        r = c.execute("SELECT dokument_id FROM beleg_schluessel WHERE schluessel = ?", (k,)).fetchone()
        if r and r[0] != dok:
            continue                      # derselbe Umsatz stand schon in einem anderen Auszug
        c.execute("INSERT OR IGNORE INTO beleg_schluessel(schluessel, dokument_id) VALUES (?, ?)", (k, dok))
        if _erledigt(c, dok, u["position"]):
            if not _hat_bezug(c, dok, u["position"]):
                bleibt += _offene_fragen(c, dok, f"%dok:{dok}:{u['position']}")
            continue
        aus = _zusammen(aus, _umsatz(c, dok, extrakt_id, e, u, konto_depot, index))
    if aus["ergebnis"] == "pruefliste":
        aus["pruefpunkte"] += bleibt
    elif offen_ := _offen_ohne_ueberholte(c, dok):
        aus["ergebnis"], aus["pruefpunkte"] = "pruefliste", aus["pruefpunkte"] + offen_
    aus["pruefpunkte"] = list(dict.fromkeys(aus["pruefpunkte"]))
    aus["offen"] = len(_offene(c, dok, e))
    aus["buchungen"] = list(dict.fromkeys(aus["buchungen"]))
    if aus["ergebnis"] != "pruefliste" and aus["offen"]:
        aus["zustand"] = "gelesen"        # wartet auf Partner (nachbewerten)
    return aus


def _offen_ohne_ueberholte(c, dok) -> list[int]:
    """Alle offenen Fragen an diesem Auszug, ohne die wartenden zu Zeilen, die inzwischen gebucht oder bestätigt sind."""
    aus = []
    for pid, art, unterart, daten in c.execute("SELECT id, art, unterart, daten FROM pruefpunkt WHERE dokument_id = ? AND status = 'offen'", (dok,)).fetchall():
        pos = json.loads(daten or "{}").get("position") if art == "beleg_fehlt" or unterart in pruefliste.WARTEN else None
        if pos is None or not _hat_bezug(c, dok, pos):
            aus.append(pid)
    return aus


def _konto_vorschlag(c, konto):
    """Depot, dessen Abrechnungen auf dieses Konto gebucht wurden (gedruckt), als Vorschlag; entscheiden muss der Nutzer."""
    gefunden = set()
    if not c.execute("SELECT 1 FROM depot").fetchone():
        return None                        # noch kein Depot: ein ganzer Upload fragt hier je Auszug
    for depot_nummer, buchungskonto in c.execute("""SELECT DISTINCT json_extract(x.daten, '$.depot_nummer'), json_extract(v.value, '$.buchungskonto')
            FROM extrakt x JOIN dokument d ON d.id = x.dokument_id, json_each(x.daten, '$.vorgaenge') v WHERE d.belegart = 'wertpapierabrechnung'"""):
        if depots.nummer(buchungskonto) == depots.nummer(konto):
            d = depots.depot_zu(c, depot_nummer)
            if d not in (None, depots.IGNORIERT):
                gefunden.add(d)
    return gefunden.pop() if len(gefunden) == 1 else None


def in_euro(c, betrag, waehrung, tag):
    """Betrag des Kontos in Euro: EUR wie gedruckt, sonst mit dem EZB-Kurs zum Tag; fehlt er, wartet der Umsatz."""
    from lotwise.einlesen.buchen_aus_extrakt import _ezb
    b = D(betrag)
    return b if waehrung in (None, "EUR") else (b * _ezb(c, waehrung, tag)).quantize(D("0.01"))


def waehrung_der_zeile(c, dok, daten):
    """Währung einer Kontozeile aus ihrer Frage: an der Zeile, an der Frage, sonst die des Auszugs; None, wenn keine genannt ist."""
    w = daten.get("waehrung") or (daten.get("umsatz") or {}).get("waehrung")
    return w or (_auszug(jungster_extrakt(c, dok)[1] or {}).get("waehrung") if dok else None)


def _umsatz(c, dok, extrakt_id, e, u, konto_depot, index=None):
    pos, kat = u["position"], u["kategorie"]
    depot = _depot_der_zeile(c, u, konto_depot, index)
    if kat in ZU_PAPIER and not u.get("depot_nummer") and (wahl := _entschieden(c, dok, pos)):
        depot = depots.IGNORIERT if wahl == "ignoriert" else wahl          # Antwort auf die gemeinsame Frage
        if depot == depots.IGNORIERT:
            _ignoriert_vermerken(c, dok, u, "Erstattung ohne Papierangabe: ignoriert (Antwort).")
            return ergebnis("bestaetigt")
    elif depot is None and kat in ZU_PAPIER and not u.get("depot_nummer") and ohne_papier(c, u):
        return ergebnis("pruefliste", pruefpunkte=[_ohne_papier_frage(c, dok, u)])
    if depot == WARTET:
        return ergebnis("bestaetigt")     # wartet auf den Beleg bzw. die Depotfrage, nachbewerten versucht es wieder
    if depot == depots.IGNORIERT:
        if kat in ZU_PAPIER and not u.get("depot_nummer"):
            _ignoriert_vermerken(c, dok, u)
        return ergebnis("bestaetigt")     # Zeile eines ignorierten Depots: ausdrücklich ignoriert (Einstellung)
    if depot is None:
        pid = pruefliste.anlegen(c, "eingang_ohne_beleg", f"eingang_ohne_beleg:depot:dok:{dok}:{pos}",
                                 "Zahlung ohne Depot: zu welcher Buchung gehört sie?", unterart="ohne_depot", dokument_id=dok,
                                 papier_id=_papier_der_zeile(c, u), daten={"position": pos, "umsatz": _kurz(u)})
        return ergebnis("pruefliste", pruefpunkte=[pid])
    try:
        bid = _partner(c, e, u, depot, index) if kat in PARTNER else None
        if bid == ABWEICHUNG:
            pid = pruefliste.anlegen(c, "eingang_ohne_beleg", f"eingang_ohne_beleg:betrag:dok:{dok}:{pos}",
                                     "Belegnummer passt, der Betrag auf dem Konto weicht aber ab: welche Buchung ist es?",
                                     unterart="betrag", dokument_id=dok, daten={"position": pos, "umsatz": _kurz(u)})
            return ergebnis("pruefliste", pruefpunkte=[pid])
        if bid:
            c.execute("INSERT OR IGNORE INTO beleg_bezug(buchung_id, dokument_id, extrakt_id, position, rolle) VALUES (?,?,?,?, 'bestaetigung')",
                      (bid, dok, extrakt_id, pos))
            return ergebnis("bestaetigt", buchungen=[bid])
        if kat in PARTNER and kat not in FRAGEN:    # wartet bis zu 14 Tage auf den Beleg (nachbewerten); danach gilt die Frage nach ihm
            return ergebnis("bestaetigt", pruefpunkte=_offene_fragen(c, dok, f"beleg_fehlt:%dok:{dok}:{pos}"))
        if kat in SELBST:
            netto = in_euro(c, u["betrag"], u.get("waehrung") or _auszug(e).get("waehrung"), u["buchungstag"])
            b = {"art": SELBST[kat], "depot": depot, "datum": u["buchungstag"], "unterart": kat, "netto": format(netto, "f")}
            return beleg_buchen(c, b, dok, extrakt_id, position=pos)
    except Problem as p:
        return ergebnis("pruefliste", pruefpunkte=[pruefliste.anlegen(
            c, p.art, f"{p.art}:{p.unterart}:dok:{dok}:{pos}", p.text, unterart=p.unterart, dokument_id=dok,
            daten={**(p.daten or {}), "position": pos})])
    if kat in FRAGEN and (u.get("vorschlag") or {}).get("art") == "steuer" and (u.get("vorschlag") or {}).get("zu_position"):
        r = _steuer_zur_position(c, dok, extrakt_id, e, u, depot)
        if r is not None:
            return r
    if kat == "faellig" and _rueckzahlungsbeleg_wartet(c, u, depot):
        pid = pruefliste.anlegen(c, "kapitalmassnahme", f"kapitalmassnahme:rueckzahlung_wartet:dok:{dok}:{pos}",
                                 "Fällige Wertpapiere laut Kontoauszug: wartet auf den Rückzahlungsbeleg.", unterart="rueckzahlung_wartet",
                                 dokument_id=dok, daten={"position": pos, "depot": depot, "umsatz": _kurz(u), "wartet": True})
        return ergebnis("pruefliste", pruefpunkte=[pid, *_offene_fragen(c, dok, f"beleg_fehlt:%dok:{dok}:{pos}")])
    if kat in FRAGEN:
        return ergebnis("pruefliste", pruefpunkte=[_frage_massnahme(c, dok, e, u, depot)])
    pid = pruefliste.anlegen(c, "eingang_ohne_beleg", f"eingang_ohne_beleg:{kat}:dok:{dok}:{pos}",
                             "Kontobuchung ohne passenden Beleg: von Hand buchen oder ignorieren?", unterart=kat, dokument_id=dok,
                             daten={"position": pos, "depot": depot, "umsatz": _kurz(u)})
    return ergebnis("pruefliste", pruefpunkte=[pid])


def _frage_massnahme(c, dok, e, u, depot):
    pos = u["position"]
    return pruefliste.anlegen(c, "kapitalmassnahme", f"kapitalmassnahme:konto:dok:{dok}:{pos}",
                              "Kapitaltransaktion laut Kontoauszug: wie vorgeschlagen buchen?", unterart="konto", dokument_id=dok,
                              papier_id=next((p for k in (u.get("isin"), u.get("wkn")) if k and (p := buchen.papier_id(c, k))), None),
                              daten={"position": pos, "depot": depot, "umsatz": _kurz(u), "vorschlag": u.get("vorschlag"),
                                     "tag": u["buchungstag"], "waehrung": u.get("waehrung") or _auszug(e).get("waehrung")})


def neu_fragen(c, dok, pos, depot, grund):
    """Der Nutzer hat die Buchung einer Kontozeile zurückgenommen: die Zeile ist wieder eine offene Frage, auch wenn sie schon
    einmal beantwortet war oder ohne Frage gebucht wurde. grund steht an der Frage."""
    _, e = jungster_extrakt(c, dok)
    u = next(x for x in e["konto_umsaetze"] if x["position"] == pos)
    c.execute("UPDATE pruefpunkt SET loesung = 'von selbst' WHERE schluessel = ? AND status <> 'offen'", (f"kapitalmassnahme:konto:dok:{dok}:{pos}",))
    pid = _frage_massnahme(c, dok, e, u, depot)
    pruefliste.wieder_offen(c, pid, grund)
    return pid


def _steuer_zur_position(c, dok, extrakt_id, e, u, depot):
    """Belastung, die laut Auszug zu einer Gutschrift desselben Papiers am selben Tag gehört (Vorschlag steuer mit zu_position):
    als Steuer an diesem Papier buchen, ohne Frage. Fehlt das Papier oder scheitert es, None (dann die Frage)."""
    zu = next((x for x in e.get("konto_umsaetze") or [] if x["position"] == u["vorschlag"]["zu_position"]), None)
    pid = _papier_der_zeile(c, u) or (_papier_der_zeile(c, zu) if zu else None)
    if pid is None:
        return None
    isin = c.execute("SELECT isin FROM papier WHERE id = ?", (pid,)).fetchone()[0]
    try:
        netto = in_euro(c, u["betrag"], u.get("waehrung") or _auszug(e).get("waehrung"), u["buchungstag"])
        return beleg_buchen(c, {"art": "steuer", "depot": depot, "isin": isin, "datum": u["buchungstag"], "netto": format(netto, "f")},
                            dok, extrakt_id, position=u["position"])
    except Problem:
        return None


TEILBAR = ("kauf", "verkauf")


def _teilsumme(c, bid) -> D:
    """Summe der Beträge aller schon mit dieser Buchung verknüpften Kontozeilen (alle Auszüge)."""
    s = D(0)
    for pos, daten in c.execute("""SELECT z.position, x.daten FROM beleg_bezug z JOIN dokument d ON d.id = z.dokument_id
            JOIN extrakt x ON x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = z.dokument_id)
            WHERE z.buchung_id = ? AND z.position IS NOT NULL AND d.belegart = 'kontoauszug'""", (bid,)):
        x = next((y for y in json.loads(daten).get("konto_umsaetze") or [] if y["position"] == pos), None)
        if x:
            s += abs(D(x["betrag"]))
    return s


def _teile_zuordnen(c, dok, extrakt_id, e, u, depot, ohne_partner, index):
    """Mehrere Teilausführungen auf dem Konto zu einer Abrechnung: Zeilen desselben Auszugs mit gleicher Art, Valuta und
    Kennung (oder ohne), deren Summe genau der Betrag eines Belegs mit diesem Konto und dieser Valuta ist. Die Zeile wird
    vorgemerkt; passt die Summe der vorgemerkten, werden alle bestätigt. True, wenn diese Zeile damit bestätigt ist."""
    if c.execute("SELECT 1 FROM beleg_bezug WHERE dokument_id = ? AND position = ?", (dok, u["position"])).fetchone():
        return True                            # schon mit einer früheren Zeile der Gruppe bestätigt
    if u["kategorie"] not in TEILBAR:
        return False
    gruppe = [x for x in ohne_partner if x["kategorie"] == u["kategorie"] and x["valuta"] == u["valuta"]
              and (x.get("isin") or x.get("wkn")) == (u.get("isin") or u.get("wkn"))
              and not c.execute("SELECT 1 FROM beleg_bezug WHERE dokument_id = ? AND position = ?", (dok, x["position"])).fetchone()]
    ohne_partner.append(u)
    gruppe.append(u)
    if len(gruppe) < 2:
        return False
    summe = sum(abs(D(x["betrag"])) for x in gruppe)
    eur = _auszug(e).get("waehrung") == "EUR"
    treffer = {bid for bid, kb, end_eur, end in index().get((depots.nummer(_auszug(e).get("konto")), u["valuta"]), [])
               if (s := kb or (end_eur if eur else end)) and abs(D(str(s))) == summe}
    treffer = {b for b in treffer if _passt_zur_zeile(c, b, u) and not _schon_bestaetigt(c, b)
               and c.execute("SELECT depot_id FROM buchung WHERE id = ?", (b,)).fetchone()[0] == depot}
    if len(treffer) != 1:
        return False
    bid = treffer.pop()
    for x in gruppe:
        c.execute("INSERT OR IGNORE INTO beleg_bezug(buchung_id, dokument_id, extrakt_id, position, rolle) VALUES (?,?,?,?, 'bestaetigung')",
                  (bid, dok, extrakt_id, x["position"]))
        c.execute("""UPDATE pruefpunkt SET status = 'erledigt', loesung = 'von selbst', erledigt = strftime('%Y-%m-%dT%H:%M:%S','now')
                     WHERE schluessel IN (?, ?) AND status = 'offen'""", (f"beleg_fehlt:dok:{dok}:{x['position']}", _wartet_schluessel(dok, x["position"])))
    return True


def _rueckzahlungsbeleg_wartet(c, u, depot) -> bool:
    """Ein eingelesener, noch nicht gebuchter Rückzahlungsbeleg im Depot um den Tag (±5 Tage), zum Papier der Zeile (oder ohne
    Kennung der Zeile mit derselben Stückzahl): die Zeile wartet auf ihn, statt selbst zu buchen."""
    tag = u.get("valuta") or u.get("buchungstag")
    for (daten,) in c.execute("""SELECT x.daten FROM dokument d JOIN extrakt x ON x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = d.id)
                                 WHERE d.zustand = 'pruefung' AND d.fassung_von IS NULL AND d.belegart IN ('kupon', 'kapitalrueckzahlung', 'ausschuettung', 'dividende')"""):
        e = json.loads(daten)
        if depots.depot_zu(c, e.get("depot_nummer")) not in (depot, None):
            continue
        for v in e.get("vorgaenge") or []:
            t = v.get("zahltag") or v.get("datum")
            if v.get("art") != "rueckzahlung" or not t or not tag or abs((dt.date.fromisoformat(t) - dt.date.fromisoformat(tag)).days) > 5:
                continue
            kenn = {x for x in (u.get("isin"), u.get("wkn")) if x}
            if (kenn and kenn & {v.get("isin"), v.get("wkn")}) or (not kenn and u.get("stueck") and v.get("stueck")
                                                                     and D(str(u["stueck"])) == D(str(v["stueck"]))):
                return True
    return False


def _wartet_schluessel(dok, pos):
    return f"beleg_fehlt:wartet:dok:{dok}:{pos}"


def _nach_der_frist(c, dok, e, u, depot, abweichung, index, vergeben, offene):
    """Eine Zeile hat nach der Frist keinen Partner: Ist ihr Beleg da und wartet nur (wartebeleg), wartet sie sichtbar auf ihn; sonst die Frage
    nach dem Beleg. Von beiden Fragen ist immer nur eine offen."""
    pos = u["position"]
    fehlt, wartet = f"beleg_fehlt:dok:{dok}:{pos}", _wartet_schluessel(dok, pos)
    if u["kategorie"] == "faellig" and _offene_fragen(c, dok, f"kapitalmassnahme:rueckzahlung_wartet:dok:{dok}:{pos}"):
        beleg, steht_schon = None, True                # die Rückzahlung hat dafür ihre eigene wartende Frage
    else:
        beleg, steht_schon = None if abweichung else wartebeleg.zu(c, lambda: index("wartend"), {"dok": dok, "auszug": _auszug(e)}, u, depot,
                                                                   PARTNER.get(u["kategorie"], ()), vergeben,
                                                                   [x for x in offene if not _hat_bezug(c, dok, x["position"])]), False
    for pid in _offene_fragen(c, dok, fehlt if beleg or steht_schon else wartet):
        pruefliste.erledigen(c, pid)
    if beleg:
        vergeben.setdefault(beleg, (dok, pos))
        pruefliste.anlegen(c, "beleg_fehlt", wartet, "Der Beleg zu dieser Zahlung ist hochgeladen, aber noch nicht gebucht.",
                           unterart=wartebeleg.UNTERART, dokument_id=dok, papier_id=_papier_der_zeile(c, u),
                           daten={"position": pos, "umsatz": _kurz(u), "beleg": beleg, "wartet": True})
    elif not steht_schon and not _offene_fragen(c, dok, fehlt):
        pruefliste.anlegen(c, "beleg_fehlt", fehlt, "Kontobuchung ohne Beleg seit 14 Tagen: Beleg nachreichen?", unterart=u["kategorie"],
                           dokument_id=dok, daten={"position": pos, "umsatz": _kurz(u)})


def _kurz(u):
    return {k: u.get(k) for k in ("position", "buchungstag", "valuta", "betrag", "waehrung", "vorgang", "kategorie", "stueck",
                                  "isin", "wkn", "belegnummer", "name")}


def _einmal(c):
    """Nachschlagewerke für einen Durchlauf, erst beim ersten Bedarf gelesen: holen() Belege nach Konto und Valuta,
    holen("hand") Handbuchungen je Depot, holen("wartend") noch nicht gebuchte Belege, holen("bestand") Zu- und Abgänge je Depot und Papier (Kontozeilen ändern sie nie). Innerhalb
    von `nachschlagen` stammt von dort, wofür alle Belege oder Buchungen zu lesen sind."""
    wert, geteilt = {}, _GETEILT.get()
    if geteilt is None or geteilt.c is not c:
        geteilt = _Geteilt(c)

    def holen(was="belegt"):
        if was not in wert:
            wert[was] = {"belegt": geteilt.belegt, "hand": lambda: _handbuchungen(c), "erstattung": geteilt.erstattung, "bestand": geteilt.bestand,
                         "wartend": lambda: wartebeleg.index(c), "selbst": lambda: _von_selbst_gebucht(c)}[was]()
        return wert[was]
    return holen


def _von_selbst_gebucht(c) -> set:
    from lotwise.einlesen import selbst
    return set(selbst.fragen(c))


class _Geteilt:
    """erstattung_index, belegt_index und je_gruppe für viele Belege nacheinander: Vor jeder Ausgabe steht fest, ob sich ihre Grundlage geändert
    hat. Neu gebuchte Belege kommen dazu, bei jeder anderen Änderung wird neu gelesen."""
    BEZUEGE = """SELECT count(*), coalesce(max(id), 0), coalesce(sum(id), 0), coalesce(sum(buchung_id * dokument_id), 0) FROM beleg_bezug
                 WHERE rolle IN ('haupt', 'teil') AND position IS NULL"""

    def __init__(self, c):
        self.c = c
        self.verwerfen()

    def verwerfen(self):
        self._erstattung = self._belegt = self._bestand = None

    def bestand(self):
        ohne = ERTRAG + KONTO              # ändern keinen Bestand
        stand = tuple(self.c.execute(f"""SELECT count(*), coalesce(sum(id), 0), (SELECT max(id) FROM korrektur) FROM buchung
                                         WHERE aktiv = 1 AND (art NOT IN ({",".join("?" * len(ohne))}) OR storno_von IS NOT NULL)""", ohne).fetchone())
        if self._bestand is None or self._bestand[0] != stand:
            self._bestand = stand, je_gruppe(self.c)
        return self._bestand[1]

    def erstattung(self):
        stand = tuple(self.c.execute("""SELECT (SELECT count(*) FROM extrakt), (SELECT max(id) FROM extrakt), (SELECT count(*) FROM dokument),
                                               (SELECT count(*) FROM dokument WHERE fassung_von IS NOT NULL)""").fetchone())
        if self._erstattung is None or self._erstattung[0] != stand:
            self._erstattung = stand, erstattung_index(self.c)
        return self._erstattung[1]

    def belegt(self):
        extrakt = self.c.execute("SELECT max(id) FROM extrakt").fetchone()[0]
        stand = tuple(self.c.execute(self.BEZUEGE).fetchone())
        if self._belegt and self._belegt[0] == extrakt and tuple(self.c.execute(self.BEZUEGE + " AND id <= ?", (self._belegt[1][1],)).fetchone()) == self._belegt[1]:
            index = self._belegt[2]
            if stand != self._belegt[1]:
                for k, zeilen in belegt_index(self.c, self._belegt[1][1]).items():
                    index.setdefault(k, []).extend(zeilen)
        else:
            index = belegt_index(self.c)
        self._belegt = extrakt, stand, index
        return index


_GETEILT = contextvars.ContextVar("konto_nachschlagen", default=None)


@contextlib.contextmanager
def nachschlagen(c):
    """Um eine Schleife über mehrere Belege in einer Transaktion: Was alle Belege liest, wird nur einmal gebaut und dann fortgeschrieben;
    sonst läse jeder Kontoauszug alle Belege, und die Arbeit wüchse quadratisch."""
    t = _GETEILT.set(_Geteilt(c))
    try:
        yield
    finally:
        _GETEILT.reset(t)


def zurueckgerollt():
    """Ein Sicherungspunkt wurde zurückgenommen: Danach vergebene Nummern können zu anderen Zeilen gehören."""
    if (g := _GETEILT.get()) is not None:
        g.verwerfen()


def belegt_index(c, ab=0) -> dict:
    """Buchungen mit Beleg (haupt/teil) nach Buchungskonto und Valuta ihrer Belegvorgänge:
    {(konto, valuta): [(buchung_id, konto_betrag, endbetrag_eur, endbetrag)]}. Einmal je Durchlauf gelesen (SQLite liest das JSON
    selbst), dann nachgeschlagen statt je Kontozeile alle Belege zu durchsuchen. Gültig, solange im Durchlauf kein Beleg ohne
    Position neu gebucht wird: Kontozeilen buchen und bestätigen immer mit Position. ab: nur Bezüge nach dieser Nummer."""
    aus = {}
    for bid, konto, valuta, kb, eur, end in c.execute(
            """SELECT z.buchung_id, json_extract(v.value, '$.buchungskonto'), json_extract(v.value, '$.valuta'),
                      json_extract(v.value, '$.konto_betrag'), json_extract(v.value, '$.endbetrag_eur'), json_extract(v.value, '$.endbetrag')
               FROM beleg_bezug z JOIN extrakt x ON x.dokument_id = z.dokument_id
               AND x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = z.dokument_id), json_each(x.daten, '$.vorgaenge') v
               WHERE z.rolle IN ('haupt','teil') AND z.position IS NULL AND z.id > ?""", (ab,)):
        aus.setdefault((depots.nummer(konto), valuta), []).append((bid, kb, eur, end))
    return aus


def _schon_bestaetigt(c, bid):
    return c.execute("""SELECT 1 FROM beleg_bezug z JOIN dokument d ON d.id = z.dokument_id
                        WHERE z.buchung_id = ? AND z.rolle = 'bestaetigung' AND d.belegart = 'kontoauszug'""", (bid,)).fetchone()


ABWEICHUNG = "abweichung"
BETRAG_TOLERANZ = D("0.01")     # Belegnummer gleich, Betrag mehr als 1 % anders: Frage


def _passt_zur_zeile(c, bid, u):
    """Stornozeile nur zum Storno, sonst nie zu einem Storno; Vorzeichen wie die Buchung."""
    r = c.execute("SELECT storno_von, netto_ct, aktiv, art FROM buchung WHERE id = ?", (bid,)).fetchone()
    if r is None or not r["aktiv"]:
        return False
    storno = u["kategorie"] in ("ertrag_storno", "storno_sonst")
    if storno != (r["storno_von"] is not None):
        return False
    if r["art"] in ERTRAG and r["netto_ct"]:
        return (D(u["betrag"]) > 0) == (r["netto_ct"] > 0)
    return True


def _erwartet(c, bid, u, e):
    """Betrag, den das Konto für diese Buchung zeigen sollte (in Kontowährung), oder None."""
    nr = u.get("belegnummer")
    for x in [json.loads(d) for (d,) in c.execute(
            """SELECT x.daten FROM beleg_bezug z JOIN extrakt x ON x.dokument_id = z.dokument_id
               AND x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = z.dokument_id)
               WHERE z.buchung_id = ? AND z.rolle IN ('haupt','teil')""", (bid,))]:
        for v in x.get("vorgaenge") or []:
            teil = next((t for t in v.get("teilausfuehrungen") or [] if t.get("beleg") == nr), None)
            if teil and teil.get("betrag_eur"):
                return D(teil["betrag_eur"])
            if _auszug(e).get("waehrung") in (None, "EUR"):
                return D(v["endbetrag_eur"]) if v.get("endbetrag_eur") else None
            return D(v["endbetrag"]) if v.get("endbetrag") and v.get("endbetrag_waehrung") == _auszug(e).get("waehrung") else None
    return None


def buchung_zur_nummer(c, u):
    """Die wirksame Buchung aus dem Beleg mit der Belegnummer (auch Teilbelegnummer) der Kontozeile, sonst None."""
    if not u.get("belegnummer"):
        return None
    r = c.execute("""SELECT k.buchung_id FROM beleg_schluessel k JOIN buchung b ON b.id = k.buchung_id
                     WHERE k.schluessel IN (?, ?) AND b.aktiv = 1""", (f"abr:{u['belegnummer']}", f"teil:{u['belegnummer']}")).fetchone()
    return r[0] if r else None


def _partner(c, e, u, depot, index=None):
    """Zwei Quellen: Belegnummer (auch Teilbelegnummer), sonst Konto, Valuta und Betrag exakt; sonst eine Handbuchung
    ohne Beleg mit Stück, Datum ±5 Tage und Betrag in Toleranz. Nur ein eindeutiger Partner zählt. ABWEICHUNG, wenn
    die Belegnummer passt, der Betrag aber mehr als 1 % abweicht."""
    arten = PARTNER.get(u["kategorie"], ())
    betrag = abs(D(u["betrag"]))
    if (nr := buchung_zur_nummer(c, u)) is not None:
        r = (nr,)
        if _passt_zur_zeile(c, r[0], u):
            soll = _erwartet(c, r[0], u, e)
            # Teilausführung: dieselbe Belegnummer, kleinerer Betrag; zusammen mit den schon verknüpften Zeilen (auch aus
            # anderen Auszügen und Tagen) höchstens der Betrag des Belegs
            if soll is not None and u["kategorie"] in TEILBAR and betrag < abs(soll) * (1 - BETRAG_TOLERANZ) \
                    and _teilsumme(c, r[0]) + betrag <= abs(soll) * (1 + BETRAG_TOLERANZ):
                return r[0]
            if not _schon_bestaetigt(c, r[0]):
                if soll is not None and abs(abs(soll) - betrag) > BETRAG_TOLERANZ * abs(soll):
                    return ABWEICHUNG
                return r[0]
    konto = _auszug(e).get("konto")
    treffer = set()
    eur = _auszug(e).get("waehrung") == "EUR"
    for bid, kb, end_eur, end in (index() if index is not None else belegt_index(c)).get((depots.nummer(konto), u["valuta"]), []):
        summe = kb or (end_eur if eur else end)
        if summe and abs(D(str(summe))) == betrag:
            treffer.add(bid)
    treffer = {b for b in treffer if _passt_zur_zeile(c, b, u) and not _schon_bestaetigt(c, b)}
    if len(treffer) == 1:
        return treffer.pop()
    if treffer:
        return None
    if u["kategorie"] == "faellig":
        r = _rueckzahlung_ohne_kennung(c, u, depot, betrag)
        if r:
            return r
    return _hand_partner(c, e, u, depot, arten, index)


def _rueckzahlung_ohne_kennung(c, u, depot, betrag):
    """Fällige Wertpapiere ohne ISIN auf dem Konto: die eine schon aus einem Beleg gebuchte Rückzahlung im Depot mit demselben
    Betrag und Tag (±5 Tage), die noch keine Bestätigung hat."""
    tag = u.get("valuta") or u.get("buchungstag")
    st = e6(u["stueck"]) if u.get("stueck") else None
    pid = _papier_der_zeile(c, u)
    r = [b for (b,) in c.execute("""SELECT b.id FROM buchung b WHERE b.aktiv = 1 AND b.art = 'rueckzahlung' AND b.depot_id = ?
                                    AND abs(julianday(b.datum) - julianday(?)) <= 5 AND (abs(b.netto_ct) = ? OR b.stueck_e6 = ?)
                                    AND (? IS NULL OR b.papier_id = ?)
                                    AND EXISTS (SELECT 1 FROM beleg_bezug z WHERE z.buchung_id = b.id AND z.rolle IN ('haupt','teil'))""",
                                 (depot, tag, int(cent(betrag)), st, pid, pid))
         if not _schon_bestaetigt(c, b)]
    return r[0] if len(r) == 1 else None


def _handbuchungen(c) -> dict:
    """Handbuchungen ohne Beleg und ohne Storno je Depot (einmal je Durchlauf gelesen). Ob inzwischen ein Bezug entstanden
    ist, prüft _hand_partner je Kandidat neu (Bestätigungen entstehen im selben Durchlauf)."""
    aus = {}
    for r in c.execute("""SELECT * FROM buchung b WHERE aktiv = 1 AND quelle IN ('hand','datei')
                          AND NOT EXISTS (SELECT 1 FROM beleg_bezug z WHERE z.buchung_id = b.id)
                          AND NOT EXISTS (SELECT 1 FROM buchung s WHERE s.storno_von = b.id AND s.aktiv = 1) ORDER BY id"""):
        aus.setdefault(r["depot_id"], []).append(r)
    return aus


def _hand_partner(c, e, u, depot, arten, index=None):
    try:
        betrag = cent(abs(in_euro(c, u["betrag"], u.get("waehrung") or _auszug(e).get("waehrung"), u["valuta"] or u["buchungstag"])))
    except Problem:
        return None                       # ohne Kurs kein Vergleich mit Handbuchungen in Euro
    pid = next((p for k in (u.get("isin"), u.get("wkn")) if k and (p := buchen.papier_id(c, k)) is not None), None)
    tag = dt.date.fromisoformat(u["valuta"] or u["buchungstag"])
    passend = []
    hand = index("hand").get(depot, []) if index is not None else _handbuchungen(c).get(depot, [])
    for r in hand:
        if r["art"] not in arten:
            continue
        if not _passt_zur_zeile(c, r["id"], u) or (pid is not None and r["papier_id"] != pid):
            continue
        if u.get("stueck") and r["stueck_e6"] is not None and r["stueck_e6"] != e6(u["stueck"]):
            continue
        if abs((dt.date.fromisoformat(r["datum"]) - tag).days) > kandidaten.TAGE:
            continue
        if not kandidaten._nah(abs(r["netto_ct"] or 0), betrag):
            continue
        if c.execute("SELECT 1 FROM beleg_bezug WHERE buchung_id = ?", (r["id"],)).fetchone():
            continue                      # im selben Durchlauf schon bestätigt
        passend.append(r["id"])
    return passend[0] if len(passend) == 1 else None


def _offene(c, dok, e, schl=None):
    """Umsätze dieses Auszugs, die auf einen Partner warten (noch kein Bezug, kein Prüfpunkt). schl: umsatz_schluessel_alle."""
    eigen = {r[0] for r in c.execute("SELECT schluessel FROM beleg_schluessel WHERE dokument_id = ?", (dok,))}
    schl = schl if schl is not None else umsatz_schluessel_alle(c, e)
    umsaetze = [u for u in e.get("konto_umsaetze") or [] if schluessel.relevant(u)]
    return [u for u in umsaetze if (u["kategorie"] in PARTNER and (u["kategorie"] not in FRAGEN or u["kategorie"] == "faellig")
                                    or u["kategorie"] in ZU_PAPIER and not u.get("depot_nummer"))
            and schl[u["position"]] in eigen and not _erledigt(c, dok, u["position"], u["kategorie"] in ZU_PAPIER)]


STAND = "konto_nachbewertung"   # Einstellung: Merkmale des letzten Durchlaufs, für die gezielte Partnersuche


def _merkmale(c, tag):
    r = c.execute("""SELECT (SELECT coalesce(max(id), 0) FROM beleg_bezug WHERE rolle IN ('haupt','teil')),
                            (SELECT count(*) FROM beleg_bezug WHERE rolle IN ('haupt','teil')),
                            (SELECT count(*) FROM beleg_bezug WHERE rolle = 'bestaetigung'),
                            (SELECT coalesce(max(id), 0) FROM buchung WHERE quelle IN ('hand','datei')),
                            (SELECT count(*) FROM buchung WHERE quelle IN ('hand','datei') AND aktiv = 1),
                            (SELECT coalesce(max(id), 0) FROM korrektur),
                            (SELECT coalesce(max(id), 0) FROM extrakt),
                            (SELECT group_concat(id || '=' || coalesce(bank_nummern, ''), ';') FROM depot),
                            (SELECT group_concat(schluessel || '=' || wert, ';') FROM einstellung
                             WHERE schluessel IN ('verrechnungskonten', 'depot_ignoriert', 'konto_ignoriert', 'erstattung_depot'))""").fetchone()
    return {"tag": tag.isoformat(), "bezug": r[0], "bezug_n": r[1], "best_n": r[2], "hand": [r[3], r[4]], "korr": r[5],
            "extrakt": r[6], "zuordnung": [r[7], r[8]], "wartend": wartebeleg.zahl(c)}


def _gezielt(c, alt, jetzt):
    """None: alle offenen Zeilen prüfen. Sonst (neue Auszüge, {(Konto, Valuta)}, {Belegnummern}, {Kennungen}, {(Auszug, Position)}): nur Zeilen,
    zu denen seit dem letzten Durchlauf ein Beleg passen kann (neu gebucht oder neu und wartend), deren Auszug neu ist oder deren wartender
    Beleg nicht mehr wartet. Alles andere (neuer Tag wegen der Frist, Handbuchungen, Korrekturen, Zuordnungen, entfernte Bezüge, ein
    schon bekannter Beleg wartet wieder) prüft alle."""
    if not alt or any(alt.get(k) != jetzt[k] for k in ("tag", "hand", "korr", "zuordnung")) or jetzt["best_n"] < alt.get("best_n", 0):
        return None
    neu_n = c.execute("SELECT count(*) FROM beleg_bezug WHERE rolle IN ('haupt','teil') AND id > ?", (alt["bezug"],)).fetchone()[0]
    if jetzt["bezug_n"] != alt["bezug_n"] + neu_n:
        return None                         # Bezüge entfernt (Beleg gelöscht, außer Kraft): alles
    schluessel_, nummern = set(), set()
    for konto, valuta, dok in c.execute(
            """SELECT json_extract(v.value, '$.buchungskonto'), json_extract(v.value, '$.valuta'), z.dokument_id
               FROM beleg_bezug z JOIN extrakt x ON x.dokument_id = z.dokument_id
               AND x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = z.dokument_id), json_each(x.daten, '$.vorgaenge') v
               WHERE z.rolle IN ('haupt','teil') AND z.position IS NULL AND z.id > ?""", (alt["bezug"],)):
        schluessel_.add((depots.nummer(konto), valuta))
    for (s,) in c.execute("""SELECT k.schluessel FROM beleg_schluessel k JOIN beleg_bezug z ON z.dokument_id = k.dokument_id
                             WHERE z.rolle IN ('haupt','teil') AND z.id > ?""", (alt["bezug"],)):
        if s.startswith(("abr:", "teil:")):
            nummern.add(s.split(":", 1)[1])
    neue = {r[0] for r in c.execute("SELECT DISTINCT dokument_id FROM extrakt WHERE id > ?", (alt["extrakt"],))}
    if neue and c.execute(f"""SELECT 1 FROM beleg_bezug WHERE rolle IN ('haupt','teil') AND id <= ?
                              AND dokument_id IN ({','.join('?' * len(neue))}) LIMIT 1""", (alt["bezug"], *neue)).fetchone():
        return None                         # ein schon gebuchter Beleg neu gelesen: seine Werte können sich geändert haben
    kennungen, neu_wartend = set(), wartebeleg.vorgaenge(c, neue) if neue else []
    if jetzt["wartend"] - len({x["dok"] for x in neu_wartend}) > alt.get("wartend", -1):
        return None
    for x in neu_wartend:
        schluessel_.add(x["konto"])
        nummern |= {x["nummer"], *x["teile"]} - {None}
        kennungen |= x["kennungen"]
    fertig = {(d, p) for d, p, beleg in _wartende_zeilen(c) if not wartebeleg.wartet(c, beleg)}
    return neue, schluessel_, nummern, kennungen, fertig


def _wartende_zeilen(c) -> list:
    """[(Auszug, Position, Beleg)] der Kontozeilen, die auf einen schon hochgeladenen Beleg warten."""
    return [tuple(r) for r in c.execute("""SELECT dokument_id, json_extract(daten, '$.position'), json_extract(daten, '$.beleg') FROM pruefpunkt
                                           WHERE art = 'beleg_fehlt' AND unterart = ? AND status = 'offen' ORDER BY id""", (wartebeleg.UNTERART,))]


def nachbewerten(c):
    """Haken nach jedem Schreibvorgang: Partner für offene Umsätze, beleg_fehlt je Position nach der Frist (unabhängig vom
    Zustand des Auszugs), U4 im Abgleich. Gezielt (_gezielt): eine wartende Zeile wird nur neu gesucht, wenn seit dem letzten
    Durchlauf ein Beleg dazugekommen ist, der zu ihr passen kann; sonst wüchse die Arbeit je Schreibvorgang mit der Zahl der
    wartenden Zeilen (Upload von Auszügen vor den Abrechnungen)."""
    tag = heute()
    # Zeilen, die auf ihren Beleg warten: erledigt, sobald die Zeile einen Bezug hat (der Beleg hat sie bestätigt)
    c.execute("""UPDATE pruefpunkt SET status = 'erledigt', loesung = 'von selbst', erledigt = strftime('%Y-%m-%dT%H:%M:%S','now')
                 WHERE art IN ('kapitalmassnahme', 'beleg_fehlt') AND unterart IN ('rueckzahlung_wartet', 'beleg_wartet') AND status = 'offen'
                 AND EXISTS (SELECT 1 FROM beleg_bezug z WHERE z.dokument_id = pruefpunkt.dokument_id
                             AND z.position = json_extract(pruefpunkt.daten, '$.position'))""")
    index = _einmal(c)           # in diesem Durchlauf entstehen nur Bestätigungen mit Position: der Index bleibt gültig
    gezielt = _gezielt(c, db.einstellung(c, STAND, None), _merkmale(c, tag))
    # Auszüge, deren Wertpapier-Umsätze alle schon einen Bezug haben und die nicht mehr „gelesen“ sind, haben nichts zu tun:
    # ohne sie wächst die Arbeit je Schreibvorgang nicht mit der Zahl der erledigten Auszüge
    platz = ",".join("?" * len(schluessel.WERTPAPIER))
    vergeben = {beleg: (d, p) for d, p, beleg in reversed(_wartende_zeilen(c)) if wartebeleg.wartet(c, beleg)}
    for dok, eingang in c.execute(f"""SELECT d.id, d.eingang FROM dokument d WHERE d.belegart = 'kontoauszug' AND d.fassung_von IS NULL
                                     AND d.zustand NOT IN ('ignoriert', 'fehler') AND NOT (d.zustand <> 'gelesen' AND
                                         (SELECT count(DISTINCT z.position) FROM beleg_bezug z WHERE z.dokument_id = d.id AND z.position > 0)
                                         >= (SELECT count(*) FROM extrakt x, json_each(x.daten, '$.konto_umsaetze') j
                                             WHERE x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = d.id)
                                             AND json_extract(j.value, '$.kategorie') IN ({platz})))""",
                                  sorted(schluessel.WERTPAPIER)).fetchall():
        extrakt_id, e = jungster_extrakt(c, dok)
        if e is None or e.get("urteil") != "sicher":
            continue
        konto_depot = depots.konto_zu(c, _auszug(e).get("konto"))
        if konto_depot in (None, depots.IGNORIERT):
            continue
        schl = umsatz_schluessel_alle(c, e)
        ohne_partner, offene = [], _offene(c, dok, e, schl)
        for u in offene:
            if u["kategorie"] in ZU_PAPIER:   # Erstattung: buchen, ignorieren oder fragen, sobald es eindeutig ist
                r = _umsatz(c, dok, extrakt_id, e, u, konto_depot, index)
                if r["ergebnis"] != "pruefliste" and (r["buchungen"] or _erledigt(c, dok, u["position"], True)):
                    _frage_ohne_depot_schliessen(c, dok, u["position"])
                continue
            if gezielt is not None and dok not in gezielt[0] and u.get("belegnummer") not in gezielt[2] \
                    and (depots.nummer(_auszug(e).get("konto")), u["valuta"]) not in gezielt[1] \
                    and not {u.get("isin"), u.get("wkn")} & gezielt[3] and (dok, u["position"]) not in gezielt[4]:
                continue                       # seit dem letzten Durchlauf kann kein neuer Partner dazugekommen sein
            depot = _depot_der_zeile(c, u, konto_depot, index)
            if depot in (None, depots.IGNORIERT, WARTET):
                continue
            bid = _partner(c, e, u, depot, index)
            if bid and bid != ABWEICHUNG:
                c.execute("""INSERT OR IGNORE INTO beleg_bezug(buchung_id, dokument_id, extrakt_id, position, rolle)
                             VALUES (?,?,?,?, 'bestaetigung')""", (bid, dok, extrakt_id, u["position"]))
                c.execute("""UPDATE pruefpunkt SET status = 'erledigt', loesung = 'von selbst', erledigt = strftime('%Y-%m-%dT%H:%M:%S','now')
                             WHERE schluessel IN (?, ?, ?) AND status = 'offen'""", (
                                 f"beleg_fehlt:dok:{dok}:{u['position']}", _wartet_schluessel(dok, u["position"]), f"kapitalmassnahme:rueckzahlung_wartet:dok:{dok}:{u['position']}"))
            elif bid is None and _teile_zuordnen(c, dok, extrakt_id, e, u, depot, ohne_partner, index):
                pass                           # zusammen mit anderen Zeilen (Teilausführungen) bestätigt
            elif (tag - dt.date.fromisoformat(eingang[:10])).days >= FRIST_TAGE:
                _nach_der_frist(c, dok, e, u, depot, bid == ABWEICHUNG, index, vergeben, offene)
        if not _offene(c, dok, e, schl) and not c.execute("SELECT 1 FROM pruefpunkt WHERE dokument_id = ? AND status = 'offen'", (dok,)).fetchone():
            c.execute("UPDATE dokument SET zustand = 'gebucht' WHERE id = ? AND zustand = 'gelesen'", (dok,))   # nur wer schon entschieden war
    _erstattungen_berichtigen(c, index)
    c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES (?, ?)", (STAND, json.dumps(_merkmale(c, tag))))
    _u4(c)


def _frage_ohne_depot_schliessen(c, dok, pos):
    for (pid,) in c.execute("SELECT id FROM pruefpunkt WHERE schluessel = ? AND status = 'offen'",
                            (f"eingang_ohne_beleg:depot:dok:{dok}:{pos}",)).fetchall():
        pruefliste.erledigen(c, pid)


def _erstattungen_berichtigen(c, index):
    """Automatisch gebuchte Erstattungen, die der Nutzer nicht angefasst hat, folgen den Belegen: gehören sie nach heutigem
    Wissen in ein anderes Depot, werden sie dort neu gebucht (die alte Buchung außer Kraft, Grund im Verlauf); gehören sie nur
    zu ignorierten Depots, außer Kraft und als ignoriert vermerkt; ist es nicht mehr eindeutig, außer Kraft und eine Frage.
    Von Hand geänderte oder bestätigte Buchungen bleiben."""
    from lotwise.einlesen import offen
    platz = ",".join("?" * len(ZU_PAPIER))
    for bid, depot_alt, dok, pos in c.execute(f"""SELECT b.id, b.depot_id, z.dokument_id, z.position FROM buchung b
            JOIN beleg_bezug z ON z.buchung_id = b.id AND z.rolle = 'haupt' AND z.position IS NOT NULL
            WHERE b.aktiv = 1 AND b.quelle = 'import' AND b.art = 'steuer' AND b.unterart IN ({platz})""", ZU_PAPIER).fetchall():
        if offen._korrigiert(c, bid) or c.execute("SELECT 1 FROM beleg_bezug WHERE buchung_id = ? AND dokument_id <> ?", (bid, dok)).fetchone():
            continue
        extrakt_id, e = jungster_extrakt(c, dok)
        u = next((x for x in (e or {}).get("konto_umsaetze") or [] if x["position"] == pos), None)
        if u is None or u.get("depot_nummer") or _entschieden(c, dok, pos):
            continue                       # gedruckte Nummer oder Antwort des Nutzers: bleibt
        konto_depot = depots.konto_zu(c, _auszug(e).get("konto"))
        ziel = _depot_der_erstattung(c, u, konto_depot, index)
        if ziel in (WARTET, depot_alt):
            continue
        # der Grund sagt, was daraus wird: nur ein neues Depot zählt als berichtigt, eine Frage als Frage
        buchen.ausser_kraft(c, bid, UNKLAR if ziel is None else MIT_IGNORIERT if ziel == depots.IGNORIERT else BERICHTIGT)
        c.execute("DELETE FROM beleg_bezug WHERE buchung_id = ? AND dokument_id = ? AND position = ?", (bid, dok, pos))
        _umsatz(c, dok, extrakt_id, e, u, konto_depot, index)


def _u4(c):
    """U4: Bank hat mehr, und zur ISIN gibt es eine Kontobuchung „Kauf“ ohne Abrechnung."""
    for depot, stichtag, pid in c.execute("SELECT depot_id, stichtag, papier_id FROM abgleich WHERE status = 'abweichung' AND ursache = 'U3'").fetchall():
        kennungen = {r[0] for r in c.execute("SELECT isin FROM papier WHERE id = ? UNION SELECT kennung FROM papier_kennung WHERE papier_id = ?",
                                             (pid, pid))}
        for (daten,) in c.execute("""SELECT daten FROM pruefpunkt WHERE art = 'beleg_fehlt' AND unterart = 'kauf' AND status = 'offen'"""):
            u = json.loads(daten)["umsatz"]
            if (u.get("isin") in kennungen or u.get("wkn") in kennungen) and u["buchungstag"] <= stichtag:
                c.execute("UPDATE abgleich SET ursache = 'U4' WHERE depot_id = ? AND stichtag = ? AND papier_id = ?", (depot, stichtag, pid))
                c.execute("""UPDATE pruefpunkt SET text = 'Bank hat mehr: Kaufabrechnung fehlt (Kontobuchung „Kauf“ ohne Beleg).',
                             daten = json_set(daten, '$.ursache', 'U4') WHERE schluessel = ? AND status = 'offen'""",
                          (f"eingang_ohne_beleg:{depot}:{stichtag}:{pid}",))
                break


def bestand(c, dok, e):
    """Bestandsbericht: Positionen nach bestand_bank (Abgleich macht abgleich/bank.py nach dem Schreiben). Ein Bericht kann
    mehrere Depots und dasselbe Papier in zwei Zeilen haben; Zeilen ignorierter Depots fallen weg."""
    nummern = sorted({p.get("depot_nummer") for p in e.get("bestand") or []} | {s.get("depot_nummer") for s in e.get("summen") or []},
                     key=lambda x: x or "")
    if None in nummern:
        raise Problem("unbekanntes_layout", "layout", "Depotnummer nicht gelesen.", daten={"gruende": ["fehlt: depot_nummer"]})
    ziel = {k: depots.depot_zu(c, k) for k in nummern}
    if None in ziel.values():           # erst alle Depots klären, dann übernehmen
        return ergebnis("pruefliste", pruefpunkte=[depots.frage_depot(c, k, dok) for k, d in ziel.items() if d is None])
    if falsch := sorted({p["stichtag"] for p in e.get("bestand") or [] if p.get("stichtag") and buchen.tag_oder_leer(p["stichtag"]) is None}):
        raise Problem("unbekanntes_layout", "layout", "Den Stichtag gibt es nicht.", daten={"gruende": [f"Stichtag: {x}" for x in falsch]})
    c.execute("DELETE FROM bestand_bank WHERE dokument_id = ?", (dok,))   # erst, wenn alle Depots geklärt sind
    if set(ziel.values()) <= {depots.IGNORIERT}:
        return ergebnis("ohne_buchungsinhalt", belegart=e.get("belegart"), grund="Depot ignoriert")
    stichtag = next((s["stichtag"] for s in e.get("summen") or []), None)
    aus = ergebnis("bestaetigt")
    for p in e.get("bestand") or []:
        d = ziel[p["depot_nummer"]]
        if d == depots.IGNORIERT:
            continue
        pid = next((x for k in (p.get("isin"), p.get("wkn")) if k and (x := buchen.papier_id(c, k)) is not None), None) or papier_selbst.aus_auszug(c, p, e, d)
        if pid is None:
            aus["pruefpunkte"].append(pruefliste.anlegen(
                c, "unbekanntes_papier", f"unbekanntes_papier:{p.get('isin') or p.get('wkn')}",
                papier_selbst.TEXT, dokument_id=dok,
                daten={"isin": p.get("isin"), "wkn": p.get("wkn"), "bankname": p.get("name"), "wartet": True}))
        c.execute("""INSERT INTO bestand_bank(depot_id, stichtag, dokument_id, zeile, papier_id, kennung_roh, name_roh, stueck_e6,
                     kurs, kurs_waehrung, marktwert_ct, datum_letzte_buchung, sitz_emittent) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (d, p.get("stichtag") or stichtag, dok, p["zeile"], pid, p.get("isin") or p.get("wkn"), p.get("name"), e6(p["stueck"]),
                   float(p["kurs"]) if p.get("kurs") and float(p["kurs"]) < GRENZE else None, p.get("waehrung"),
                   cent(p["marktwert"]) if p.get("marktwert") else None, buchen.tag_oder_leer(p.get("datum_letzte_buchung")), p.get("sitz_emittent")))
    if aus["pruefpunkte"]:
        aus["ergebnis"] = "pruefliste"
        aus["zustand"] = "gebucht"
    return aus


def positionen_umstellen(c, dok, alt, neu):
    """Neu gelesener Auszug: Bezüge und Fragen hängen am Umsatzschlüssel, nicht an der Position. Was
    schon entschieden war, wandert zur neuen Position desselben Umsatzes; fehlt ein Umsatz im neuen Lesen, bleibt sein Bezug
    unter einer negativen Position erhalten und es entsteht eine Frage."""
    def karte(e):
        return {k: p for p, k in umsatz_schluessel_alle(c, e).items()}
    vorher, nachher = karte(alt), karte(neu)
    ziel = {p: nachher.get(k) for k, p in vorher.items()}
    # Was nicht am Schlüssel hängt (z. B. anderer Text), eins zu eins über Buchungstag, Valuta, Betrag
    # und Währung; bleibt es mehrdeutig, fragt eine Frage je neuer Position „derselbe oder neu?“
    frei_neu = {q for q in nachher.values()} - {q for q in ziel.values() if q is not None}
    merkmal = {"alt": {u["position"]: _merkmal(alt, u) for u in alt.get("konto_umsaetze") or []},
               "neu": {u["position"]: _merkmal(neu, u) for u in neu.get("konto_umsaetze") or []}}
    frei_alt = [p for p, q in ziel.items() if q is None]
    fragen = {}
    for p in frei_alt:
        kand = [q for q in frei_neu if merkmal["neu"][q] == merkmal["alt"][p]]
        gegen = [p2 for p2 in frei_alt if merkmal["alt"][p2] == merkmal["alt"][p]]
        if len(kand) == 1 and len(gegen) == 1:
            ziel[p] = kand[0]
            frei_neu.discard(kand[0])
        elif kand:
            for q in kand:
                fragen.setdefault(q, []).append(p)
    if all(p == q for p, q in ziel.items()) and not fragen:
        return
    for p in ziel:                                           # erst aus dem Weg (eindeutige Indizes), dann an den neuen Platz
        c.execute("UPDATE beleg_bezug SET position = ? WHERE dokument_id = ? AND position = ?", (-1_000_000 - p, dok, p))
        for pid, s in c.execute("SELECT id, schluessel FROM pruefpunkt WHERE dokument_id = ? AND schluessel LIKE ?",
                                (dok, f"%dok:{dok}:{p}")).fetchall():
            c.execute("UPDATE pruefpunkt SET schluessel = ? WHERE id = ?", (f"{s}#um:{pid}", pid))
    for p, q in ziel.items():
        neu_p = q if q is not None else -p
        c.execute("UPDATE beleg_bezug SET position = ? WHERE dokument_id = ? AND position = ?", (neu_p, dok, -1_000_000 - p))
        for pid, s in c.execute("SELECT id, schluessel FROM pruefpunkt WHERE dokument_id = ? AND schluessel LIKE ?",
                                (dok, f"%dok:{dok}:{p}#um:%")).fetchall():
            basis = s[:s.rindex(f"dok:{dok}:{p}#um:")]
            c.execute("UPDATE pruefpunkt SET schluessel = ?, daten = json_set(coalesce(daten, '{}'), '$.position', ?) WHERE id = ?",
                      (f"{basis}dok:{dok}:{neu_p}", neu_p, pid))
        if q is None:          # immer, auch wenn er Kandidat einer Frage derselbe_umsatz ist
            pruefliste.anlegen(c, "unbekanntes_layout", f"unbekanntes_layout:neu_gelesen:dok:{dok}:{-p}",
                               "Eine Kontobewegung fehlt im neu gelesenen Auszug: bitte prüfen.", unterart="neu_gelesen", dokument_id=dok,
                               daten={"position_alt": p})
    for q, alte in sorted(fragen.items()):
        pruefliste.anlegen(c, "unbekanntes_layout", f"unbekanntes_layout:derselbe_umsatz:dok:{dok}:{q}",
                           "Neu gelesen: ist diese Kontobewegung dieselbe wie eine schon entschiedene oder eine neue?",
                           unterart="derselbe_umsatz", dokument_id=dok, daten={"position": q, "positionen_alt": [-p for p in alte]})


def _merkmal(e, u):
    return (u.get("buchungstag"), u.get("valuta"), u.get("betrag"), _auszug(e).get("waehrung"))


def derselbe(c, dok, q, alt_pos):
    """Antwort „ist derselbe“: was am alten Umsatz (jetzt unter alt_pos < 0) hing, gilt für Position q. Ein alter Umsatz lässt
    sich nur einmal verwenden: schon zugeordnet, fällt weg oder bleibt -> 409."""
    from lotwise.kern.buchen import Konflikt
    schon = c.execute("SELECT loesung FROM pruefpunkt WHERE schluessel = ? AND status <> 'offen'",
                      (f"unbekanntes_layout:neu_gelesen:dok:{dok}:{alt_pos}",)).fetchone()
    if schon or not c.execute("SELECT 1 FROM beleg_bezug WHERE dokument_id = ? AND position = ?", (dok, alt_pos)).fetchone():
        raise Konflikt("Diese frühere Kontobewegung ist schon entschieden (zugeordnet, fällt weg oder bleibt).", grund="schon_verwendet",
                       position_alt=alt_pos)
    c.execute("UPDATE beleg_bezug SET position = ? WHERE dokument_id = ? AND position = ?", (q, dok, alt_pos))
    for pid, daten in c.execute("SELECT id, daten FROM pruefpunkt WHERE unterart = 'derselbe_umsatz' AND dokument_id = ? AND status = 'offen'",
                                (dok,)).fetchall():
        d = json.loads(daten)
        if alt_pos in d["positionen_alt"] and d["position"] != q:
            d["positionen_alt"].remove(alt_pos)
            c.execute("UPDATE pruefpunkt SET daten = ? WHERE id = ?", (json.dumps(d), pid))
    for (pid,) in c.execute("SELECT id FROM pruefpunkt WHERE schluessel = ? AND status = 'offen'",
                            (f"unbekanntes_layout:neu_gelesen:dok:{dok}:{alt_pos}",)).fetchall():
        pruefliste.erledigen(c, pid, "ist_derselbe")       # der alte Umsatz ist wiedergefunden


def umsatz_faellt_weg(c, dok, alt_pos, grund):
    """Antwort „fällt weg“ auf einen Umsatz, der im neu gelesenen Auszug fehlt: was nur an ihm hing, wird außer Kraft gesetzt;
    Bestätigungen anderer Buchungen fallen weg. Schon als „derselbe“ verwendet: 409."""
    from lotwise.kern.buchen import Konflikt
    if not c.execute("SELECT 1 FROM beleg_bezug WHERE dokument_id = ? AND position = ?", (dok, alt_pos)).fetchone():
        raise Konflikt("Diese frühere Kontobewegung ist schon einer neuen zugeordnet.", grund="schon_verwendet", position_alt=alt_pos)
    for bid, rolle in c.execute("SELECT buchung_id, rolle FROM beleg_bezug WHERE dokument_id = ? AND position = ?", (dok, alt_pos)).fetchall():
        if rolle == "bestaetigung":
            c.execute("DELETE FROM beleg_bezug WHERE dokument_id = ? AND position = ? AND buchung_id = ?", (dok, alt_pos, bid))
        elif c.execute("SELECT aktiv FROM buchung WHERE id = ?", (bid,)).fetchone()[0] and not c.execute(
                """SELECT 1 FROM beleg_bezug WHERE buchung_id = ? AND rolle IN ('haupt', 'teil')
                   AND NOT (dokument_id = ? AND position = ?)""", (bid, dok, alt_pos)).fetchone():
            buchen.ausser_kraft(c, bid, grund)
    return []


def ist_neu(c, dok, q):
    """Antwort „ist neu“: Position q wie ein neuer Umsatz behandeln."""
    extrakt_id, e = jungster_extrakt(c, dok)
    u = next(x for x in e["konto_umsaetze"] if x["position"] == q)
    return _umsatz(c, dok, extrakt_id, e, u, depots.konto_zu(c, _auszug(e).get("konto")))
