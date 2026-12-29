"""Kontobewegungen: jede Zeile jedes Kontoauszugs einmal, aus dem jüngsten Extrakt.

`erfassen(c, dok)` schreibt Bankkonto (neu immer mit Umfang `alle`, auch ohne Depot), Auszug (für die Saldenkette),
Bewegungen und Fundstellen; wiederholbar, in der Transaktion des Aufrufers. Bewegungen sind Nachweise, keine Buchungen: sie
buchen nie, und die Verbindung zu einer Buchung steht nur in beleg_bezug (Sicht kontobewegung_buchung). Der Schlüssel ist
Konto (als Hash), Währung, Buchungstag, Valuta, Betrag und der Saldo NACH der Zeile (Alter Saldo plus alle Zeilen bis dorthin):
dieselbe Zeile in zwei überlappenden Auszügen hat denselben Saldo danach, zwei verschiedene Zahlungen gleichen Betrags nicht. Nur
wenn auch der Saldo gleich ist (+50, −50, +50 an einem Tag), zählt ein Zähler die gleichen Zeilen dieses Tages (`_vorher`). Ein
Auszug, dessen Salden nicht aufgehen oder fehlen, liefert keine Bewegungen: er gilt als nicht sicher gelesen und steht als Lücke
in der Kette. Der Schlüssel kennt keinen Text: ein vollständiger gelesener Text lässt Bewegung und Angaben des Nutzers (Art von
Hand, Notiz) stehen. Abgeleitete Spalten kommen aus der Fundstelle mit dem kleinsten Dokument.

Nach außen (KI-Zugang, Meldungen) nur über `oeffentlich`: bei privaten Zeilen nie Text, Gegenpartei, Gegenkonto, Notiz. Logs
nennen nur Anzahlen."""
import datetime as dt
import json
import logging
import re
import unicodedata
from collections import Counter
from decimal import Decimal as D, InvalidOperation

from lotwise.einlesen import depots, einordnung, schluessel
from lotwise.einlesen.buchen_aus_extrakt import Problem, jungster_extrakt
from lotwise.kern.buchen import tag_oder_leer
from lotwise.waehrung import gueltig
from lotwise.zahlen import GRENZE

log = logging.getLogger("lotwise.einlesen")
ARTEN = ("einzahlung", "auszahlung", "umbuchung", "umbuchung_depot", "wertpapier", "ertrag", "steuer", "gebuehr", "zins", "sonstiges")
# Der Vorgang geht nur bei diesen Bankkategorien nach außen: der Leser erkennt sie am festen Wortlaut der Bank. Bei den beiden mit
# Muster reicht die Kategorie allein nicht (sie trifft auch private Texte), der Text muss so beginnen bzw. ein Depot nennen
VORGANG_SICHER = {**dict.fromkeys(("kauf", "verkauf", "kapitaltransaktion", "faellig", "ertrag", "ertrag_storno", "vorabpauschale",
                                   "steuererstattung_wertpapier", "steuererstattung_sonst", "steuerbelastung", "quellensteuer_erstattung",
                                   "depotwechselpraemie", "entgelt_erstattung_depot", "abschluss", "kontoentgelt", "kulanz")),
                  "storno_sonst": re.compile(r"^STORNO WERTPAPIER-", re.I),
                  "depotentgelt": re.compile(r"^(Wertpapier-Depot|Korrekturabrechnung)\b|\d{3}[ /]?\d{7} ?\d\d", re.I)}
# Bei allen anderen (auch ohne erkannte Art) kann der Vorgang der Anfang des Verwendungszwecks sein: nur eine allgemeine Bezeichnung
VORGANG_ALLGEMEIN = {"zahlungsverkehr": "Zahlung", "uebertrag": "Übertrag", "devisen": "Devisen", "auszahlung": "Auszahlung",
                     "scheck": "Scheck", "sorten": "Sorten", "storno_sonst": "Storno"}
# Zeilen, deren Text ein eigenes Bankkonto als Gegenkonto nennen kann (nie Wertpapier- und Entgeltzeilen: dort steht das Depot)
MIT_GEGENKONTO = ("zahlungsverkehr", "uebertrag", "devisen", "auszahlung", "scheck", "sorten")
NUTZERANGABEN = "(art_quelle IN ('hand','bestaetigt') OR bestaetigt_als IS NOT NULL OR notiz IS NOT NULL)"
ERSETZEN = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def kennung(konto) -> str:
    """Kennung eines Bankkontos (Id) nach außen: die interne Id, aus der Nummer nicht zu errechnen."""
    return f"konto:{konto}"


MIT_NUMMER = "SELECT b.*, k.nummer FROM kontobewegung b JOIN bankkonto k ON k.id = b.konto"   # Zeilen für oeffentlich


def suchform(text) -> str:
    """Klein geschrieben, Umlaute ersetzt (auch aus zwei Zeichen, so liefert sie macOS), Leerraum einfach: für `suchtext` und die Suchwörter."""
    return " ".join(unicodedata.normalize("NFC", text or "").lower().translate(ERSETZEN).split())


def _kw(x):
    try:
        b = D(str(x))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not b.is_finite() or abs(b) >= GRENZE // 100 or b != b.quantize(D("0.01")):
        return None
    return int(b * 100)


def _zeilen(e) -> list[tuple] | None:
    """[(Zeile, Betrag, Saldo danach)] in der Reihenfolge des Auszugs; None, wenn die Salden fehlen oder nicht aufgehen oder
    eine Zeile ohne Betrag oder Tag ist (dann ist der Saldo je Zeile nicht bekannt)."""
    a = e.get("auszug") or {}
    saldo, neu = _kw(a.get("saldo_alt")), _kw(a.get("saldo_neu"))
    if saldo is None or neu is None:
        return None
    aus = []
    for u in sorted(e.get("konto_umsaetze") or [], key=lambda x: x["position"]):
        betrag = _kw(u.get("betrag"))
        if betrag is None or not u.get("buchungstag"):
            return None
        saldo += betrag
        aus.append((u, betrag, saldo))
    return aus if saldo == neu else None


def _tageszeilen(c, konto, tag) -> dict:
    """{Dokument: (beginnt vor diesem Tag, [(Valuta, Betrag, Saldo danach)], [Zähler])} aller erfassten Auszüge mit Zeilen an diesem Tag."""
    aus = {}
    for dok, von, valuta, betrag, saldo, schl in c.execute(
            """SELECT a.dokument_id, a.von, b.valuta, b.betrag_kw, f.saldo_kw, b.schluessel FROM kontoauszug a
               JOIN kontobewegung_fundstelle f ON f.dokument_id = a.dokument_id JOIN kontobewegung b ON b.id = f.bewegung_id
               WHERE a.konto = ? AND a.von <= ? AND a.bis >= ? AND a.erfasst = 1 AND b.buchungstag = ?
               ORDER BY a.dokument_id, f.position""", (konto, tag, tag, tag)):
        _, zeilen, zaehler = aus.setdefault(dok, (von < tag, [], []))
        zeilen.append((valuta, betrag, saldo))
        zaehler.append(int(schl.rsplit("#", 1)[1]))
    return aus


def _stelle(folge, zeilen):
    """Kleinste Stelle der Tagesfolge, an der `zeilen` beginnen kann: gleicher Saldo davor, gleiche Zeilen, soweit beide reichen."""
    for i in range(len(folge)):
        if all(x == y for x, y in zip(folge[i:], zeilen)):
            return i
    return len(folge) if folge[-1][2] == zeilen[0][2] - zeilen[0][1] else None


def _vorher(tag, dok) -> Counter:
    """Zeilen (Valuta, Betrag, Saldo) dieses Tages, die vor dem Beginn des Auszugs `dok` liegen: ein Auszug, der an diesem Tag
    beginnt, kann mitten im Tag einsetzen. Die Tagesfolge entsteht aus einem Auszug, der den Tag von Anfang an kennt, sonst aus
    der Anordnung mit den wenigsten Zeilen; die übrigen legen sich mit passendem Saldo an. tag: aus _tageszeilen."""
    if tag[dok][0] or len(tag) == 1:
        return Counter()
    beste = None
    for basis in sorted((d for d in tag if tag[d][0]), key=lambda d: (-len(tag[d][1]), d))[:1] or sorted(tag):
        folge, ab, rest = list(tag[basis][1]), {basis: 0}, [d for d in sorted(tag) if d != basis]
        while passend := next(((d, i) for d in rest if (i := _stelle(folge, tag[d][1])) is not None), None):
            d, i = passend
            rest.remove(d)
            ab[d] = i
            folge = max(folge, folge[:i] + tag[d][1], key=len)
        if beste is None or (len(rest), len(folge)) < beste[0]:
            beste = (len(rest), len(folge)), folge[:ab.get(dok, 0)]
    return Counter(beste[1])


def _nachbarn(c, konto, dok, von, bis):
    """Auszüge, die an einem Tag dieses Auszugs beginnen und deren Zähler sich durch ihn ändern: neu erfassen."""
    neu = []
    for tag in [r[0] for r in c.execute("""SELECT DISTINCT von FROM kontoauszug WHERE konto = ? AND erfasst = 1 AND von BETWEEN ? AND ?
                                           AND dokument_id <> ?""", (konto, von, bis, dok))]:
        zeilen = _tageszeilen(c, konto, tag)
        for d, (_, z, zaehler) in zeilen.items():
            vorher, soll = _vorher(zeilen, d), []
            for x in z:
                soll.append(vorher[x])
                vorher[x] += 1
            if d != dok and soll != zaehler:
                neu.append(d)
    for d in neu:
        erfassen(c, d, nachbarn=False)


def _fassung_offen(c, dok):
    """Offene Frage „weitere Fassung oder anderer Beleg?“: bis zur Antwort kein Auszug (wie beim Einlesen, das vorher endet)."""
    return c.execute("SELECT 1 FROM pruefpunkt WHERE dokument_id = ? AND status = 'offen' AND art = 'doppelt_verdacht' "
                     "AND unterart = 'fassung'", (dok,)).fetchone() is not None


def _sicher(c, dok, e, trotz_urteil):
    """Sicher gelesen oder vom Nutzer bestätigt („so buchen“, „Beleg stimmt“)."""
    return e.get("urteil") == "sicher" or trotz_urteil or bool(c.execute(
        "SELECT 1 FROM pruefpunkt WHERE dokument_id = ? AND loesung IN ('so_buchen', 'beleg_stimmt')", (dok,)).fetchone())


def _in_euro(c, betrag_kw, waehrung, tag):
    if waehrung == "EUR":
        return betrag_kw
    from lotwise.einlesen.buchen_aus_extrakt import _ezb
    try:
        return int((D(betrag_kw) * _ezb(c, waehrung, tag)).quantize(D("1")))
    except Problem:
        return None                           # EZB-Kurs fehlt noch: ohne Betrag in EUR


def eurobetraege_nachfuellen(c) -> int:
    """Fehlende Eurobeträge eintragen, für die es inzwischen einen Devisenkurs gibt (nach dem Kurslauf); Zahl der Zeilen."""
    fehlend = c.execute("SELECT id, betrag_kw, waehrung, buchungstag FROM kontobewegung WHERE betrag_ct IS NULL").fetchall()
    neu = [(ct, bid) for bid, kw, w, tag in fehlend if (ct := _in_euro(c, kw, w, tag)) is not None]
    c.executemany("UPDATE kontobewegung SET betrag_ct = ? WHERE id = ?", neu)
    return len(neu)


def _bankkonto(c, nummer, waehrung):
    """(Id, Umfang) des Bankkontos dieser Nummer und Währung; neu immer mit Umfang `alle`. Eine neue Nummer kann in schon
    erfassten Zeilen als Gegenkonto stehen."""
    neu = not c.execute("SELECT 1 FROM bankkonto WHERE nummer = ?", (nummer,)).fetchone()
    c.execute("INSERT OR IGNORE INTO bankkonto(nummer, waehrung) VALUES (?, ?)", (nummer, waehrung))
    if neu:
        platz = ",".join("?" * len(MIT_GEGENKONTO))
        for bid, text, eigen in c.execute(f"""SELECT b.id, b.text, k.nummer FROM kontobewegung b JOIN bankkonto k ON k.id = b.konto
                WHERE b.bankkategorie IN ({platz}) AND instr(replace(b.text, ' ', ''), ?)""", (*MIT_GEGENKONTO, nummer)).fetchall():
            c.execute("UPDATE kontobewegung SET gegen_konto = ? WHERE id = ?", (_gegenkonto(c, text, eigen), bid))
    return tuple(c.execute("SELECT id, umfang FROM bankkonto WHERE nummer = ? AND waehrung = ?", (nummer, waehrung)).fetchone())


def _gegenkonto(c, text, eigen):
    """Volle Nummer des eigenen Bankkontos, das der Text einer privaten Zeile nennt, sonst None. Steht eine gültige IBAN da, zählt
    nur sie (deutsche: die letzten zehn Stellen sind die Kontonummer), sonst eine einzeln stehende Kontonummer. Nennt der Text
    mehrere eigene Konten, bleibt es offen. eigen: Nummer des Kontos, auf dem die Zeile steht."""
    if not text:
        return None
    konten = {n.lstrip("0"): n for (n,) in c.execute("SELECT DISTINCT nummer FROM bankkonto WHERE nummer <> ?", (eigen,))}
    ibans = [i for i in _ibans(text) if not (i.startswith("DE") and i[-10:].lstrip("0") == eigen.lstrip("0"))]
    if ibans:
        genannt = {i[-10:].lstrip("0") if i.startswith("DE") else None for i in ibans}
    else:
        genannt = {(m.group(1) + m.group(2)).lstrip("0") for m in _KONTO.finditer(text)} & set(konten)
    return konten.get(genannt.pop()) if len(genannt) == 1 else None


def waehrung_von(e):
    """Währung des Auszugs (drei Großbuchstaben) oder None."""
    w = ((e or {}).get("auszug") or {}).get("waehrung")
    return w if gueltig(w) else None


def geltend(c, dok) -> tuple:
    """(Dokument, Extrakt-ID, Extrakt), dessen Angaben für diesen Auszug gelten: er selbst oder die neue Fassung, die der Nutzer gewählt hat."""
    neu = c.execute("""SELECT d.id FROM dokument d JOIN pruefpunkt p ON p.dokument_id = d.id AND p.unterart = 'fassung' AND p.loesung = 'auszug_neu'
                       AND p.status <> 'offen' WHERE d.fassung_von = ? ORDER BY p.erledigt DESC, d.id DESC LIMIT 1""", (dok,)).fetchone()
    quelle = neu[0] if neu else dok
    return (quelle, *jungster_extrakt(c, quelle))


def versuchen(c, dok, trotz_urteil=False) -> dict:
    """`erfassen` für den Einleseweg: ein Fehler bricht ihn nie ab und ändert nichts an ihm. Dann bleibt der bisherige Stand
    des Auszugs, die Fehlerklasse steht im Log, und der Nachtragslauf nimmt den Auszug wieder auf."""
    c.execute("SAVEPOINT kontobewegungen")
    try:
        aus = erfassen(c, dok, trotz_urteil=trotz_urteil)
    except Exception as e:
        c.execute("ROLLBACK TO kontobewegungen")
        log.error("kontobewegungen erfassen klasse=%s", type(e).__name__)
        from lotwise.einlesen import nachtragen
        nachtragen.gescheitert(c, dok)
        aus = {"neu": 0, "fundstellen": 0, "entfernt": 0}
    c.execute("RELEASE kontobewegungen")
    return aus


def erfassen(c, dok, trotz_urteil=False, nachbarn=True) -> dict:
    """Bewegungen eines Kontoauszugs aus seinem jüngsten Extrakt: {"neu", "fundstellen", "entfernt"}. Nur der erste Auszug
    (keine Fassung), nur sicher gelesen oder bestätigt und nur mit Salden, die aufgehen (auch nach einer Bestätigung: sonst wäre
    der Saldo je Zeile geraten); ein ausgeblendetes Konto bekommt nur seinen Auszug (Abdeckung).
    Ein Bankkonto ist Nummer UND Währung. Ohne gelesene Währung entsteht nichts: der Auszug wird keinem Währungskonto der Nummer
    zugeschlagen (auch nicht, wenn es nur eines gibt; die Bank kann jederzeit ein weiteres führen)."""
    aus = {"neu": 0, "fundstellen": 0, "entfernt": 0}
    d = c.execute("SELECT belegart, fassung_von FROM dokument WHERE id = ?", (dok,)).fetchone()
    quelle, extrakt_id, e = geltend(c, dok) if d else (dok, None, None)
    a = (e or {}).get("auszug") or {}
    nummer, waehrung = depots.nummer(a.get("konto")), waehrung_von(e)
    if d is None or d["belegart"] != "kontoauszug" or d["fassung_von"] is not None or nummer is None or waehrung is None \
            or _fassung_offen(c, dok):
        aus["entfernt"] = entfernen(c, dok)
        return aus
    konto, umfang = _bankkonto(c, nummer, waehrung)
    a = {**a, **{k: tag_oder_leer(a.get(k)) for k in ("von", "bis", "saldo_alt_datum")}}
    zeilen = _zeilen(e)
    sicher = zeilen is not None and _sicher(c, quelle, e, trotz_urteil)
    erfasst = sicher and umfang == "alle"
    c.execute("""INSERT INTO kontoauszug(dokument_id, konto, nummer, von, bis, saldo_alt_kw, saldo_alt_datum, saldo_neu_kw, sicher, erfasst)
                 VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(dokument_id) DO UPDATE SET konto = excluded.konto, nummer = excluded.nummer,
                 von = excluded.von, bis = excluded.bis, saldo_alt_kw = excluded.saldo_alt_kw, saldo_alt_datum = excluded.saldo_alt_datum,
                 saldo_neu_kw = excluded.saldo_neu_kw, sicher = excluded.sicher, erfasst = excluded.erfasst""",
              (dok, konto, a.get("nummer"), a.get("von"), a.get("bis"), _kw(a.get("saldo_alt")), a.get("saldo_alt_datum"),
               _kw(a.get("saldo_neu")), int(sicher), int(erfasst)))
    if not erfasst:
        aus["entfernt"] = _fundstellen_weg(c, dok)
        return aus
    kennung_ = depots.konto_kennung(c, nummer)
    behalten, frei, von = set(), [], a.get("von")
    tag = _tageszeilen(c, konto, von) if von else {}
    gesehen = Counter()                       # (Tag, Valuta, Betrag, Saldo) -> so oft schon da gewesen
    if eigene := [(u.get("valuta"), betrag, saldo) for u, betrag, saldo in zeilen if u["buchungstag"] == von]:
        tag[dok] = (False, eigene, [])
        gesehen.update({(von, *k): n for k, n in _vorher(tag, dok).items()})
    schl = []
    for u, betrag, saldo in zeilen:
        k = (u["buchungstag"], u.get("valuta"), betrag, saldo)
        schl.append(f"bew:{kennung_}|{waehrung}|{k[0]}|{k[1]}|{D(betrag) / 100:.2f}|{D(saldo) / 100:.2f}#{gesehen[k]}")
        gesehen[k] += 1
    _umschluesseln(c, konto, dok, [(s, u, betrag) for s, (u, betrag, _) in zip(schl, zeilen)])
    for s, (u, betrag, saldo) in zip(schl, zeilen):
        bid = _bewegung(c, dok, u, s, aus)
        pos = u["position"]
        behalten.add(pos)
        alt = c.execute("SELECT bewegung_id FROM kontobewegung_fundstelle WHERE dokument_id = ? AND position = ?", (dok, pos)).fetchone()
        if alt is None:
            aus["fundstellen"] += 1
        elif alt[0] != bid:
            frei.append(alt[0])               # neu gelesen: die Position gehört jetzt zu einer anderen Bewegung
        c.execute("""INSERT INTO kontobewegung_fundstelle(dokument_id, position, bewegung_id, extrakt_id, saldo_kw) VALUES (?,?,?,?,?)
                     ON CONFLICT(dokument_id, position) DO UPDATE SET bewegung_id = excluded.bewegung_id,
                     extrakt_id = excluded.extrakt_id, saldo_kw = excluded.saldo_kw""", (dok, pos, bid, extrakt_id, saldo))
        if _erste_fundstelle(c, bid) == dok:
            _ableiten(c, bid, u, waehrung, saldo)
    platz = ",".join("?" * len(behalten))
    frei += [r[0] for r in c.execute(f"SELECT bewegung_id FROM kontobewegung_fundstelle WHERE dokument_id = ? AND position NOT IN ({platz})",
                                     (dok, *behalten))]
    c.execute(f"DELETE FROM kontobewegung_fundstelle WHERE dokument_id = ? AND position NOT IN ({platz})", (dok, *behalten))
    aus["entfernt"] = _verwaiste(c, frei)
    einordnung.einordnen(c, [r[0] for r in c.execute("SELECT bewegung_id FROM kontobewegung_fundstelle WHERE dokument_id = ?", (dok,))])
    if nachbarn and von and a.get("bis"):
        _nachbarn(c, konto, dok, von, a["bis"])
    return aus


def _umschluesseln(c, konto, dok, ziele):
    """Neu gelesener Auszug mit anderem Saldo oder anderer Valuta: eine Zeile mit gleichem Tag und Betrag an derselben Stelle, die
    in keinem anderen Auszug steht, bleibt dieselbe Bewegung (samt Angaben des Nutzers) und bekommt den neuen Schlüssel."""
    alt = {r[0]: r[1:] for r in c.execute(
        """SELECT f.position, b.id, b.schluessel, b.buchungstag, b.betrag_kw FROM kontobewegung_fundstelle f
           JOIN kontobewegung b ON b.id = f.bewegung_id WHERE f.dokument_id = ? AND b.konto = ?
           AND NOT EXISTS (SELECT 1 FROM kontobewegung_fundstelle g WHERE g.bewegung_id = b.id AND g.dokument_id <> f.dokument_id)""",
        (dok, konto))}
    neu = [(schl, alt[u["position"]][0]) for schl, u, betrag in ziele
           if u["position"] in alt and alt[u["position"]][2:] == (u["buchungstag"], betrag) and alt[u["position"]][1] != schl]
    for _, bid in neu:                        # erst alle frei machen: ein neuer Schlüssel kann der alte einer Nachbarzeile sein
        c.execute("UPDATE kontobewegung SET schluessel = 'frei:' || id WHERE id = ?", (bid,))
    for schl, bid in neu:
        c.execute("UPDATE OR IGNORE kontobewegung SET schluessel = ? WHERE id = ?", (schl, bid))


def _bewegung(c, dok, u, schl, aus):
    """Id der Bewegung zu diesem Schlüssel; neu angelegt, wenn es keine gibt."""
    r = c.execute("SELECT id FROM kontobewegung WHERE schluessel = ?", (schl,)).fetchone()
    if r is not None:
        return r[0]
    aus["neu"] += 1
    return c.execute("""INSERT INTO kontobewegung(schluessel, konto, buchungstag, valuta, betrag_kw, waehrung, wertpapier, art, art_quelle)
                        SELECT ?, k.konto, ?, ?, ?, b.waehrung, ?, 'sonstiges', 'bank'
                        FROM kontoauszug k JOIN bankkonto b ON b.id = k.konto WHERE k.dokument_id = ?""",
                     (schl, u["buchungstag"], u.get("valuta"), _kw(u["betrag"]), int(schluessel.relevant(u)), dok)).lastrowid


def _erste_fundstelle(c, bid):
    return c.execute("SELECT min(dokument_id) FROM kontobewegung_fundstelle WHERE bewegung_id = ?", (bid,)).fetchone()[0]


def _ableiten(c, bid, u, waehrung, saldo):
    """Abgeleitete Spalten aus dieser Zeile (jederzeit neu schreibbar); Art von Hand, Bestätigung und Notiz bleiben."""
    w = waehrung                              # die des Bankkontos (Auszug), nie die einer Zeile
    betrag = _kw(u["betrag"])
    text = (u.get("text") or "").strip() or None
    gegen = (u.get("gegenpartei") or "").strip() or None
    eigen = c.execute("SELECT k.nummer FROM kontobewegung b JOIN bankkonto k ON k.id = b.konto WHERE b.id = ?", (bid,)).fetchone()[0]
    konto = _gegenkonto(c, text, eigen) if u.get("kategorie") in MIT_GEGENKONTO else None
    c.execute("""UPDATE kontobewegung SET valuta = ?, betrag_kw = ?, waehrung = ?, betrag_ct = ?, saldo_kw = ?, vorgang = ?, text = ?,
                 gegenpartei = coalesce(?, gegenpartei), gegen_konto = ?, bankkategorie = ?, wertpapier = ?, suchtext = ? WHERE id = ?""",
              (u.get("valuta"), betrag, w, _in_euro(c, betrag, w, u["buchungstag"]), saldo, u.get("vorgang"), text, gegen, konto,
               u.get("kategorie"), int(schluessel.relevant(u)), suchform(" ".join(x for x in (u.get("vorgang"), text, gegen) if x)), bid))


def _verwaiste(c, ids) -> int:
    """Bewegungen ohne Fundstelle löschen; bei den übrigen kommen die abgeleiteten Spalten aus der ersten verbleibenden."""
    n, extrakte, geblieben = 0, {}, []
    for bid in sorted(set(ids)):
        erste = c.execute("""SELECT f.dokument_id, f.position, f.saldo_kw, b.waehrung FROM kontobewegung_fundstelle f
                             JOIN kontobewegung b ON b.id = f.bewegung_id WHERE f.bewegung_id = ? ORDER BY f.dokument_id LIMIT 1""",
                          (bid,)).fetchone()
        if erste is None:
            n += c.execute("DELETE FROM kontobewegung WHERE id = ?", (bid,)).rowcount
            continue
        dok, pos, saldo, waehrung = erste
        if dok not in extrakte:
            extrakte[dok] = {u["position"]: u for u in (jungster_extrakt(c, dok)[1] or {}).get("konto_umsaetze") or []}
        if pos in extrakte[dok]:
            _ableiten(c, bid, extrakte[dok][pos], waehrung, saldo)
            geblieben.append(bid)
    einordnung.einordnen(c, geblieben)
    return n


def _fundstellen_weg(c, dok) -> int:
    ids = [r[0] for r in c.execute("SELECT bewegung_id FROM kontobewegung_fundstelle WHERE dokument_id = ?", (dok,))]
    c.execute("DELETE FROM kontobewegung_fundstelle WHERE dokument_id = ?", (dok,))
    return _verwaiste(c, ids)


def entfernen(c, dokument_id) -> int:
    """Auszug wird gelöscht oder liefert nichts mehr: Fundstellen weg, Bewegungen ohne Fundstelle weg, Auszug weg. Gibt die
    Zahl der gelöschten Bewegungen."""
    n = _fundstellen_weg(c, dokument_id)
    c.execute("DELETE FROM kontoauszug WHERE dokument_id = ?", (dokument_id,))
    return n


def nicht_erfasst(con) -> list[dict]:
    """Kontoauszüge (ohne Fassungen), deren Zeilen fehlen und die in keiner Kette stehen: {"dokument_id", "grund", "nummer" (voll),
    "waehrung", "von", "bis"}. grund: fassungsfrage (offen, ob derselbe Beleg), fehler (Erfassen gescheitert), nicht_gelesen
    (keine Kontonummer), ohne_waehrung, unsicher (ohne Zeitraum, sonst steht er als Lücke in der Kette), steht_aus (der
    Nachtragslauf kommt noch)."""
    from lotwise.einlesen import nachtragen
    gescheitert = nachtragen.gescheiterte(con)
    aus = []
    for dok, nummer, waehrung, von, bis, frage, bekannt, sicher, erfasst, umfang, zeitraum in con.execute(
            """SELECT d.id, json_extract(x.daten, '$.auszug.konto'), json_extract(x.daten, '$.auszug.waehrung'),
                      json_extract(x.daten, '$.auszug.von'), json_extract(x.daten, '$.auszug.bis'),
                      EXISTS (SELECT 1 FROM pruefpunkt p WHERE p.dokument_id = d.id AND p.status = 'offen'
                              AND p.art = 'doppelt_verdacht' AND p.unterart = 'fassung'),
                      k.dokument_id IS NOT NULL, k.sicher, k.erfasst, b.umfang, k.von IS NOT NULL AND k.bis IS NOT NULL
               FROM dokument d LEFT JOIN kontoauszug k ON k.dokument_id = d.id LEFT JOIN bankkonto b ON b.id = k.konto
               LEFT JOIN extrakt x ON x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = d.id)
               WHERE d.belegart = 'kontoauszug' AND d.fassung_von IS NULL
               AND (k.dokument_id IS NULL OR k.erfasst = 0 OR d.id IN (SELECT value FROM json_each(?))) ORDER BY d.id""",
            (json.dumps(gescheitert),)).fetchall():
        nummer, waehrung = depots.nummer(nummer), waehrung_von({"auszug": {"waehrung": waehrung}})
        if frage:
            grund = "fassungsfrage"
        elif dok in gescheitert:
            grund = "fehler"
        elif nummer is None:
            grund = "nicht_gelesen"
        elif waehrung is None:
            grund = "ohne_waehrung"
        elif bekannt and (umfang == "aus" or (not sicher and zeitraum)):
            continue
        else:
            grund = "steht_aus" if not bekannt or sicher else "unsicher"
        aus.append({"dokument_id": dok, "grund": grund, "nummer": nummer, "waehrung": waehrung, "von": von, "bis": bis})
    return aus


def ausblenden(c, konto, *, vorschau=False) -> dict:
    """Bankkonto (Id: Nummer und Währung) ausblenden: seine Bewegungen samt Fundstellen, Notizen, Arten von Hand und
    Bestätigungen und die Regeln nur dieses Kontos werden gelöscht; Umfang `aus`. Die Auszüge (Abdeckung) bleiben. Die übrigen
    Währungskonten derselben Nummer bleiben, wie sie sind. Buchungen von Hand (kontobuchung) bleiben und zählen nach dem Einblenden
    wieder. vorschau: nur zählen."""
    zahl = lambda sql: c.execute(sql, (konto,)).fetchone()[0]                     # noqa: E731
    aus = {"zeilen": zahl("SELECT count(*) FROM kontobewegung WHERE konto = ?"),
           "eigene_angaben": zahl(f"SELECT count(*) FROM kontobewegung WHERE konto = ? AND schluessel NOT LIKE 'hand:%' AND {NUTZERANGABEN}"),
           "regeln": zahl("SELECT count(*) FROM kontoregel WHERE konto = ?")}
    if vorschau:
        return aus
    c.execute("DELETE FROM kontobewegung_fundstelle WHERE bewegung_id IN (SELECT id FROM kontobewegung WHERE konto = ?)", (konto,))
    c.execute("DELETE FROM kontobewegung WHERE konto = ?", (konto,))
    c.execute("UPDATE kontobewegung SET regel_id = NULL WHERE regel_id IN (SELECT id FROM kontoregel WHERE konto = ?)", (konto,))
    c.execute("DELETE FROM kontoregel WHERE konto = ?", (konto,))
    c.execute("UPDATE kontoauszug SET erfasst = 0 WHERE konto = ?", (konto,))
    c.execute("UPDATE bankkonto SET umfang = 'aus', ausgeblendet = ? WHERE id = ?",
              (dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%S"), konto))
    return aus


SOFORT = 50          # so viele Auszüge erfasst `einblenden` selbst; mehr übernimmt der Nachtragslauf in Abschnitten


def einblenden(c, konto) -> dict:
    """Wieder einblenden: Umfang `alle`, die Bewegungen kommen aus den Extrakten zurück (die gelöschten eigenen Angaben nicht).
    Bis SOFORT Auszüge gleich hier, sonst über den Nachtragslauf ({"nachtragen": n})."""
    c.execute("UPDATE bankkonto SET umfang = 'alle', ausgeblendet = NULL WHERE id = ?", (konto,))
    doks = [r[0] for r in c.execute("SELECT dokument_id FROM kontoauszug WHERE konto = ? AND sicher = 1 AND erfasst = 0 ORDER BY bis DESC",
                                    (konto,))]
    from lotwise.einlesen import nachtragen
    nachtragen.nachlesen_vormerken(c)         # Auszüge, die der heutige Leser noch nicht gelesen hat
    if len(doks) > SOFORT:
        nachtragen.vormerken(c)
        return {"neu": 0, "nachtragen": len(doks)}
    neu = sum(versuchen(c, d)["neu"] for d in doks)
    return {"neu": neu, "nachtragen": 0}


def vorgang_allgemein(b) -> str | None:
    """Allgemeine Bezeichnung statt des Vorgangs (nach außen und bei „Beträge verbergen“); None, wenn die Zeile sicher als
    Wertpapier- oder Bankvorgang erkannt ist und ihr Vorgang bleiben darf."""
    k = b["bankkategorie"]
    if b["schluessel"].startswith("hand:"):
        return None                           # „Einzahlung“ oder „Auszahlung“, von Lotwise geschrieben
    if k in VORGANG_SICHER and (VORGANG_SICHER[k] is None or VORGANG_SICHER[k].search(b["text"] or b["vorgang"] or "")):
        return None
    return VORGANG_ALLGEMEIN.get(k, "Umsatz")


def oeffentlich(b) -> dict:
    """Die Felder einer Kontobewegung, die ein Weg nach außen (KI-Zugang, Meldungen) bekommen darf: Bankkonto gekürzt (mit
    Währung), Tage, Vorgang (nur sicher erkannte, sonst allgemein), Art, Betrag, Saldo. Text nur bei sicher erkannten Wertpapierzeilen (ohne Nummern); nie Gegenpartei, Gegenkonto, Notiz,
    Suchtext. b: Zeile aus MIT_NUMMER (Bewegung mit der Nummer ihres Bankkontos)."""
    b = dict(b)
    allgemein = vorgang_allgemein(b)
    aus = {"id": b["id"], "konto": depots.maskiert(b["nummer"]), "buchungstag": b["buchungstag"], "valuta": b["valuta"],
           "vorgang": allgemein or ohne_nummern(b["vorgang"]), "art": b["art"], "wertpapier": bool(b["wertpapier"]),
           "waehrung": b["waehrung"], "betrag": None if b["betrag_kw"] is None else b["betrag_kw"] / 100,
           "betrag_eur": None if b["betrag_ct"] is None else b["betrag_ct"] / 100,
           "saldo": None if b["saldo_kw"] is None else b["saldo_kw"] / 100}
    if b["wertpapier"] and allgemein is None:
        aus["text"] = ohne_nummern(b["text"])
    return aus


# Länge der IBAN je Land (IBAN-Register)
IBAN_LAENGE = {"AD": 24, "AT": 20, "BA": 20, "BE": 16, "BG": 22, "CH": 21, "CY": 28, "CZ": 24, "DE": 22, "DK": 18, "EE": 20, "ES": 24,
               "FI": 18, "FO": 18, "FR": 27, "GB": 22, "GI": 23, "GL": 18, "GR": 27, "HR": 21, "HU": 28, "IE": 22, "IL": 23, "IS": 26,
               "IT": 27, "LI": 21, "LT": 20, "LU": 20, "LV": 21, "MC": 27, "MT": 31, "NL": 18, "NO": 15, "PL": 28, "PT": 25, "RO": 24,
               "RS": 22, "SE": 24, "SI": 19, "SK": 24, "SM": 27, "TR": 26, "UA": 29}
_ANFANG = re.compile(r"(?<![A-Z0-9])([A-Z]{2})\d{2}|(?<=IBAN)([A-Z]{2})\d{2}")
_NACH_IBAN = re.compile(r"\bIBAN:?\s*([A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b)")
_ISIN = re.compile(r"(?<![A-Z0-9])[A-Z]{2}[A-Z0-9]{9}\d(?!\d)")
_LANG = re.compile(r"\d(?:[ /.-]?\d){6,}")
_KONTO = re.compile(r"(?<![\dA-Za-z])(?:\d{3}[ /]?)?(\d{7}) ?(\d\d)(?!\d)")
_DEPOT = re.compile(r"(?<!\d)\d{3}[ /]?\d{7} ?\d\d(?!\d)")


def _ist_isin(k):
    """Prüfziffer einer Wertpapierkennung."""
    z = "".join(str(int(x, 36)) for x in k)
    return sum(sum(divmod(int(x) * (1 + i % 2), 10)) for i, x in enumerate(reversed(z))) % 10 == 0


def _iban_ende(text, i, laenge):
    """Ende einer IBAN ab i (am Stück oder in Vierergruppen mit Leerzeichen), wenn Länge und Prüfziffer stimmen, sonst None."""
    zeichen, j = "", i
    while len(zeichen) < laenge:
        if j < len(text) and text[j] == " " and len(zeichen) % 4 == 0:
            j += 1
        if j >= len(text) or not re.match("[A-Z0-9]", text[j]):
            return None
        zeichen += text[j]
        j += 1
    return j if int("".join(str(int(x, 36)) for x in zeichen[4:] + zeichen[:4])) % 97 == 1 else None


def _ibans(text) -> list[str]:
    """Gültige IBAN (Land, Länge, Prüfziffer) im Text, ohne Leerzeichen."""
    aus, i = [], 0
    while m := _ANFANG.search(text, i):
        laenge = IBAN_LAENGE.get(m.group(1) or m.group(2))
        ende = laenge and _iban_ende(text, m.start(), laenge)
        if ende:
            aus.append(text[m.start():ende].replace(" ", ""))
        i = ende or m.start() + 2
    return aus


def _ohne_iban(text):
    """Gültige IBAN (Land, Länge, Prüfziffer) und was ausdrücklich als IBAN bezeichnet ist: nur „…1234“."""
    i = 0
    while m := _ANFANG.search(text, i):
        laenge = IBAN_LAENGE.get(m.group(1) or m.group(2))
        isin = _ISIN.match(text, m.start())
        # eine Kennung aus zwölf Zeichen, danach ein Leerzeichen: keine IBAN (die stünde am Stück oder in Vierergruppen)
        ende = None if laenge is None or (isin and not text[isin.end():isin.end() + 1].isalnum()) else _iban_ende(text, m.start(), laenge)
        if ende:
            text = text[:m.start()] + "…" + text[:ende].replace(" ", "")[-4:] + text[ende:]
        i = m.start() + 2
    return _NACH_IBAN.sub(lambda m: "IBAN …" + re.sub(r"\W", "", m.group(1))[-4:], text)


def _gekuerzt(text, nummern):
    """IBAN kürzen, dann nummern(text) auf alles außer den Wertpapierkennungen anwenden."""
    if not isinstance(text, str):
        return text
    aus, ab = [], 0
    text = _ohne_iban(text)
    for m in _ISIN.finditer(text):
        if _ist_isin(m.group(0)):
            aus += [nummern(text[ab:m.start()]), m.group(0)]
            ab = m.end()
    return "".join(aus) + nummern(text[ab:])


def ohne_nummern(text):
    """Für Wege nach außen: IBAN und jede Ziffernfolge ab sieben Stellen (Konto-, Depot-, Bankleitzahlen, auch ohne Abstand zum
    folgenden Wort) nur gekürzt; Wertpapierkennungen bleiben."""
    return _gekuerzt(text, lambda t: _LANG.sub(lambda m: "…" + re.sub(r"\D", "", m.group(0))[-2:], depots.ohne_nummern(t)))


def kurz(text):
    """Für die Liste: IBAN nur „…1234“, Konto- und Depotnummern nur „…03“ (auch ohne Abstand zum folgenden Wort); andere
    Zahlen (Belegnummern, Beträge) und Wertpapierkennungen bleiben."""
    return _gekuerzt(text, lambda t: depots.ohne_nummern(_DEPOT.sub(lambda m: "…" + re.sub(r"\D", "", m.group(0))[-2:], t)))
