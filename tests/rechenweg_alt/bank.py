"""Eingefrorene Fassung von lotwise/abgleich/bank.py vor dem schnelleren Rechenweg (nur Referenz im Test).

Abgleich mit den Bestandsberichten der Bank. Läuft als Haken nach jedem Schreibvorgang
(db.NACHBEWERTUNG): rechnet alle Berichte neu, idempotent; schreibt abgleich, Prüfpunkte und Bestätigungen (Rolle bestaetigung).
Stück hart (0,02), Kurse weich. Vor einem Alarm: durchlaufende Rechte (a) und Zeitversatz (b) sind Hinweise."""
import datetime as dt
import json
from collections import defaultdict
from fractions import Fraction

from lotwise import db
from lotwise.kern import buchen
from lotwise.kern.ableitung import ABGANG, STAUB_E6, ZUGANG, _buchungen, _lauf, _Papiere
from lotwise.kurse import reihen
from lotwise.zahlen import stueck

TOLERANZ_E6 = 20_000            # 0,02 Stück
RECHTE_TAGE = 90                # (a) Maßnahme beim Stammpapier bis 90 Tage nach dem Stichtag
VERSATZ_TAGE = 10               # (b) eigene Buchung über die Differenz bis 10 Tage nach dem Stichtag
U2_TAGE = 90                    # U2: Kapitalmaßnahme-Meldung in den 90 Tagen davor
KURS_HART, KURS_WEICH = 0.10, 0.03
RECHT_MASSNAHME = ("wahldividende", "bezug", "abspaltung")
HAND = ("hand", "datei")
GLATT = 10                      # U1: Verhältnis k:1 oder 1:k bis 10 (3:2 wäre eher ein Eingang)
BELEG_FEHLT = "Beleg fehlt noch"
ABWEICHUNG_ARTEN = ("bestand_abweichung", "eingang_ohne_beleg")


def _tage(a, b):
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days


def _glatt(a, b):
    """a/b als glattes Verhältnis z/n (ungleich 1) oder None."""
    if a <= 0 or b <= 0:
        return None
    f = Fraction(a, b).limit_denominator(GLATT)
    if f == 1 or 1 not in (f.numerator, f.denominator) or abs(float(f) * b - a) > TOLERANZ_E6:
        return None
    return f


class _Stand:
    """Einmal je Nachbewertung: Buchungen, Splits, Kennungen; Bestand je Stichtag aus der Ableitung (FIFO, wie Bank)."""

    def __init__(self, con):
        self.con = con
        self.buchungen, _ = _buchungen(con)
        self.pap = _Papiere(self.buchungen, [])
        self.belegt = {r[0] for r in con.execute("SELECT DISTINCT buchung_id FROM beleg_bezug WHERE rolle IN ('haupt','teil')")}
        self.isin = dict(con.execute("SELECT id, isin FROM papier").fetchall())
        self.anrecht = dict(con.execute("SELECT kennung, papier_id FROM papier_kennung WHERE typ = 'anrecht'").fetchall())
        self.papiere = {r["id"]: dict(r) for r in con.execute("SELECT id, art, kursquelle FROM papier")}
        self._kurs = None
        self.abweichung, self.gesehen, self.quittiert = defaultdict(list), set(), set()
        self.kurse = defaultdict(dict)       # {papier_id: {stichtag: (abweichung, auffällig, dokument)}} für _kursfragen   # für _fragen: Abweichungen je (Depot, Papier) in Stichtagsfolge

    def kurs_eur(self):
        if self._kurs is None:
            self._kurs = reihen.kurs_eur(self.con)
        return self._kurs

    def ist(self, depot, stichtag):
        """{papier_id (am Stichtag): Millionstel in Stückelung am Stichtag}."""
        bis = [b for b in self.buchungen if b["datum"] <= stichtag and b["art"] in ZUGANG + ABGANG]
        tranchen, _, _ = _lauf(bis, "fifo", buchen.kein_kurs, self.pap, [])
        summe = defaultdict(int)
        for t in tranchen.values():
            if t["b"]["depot_id"] == depot:
                summe[self.pap.am(t["papier_id"], stichtag)] += t["rest"]
        return {p: round(n / self.pap.faktor(p, stichtag)) for p, n in summe.items() if n > STAUB_E6}

    def eigene(self, depot, pid, von, bis):
        """Zu- und Abgänge dieses Papiers (am jeweiligen Tag) im Zeitraum (von, bis]."""
        return [b for b in self.buchungen if b["depot_id"] == depot and b["art"] in ZUGANG + ABGANG and von < b["datum"] <= bis
                and self.pap.am(b["papier_id"], b["datum"]) == pid]


def _berichte(con):
    """Je Depot und Stichtag der jüngste Bericht (ein Jahresauszug und ein Quartalsbericht zum selben Tag zählen einmal)."""
    return con.execute("SELECT depot_id, stichtag, max(dokument_id) FROM bestand_bank GROUP BY depot_id, stichtag ORDER BY stichtag").fetchall()


def nachbewerten(con):
    """Haken für db.NACHBEWERTUNG: alle Berichte neu abgleichen."""
    berichte = _berichte(con)
    if not berichte:
        return
    stand = _Stand(con)
    for depot, stichtag, dok in berichte:
        _abgleichen(con, stand, depot, stichtag, dok)
    _fragen(con, stand)
    _kursfragen(con, stand)
    gueltig = {(d, s) for d, s, _ in berichte}
    for d, s in con.execute("SELECT DISTINCT depot_id, stichtag FROM abgleich").fetchall():
        if (d, s) not in gueltig:
            con.execute("DELETE FROM abgleich WHERE depot_id = ? AND stichtag = ?", (d, s))


def abgleichen(con, dokument_id):
    """Einen Bericht abgleichen (Depot und Stichtag dieses Dokuments; maßgeblich ist der jüngste Bericht des Tages)."""
    r = {d for (d,) in con.execute("SELECT DISTINCT depot_id FROM bestand_bank WHERE dokument_id = ?", (dokument_id,))}
    if not r:
        return
    stand = _Stand(con)
    for depot, stichtag, dok in _berichte(con):      # alle Stichtage des Depots: die Fragen fassen sie zusammen
        if depot in r:
            _abgleichen(con, stand, depot, stichtag, dok)
    _fragen(con, stand)
    _kursfragen(con, stand)


def _recht(z, stand):
    """Stammpapier, wenn die Zeile ein Anrecht oder Bezugsrecht ist, sonst None."""
    name = (z["name_roh"] or "").upper()
    if z["kennung_roh"] in stand.anrecht:
        return stand.anrecht[z["kennung_roh"]]
    if z["kennung_roh"].startswith("XF") or "ANR." in name or "BZR." in name:
        return z["papier_id"] or -1
    return None


def _abgleichen(con, stand, depot, stichtag, dok):
    zeilen = [dict(r) for r in con.execute("SELECT * FROM bestand_bank WHERE dokument_id = ? AND depot_id = ? AND stichtag = ?",
                                           (dok, depot, stichtag))]
    soll, rechte, letzte, wert = defaultdict(int), defaultdict(int), {}, defaultdict(int)
    for z in zeilen:
        stamm = _recht(z, stand)
        if stamm is not None:
            if stamm > 0:
                rechte[stamm] += z["stueck_e6"]
            continue
        pid = z["papier_id"] or buchen.papier_id(con, z["kennung_roh"])
        if pid is None:
            continue   # unbekanntes Papier: Sache des Einlesens (Prüfpunkt unbekanntes_papier)
        pid = stand.pap.am(pid, stichtag)
        soll[pid] += z["stueck_e6"]
        if z["datum_letzte_buchung"]:
            letzte[pid] = max(letzte.get(pid, ""), z["datum_letzte_buchung"])
        if z["marktwert_ct"]:
            wert[pid] += z["marktwert_ct"]
    ist = stand.ist(depot, stichtag)
    vorher = con.execute("SELECT max(stichtag) FROM bestand_bank WHERE depot_id = ? AND stichtag < ?", (depot, stichtag)).fetchone()[0]
    alt = {r["papier_id"]: dict(r) for r in con.execute("SELECT * FROM abgleich WHERE depot_id = ? AND stichtag = ?", (depot, stichtag))}
    papiere = sorted(set(soll) | set(ist) | set(rechte))
    fehlt_bank = [p for p in papiere if ist.get(p, 0) and not soll.get(p, 0)]
    neu_bank = [p for p in papiere if soll.get(p, 0) and not ist.get(p, 0)]
    for pid in papiere:
        bank_e6, app_e6 = soll.get(pid, 0), ist.get(pid, 0)
        status, ursache, grund, vorschlag = "ok", None, None, None
        d = bank_e6 - app_e6
        if abs(d) <= TOLERANZ_E6:
            hand = [b for b in stand.eigene(depot, pid, "", stichtag) if b["quelle"] in HAND and b["id"] not in stand.belegt]
            for b in hand:   # Bericht bestätigt die Handbuchung
                con.execute("INSERT OR IGNORE INTO beleg_bezug(buchung_id, dokument_id, rolle) VALUES (?, ?, 'bestaetigung')", (b["id"], dok))
            if any(b["beleg_erwartet"] for b in hand):
                status, grund = "hinweis", BELEG_FEHLT
        elif (v := _versatz(stand, depot, pid, stichtag, d, letzte.get(pid))):
            status, ursache, grund = "hinweis", "zeitversatz", "Buchungsdatum laut Bank: " + dt.date.fromisoformat(v).strftime("%d.%m.")
        else:
            status = "abweichung"
            ursache, vorschlag = _ursache(con, stand, pid, bank_e6, app_e6, soll, ist, fehlt_bank, neu_bank, letzte.get(pid), vorher, stichtag)
        if rechte.get(pid):
            massnahme = any(b["art"] in RECHT_MASSNAHME and 0 <= _tage(stichtag, b["datum"]) <= RECHTE_TAGE
                            and pid in (b["papier_id"], b["gegen_papier_id"]) for b in stand.buchungen)
            if massnahme and status == "ok":
                status, ursache, grund = "hinweis", "recht", "durchlaufendes Recht"
            elif not massnahme:
                status, ursache, grund = "abweichung", "recht", "Recht ohne Kapitalmaßnahme"
        abw = alt[pid]["kursabweichung"] if pid in alt else None
        if abw is None and wert.get(pid) and bank_e6 and stand.papiere[pid]["kursquelle"] == "yahoo":
            # shortcut: nur neu gerechnet, solange leer; Handkurse an alten Stichtagen ändern sie nicht, bei Bedarf hier immer rechnen
            k = stand.kurs_eur()(stand.pap.heute(pid), stichtag)
            if k is not None:
                abw = k * float(stand.pap.faktor(pid, stichtag)) / (wert[pid] / 100 / (bank_e6 / 10**6)) - 1
        if pid in alt and alt[pid]["status"] == "quittiert" and (alt[pid]["bank_e6"], alt[pid]["app_e6"]) == (bank_e6, app_e6):
            status = "quittiert"
        if status == "ok" and (h := faktor_hinweis(con, pid, stichtag)):
            status, grund = "hinweis", h
        con.execute("""INSERT OR REPLACE INTO abgleich(depot_id, stichtag, papier_id, bank_e6, app_e6, kursabweichung, status, ursache, grund)
                       VALUES (?,?,?,?,?,?,?,?,?)""", (depot, stichtag, pid, bank_e6, app_e6, abw, status, ursache, grund))
        stand.gesehen.add((depot, pid))
        if status == "quittiert":
            stand.quittiert.add((depot, stichtag, pid))   # deren Frage bleibt, wie sie ist
            continue
        if status == "abweichung":
            art = "eingang_ohne_beleg" if d > TOLERANZ_E6 and ursache in ("U2", "U3") else "bestand_abweichung"
            stand.abweichung[(depot, pid)].append({"stichtag": stichtag, "art": art, "ursache": ursache, "bank_e6": bank_e6,
                                                   "app_e6": app_e6, "vorschlag": vorschlag, "dok": dok})
        if abw is not None and stand.papiere[pid]["kursquelle"] == "yahoo":
            davor = con.execute("SELECT kursabweichung FROM abgleich WHERE depot_id = ? AND stichtag = ? AND papier_id = ?",
                                (depot, vorher, pid)).fetchone() if vorher else None
            auffaellig = abs(abw) > KURS_HART or (abs(abw) > KURS_WEICH and davor and davor[0] is not None and abs(davor[0]) > KURS_WEICH)
            stand.kurse[pid][stichtag] = (abw, auffaellig, dok)     # je Papier eine Frage, fester Faktor: _kursfragen
    for pid in set(alt) - set(papiere):
        con.execute("DELETE FROM abgleich WHERE depot_id = ? AND stichtag = ? AND papier_id = ?", (depot, stichtag, pid))
        stand.gesehen.add((depot, pid))


def _gleiche_ursache(a, b):
    """Kann die Abweichung am späteren Stichtag b aus derselben Ursache kommen wie die an a? Gleiche Ursache und gleiche
    Differenz (beim Split: gleiches Verhältnis)."""
    if a["ursache"] != b["ursache"] or a["art"] != b["art"]:
        return False
    if a["ursache"] == "U1":
        return a["app_e6"] and b["app_e6"] and Fraction(a["bank_e6"], a["app_e6"]) == Fraction(b["bank_e6"], b["app_e6"])
    return abs((a["bank_e6"] - a["app_e6"]) - (b["bank_e6"] - b["app_e6"])) <= TOLERANZ_E6


def gruppen(zeilen):
    """Abweichungen eines Papiers in Stichtagsfolge → Gruppen ab der frühesten, je Gruppe die Stichtage gleicher Ursache.
    Ein späterer Stichtag ohne Abweichung beendet die Gruppe nicht (er kann gelöst oder quittiert sein)."""
    aus = []
    for z in zeilen:
        if aus and _gleiche_ursache(aus[-1][0], z):
            aus[-1].append(z)
        else:
            aus.append([z])
    return aus


def _fragen(con, stand):
    """Je Depot und Papier höchstens EINE offene Frage, zur frühesten Abweichung; sie nennt alle Stichtage, die sich aus
    derselben Ursache erklären könnten. Eine beantwortete Gruppe (quittiert, ignoriert, von Hand) gilt als erledigt, dann
    fragt die nächste Gruppe. Offene Einzelfragen zu anderen Stichtagen gehen darin auf (von selbst erledigt)."""
    for depot, pid in sorted(stand.gesehen, key=lambda x: (x[0], x[1])):
        offen = None
        for g in gruppen(stand.abweichung.get((depot, pid), [])):
            erst = g[0]
            schluessel = f"{erst['art']}:{depot}:{erst['stichtag']}:{pid}"
            alt = con.execute("SELECT status, loesung FROM pruefpunkt WHERE schluessel = ?", (schluessel,)).fetchone()
            if alt and alt[0] != "offen" and alt[1] != "von selbst":
                continue                     # schon beantwortet: diese Ursache ist entschieden
            tage = [z["stichtag"] for z in g]
            text = _text(erst["art"], erst["ursache"])
            if len(tage) > 1:
                text += f" Betrifft {len(tage)} Depotauszüge, {_de(tage[0])} bis {_de(tage[-1])}."
            _pruefpunkt(con, erst["art"], schluessel, pid, erst["dok"], text,
                        {"stichtag": erst["stichtag"], "ursache": erst["ursache"], "bank": stueck(erst["bank_e6"]),
                         "app": stueck(erst["app_e6"]), "stichtage": tage, "anzahl": len(tage), "von": tage[0], "bis": tage[-1],
                         **({"vorschlag": erst["vorschlag"]} if erst["vorschlag"] else {})})
            offen = schluessel
            break
        for art in ABWEICHUNG_ARTEN:         # alle übrigen offenen Fragen dieses Papiers aus dem Abgleich
            for (s,) in con.execute("SELECT schluessel FROM pruefpunkt WHERE schluessel LIKE ? AND status = 'offen'",
                                    (f"{art}:{depot}:____-__-__:{pid}",)).fetchall():
                if s != offen and (depot, s.split(":")[2], pid) not in stand.quittiert:
                    _erledigt(con, s)


FAKTOR_MIN_STICHTAGE = 3      # so viele aufeinanderfolgende auffällige Stichtage, bevor ein fester Faktor gilt
FAKTOR_STREUUNG = 0.005       # höchstens so weit dürfen die Verhältnisse vom Mittel abweichen
FAKTOR = "kurs_faktor"        # Einstellung {papier_id: [[von, bis, faktor], …]}: Zeiträume mit zurückgerechneten Kursen der Quelle
FAKTOR_GRUND = "faktor_bank"


def faktoren(con) -> dict:
    return {int(k): v for k, v in (db.einstellung(con, FAKTOR, None) or {}).items()}


def faktor_hinweis(con, pid, stichtag):
    """Text für den Abgleich, wenn der Stichtag in einem Zeitraum mit erkanntem festem Faktor liegt, sonst None."""
    for von, bis, f in faktoren(con).get(pid, []):
        if von <= stichtag <= bis:
            return faktor_hinweis_text(f)
    return None


def _laeufe(reihe):
    """Zusammenhängende Läufe auffälliger Stichtage: [(vorheriger unauffälliger Stichtag oder None, [Stichtage])]."""
    aus, lauf, davor = [], [], None
    for tag in sorted(reihe):
        if reihe[tag][1]:
            lauf.append(tag)
            continue
        if lauf:
            aus.append((davor, lauf))
            lauf = []
        davor = tag
    if lauf:
        aus.append((davor, lauf))
    return aus


def _kursfragen(con, stand):
    """Je Papier höchstens EINE offene Frage „Quelle prüfen“, sie nennt alle auffälligen Stichtage. Weicht die Quelle über
    mindestens FAKTOR_MIN_STICHTAGE Stichtage in Folge um denselben Faktor ab (Yahoo rechnet z. B. Bezugsrechte zurück), werden
    deren Kurse in diesem Zeitraum auf Bankniveau gesetzt (Rohwert bleibt, Status korrigiert) und der Abgleich zeigt einen
    Hinweis statt einer Frage."""
    karte = faktoren(con)
    for pid, reihe in stand.kurse.items():
        bekannt = karte.get(pid, [])
        erklaert = {t for t in reihe for von, bis, _ in bekannt if von <= t <= bis}
        for davor, lauf in _laeufe(reihe):
            lauf = [t for t in lauf if t not in erklaert]
            if len(lauf) < FAKTOR_MIN_STICHTAGE:
                continue
            verh = sorted(1 + reihe[t][0] for t in lauf)
            mitte = verh[len(verh) // 2]
            if abs(mitte - 1) <= KURS_WEICH or any(abs(v / mitte - 1) > FAKTOR_STREUUNG for v in verh):
                continue
            von = (dt.date.fromisoformat(davor) + dt.timedelta(days=1)).isoformat() if davor else "1900-01-01"
            bis = lauf[-1]
            con.execute("""UPDATE kurs SET roh = coalesce(roh, kurs), kurs = coalesce(roh, kurs) / ?, status = 'korrigiert', grund = ?
                           WHERE papier_id = ? AND quelle = 'yahoo' AND datum BETWEEN ? AND ? AND coalesce(grund, '') <> 'pruefliste'""",
                        (mitte, FAKTOR_GRUND, pid, von, bis))
            con.execute("UPDATE abgleich SET kursabweichung = NULL WHERE papier_id = ? AND stichtag BETWEEN ? AND ?", (pid, von, bis))
            bekannt.append([von, bis, round(mitte, 6)])
            erklaert |= set(lauf)
            for t in lauf:              # Hinweis statt Frage, sofern der Bestand stimmt
                con.execute("""UPDATE abgleich SET status = 'hinweis', grund = ? WHERE papier_id = ? AND stichtag = ? AND status = 'ok'""",
                            (faktor_hinweis_text(mitte), pid, t))
        if bekannt:
            karte[pid] = bekannt
        beantwortet = set()
        for daten, in con.execute("""SELECT daten FROM pruefpunkt WHERE art = 'kurs_unplausibel' AND unterart = 'quelle_pruefen'
                                     AND papier_id = ? AND status <> 'offen' AND coalesce(loesung, '') <> 'von selbst'""", (pid,)):
            d = json.loads(daten or "{}")
            beantwortet |= set(d.get("stichtage") or [d.get("stichtag")])
        offen = [t for t in sorted(reihe) if reihe[t][1] and t not in erklaert and t not in beantwortet]
        schluessel = None
        if offen:
            schluessel = f"kurs_unplausibel:quelle_pruefen:{pid}:{offen[0]}"
            text = "Kurs weicht vom Bankkurs ab: Quelle prüfen." + (
                f" Betrifft {len(offen)} Depotauszüge, {_de(offen[0])} bis {_de(offen[-1])}." if len(offen) > 1 else "")
            con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, dokument_id, text, daten)
                           VALUES ('kurs_unplausibel', 'quelle_pruefen', ?, ?, ?, ?, ?)
                           ON CONFLICT(schluessel) DO UPDATE SET status = 'offen', loesung = NULL, erledigt = NULL, text = excluded.text,
                             daten = excluded.daten WHERE pruefpunkt.status = 'offen' OR pruefpunkt.loesung = 'von selbst'""",
                        (schluessel, pid, reihe[offen[0]][2], text,
                         json.dumps({"stichtag": offen[0], "stichtage": offen, "anzahl": len(offen), "von": offen[0], "bis": offen[-1]})))
        for (s,) in con.execute("""SELECT schluessel FROM pruefpunkt WHERE art = 'kurs_unplausibel' AND unterart = 'quelle_pruefen'
                                   AND papier_id = ? AND status = 'offen'""", (pid,)).fetchall():
            if s != schluessel:
                _erledigt(con, s)
    if karte != faktoren(con):
        con.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES (?, ?)", (FAKTOR, json.dumps(karte)))


def faktor_hinweis_text(f):
    return f"Kursquelle um Faktor {f:.4f} zurückgerechnet (z. B. Bezugsrecht): Kurse auf Bankniveau gesetzt"


def _de(tag):
    return dt.date.fromisoformat(tag).strftime("%d.%m.%Y")


def frage_zu(con, depot, stichtag, pid):
    """Offene Frage aus dem Abgleich, die diesen Stichtag umfasst (für GET /api/abgleich), sonst None."""
    for art in ABWEICHUNG_ARTEN:
        for pp, daten in con.execute("SELECT id, daten FROM pruefpunkt WHERE schluessel LIKE ? AND status = 'offen'",
                                     (f"{art}:{depot}:____-__-__:{pid}",)):
            d = json.loads(daten or "{}")
            if stichtag in d.get("stichtage", [d.get("stichtag")]):
                return pp
    return None


def _versatz(stand, depot, pid, stichtag, d, letzte):
    """(b) Bank hat schon gebucht, wir kurz danach genau die Differenz: Datum laut Bank, sonst None."""
    if not letzte or letzte > stichtag:
        return None
    bis = (dt.date.fromisoformat(stichtag) + dt.timedelta(VERSATZ_TAGE)).isoformat()
    for b in stand.eigene(depot, pid, stichtag, bis):
        n = round(b["stueck_e6"] * stand.pap.faktor(b["papier_id"], b["datum"]) / stand.pap.faktor(pid, stichtag))
        if abs(n - abs(d)) <= TOLERANZ_E6 and (b["art"] in ZUGANG) == (d > 0):
            return letzte
    return None


def _ursache(con, stand, pid, bank_e6, app_e6, soll, ist, fehlt_bank, neu_bank, letzte, vorher, stichtag):
    """U1 bis U6 mit Vorschlag; U4 braucht die Kontoumsätze und entfällt hier."""
    f = _glatt(bank_e6, app_e6)
    if f is not None:
        return "U1", {"art": "split", "verh_z": f.numerator, "verh_n": f.denominator}
    if pid in fehlt_bank:   # U6: Kennung verschwindet, neue mit gleichem Bestand oder festem Verhältnis erscheint
        for q in neu_bank:
            n = soll[q]
            if abs(n - app_e6) <= TOLERANZ_E6 or _glatt(n, app_e6):
                return "U6", {"art": "kennungswechsel", "isin": stand.isin[q]}
    if pid in neu_bank:
        for q in fehlt_bank:
            n = ist[q]
            if abs(bank_e6 - n) <= TOLERANZ_E6 or _glatt(bank_e6, n):
                return "U6", {"art": "kennungswechsel", "isin": stand.isin[q]}
    if bank_e6 > app_e6:
        if not app_e6:
            grenze = (dt.date.fromisoformat(stichtag) - dt.timedelta(U2_TAGE)).isoformat()
            for (daten,) in con.execute("SELECT daten FROM pruefpunkt WHERE art = 'kapitalmassnahme' AND daten IS NOT NULL"):
                tag = json.loads(daten).get("tag") or json.loads(daten).get("datum")
                if tag and grenze <= tag <= stichtag:
                    return "U2", {"art": "abspaltung"}
        eingang = letzte if letzte and letzte <= stichtag and (not vorher or letzte > vorher) else None
        return "U3", {"art": "einlieferung", "datum": eingang, "stueck": stueck(bank_e6 - app_e6)}
    art = {"Hebelprodukt": "knockout", "Zertifikat": "knockout", "Anleihe": "rueckzahlung"}.get(stand.papiere[pid]["art"], "verkauf")
    return "U5", {"art": art, "stueck": stueck(app_e6 - bank_e6)}


def _text(art, ursache):
    return {"U1": "Bestand weicht ab: Split nicht gebucht?", "U2": "Neues Papier bei der Bank: Abspaltung oder Sachdividende?",
            "U3": "Bank hat mehr: Eingang ohne Beleg?", "U5": "Bank hat weniger: Abgang ohne Beleg?",
            "U6": "Kennung gewechselt?", "recht": "Recht im Bestand ohne Kapitalmaßnahme."}.get(
        ursache, "Bestand weicht von der Bank ab." if art == "bestand_abweichung" else "Eingang ohne Beleg?")


def _pruefpunkt(con, art, schluessel, pid, dok, text, daten):
    con.execute("""INSERT INTO pruefpunkt(art, schluessel, papier_id, dokument_id, text, daten) VALUES (?,?,?,?,?,?)
                   ON CONFLICT(schluessel) DO UPDATE SET status = 'offen', loesung = NULL, erledigt = NULL, text = excluded.text,
                   daten = excluded.daten, dokument_id = excluded.dokument_id
                   WHERE pruefpunkt.status = 'offen' OR pruefpunkt.loesung = 'von selbst'""",
                (art, schluessel, pid, dok, text, json.dumps(daten)))


def _erledigt(con, schluessel):
    con.execute("""UPDATE pruefpunkt SET status = 'erledigt', loesung = 'von selbst', erledigt = strftime('%Y-%m-%dT%H:%M:%S','now')
                   WHERE schluessel = ? AND status = 'offen'""", (schluessel,))
