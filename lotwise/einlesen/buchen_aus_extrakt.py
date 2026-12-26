"""Extrakt -> Buchung. Rät nie: Alles, was nicht eindeutig ist, wird Prüfpunkt.

`verarbeiten(c, dokument_id)` entscheidet für ein gespeichertes Dokument anhand seines jüngsten Extrakts und ist wiederholbar
(Lauf der wartenden Belege). Kontoauszüge macht konto.py. Ergebnis je Dokument: {ergebnis, buchungen, pruefpunkte, …}
mit einem der acht Ergebnisse außer schon_vorhanden/abgewiesen, die vor dem Speichern feststehen."""
import contextlib
import contextvars
import datetime as dt
import hashlib
import json
import re
from decimal import Decimal as D

from lotwise import db
from lotwise.einlesen import depots, pruefliste, schluessel, verweise, von_hand
from lotwise.kern import ableitung, buchen, kandidaten, verknuepfen
from lotwise.kern.ableitung import ABGANG, BELEGFELDER, ERTRAG, ZUGANG
from lotwise.kern.buchen import Konflikt, SPALTE_ZU_API
from lotwise.lesen.erkennung import OHNE_BUCHUNGSINHALT

BUCHBAR = ("wertpapierabrechnung", *schluessel.ERTRAG)
NUR_VORSCHLAG = ("ertraegnisaufstellung", "jahressteuerbescheinigung")   # liefern nur Vorschläge an offene Prüfpunkte, buchen nie selbst
ANKUENDIGUNG = ("kapitalmassnahme", "ankuendigung_rueckzahlung")
MASSNAHME_ANGEKUENDIGT = ("stockdividende", "bezug")                       # nur diese sind ein erwartetes Ereignis ohne Beleg
BELEG_API = {SPALTE_ZU_API.get(f, f) for f in BELEGFELDER} - {"papier_id", "gegen_papier_id"} | {"isin", "gegen_isin"}
STEUERN = ("quellensteuer_eur", "kest_eur", "soli_eur", "kist_eur")
FX_TAGE = 7          # EZB-Kurs des Tages: der letzte bis 7 Tage davor (Wochenende, Feiertage)


class Ignoriert(Exception):
    """Papier oder Depot ist auf Antwort des Nutzers hin ignoriert: Beleg ohne Buchungsinhalt."""


class Problem(Exception):
    """Ein Vorgang lässt sich (noch) nicht buchen; wird zum Prüfpunkt."""
    def __init__(self, art, unterart, text, schluessel=None, papier_id=None, daten=None, pid=None):
        super().__init__(text)
        self.art, self.unterart, self.text, self.schluessel, self.papier_id, self.daten = art, unterart, text, schluessel, papier_id, daten
        self.pid = pid          # schon angelegt (gemeinsame Frage, z. B. neues Depot)


def ergebnis(art, **mehr):
    return {"ergebnis": art, "buchungen": [], "pruefpunkte": [], **mehr}


def _d(x):
    return None if x is None else D(str(x))


def _txt(x):
    return None if x is None else format(x, "f")


# --- Extrakt -> Buchung in API-Form ---

DIVIDENDE_AUF_RECHT = ("dividende", "ausschuettung")
_TROTZDEM = contextvars.ContextVar("anrecht_dividende_trotzdem", default=False)


@contextlib.contextmanager
def anrecht_dividende_trotzdem():
    """Antwort „so buchen“ auf eine Dividende auf ein Anrecht: als Dividende des Stammpapiers, auch wenn die Stücke nicht
    zum Bestand passen (der Nutzer hat es bestätigt)."""
    t = _TROTZDEM.set(True)
    try:
        yield
    finally:
        _TROTZDEM.reset(t)


def _bestand_passt(c, pid, depot, v, tage):
    """Stückzahl des Belegs = Bestand des Stammpapiers an einem der Tage (Ex-Tag-Vortag bzw. Zahltag)."""
    if depot is None or v.get("stueck") is None:
        return False
    soll = round(D(str(v["stueck"])) * 10**6)
    return any(t and abs(ableitung.bestand(c, depot, pid, t) - soll) <= 20_000 for t in tage)


def _papier(c, v, depot=None, tage=()):
    for k in (v.get("isin"), v.get("wkn")):
        if k and (pid := buchen.papier_id(c, k)) is not None:
            isin = c.execute("SELECT isin FROM papier WHERE id = ?", (pid,)).fetchone()[0]
            if isin != k and c.execute("SELECT 1 FROM papier_kennung WHERE kennung = ? AND typ = 'anrecht'", (k,)).fetchone():
                # Dividende auf ein Anrecht ist eindeutig eine Dividende des Stammpapiers, wenn die Stücke zum Bestand passen
                # (die Rechenprobe läuft wie bei jeder Dividende)
                if v.get("art") in DIVIDENDE_AUF_RECHT:
                    if _TROTZDEM.get() or _bestand_passt(c, pid, depot, v, tage):
                        return isin
                    # Stücke passen (noch) nicht zum Bestand, meist fehlt ein Zugang: Frage, die wartet und sich nach dem
                    # Zugang von selbst bucht
                    raise Problem("unbekanntes_layout", "anrecht_dividende", "Dividende auf ein Anrecht des Papiers " + isin
                                  + ": die Stückzahl passt nicht zum Bestand. Fehlt ein Kauf oder Eingang? Bucht sich, sobald er da ist.",
                                  daten={"stammpapier": isin, "stueck": v.get("stueck"), "wartet": True})
                # sonst nie als Stück des Stammpapiers buchen; Kauf und Verkauf eines Rechts bucht der Nutzer mit eigenen Werten
                raise Problem("unbekanntes_layout", "anrecht", "Beleg über ein Anrecht oder Bezugsrecht des Papiers " + isin
                              + ": mit eigenen Werten buchen (z. B. als Bezugsrecht) oder ignorieren.",
                              daten={"stammpapier": isin, **({"vorschlag": "bezugsrechte"} if v.get("art") in ZUGANG + ABGANG else {})})
            return isin
    isin = v.get("isin") or v.get("wkn")
    r = c.execute("SELECT status FROM pruefpunkt WHERE schluessel = ?", (f"unbekanntes_papier:{isin}",)).fetchone()
    if r and r[0] == "verworfen":
        raise Ignoriert("Papier ignoriert")
    from lotwise.einlesen.papier_selbst import TEXT
    raise Problem("unbekanntes_papier", None, TEXT,
                  schluessel=f"unbekanntes_papier:{isin}",
                  daten={"isin": v.get("isin"), "wkn": v.get("wkn"), "bankname": v.get("name"), "wartet": True})


def _ezb(c, waehrung, tag):
    """EUR je Einheit am Tag (Handel bzw. Zahlung); fehlt er, wartet der Beleg auf den Kurslauf."""
    von = (dt.date.fromisoformat(tag) - dt.timedelta(FX_TAGE)).isoformat()
    r = c.execute("""SELECT kurs FROM devisenkurs WHERE waehrung = ? AND datum BETWEEN ? AND ? AND status = 'ok'
                     ORDER BY datum DESC LIMIT 1""", (waehrung, von, tag)).fetchone()
    if r is None:
        raise Problem("rechenprobe", "devisenkurs_fehlt", "Der EZB-Kurs des Tages fehlt noch; der Beleg wird nach dem Kurslauf gebucht.",
                      daten={"waehrung": waehrung, "tag": tag, "wartet": True})
    return D(str(r[0]))


def _abrechnung(c, e, v, depot):
    """Ohne Eurobetrag auf dem Beleg: EZB-Kurs des Handelstags. „kurstag“ nur zum Prüfen älterer Buchungen (offen._passt_zum_beleg)."""
    isin = _papier(c, v)
    zugang = v["art"] in ZUGANG
    vz = 1 if zugang else -1
    fw, kurs = v.get("waehrung_fw"), _d(v.get("devisenkurs"))
    ezb = _ezb(c, fw, v.get("kurstag") or v["datum"]) if fw and v.get("fx_quelle") == "ezb" else None

    def eur(betrag, waehrung):
        b = D(betrag)
        if waehrung in (None, "EUR"):
            return b
        if ezb is None and (not kurs or waehrung != fw):
            raise Problem("rechenprobe", "waehrung", "Betrag in einer Währung ohne Kurs auf dem Beleg.", daten={"waehrung": waehrung})
        return (b * ezb if ezb is not None else b / kurs).quantize(D("0.01"))

    summe = {"gebuehr": D(0), "steuer": D(0), "kurswert": D(0), "stueckzinsen": D(0)}
    for b in v.get("betraege") or []:
        summe[b["rolle"]] = summe.get(b["rolle"], D(0)) + eur(b["betrag"], b.get("waehrung"))
    netto = D(v["endbetrag_eur"]) if v.get("endbetrag_eur") is not None else eur(v["endbetrag"], fw)
    geb, st = vz * summe["gebuehr"], vz * summe["steuer"]
    zinsen = summe["stueckzinsen"]
    brutto = summe["kurswert"] if not fw else (netto - zinsen - geb - st if zugang else netto - zinsen + geb + st)
    b = {"art": v["art"], "depot": depot, "isin": isin, "datum": v["datum"], "zeit": v.get("zeit"), "stueck": v["stueck"],
         "einheit": "prozent" if v.get("einheit") == "prozent" else None, "kurs": float(v["kurs"]) if v.get("kurs") else None,
         "kurs_waehrung": v.get("kurs_waehrung") or None, "brutto": _txt(abs(brutto)), "gebuehren": _txt(geb), "steuern": _txt(st),
         "stueckzinsen": _txt(zinsen) if zinsen else None, "netto": _txt(abs(netto))}
    if fw:
        b.update(waehrung_fw=fw, betrag_fw_brutto=v.get("betrag_fw_brutto"), betrag_fw_netto=v.get("betrag_fw_netto"),
                 fx_quelle="ezb" if ezb is not None else "beleg", devisenkurs=float(1 / ezb if ezb is not None else kurs))   # Fremdwährung je Euro
    return b


def _ertrag(c, e, v, depot):
    art = v["art"]
    fw = v.get("waehrung_fw")
    datum = v.get("zahltag") or v.get("thesaurierungstag") or e.get("belegdatum")
    vortag = v.get("ex_tag") and (dt.date.fromisoformat(v["ex_tag"]) - dt.timedelta(days=1)).isoformat()
    isin = _papier(c, v, depot, (vortag, datum))
    ezb = _ezb(c, fw, datum) if fw and v.get("fx_quelle") == "ezb" else None

    def eur(feld, fw_feld):
        if v.get(feld) is not None:
            return D(v[feld])
        if ezb is not None and v.get(fw_feld) is not None:
            return (abs(D(v[fw_feld])) * ezb).quantize(D("0.01"))
        return None

    brutto, netto = eur("brutto_eur", "brutto"), eur("netto_eur", "netto")
    steuern = sum((eur(s, s[:-4]) or D(0) for s in STEUERN), D(0))
    spesen = eur("spesen_eur", "spesen") or D(0)
    netto, brutto = abs(netto or D(0)), abs(brutto or D(0))    # ohne Netto: Thesaurierung/Vorabpauschale ohne Geldfluss
    storno = -1 if v.get("storno") else 1
    b = {"art": art, "depot": depot, "isin": isin, "datum": datum, "stueck": v.get("stueck"),
         "einheit": "prozent" if v.get("einheit") == "prozent" else None}
    if art == "rueckzahlung":             # Kapitalrückzahlung bei Fälligkeit ist ein Abgang
        b.update(brutto=_txt(brutto), gebuehren=_txt(spesen), steuern=_txt(steuern), netto=_txt(netto))
    elif art == "vorabpauschale" or art == "thesaurierung" and (not netto or (v.get("buchung") == "belastung") != bool(v.get("storno"))):
        # Netto = belastete Steuer (negativ) oder kein Geldfluss, kein Bruttoertrag; eine ausgezahlte Thesaurierung rechnet unten
        b.update(ex_tag=v.get("ex_tag"), brutto="0", steuern=_txt(storno * netto), netto=_txt(-storno * netto))
    else:
        vz = -storno if v.get("buchung") == "belastung" and not v.get("storno") else storno
        b.update(ex_tag=v.get("ex_tag"), brutto=_txt(vz * brutto), gebuehren=_txt(vz * spesen), steuern=_txt(vz * steuern),
                 netto=_txt(vz * netto))
    if fw:
        vzw = -1 if v.get("storno") else 1
        b.update(waehrung_fw=fw, betrag_fw_brutto=_txt(vzw * abs(D(v["betrag_fw_brutto"]))) if v.get("betrag_fw_brutto") else None,
                 betrag_fw_netto=_txt(vzw * abs(D(v["betrag_fw_netto"]))) if v.get("betrag_fw_netto") else None,
                 fx_quelle="ezb" if ezb is not None else "beleg",
                 devisenkurs=float(1 / ezb if ezb is not None else D(v["devisenkurs"])) if (ezb or v.get("devisenkurs")) else None)
    return b


def _erlaubt(b):
    """Nur Felder, die die Regel der Art kennt (z. B. Einheit nur bei Zu- und Abgängen), ohne leere."""
    r = buchen.REGELN[b["art"]]
    return {k: x for k, x in b.items() if x is not None and (k in ("art", "depot", "storno_von") or k in r.pflicht + r.erlaubt)}


def buchung_aus(c, e, v, depot) -> dict:
    """Vorgang eines Abrechnungs- oder Ertragsextrakts als Buchung in API-Form; Problem, wenn das (noch) nicht geht."""
    return _erlaubt((_abrechnung if e["belegart"] == "wertpapierabrechnung" else _ertrag)(c, e, v, depot))


def _buchung_mit_papier(c, e, v, depot) -> dict:
    """Wie buchung_aus; ein unbekanntes Papier legt Lotwise dabei selbst an, wenn nichts dagegen spricht (papier_selbst). Nur beim
    Entscheiden eines Belegs, nie auf den Wegen, die nur nachsehen."""
    from lotwise.einlesen import papier_selbst
    try:
        return buchung_aus(c, e, v, depot)
    except Problem as p:
        if p.art != "unbekanntes_papier" or papier_selbst.aus_vorgang(c, p.daten, v, depot) is None:
            raise
        return buchung_aus(c, e, v, depot)


# --- Buchen mit Kandidatensuche (Ebene 4) ---

def _pp(c, p: Problem, dok, standard):
    if p.pid is not None:
        return p.pid
    if p.unterart == "ueberverkauf" and p.papier_id is not None and dok is not None:
        return _ueberverkauf_frage(c, p, dok)
    return pruefliste.anlegen(c, p.art, p.schluessel or f"{p.art}:{p.unterart or 'beleg'}:dok:{standard}", p.text,
                              unterart=p.unterart, dokument_id=dok, papier_id=p.papier_id, daten=p.daten)


def _werte(buchung):
    return {k: v for k, v in buchung.items() if k in BELEG_API}


def _gruppe_papiere(c, papier_id):
    """Papiere, die über Umtausch, Abspaltung oder Wahldividende mit diesem zusammenhängen (ihre Tranchen hängen voneinander ab)."""
    komp, paare = {papier_id}, c.execute("SELECT DISTINCT papier_id, gegen_papier_id FROM buchung WHERE gegen_papier_id IS NOT NULL").fetchall()
    while True:
        neu = {x for p, q in paare if p in komp or q in komp for x in (p, q)} - komp
        if not neu:
            return komp
        komp |= neu


def ueberverkauf_papier(c, papier_id) -> dict:
    """Überverkauf wie kern.buchen.ueberverkauf, aber nur für die Gruppe dieses Papiers (Tranchen anderer Papiere hängen nicht
    davon ab): lineare statt quadratische Zeit über einen ganzen Upload."""
    komp = sorted(_gruppe_papiere(c, papier_id))
    platz = ",".join("?" * len(komp))
    alle = [dict(r) for r in c.execute(f"""SELECT * FROM buchung WHERE aktiv = 1 AND (papier_id IN ({platz})
                                         OR gegen_papier_id IN ({platz})) ORDER BY id""", komp + komp)]
    ids = {b["id"] for b in alle}
    raus = {x for b in alle if b["storno_von"] is not None for x in (b["id"], b["storno_von"]) if x in ids or x == b["id"]}
    buchungen = [b for b in alle if b["id"] not in raus]
    folge = db.einstellung(c, "verbrauchsfolge", "fifo")
    if komp == [papier_id] and all(b["gegen_papier_id"] is None and b["art"] in ZUGANG + ABGANG + ERTRAG + ableitung.KONTO
                                   for b in buchungen):
        return ueberverkauf_einfach(buchungen)
    pap = ableitung._Papiere(buchungen, [])
    _, _, ueber = ableitung._lauf(buchungen, folge, buchen.kein_kurs, pap, [])
    return ueber


def ueberverkauf_einfach(buchungen) -> dict:
    """Überverkauf eines Papiers ohne Split, Umtausch und Gegenpapier: nur die Stückzahl je Depot in der Reihenfolge der
    Ableitung, mit Staubgrenze. Gleiches Ergebnis wie ableitung._lauf (Test test_einlesen_ueberverkauf), ohne die Tranchen."""
    from fractions import Fraction
    RANG, STAUB = ableitung.RANG, ableitung.STAUB_E6
    ereignisse = sorted((b["datum"], RANG["kauf" if b["art"] == "kauf" else "zu"] if b["art"] in ZUGANG else RANG["ab"],
                         b["zeit"] or "", b["id"], b) for b in buchungen if b["art"] in ZUGANG + ABGANG)
    bestand, ueber = {}, {}
    for _, rang, _, bid, b in ereignisse:
        n = b["stueck_e6"] * Fraction(1)
        habe = bestand.get(b["depot_id"], 0)
        if rang != RANG["ab"]:
            bestand[b["depot_id"]] = habe + n
            continue
        fehlt = n - min(n, habe)
        if fehlt > STAUB:
            ueber[bid] = ableitung.rund_e6(fehlt)
        rest = habe - min(n, habe)
        bestand[b["depot_id"]] = 0 if rest <= STAUB else rest
    return ueber


def _anlegen_ohne_ueberverkauf(c, buchung, bezuege):
    """Ein Beleg, der zu Überverkauf führt, wird nicht gebucht (am Ende des Uploads neu versucht). Nur Abgänge,
    Maßnahmen und Stornos können einen Überverkauf erzeugen; ein Zugang oder Ertrag nie, dort entfällt die Rechnung."""
    pruefen = buchung["art"] in ABGANG or buchung["art"] in ("split", "kennungswechsel") or buchung.get("storno_von")
    pid = buchen.papier_id(c, buchung.get("isin")) if pruefen and buchung.get("isin") else None
    vorher = ueberverkauf_papier(c, pid) if pid else {}
    c.execute("SAVEPOINT einlesen_anlegen")
    try:
        bid = buchen.anlegen(c, {**buchung, "quelle": "import"}, bezuege, ueberverkauf_pruefen=False)
        if pid and any(n > vorher.get(b, 0) for b, n in ueberverkauf_papier(c, pid).items()):
            c.execute("ROLLBACK TO einlesen_anlegen")
            return None
        return bid
    finally:
        c.execute("RELEASE einlesen_anlegen")


def _ueberverkauf(c, buchung):
    """Überverkauf: EINE gemeinsame Frage je Depot und Papier (ueberverkauf_frage), sie nennt das Papier und alle wartenden Belege."""
    pid = buchen.papier_id(c, buchung.get("isin")) if buchung.get("isin") else None
    return Problem("bestand_abweichung", "ueberverkauf", "Verkauf ohne ausreichenden Bestand: wartet auf den Kauf oder eine Antwort.",
                   papier_id=pid, daten={"wartet": True, "depot": buchung.get("depot"), "isin": buchung.get("isin")})


def ueberverkauf_schluessel(depot, papier_id):
    return f"bestand_abweichung:ueberverkauf:papier:{depot}:{papier_id}"


def _ueberverkauf_frage(c, p, dok):
    """Gemeinsame Frage je Depot und Papier; `daten.belege` sind die Belege, die auf sie warten. Sie löst sich von selbst,
    sobald keiner mehr wartet (Zugang oder Split nachgebucht)."""
    depot = p.daten.get("depot")
    s = ueberverkauf_schluessel(depot, p.papier_id)
    alt = c.execute("SELECT id, status, loesung, daten FROM pruefpunkt WHERE schluessel = ?", (s,)).fetchone()
    belege = sorted(set((json.loads(alt[3] or "{}").get("belege") or []) if alt and alt[1] == "offen" else []) | {dok})
    name = c.execute("SELECT name FROM papier WHERE id = ?", (p.papier_id,)).fetchone()
    text = (f"Verkauf von {name[0] if name else p.daten.get('isin')} ohne ausreichenden Bestand: fehlt ein Kauf, Eingang oder Split? "
            f"Wartet auf den Zugang oder eine Antwort." + (f" Betrifft {len(belege)} Belege." if len(belege) > 1 else ""))
    daten = {**p.daten, "belege": belege, "anzahl": len(belege)}
    if alt and alt[1] != "offen" and alt[2] != "von selbst":       # schon beantwortet, und es wartet wieder ein Beleg: neue Frage
        s = f"{s}:dok:{dok}"
    pruefliste.anlegen(c, p.art, s, text, unterart=p.unterart, dokument_id=belege[0], papier_id=p.papier_id, daten=daten)
    return c.execute("SELECT id FROM pruefpunkt WHERE schluessel = ?", (s,)).fetchone()[0]


def ueberverkauf_aufraeumen(c, dok, bleibt=()):
    """Beleg wartet nicht mehr (gebucht, ignoriert, gelöscht): aus den gemeinsamen Überverkauf-Fragen nehmen; ohne Belege
    erledigt sich die Frage von selbst. bleibt: Fragen, auf die er weiter wartet."""
    for pid, daten in c.execute("""SELECT id, daten FROM pruefpunkt WHERE status = 'offen' AND unterart = 'ueberverkauf'
                                   AND schluessel LIKE 'bestand_abweichung:ueberverkauf:papier:%'""").fetchall():
        d = json.loads(daten or "{}")
        if dok not in (d.get("belege") or []) or pid in bleibt:
            continue
        rest = [x for x in d["belege"] if x != dok]
        if not rest:
            pruefliste.erledigen(c, pid)
        else:
            c.execute("UPDATE pruefpunkt SET daten = ?, dokument_id = ? WHERE id = ?",
                      (json.dumps({**d, "belege": rest, "anzahl": len(rest)}), rest[0], pid))


def _neuabrechnung(c, zeile):
    """Ein Ertrag desselben Papiers und Termins, der schon aus einem Beleg gebucht und nicht storniert ist."""
    if zeile["art"] not in ERTRAG or zeile.get("storno_von"):
        return []
    g = kandidaten.gruppe(zeile["art"])
    aus = []
    for r in c.execute("""SELECT * FROM buchung b WHERE aktiv = 1 AND storno_von IS NULL AND depot_id = ? AND papier_id = ?
                          AND NOT EXISTS (SELECT 1 FROM buchung s WHERE s.storno_von = b.id AND s.aktiv = 1)
                          AND EXISTS (SELECT 1 FROM beleg_bezug z WHERE z.buchung_id = b.id AND z.rolle IN ('haupt','teil'))""",
                       (zeile["depot_id"], zeile["papier_id"])):
        if kandidaten.gruppe(r["art"]) != g or (r["netto_ct"] or 0) * (zeile["netto_ct"] or 0) < 0:
            continue
        gleich = r["ex_tag"] == zeile.get("ex_tag") if r["ex_tag"] and zeile.get("ex_tag") else \
            abs((dt.date.fromisoformat(r["datum"]) - dt.date.fromisoformat(zeile["datum"])).days) <= kandidaten.TAGE
        if gleich:
            aus.append(r["id"])
    return aus


def _neuabrechnung_frage(c, zeile, buchung, tag, position):
    alt = _neuabrechnung(c, zeile)
    if alt:
        raise Problem("doppelt_verdacht", "neuabrechnung",
                      "Für diesen Termin ist schon ein Ertrag gebucht: Neuabrechnung ohne Storno? Wartet auf das Storno.",
                      schluessel=f"doppelt_verdacht:neuabrechnung:dok:{tag}", papier_id=zeile["papier_id"],
                      daten={"kandidaten": [{"buchung_id": b, "stufe": "passt"} for b in alt], "buchung": buchung,
                             "position": position, "wartet": True})


def beleg_buchen(c, buchung, dok, extrakt_id, position=None, gegen="hand", ohne_kandidaten=False) -> dict:
    """Ein Vorgang eines Belegs: verknüpfen (genau ein passender Kandidat), Prüfpunkt (Zweifel) oder neu buchen.
    gegen="alle" vor „wie Vorschlag buchen“: auch vorhandene Belegbuchungen zählen als Treffer. Ein Beleg als Ganzes (ohne Position) geht
    dem vor, was Lotwise von selbst aus Kontozeilen gebucht hat."""
    fn = lambda: _beleg_buchen(c, buchung, dok, extrakt_id, position, gegen, ohne_kandidaten)        # noqa: E731

    def ohne_wirkung():
        if buchen.aus_api(c, {**buchung, "quelle": "import"})[1]:
            return fn()                   # nennt, was an den Werten nicht stimmt
        bid = buchen.anlegen(c, {**buchung, "quelle": "import"}, [{"dokument_id": dok, "extrakt_id": extrakt_id, "position": position}], ueberverkauf_pruefen=False)
        return ergebnis("neu_gebucht", buchungen=[bid])
    if r := von_hand.noch_zurueckgenommen(c, dok, position, ohne_wirkung):
        return r
    r = ohne_wirkung() if verweise.storniert(c, dok, position) else _mit_vorrang(c, buchung, position, fn)
    verweise.umhaengen(c)
    return r


def _mit_vorrang(c, buchung, position, fn) -> dict:
    zeile = buchen.aus_api(c, {**buchung, "quelle": "import"})[0] if position is None else None
    if not zeile:
        return fn()
    from lotwise.einlesen import selbst
    return selbst.mit_vorrang(c, zeile, fn)


def _beleg_buchen(c, buchung, dok, extrakt_id, position, gegen, ohne_kandidaten) -> dict:
    tag = f"{dok}:{position or 0}"
    zeile, fehler = buchen.aus_api(c, {**buchung, "quelle": "import"})
    if fehler:
        raise Problem("unbekanntes_layout", "regel", "Belegwerte verletzen eine Regel der Buchungsart.",
                      schluessel=f"unbekanntes_layout:regel:dok:{tag}", daten={"felder": fehler, "buchung": buchung})
    probe = {**zeile, "id": None}
    if ohne_kandidaten:          # Antwort „weiterer“: der Nutzer hat die Kandidaten verworfen
        if ohne_kandidaten != "neuabrechnung":       # die Prüfung auf Neuabrechnung gilt weiter
            _neuabrechnung_frage(c, zeile, buchung, tag, position)
        bid = _anlegen_ohne_ueberverkauf(c, buchung, [{"dokument_id": dok, "extrakt_id": extrakt_id, "position": position}])
        if bid is None:
            raise _ueberverkauf(c, buchung)
        return ergebnis("neu_gebucht", buchungen=[bid])
    treffer = kandidaten.suche(c, probe, "hand")
    if gegen == "alle" and not treffer:
        treffer = [t for t in kandidaten.suche(c, probe, "alle") if t["stufe"] == "passt"]
    unterart = "kandidat"
    if not treffer:
        # vor der lockeren Suche: ein schon gebuchter Ertrag zum selben Termin ist der stärkere Hinweis (Neuabrechnung)
        _neuabrechnung_frage(c, zeile, buchung, tag, position)
        treffer, unterart = kandidaten.locker(c, probe), "locker"
    bezug = {"dokument_id": dok, "extrakt_id": extrakt_id, "position": position}
    entscheidung = kandidaten.entscheide(treffer)
    if entscheidung == "verknuepfen":
        partner = next(t["buchung_id"] for t in treffer if t["auto"])
        try:
            r = verknuepfen.verknuepfen(c, partner, dok, _werte(buchung), extrakt_id=extrakt_id, position=position)
            return ergebnis("verknuepft", buchungen=[partner], **r)
        except Konflikt as k:
            if k.grund != "ueberverkauf":
                raise
            entscheidung = "pruefen"      # wäre ein Überverkauf: nicht automatisch, sondern fragen
    if entscheidung == "pruefen":
        text = {"kandidat": "Beleg passt zu einer vorhandenen Buchung: derselbe Vorgang, ein Teil davon oder ein weiterer?",
                "locker": "Beleg ähnelt einer Buchung von Hand mit anderem Papier oder Datum: Tippfehler oder weiterer Vorgang?"}[unterart]
        pid = pruefliste.anlegen(c, "doppelt_verdacht", f"doppelt_verdacht:dok:{tag}", text, unterart=unterart, dokument_id=dok,
                                 papier_id=zeile["papier_id"], daten={"kandidaten": treffer, "buchung": buchung, "position": position})
        return ergebnis("pruefliste", pruefpunkte=[pid])
    fremd = _anderes_depot(c, probe)
    if fremd:
        pid = pruefliste.anlegen(c, "doppelt_verdacht", f"doppelt_verdacht:dok:{tag}",
                                 "Derselbe Vorgang ist im anderen Depot eingetragen: falsches Depot oder ein weiterer Vorgang?",
                                 unterart="anderes_depot", dokument_id=dok, papier_id=zeile["papier_id"],
                                 daten={"kandidaten": fremd, "buchung": buchung, "position": position})
        return ergebnis("pruefliste", pruefpunkte=[pid])
    _neuabrechnung_frage(c, zeile, buchung, tag, position)
    bid = _anlegen_ohne_ueberverkauf(c, buchung, [bezug])
    if bid is None:
        raise _ueberverkauf(c, buchung)
    return ergebnis("neu_gebucht", buchungen=[bid])


def _anderes_depot(c, probe):
    """Gleicher Vorgang als Handeingabe in einem anderen eigenen Depot: nie still neu buchen."""
    aus = []
    for (d,) in c.execute("SELECT id FROM depot WHERE id <> ?", (probe["depot_id"],)).fetchall():
        aus += [t for t in kandidaten.suche(c, {**probe, "depot_id": d}, "hand") if t["stufe"] == "passt"]
    return aus


def _storno(c, e, v, buchung, dok, extrakt_id, position=None):
    """Storno eines Ertrags: Original über Depot, Papier, Art, Zahltag, Stück und Betrag. Ohne Original wartet es;
    der Prüfpunkt erledigt sich nur durch Buchen des Stornos."""
    zeile, fehler = buchen.aus_api(c, {**buchung, "quelle": "import"})
    if fehler:
        raise Problem("unbekanntes_layout", "regel", "Belegwerte verletzen eine Regel der Buchungsart.", daten={"felder": fehler})
    tage = {v.get("zahlbar"), v.get("zahltag"), zeile["datum"]} - {None}
    orig = [dict(r) for r in c.execute(
        """SELECT * FROM buchung b WHERE aktiv = 1 AND storno_von IS NULL AND depot_id = ? AND papier_id = ? AND art = ?
           AND stueck_e6 IS ? AND abs(netto_ct) = ? AND NOT EXISTS (SELECT 1 FROM buchung s WHERE s.storno_von = b.id AND s.aktiv = 1)""",
        (zeile["depot_id"], zeile["papier_id"], zeile["art"], zeile["stueck_e6"], abs(zeile["netto_ct"])))
        if r["datum"] in tage or (r["ex_tag"] and r["ex_tag"] == zeile.get("ex_tag"))]
    if not orig:
        orig = _wartendes_original(c, zeile, tage)
    if not orig:
        raise Problem("eingang_ohne_beleg", "storno_ohne_original", "Storno ohne Original: wartet auf den Originalbeleg.",
                      papier_id=zeile["papier_id"], daten={"buchung": buchung, "wartet": True})
    if len(orig) > 1 or c.execute("SELECT count(*) FROM beleg_bezug WHERE buchung_id = ? AND rolle IN ('haupt','teil')",
                                  (orig[0]["id"],)).fetchone()[0] > 1:
        raise Problem("eingang_ohne_beleg", "teilstorno", "Storno passt nicht eindeutig zu einer Buchung: welche ist gemeint?",
                      papier_id=zeile["papier_id"], daten={"kandidaten": [o["id"] for o in orig], "buchung": buchung})
    return storno_zu(c, dok, extrakt_id, buchung, orig[0]["id"], position)


def _wartendes_original(c, zeile, tage):
    """Neuabrechnung kam vor dem Original: das Original wartet (doppelt_verdacht/neuabrechnung). Passt der Storno genau zu
    einem solchen wartenden Original, wird es jetzt gebucht und sofort storniert; die Neuabrechnung bleibt allein wirksam."""
    passend = []
    for pid, dok, daten in c.execute("""SELECT id, dokument_id, daten FROM pruefpunkt WHERE art = 'doppelt_verdacht'
                                        AND unterart = 'neuabrechnung' AND status = 'offen'""").fetchall():
        b = json.loads(daten)["buchung"]
        z, fehler = buchen.aus_api(c, {**b, "quelle": "import"})
        if not fehler and (z["depot_id"], z["papier_id"], z["art"], z["stueck_e6"], abs(z["netto_ct"])) == \
                (zeile["depot_id"], zeile["papier_id"], zeile["art"], zeile["stueck_e6"], abs(zeile["netto_ct"])) and \
                (z["datum"] in tage or (z.get("ex_tag") and z["ex_tag"] == zeile.get("ex_tag"))):
            passend.append((pid, dok, b))
    if len(passend) != 1:
        return []
    pid, dok, b = passend[0]
    extrakt_id, _ = jungster_extrakt(c, dok)
    pos = json.loads(c.execute("SELECT daten FROM pruefpunkt WHERE id = ?", (pid,)).fetchone()[0]).get("position")
    bid = buchen.anlegen(c, {**b, "quelle": "import"}, [{"dokument_id": dok, "extrakt_id": extrakt_id, "position": pos}],
                         ueberverkauf_pruefen=False)
    pruefliste.erledigen(c, pid)
    return [dict(c.execute("SELECT * FROM buchung WHERE id = ?", (bid,)).fetchone())]


def storno_zu(c, dok, extrakt_id, buchung, original_id, position=None):
    """Storno von original_id buchen: Werte des Originals mit umgekehrtem Vorzeichen (Erträge), Datum des Stornobelegs."""
    o = buchen.als_api(c, original_id)
    gegen = {k: o[k] for k in ("art", "depot", "isin", "stueck", "einheit", "ex_tag", "kurs", "kurs_waehrung", "devisenkurs",
                               "waehrung_fw", "fx_quelle") if o.get(k) is not None}
    vz = -1 if o["art"] in ERTRAG else 1
    for k in ("brutto", "stueckzinsen", "gebuehren", "steuern", "netto", "betrag_fw_brutto", "betrag_fw_netto"):
        if o.get(k) is not None:
            gegen[k] = _txt(vz * D(str(o[k])))
    gegen.update(datum=(buchung or {}).get("datum") or o["datum"], storno_von=o["id"])
    gegen = _erlaubt(gegen)
    # dasselbe Storno war schon gebucht und ist zurückgenommen: Je Buchung gibt es nur eines, also gilt dieses wieder
    alt = c.execute("""SELECT k.id, b.id FROM buchung b JOIN korrektur k ON k.buchung_id = b.id AND k.feld = 'aktiv' AND k.wert_neu = '0'
                       WHERE b.storno_von = ? AND b.aktiv = 0 AND b.quelle = 'import' ORDER BY k.id DESC LIMIT 1""", (o["id"],)).fetchone()
    if alt:
        buchen.ruecknehmen(c, alt[0], "Storno gilt wieder")
        c.execute("""INSERT OR IGNORE INTO beleg_bezug(buchung_id, dokument_id, extrakt_id, position, rolle)
                     VALUES (?,?,?,?, 'haupt')""", (alt[1], dok, extrakt_id, position))
        return ergebnis("neu_gebucht", buchungen=[alt[1]])
    bid = _anlegen_ohne_ueberverkauf(c, gegen, [{"dokument_id": dok, "extrakt_id": extrakt_id, "position": position}])
    if bid is None:
        raise _ueberverkauf(c, gegen)
    return ergebnis("neu_gebucht", buchungen=[bid])


# --- Ein Dokument ---

def jungster_extrakt(c, dok):
    r = c.execute("SELECT id, daten FROM extrakt WHERE dokument_id = ? ORDER BY id DESC LIMIT 1", (dok,)).fetchone()
    return (r[0], json.loads(r[1])) if r else (None, None)


def _hash(e):
    return hashlib.sha256(schluessel.inhalt(e).encode()).hexdigest()[:16]


def eigene_schluessel(c, e):
    """Schlüssel eines „weiteren“ Belegs mit gleicher Nummer: Nummer plus Inhalt; eine neue Fassung findet ihn."""
    return [f"{s}~{_hash(e)}" for s in schluessel.schluessel(e, c)]


def unwirksam(c, dok, nur_gebucht=False) -> tuple[list[int], int]:
    """(Buchungen dieses Belegs, die außer Kraft sind und nicht durch eine andere ersetzt; wie viele er insgesamt hat).
    nur_gebucht: ohne die, die der Beleg nur bestätigt."""
    alle = c.execute(f"""SELECT DISTINCT b.id, b.aktiv, b.ersetzt_durch FROM beleg_bezug z JOIN buchung b ON b.id = z.buchung_id
                        WHERE z.dokument_id = ? {"AND z.rolle IN ('haupt','teil')" if nur_gebucht else ""} ORDER BY b.id""", (dok,)).fetchall()
    return [b for b, aktiv, ersetzt in alle if not aktiv and ersetzt is None], len(alle)


def noch_ausser_kraft(c, daten) -> bool:
    """Ob die Frage „schon da, aber außer Kraft“ (daten.ausser_kraft) noch stimmt: Zählt keine Buchung des vorhandenen Belegs mit?"""
    tot, alle = unwirksam(c, wurzel(c, daten["dokument_id"]))
    return bool(tot) and len(tot) == alle


def doppelt_gebucht(c, bid) -> list[int]:
    """Andere wirksame Buchungen desselben Belegs: Er war außer Kraft und wurde aus einer zweiten Datei noch einmal gebucht („Ja, buchen“).
    Zählt die alte Buchung danach wieder, zählt der Beleg doppelt."""
    aus = set()
    for dok, tot in c.execute("""SELECT dokument_id, json_extract(daten, '$.ausser_kraft') FROM pruefpunkt WHERE unterart = 'fassung'
                                 AND loesung = 'weiterer' AND json_extract(daten, '$.ausser_kraft') IS NOT NULL""").fetchall():
        alt, neu = set(json.loads(tot)), {r[0] for r in c.execute("SELECT buchung_id FROM beleg_bezug WHERE dokument_id = ?", (dok,))}
        aus |= neu - alt if bid in alt else alt - neu if bid in neu else set()
    return [b for b in sorted(aus) if c.execute("SELECT aktiv FROM buchung WHERE id = ?", (b,)).fetchone()[0]]


def wieder_in_kraft(c, bids, grund):
    """Buchungen eines Belegs zählen wieder, über die Rücknahme im Verlauf. Geht das nicht, ein Konflikt mit klarem Satz."""
    nicht = "Die Buchung lässt sich nicht wieder mitzählen: "
    for bid in bids:
        if doppelt_gebucht(c, bid):
            raise Konflikt(nicht + "Derselbe Beleg ist inzwischen aus einer anderen Datei noch einmal gebucht und zählte sonst doppelt. "
                           "Ignorier diesen Beleg, oder nimm zuerst die andere Buchung zurück.", grund="doppelt_gebucht")
        k = c.execute("""SELECT max(id) FROM korrektur k WHERE buchung_id = ? AND feld = 'aktiv' AND wert_neu = '0' AND zu_korrektur IS NULL
                         AND NOT EXISTS (SELECT 1 FROM korrektur r WHERE r.nimmt_zurueck = k.id)""", (bid,)).fetchone()[0]
        if k is None:
            raise Konflikt(nicht + "Im Verlauf steht nicht, wodurch sie zurückgenommen ist.", grund="nicht_gebucht")
        try:
            buchen.ruecknehmen(c, k, grund)
        except Konflikt as f:
            raise Konflikt(nicht + f.text, grund=f.grund, **f.daten) from None


def _ebene2(c, dok, e, position=None):
    """Gleicher Beleg, andere Datei: Fassung, wenn alle Werte gleich; sonst Verdacht. None = kein solcher Beleg."""
    tag = f"{dok}" if position is None else f"{dok}:{position}"
    belegnr = (e.get("schluessel") or {}).get("belegnummer")
    for s in eigene_schluessel(c, e) + schluessel.schluessel(e, c) + ([f"teil:{belegnr}"] if belegnr else []):
        r = c.execute("SELECT dokument_id FROM beleg_schluessel WHERE schluessel = ? AND dokument_id <> ?", (s, dok)).fetchone()
        if r is None:
            continue
        ander = r[0]
        _, alt = jungster_extrakt(c, ander)
        gleich = alt is not None and schluessel.inhalt(alt) == schluessel.inhalt(e)
        if not gleich and alt and s.startswith("teil:") and s[5:] in (alt.get("schluessel") or {}).get("teilbelege", []):
            teil = next(t for t in alt["vorgaenge"][0]["teilausfuehrungen"] if t["beleg"] == s[5:])
            v = e["vorgaenge"][0]
            gleich = _d(teil["stueck"]) == _d(v.get("stueck")) and _d(teil["kurswert"]) == _d(v.get("kurswert"))
        if gleich and position is None and not c.execute("SELECT 1 FROM beleg_bezug WHERE dokument_id = ?", (dok,)).fetchone():
            ander = wurzel(c, ander)                 # Fassungen zeigen immer auf das erste Dokument
            tot, alle = unwirksam(c, ander)
            if tot and len(tot) == alle:             # nur dazugelegt bliebe der Beleg still ohne Wirkung
                pid = pruefliste.anlegen(c, "doppelt_verdacht", f"doppelt_verdacht:fassung:dok:{tag}",
                                         "Dieser Beleg ist schon da, aber seine Buchung ist zurückgenommen und zählt nicht mit. Soll er jetzt gebucht werden?",
                                         unterart="fassung", dokument_id=dok, daten={"dokument_id": ander, "schluessel": s, "ausser_kraft": tot})
                return ergebnis("pruefliste", pruefpunkte=[pid], schluessel_belegt=True)
            zustand = c.execute("SELECT zustand FROM dokument WHERE id = ?", (ander,)).fetchone()[0]
            c.execute("UPDATE dokument SET fassung_von = ?, zustand = ? WHERE id = ?", (ander, zustand, dok))
            bids = [r[0] for r in c.execute("SELECT DISTINCT buchung_id FROM beleg_bezug WHERE dokument_id = ? ORDER BY buchung_id",
                                            (ander,))]
            return ergebnis("weitere_fassung", fassung_von=ander, buchungen=bids, ausser_kraft=tot)
        pid = pruefliste.anlegen(c, "doppelt_verdacht", f"doppelt_verdacht:fassung:dok:{tag}",
                                 "Gleiche Belegnummer, aber andere Werte: weitere Fassung oder ein anderer Beleg?",
                                 unterart="fassung", dokument_id=dok,
                                 daten={"dokument_id": ander, "schluessel": s, **({"position": position} if position else {})})
        return ergebnis("pruefliste", pruefpunkte=[pid], schluessel_belegt=True)
    return None


def _setze_zustand(c, dok, ergebnis_):
    zustand = ergebnis_.get("zustand") or {"neu_gebucht": "gebucht", "verknuepft": "gebucht", "bestaetigt": "gebucht", "pruefliste": "pruefung",
               "ohne_buchungsinhalt": "ignoriert"}.get(ergebnis_["ergebnis"])
    if zustand:
        c.execute("UPDATE dokument SET zustand = ?, grund = ? WHERE id = ? AND fassung_von IS NULL AND zustand <> 'fehler'",
                  (zustand, ergebnis_.get("grund"), dok))


def _depot(c, kennung, dok):
    """Depot-ID; IGNORIERT; oder Problem (Frage nach dem Depot)."""
    if not depots.nummer(kennung):
        raise Problem("unbekanntes_layout", "layout", "Depotnummer nicht gelesen.", daten={"gruende": ["fehlt: depot_nummer"]})
    d = depots.depot_zu(c, kennung)
    if d is None:
        raise Problem("unbekanntes_layout", "neues_depot", "", pid=depots.frage_depot(c, kennung, dok))
    return d


MEHRERE_TEXT = "Diese Datei enthält mehrere Belege. Bitte einzeln speichern und hochladen."
UNVERWERTBAR = (ValueError, TypeError, KeyError, ArithmeticError, IndexError, AttributeError)


def verarbeiten(c, dok, *, trotz_urteil=False, trotz_fassung=False, ohne_kandidaten=False) -> dict:
    """Entscheidung für ein gespeichertes Dokument nach seinem jüngsten Extrakt; schreibt Zustand, Schlüssel, Buchungen,
    Prüfpunkte. Läuft in der Transaktion des Aufrufers und darf wiederholt werden."""
    from lotwise.einlesen import konto
    d = dict(c.execute("SELECT * FROM dokument WHERE id = ?", (dok,)).fetchone())
    extrakt_id, e = jungster_extrakt(c, dok)
    try:
        aus = _entscheiden(c, d, extrakt_id, e, konto, trotz_urteil, trotz_fassung, ohne_kandidaten)
    except Ignoriert as i:
        aus = ergebnis("ohne_buchungsinhalt", belegart=d["belegart"], grund=str(i))
    except Problem as p:
        aus = ergebnis("pruefliste", pruefpunkte=[_pp(c, p, dok, dok)])
    _setze_zustand(c, dok, aus)
    ueberverkauf_aufraeumen(c, dok, aus["pruefpunkte"])
    return aus


def _schluessel_eintragen(c, dok, e):
    for s in schluessel.schluessel(e, c):
        c.execute("INSERT OR IGNORE INTO beleg_schluessel(schluessel, dokument_id) VALUES (?, ?)", (s, dok))


def _urteil(e, trotz_urteil):
    """Urteil pruefen bucht nie, bei keinem Belegtyp."""
    if e.get("urteil") != "sicher" and not trotz_urteil:
        gruende = e.get("gruende") or []
        nur_proben = gruende and all(g.startswith("Rechenprobe") for g in gruende)
        raise Problem("rechenprobe" if nur_proben else "unbekanntes_layout", None if nur_proben else "layout",
                      "Die Summe im PDF passt nicht." if nur_proben else "Beleg nicht sicher gelesen: " + "; ".join(gruende[:3]),
                      daten={"gruende": gruende, "proben": e.get("proben")})


def _entscheiden(c, d, extrakt_id, e, konto, trotz_urteil=False, trotz_fassung=False, ohne_kandidaten=False):
    dok, belegart = d["id"], d["belegart"]
    # „so buchen“/„Beleg stimmt“ gilt auch für spätere Durchläufe desselben Belegs (z. B. nach „weiterer“)
    trotz_urteil = trotz_urteil or bool(c.execute("""SELECT 1 FROM pruefpunkt WHERE dokument_id = ? AND loesung IN ('so_buchen', 'beleg_stimmt')""",
                                                   (dok,)).fetchone())
    if d["zustand"] == "fehler":
        raise Problem("unbekanntes_layout", "fehler", "Datei konnte nicht gelesen werden.", daten={"grund": d["grund"]})
    if belegart in OHNE_BUCHUNGSINHALT or belegart in NUR_VORSCHLAG:
        return ergebnis("ohne_buchungsinhalt", belegart=belegart, grund="ohne Buchungsinhalt")
    if belegart == "mehrere":           # nie gebucht, nichts zugeordnet: das Aufteilen einer Sammeldatei wäre zu fehleranfällig
        raise Problem("unbekanntes_layout", "mehrere_belege", MEHRERE_TEXT)
    if belegart is None and e is not None and e.get("schreiben"):
        return _schreiben(c, d, e)
    if belegart is None or e is None:
        raise Problem("unbekanntes_layout", "unbekannt", "Belegtyp nicht erkannt.")
    if belegart in BUCHBAR and c.execute("SELECT 1 FROM beleg_bezug WHERE dokument_id = ? AND rolle IN ('haupt','teil')", (dok,)).fetchone():
        return ergebnis("neu_gebucht", buchungen=[r[0] for r in c.execute(
            "SELECT buchung_id FROM beleg_bezug WHERE dokument_id = ? ORDER BY id", (dok,))])
    if belegart in BUCHBAR and (nur_bestaetigt := [r[0] for r in c.execute("""SELECT z.buchung_id FROM beleg_bezug z JOIN buchung b
            ON b.id = z.buchung_id AND b.aktiv = 1 WHERE z.dokument_id = ? AND z.rolle = 'bestaetigung' AND z.position IS NULL""", (dok,))]):
        return ergebnis("bestaetigt", buchungen=nur_bestaetigt)       # Antwort „gleich“: der Beleg bestätigt nur, auch neu gelesen
    if e.get("urteil") == "unlesbar":
        raise Problem("unbekanntes_layout", "unlesbar", "Textebene oder Anker nicht lesbar.", daten={"gruende": e.get("gruende")})
    fassung = None if trotz_fassung else _ebene2(c, dok, e)
    if belegart == "kontoauszug":       # Kontobewegungen: jede Zeile, vor und unabhängig von den Wertpapierzeilen, nie im Weg
        from lotwise.einlesen import bewegungen
        bewegungen.versuchen(c, dok, trotz_urteil=trotz_urteil)
    if fassung:
        return fassung
    if not trotz_fassung:
        _schluessel_eintragen(c, dok, e)
    _urteil(e, trotz_urteil)
    if belegart == "kontoauszug":
        return konto.verbuchen(c, dok, extrakt_id, e)
    if belegart in schluessel.BESTAND:
        return konto.bestand(c, dok, e)
    if belegart in ANKUENDIGUNG:
        return _ankuendigung(c, dok, e)
    if belegart not in BUCHBAR:
        raise Problem("unbekanntes_layout", "unbekannt", "Belegtyp ohne Leser für Buchungen.")
    return _ein_beleg(c, dok, extrakt_id, e, None, ohne_kandidaten)


def _ein_beleg(c, dok, extrakt_id, e, position, ohne_kandidaten=False):
    """Abrechnung oder Ertrag."""
    depot = _depot(c, e.get("depot_nummer"), dok)
    if depot == depots.IGNORIERT:
        raise Ignoriert("Depot ignoriert")
    v0 = (e.get("vorgaenge") or [{}])[0]
    if v0.get("zusammenfassung") and not ohne_kandidaten and any(c.execute("SELECT 1 FROM beleg_bezug WHERE dokument_id = ? AND rolle = 'teil'", (ander,)).fetchone()
                                         for ander, _ in _einzel_zu(c, dok, e).values()):
        # ein Teil steckt schon in einer gesammelten Handeingabe: keine Automatik, der Nutzer entscheidet
        raise Problem("doppelt_verdacht", "zusammenfassung", "Ein Teil dieser Zusammenfassung steckt schon in einer Buchung von Hand: "
                      "dieselbe Buchung (gleich), ein Teil davon oder ein weiterer Vorgang?",
                      daten={"kandidaten": _kandidaten_der_teile(c, dok, e)})
    if v0.get("zusammenfassung") and _teile_schon_einzeln(c, dok, e):
        return _zusammenfassung_teilweise(c, dok, extrakt_id, e, depot)
    aus = ergebnis("neu_gebucht")
    for v in e.get("vorgaenge") or []:
        try:
            b = _buchung_mit_papier(c, e, v, depot)
        except UNVERWERTBAR:
            raise Problem("unbekanntes_layout", "regel", "Belegwerte nicht verwertbar (Datum, Betrag oder Währung).") from None
        storno = lambda: _storno(c, e, v, b, dok, extrakt_id, position)        # noqa: B023, E731
        r = von_hand.noch_zurueckgenommen(c, dok, position, storno) or storno() if v.get("storno") else \
            beleg_buchen(c, b, dok, extrakt_id, position, ohne_kandidaten=ohne_kandidaten)
        aus = _zusammen(aus, r)
    if v0.get("zusammenfassung") and position is None and \
            c.execute("SELECT 1 FROM beleg_bezug WHERE dokument_id = ? AND rolle IN ('haupt','teil')", (dok,)).fetchone():
        _einzel_aufnehmen(c, dok, e)
    return aus


def _einzel_zu(c, dok, e):
    """Einzelabrechnungen anderer Dokumente zu den Teilbelegnummern dieser Zusammenfassung: {belegnr: (dokument, gebucht)}."""
    aus = {}
    for t in (e.get("schluessel") or {}).get("teilbelege", []):
        r = c.execute("SELECT dokument_id FROM beleg_schluessel WHERE schluessel = ? AND dokument_id <> ?", (f"abr:{t}", dok)).fetchone()
        if r:
            aus[t] = (r[0], bool(c.execute("SELECT 1 FROM beleg_bezug WHERE dokument_id = ? AND rolle = 'haupt'", (r[0],)).fetchone()))
    return aus


def loesen_pruefen(c, buchung_id, dokument_id):
    """Vor dem Lösen: hängt die Buchung als Teil an einer schon gebuchten Zusammenfassung, ergäbe
    das Lösen des Einzelbelegs zu viele Stück. Keine Automatik: ablehnen und nennen, was zuerst zurückzunehmen ist.
    Was die App selbst bestätigt hat (Kontozeile, Bestandsbericht), geht mit dem Beleg: es hing an seinen Werten und sucht danach neu.
    Von Hand gelöst wäre es nach demselben Schreibvorgang wieder da."""
    if not c.execute("SELECT 1 FROM beleg_bezug WHERE buchung_id = ? AND dokument_id = ? AND rolle IN ('haupt', 'teil')",
                     (buchung_id, dokument_id)).fetchone():
        return                                   # nur eine Bestätigung lösen geht immer
    buchen._bestaetigungen_loesen(c, [r for r in buchen._von_selbst_bestaetigt(c, buchung_id) if r[1] != dokument_id])
    for (z,) in c.execute("""SELECT DISTINCT dokument_id FROM beleg_bezug WHERE buchung_id = ? AND rolle = 'bestaetigung'
                             AND dokument_id <> ?""", (buchung_id, dokument_id)).fetchall():
        _, ez = jungster_extrakt(c, z)
        if not ((ez or {}).get("vorgaenge") or [{}])[0].get("zusammenfassung"):
            raise Konflikt(f"Ein anderer Beleg (Dokument {z}) bestätigt diese Buchung mit den Werten dieses Belegs. Zuerst "
                           f"dessen Bestätigung lösen, dann diesen Beleg.", grund="bestaetigt_durch", dokument_id=z, buchungen=[])
        andere = [r[0] for r in c.execute("""SELECT z.buchung_id FROM beleg_bezug z JOIN buchung b ON b.id = z.buchung_id
                                             WHERE z.dokument_id = ? AND z.buchung_id <> ? AND b.aktiv = 1""", (z, buchung_id))]
        raise Konflikt(f"Der Beleg ist Teil einer schon gebuchten Zusammenfassung (Dokument {z}). Zuerst deren Buchung "
                       + (f"{', '.join(map(str, andere))} zurücknehmen und " if andere else "")
                       + f"ihre Bestätigung dieser Buchung lösen (Dokument {z}), dann diesen Beleg.",
                       grund="teil_einer_zusammenfassung", dokument_id=z, buchungen=andere)


def wurzel(c, dok):
    """Erstes Dokument einer Fassungskette."""
    seen = set()
    while dok not in seen:
        seen.add(dok)
        r = c.execute("SELECT fassung_von FROM dokument WHERE id = ?", (dok,)).fetchone()
        if r is None or r[0] is None:
            return dok
        dok = r[0]
    return dok


def _kandidaten_der_teile(c, dok, e):
    ids = {r[0] for ander, _ in _einzel_zu(c, dok, e).values()
           for r in c.execute("SELECT buchung_id FROM beleg_bezug WHERE dokument_id = ? AND rolle IN ('haupt', 'teil')", (ander,))}
    return [{"buchung_id": b} for b in sorted(ids)]


def _teile_schon_einzeln(c, dok, e):
    return any(gebucht for _, gebucht in _einzel_zu(c, dok, e).values())


def _einzel_aufnehmen(c, dok, e):
    """Zusammenfassung gebucht: noch nicht gebuchte Einzelabrechnungen ihrer Teile mit gleichen Werten werden ihre Fassung
    (ihre offenen Fragen erledigen sich); abweichende bleiben in der Prüfliste."""
    v = e["vorgaenge"][0]
    for nr, (ander, gebucht) in _einzel_zu(c, dok, e).items():
        if gebucht or c.execute("SELECT 1 FROM beleg_bezug WHERE dokument_id = ?", (ander,)).fetchone() or \
                c.execute("SELECT fassung_von FROM dokument WHERE id = ?", (ander,)).fetchone()[0] is not None:
            continue          # mit Buchungsbezug oder selbst schon Fassung: wird nie Fassung
        _, x = jungster_extrakt(c, ander)
        t = next(t for t in v["teilausfuehrungen"] if t["beleg"] == nr)
        xv = ((x or {}).get("vorgaenge") or [{}])[0]
        if _d(xv.get("stueck")) != _d(t["stueck"]) or _d(xv.get("kurswert")) != _d(t["kurswert"]):
            continue
        c.execute("DELETE FROM beleg_schluessel WHERE dokument_id = ?", (ander,))
        for (p,) in c.execute("SELECT id FROM pruefpunkt WHERE dokument_id = ? AND status = 'offen' AND schluessel LIKE ?",
                              (ander, f"%dok:{ander}%")).fetchall():
            pruefliste.erledigen(c, p)
        c.execute("UPDATE dokument SET fassung_von = ?, zustand = 'gebucht' WHERE id = ?", (dok, ander))
        c.execute("UPDATE dokument SET fassung_von = ?, zustand = 'gebucht' WHERE fassung_von = ?", (dok, ander))   # deren auch


def _linien(v):
    """Geldzeilen eines Abrechnungsvorgangs je (Rolle, Text, Währung), summiert."""
    aus = {}
    for b in v.get("betraege") or []:
        k = (b["rolle"], b.get("text"), b.get("waehrung"))
        aus[k] = aus.get(k, D(0)) + D(b["betrag"])
    return aus


def _rest_vorgang(c, v, einzelne):
    """Zusammenfassung minus gebuchte Einzelabrechnungen. Geht der Rest nicht in jedem Feld auf (Stück, Kurswert, jede
    Gebühr, jede Steuer, Endbetrag, je Währung, Vorzeichen), gibt es keinen Rest, sondern eine Frage."""
    def frage(was):
        raise Problem("doppelt_verdacht", "zusammenfassung",
                      f"Zusammenfassung und Einzelabrechnungen passen nicht zusammen ({was}): welcher Teil fehlt oder ist doppelt?")
    teile = {t["beleg"]: t for t in v["teilausfuehrungen"]}
    gebucht = set()
    linien, stueck, end = _linien(v), D(v["stueck"]), D(v["endbetrag"])
    end_eur = _d(v.get("endbetrag_eur"))
    for nr, x in einzelne:
        teiles = teile[nr]
        xv = x["vorgaenge"][0]
        if (xv["art"], xv.get("isin"), xv.get("endbetrag_waehrung")) != (v["art"], v.get("isin"), v.get("endbetrag_waehrung")):
            frage("Art, Papier oder Währung")
        if _d(xv.get("stueck")) != _d(teiles["stueck"]) or _d(xv.get("kurswert")) != _d(teiles["kurswert"]):
            frage("Stück oder Kurswert eines Teils")
        for k, w in _linien(xv).items():
            if k not in linien or (linien[k] - w) * (linien[k] or 1) < 0:
                frage(f"Zeile {k[1]}")
            linien[k] -= w
        stueck -= D(xv["stueck"])
        end -= D(xv["endbetrag"])
        if end_eur is not None:
            if xv.get("endbetrag_eur") is None:
                frage("Endbetrag in Euro")
            end_eur -= D(xv["endbetrag_eur"])
        gebucht.add(nr)
    offen_ = [t for nr, t in teile.items() if nr not in gebucht]
    if stueck != sum((D(t["stueck"]) for t in offen_), D(0)) or end < 0 or (end_eur is not None and end_eur < 0):
        frage("Stück oder Endbetrag")
    kw = sum((D(t["kurswert"]) for t in offen_), D(0))
    if not offen_:
        return None
    if linien.get(("kurswert", "Kurswert", v.get("kurswert_waehrung"))) is not None and \
            linien[("kurswert", "Kurswert", v.get("kurswert_waehrung"))] != kw:
        frage("Kurswert")
    betraege = [{"rolle": r, "text": t, "betrag": format(w, "f"), "waehrung": wae} for (r, t, wae), w in linien.items() if w]
    if sum((D(b["betrag"]) for b in betraege), D(0)) != end:
        frage("Summe der Zeilen")
    rest = {**v, "stueck": format(stueck, "f"), "kurswert": format(kw, "f"), "betraege": betraege, "endbetrag": format(end, "f"),
            "endbetrag_eur": None if end_eur is None else format(end_eur, "f"), "teilausfuehrungen": offen_,
            "kurs": format((kw / stueck).quantize(D("0.000001")), "f")}
    if v.get("waehrung_fw"):
        rest.update(betrag_fw_brutto=format(kw, "f"), betrag_fw_netto=format(end, "f"))
    return rest


def _zusammenfassung_teilweise(c, dok, extrakt_id, e, depot):
    """Zusammenfassung nach gebuchten Einzelabrechnungen: Die gebuchten Teile bestätigt sie (Position =
    Nummer der Teilausführung), den Rest bucht sie als EINE Buchung, aber nur, wenn er in jedem Feld aufgeht."""
    v = e["vorgaenge"][0]
    einzelne, bids = [], []
    for nr, (ander, gebucht) in _einzel_zu(c, dok, e).items():
        if gebucht:
            einzelne.append((nr, jungster_extrakt(c, ander)[1]))
            bids.append((nr, c.execute("SELECT buchung_id FROM beleg_bezug WHERE dokument_id = ? AND rolle = 'haupt'", (ander,)).fetchone()[0]))
    rest = _rest_vorgang(c, v, einzelne)
    aus = ergebnis("bestaetigt")
    nummern = [t["beleg"] for t in v["teilausfuehrungen"]]
    for nr, bid in bids:       # die gebuchten Teile bestätigt sie in jedem Fall, auch wenn der Rest noch eine Frage ist
        c.execute("""INSERT OR IGNORE INTO beleg_bezug(buchung_id, dokument_id, extrakt_id, position, rolle)
                     VALUES (?,?,?,?, 'bestaetigung')""", (bid, dok, extrakt_id, nummern.index(nr) + 1))
        aus = _zusammen(aus, ergebnis("bestaetigt", buchungen=[bid]))
    if rest is not None:
        r = beleg_buchen(c, buchung_aus(c, {**e, "vorgaenge": [rest]}, rest, depot), dok, extrakt_id)
        if r["ergebnis"] == "pruefliste":
            return r
        aus = _zusammen(aus, r)
    return aus


def _zusammen(a, b):
    """Ergebnis mehrerer Vorgänge: Prüfliste vor verknüpft vor neu gebucht."""
    rang = ["pruefliste", "verknuepft", "neu_gebucht", "bestaetigt", "ohne_buchungsinhalt"]
    art = min(a["ergebnis"], b["ergebnis"], key=rang.index)
    aus = {**a, **b, "ergebnis": art, "buchungen": a["buchungen"] + b["buchungen"], "pruefpunkte": a["pruefpunkte"] + b["pruefpunkte"]}
    for k in ("aenderungen", "abgeloeste_korrekturen"):
        if k in a or k in b:
            aus[k] = a.get(k, []) + b.get(k, [])
    return aus


# Schriftstückarten der Bank laut Dateiname (Downloadname); allein reichen sie nie, der Text entscheidet im Zweifel für die Frage
SCHRIFTSTUECK = re.compile(r"^(Serienbrief|Spar-Entnahmeplan_Vertragsunterlagen|Individualkorrespondenz|Datenaktualisierung|"
                           r"Kontoeroeffnungsunterlagen|Sparplan_Transaktionsprotokoll|Vertragsunterlagen|Kundeninformation)", re.I)
ABGELEGT = "abgelegt (ohne Buchungsinhalt)"


def _schreiben(c, d, e):
    """Schreiben ohne erkannten Belegtyp: kündigt es eine Kapitalmaßnahme an, sichtbar wie eine Ankündigung; nennt der
    Dateiname eine Schriftstückart UND zeigt der Text keinen Vorgang, ohne Buchungsinhalt abgelegt; sonst die Frage
    (gesammelt ablegbar)."""
    s = e["schreiben"]
    dok = d["id"]
    if s.get("massnahme"):
        isin = (s.get("isin") or [None])[0]
        pp = pruefliste.anlegen(c, "kapitalmassnahme", f"kapitalmassnahme:ankuendigung:dok:{dok}",
                                "Schreiben kündigt vermutlich eine Kapitalmaßnahme an: bitte ansehen und buchen, sobald sie stattfindet.",
                                unterart="ankuendigung", dokument_id=dok, papier_id=buchen.papier_id(c, isin) if isin else None,
                                daten={"isin": isin, "art": None, "schreiben": True})
        return ergebnis("pruefliste", pruefpunkte=[pp])
    if not s.get("vorgang") and SCHRIFTSTUECK.match(d["dateiname"] or ""):
        c.execute("UPDATE dokument SET belegart = 'schreiben' WHERE id = ?", (dok,))
        return ergebnis("ohne_buchungsinhalt", belegart="schreiben", grund="ohne Buchungsinhalt")
    raise Problem("unbekanntes_layout", "unbekannt", "Belegtyp nicht erkannt." + (" Der Text nennt einen Vorgang." if s.get("vorgang") else ""),
                  daten={"schreiben": True, "vorgang": bool(s.get("vorgang"))})


def _ankuendigung(c, dok, e):
    v = (e.get("vorgaenge") or [{}])[0]
    if v.get("art") not in MASSNAHME_ANGEKUENDIGT:
        return ergebnis("ohne_buchungsinhalt", belegart=e["belegart"], grund="Ankündigung ohne Buchung")
    depot = _depot(c, e.get("depot_nummer"), dok)
    if depot == depots.IGNORIERT:
        return ergebnis("ohne_buchungsinhalt", belegart=e["belegart"], grund="Depot ignoriert")
    pid = buchen.papier_id(c, v.get("isin") or "")
    pp = pruefliste.anlegen(c, "kapitalmassnahme", f"kapitalmassnahme:ankuendigung:dok:{dok}",
                            "Kapitalmaßnahme angekündigt: buchen, sobald sie stattfindet.", unterart="ankuendigung",
                            dokument_id=dok, papier_id=pid,
                            daten={"tag": v.get("ex_tag"), "art": v.get("art"), "isin": v.get("isin"), "depot": depot,
                                   "verhaeltnis": v.get("verhaeltnis")})
    return ergebnis("pruefliste", pruefpunkte=[pp])

