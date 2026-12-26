"""Splits aus dem Kurslauf: von selbst buchen, was die Bank genau bestätigt, und den Rest gesammelt bestätigen lassen.

Der Kurslauf legt für jeden von Yahoo gemeldeten, nicht gebuchten Split eine Frage `kapitalmassnahme`/`split` an
(daten: datum, z, n). Hier wird geprüft, ob die Bestandsberichte der Bank genau dazu passen: am letzten Stichtag vor dem Split
stimmt der Bestand, am ersten danach weicht er genau im Verhältnis z:n ab (Ursache U1). Nur solche Vorschläge lassen sich mit
einem Klick für alle Papiere buchen.

Von selbst gebucht wird nur, was die Depotauszüge davor und danach genau bestätigen (`_bestaetigung`). Die Frage ist dann mit der
Lösung SELBST erledigt und nennt in daten.selbst Buchung und Depotauszüge; `antworten.wieder_oeffnen` nimmt die Buchung zurück. Eine
zurückgenommene Splitbuchung sperrt denselben Split für immer: Danach entscheidet der Nutzer."""
import datetime as dt
import json
from fractions import Fraction

from lotwise import db
from lotwise.kern import buchen
from lotwise.kern.ableitung import ABGANG, MENGEN_SPALTEN, ZUGANG, _buchungen, _Papiere, bestaende, bestand
from lotwise.kurse import regeln
from lotwise.zahlen import rund_e6, stueck

GEGENSTANDSLOS = "gegenstandslos"

STIMMT = ("ok", "hinweis", "quittiert")

SELBST = "selbst_gebucht"                                    # Lösung der Frage: von selbst gebucht, daten.selbst nennt die Buchung
NAH = 10                                                     # so viele Tage um den Split gilt eine Maßnahme als dieselbe oder als störend
KURSFRAGEN = ("waehrungswechsel", "einheitenwechsel", "anderes_papier")      # offen: Der Quelle ist zu diesem Papier gerade nicht zu trauen
MASSNAHMEN = ("split", "kennungswechsel", "abspaltung", "bezug", "wahldividende", "sachdividende")
BEWEGT = (*ZUGANG, *ABGANG, "split", "kennungswechsel")
TOLERANZ_E6 = 20_000                                         # 0,02 Stück, wie im Abgleich


def _pruefen(con, pid, datum, z, n, vorige=()):
    """{"passt": bool, "depot", "vorher", "nachher"} aus dem Abgleich; vorher/nachher: {stichtag, bank, app, status}.
    vorige: [(datum, Fraction)] noch nicht gebuchter früherer Splits desselben Papiers, so gerechnet, als wären sie gebucht."""
    def faktor(tag):
        f = Fraction(1)
        for d, v in vorige:
            if d <= tag:
                f *= v
        return f
    aus = {"passt": False, "depot": None, "vorher": None, "nachher": None}
    for (depot,) in con.execute("SELECT DISTINCT depot_id FROM abgleich WHERE papier_id = ? ORDER BY depot_id", (pid,)).fetchall():
        vor = con.execute("""SELECT stichtag, bank_e6, app_e6, status FROM abgleich WHERE depot_id = ? AND papier_id = ? AND stichtag < ?
                             ORDER BY stichtag DESC LIMIT 1""", (depot, pid, datum)).fetchone()
        nach = con.execute("""SELECT stichtag, bank_e6, app_e6, status, ursache FROM abgleich WHERE depot_id = ? AND papier_id = ?
                              AND stichtag >= ? ORDER BY stichtag LIMIT 1""", (depot, pid, datum)).fetchone()
        if nach is None:
            continue
        zeile = lambda r: r and {"stichtag": r[0], "bank": stueck(r[1]), "app": stueck(r[2]), "status": r[3]}
        if vorige:
            passt = (nach[2] and Fraction(nach[1], nach[2]) == faktor(nach[0]) * Fraction(z, n)
                     and (vor is None or vor[3] in STIMMT or (vor[2] and Fraction(vor[1], vor[2]) == faktor(vor[0]))))
        else:
            passt = (nach[3] == "abweichung" and nach[2] and Fraction(nach[1], nach[2]) == Fraction(z, n)
                     and (vor is None or vor[3] in STIMMT))
        if passt or aus["depot"] is None:
            aus = {"passt": bool(passt), "depot": depot, "vorher": zeile(vor), "nachher": zeile(nach)}
        if passt:
            break
    return aus


def vorschlaege(con) -> list[dict]:
    """Offene Splitfragen des Kurslaufs mit Prüfung gegen die Bank, je Papier in Datumsfolge. Passt ein Split erst, wenn ein
    früherer (passender) desselben Papiers gebucht ist, steht `passt_nach` (ID der vorigen Frage) dabei: die Oberfläche hakt
    ihn mit an, das gesammelte Buchen geht in Datumsfolge vor."""
    aus, vorige = [], {}
    for r in con.execute("""SELECT p.id, p.papier_id, p.daten, x.isin, x.name FROM pruefpunkt p JOIN papier x ON x.id = p.papier_id
                            WHERE p.status = 'offen' AND p.art = 'kapitalmassnahme' AND p.unterart = 'split'
                            ORDER BY x.name, p.papier_id, json_extract(p.daten, '$.datum'), p.id""").fetchall():
        d = json.loads(r["daten"] or "{}")
        if not (d.get("datum") and d.get("z") and d.get("n")):
            continue
        pr = _pruefen(con, r["papier_id"], d["datum"], d["z"], d["n"])
        kette = vorige.get(r["papier_id"], [])
        passt_nach = None
        if not pr["passt"] and kette:
            mit = _pruefen(con, r["papier_id"], d["datum"], d["z"], d["n"], [(x[0], x[1]) for x in kette])
            if mit["passt"]:
                pr, passt_nach = {**mit, "passt": False}, kette[-1][2]
        if pr["passt"] or passt_nach:
            vorige.setdefault(r["papier_id"], []).append((d["datum"], Fraction(d["z"], d["n"]), r["id"]))
        aus.append({"id": r["id"], "isin": r["isin"], "name": r["name"], "datum": d["datum"], "verhaeltnis": f"{d['z']}:{d['n']}",
                    **pr, "passt_nach": passt_nach})
    return aus


def buchung(con, p) -> dict | None:
    """Split-Buchung zur Frage, wenn die Bank genau passt (sonst None)."""
    d = json.loads(p["daten"] or "{}")
    pr = _pruefen(con, p["papier_id"], d["datum"], d["z"], d["n"])
    if not pr["passt"]:
        return None
    isin = con.execute("SELECT isin FROM papier WHERE id = ?", (p["papier_id"],)).fetchone()[0]
    return {"art": "split", "depot": pr["depot"], "isin": isin, "datum": d["datum"], "verh_z": d["z"], "verh_n": d["n"]}


def _vortag(datum):
    return (dt.date.fromisoformat(datum) - dt.timedelta(days=1)).isoformat()


def mengen(con, daten):
    """Bestände der App an den Vortagen dieser Splitdaten, alle in einem Durchlauf: (stand, pap) für gegenstandslos."""
    alle, _ = _buchungen(con, spalten=MENGEN_SPALTEN)
    pap = _Papiere(alle, [])
    return bestaende(alle, pap, {_vortag(d) for d in daten}), pap


def gegenstandslos(con, pid, datum, mengen_=None) -> bool:
    """Am Tag vor dem Split kein Bestand, weder in der App (in keinem Depot) noch laut letztem Bestandsbericht der Bank davor.
    mengen_: Ergebnis von mengen(con, [datum, …]) für mehrere Fragen eines Durchlaufs; ohne wird einzeln gerechnet."""
    vortag = _vortag(datum)
    if mengen_ is None:
        app = lambda d: bestand(con, d, pid, vortag)
    else:                                 # wie ableitung.bestand, nur aus dem gemeinsamen Durchlauf
        stand, pap = mengen_
        app = lambda d: rund_e6(stand[vortag].get((d, pid), 0) / pap.faktor(pid, vortag))
    if any(app(d) > 0 for (d,) in con.execute("SELECT id FROM depot")):
        return False
    for (depot,) in con.execute("SELECT DISTINCT depot_id FROM bestand_bank WHERE papier_id = ?", (pid,)).fetchall():
        tag = con.execute("SELECT max(stichtag) FROM bestand_bank WHERE depot_id = ? AND stichtag <= ?", (depot, vortag)).fetchone()[0]
        if tag and con.execute("""SELECT coalesce(sum(stueck_e6), 0) FROM bestand_bank WHERE depot_id = ? AND stichtag = ? AND papier_id = ?
                                  AND dokument_id = (SELECT max(dokument_id) FROM bestand_bank WHERE depot_id = ? AND stichtag = ?)""",
                               (depot, tag, pid, depot, tag)).fetchone()[0] > 0:
            return False
    return True


def nachbewerten(c):
    """Haken für db.NACHBEWERTUNG: Splitfragen für einen Tag ohne Bestand schließen sich (gegenstandslos); kommt später ein
    Bestand über diesen Tag dazu, öffnen sie sich wieder. Gerechnet nur, wenn sich Buchungen, Berichte oder Splitfragen geändert
    haben (sonst wäre jeder Schreibvorgang teurer)."""
    pps = c.execute("""SELECT id, papier_id, status, loesung, daten FROM pruefpunkt WHERE art = 'kapitalmassnahme' AND unterart = 'split'
                       AND (status = 'offen' OR loesung = ?)""", (GEGENSTANDSLOS,)).fetchall()
    if not pps:
        return
    stand = list(c.execute("""SELECT (SELECT coalesce(max(id), 0) FROM buchung), (SELECT count(*) FROM buchung WHERE aktiv = 1),
                                     (SELECT coalesce(max(id), 0) FROM bestand_bank),
                                     (SELECT coalesce(max(id), 0) FROM pruefpunkt WHERE unterart = 'split')""").fetchone())
    if db.einstellung(c, "split_pruefstand", None) == stand:
        return
    fragen = [(pid, papier, status, loesung, json.loads(daten or "{}")) for pid, papier, status, loesung, daten in pps]
    m = mengen(c, [d["datum"] for _, papier, _, _, d in fragen if papier and d.get("datum")])   # ein Durchlauf für alle Fragen
    for pid, papier, status, loesung, d in fragen:
        if not papier or not d.get("datum"):
            continue
        weg = gegenstandslos(c, papier, d["datum"], m)
        if status == "offen" and weg:
            c.execute("""UPDATE pruefpunkt SET status = 'erledigt', loesung = ?, erledigt = strftime('%Y-%m-%dT%H:%M:%S','now')
                         WHERE id = ? AND status = 'offen'""", (GEGENSTANDSLOS, pid))
        elif status != "offen" and not weg:
            c.execute("""UPDATE pruefpunkt SET status = 'offen', loesung = NULL, erledigt = NULL,
                         daten = json_set(coalesce(daten, '{}'), '$.wieder_offen', json_object('am', strftime('%Y-%m-%dT%H:%M:%SZ','now'),
                           'grund', 'Am Tag des Splits gibt es jetzt einen Bestand.')) WHERE id = ?""", (pid,))
    c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES ('split_pruefstand', ?)", (json.dumps(stand),))


def _platz(werte):
    return ",".join("?" * len(werte))


def _gesperrt(c, pid, datum, z, n) -> bool:
    """Was unabhängig von den Depotauszügen gegen das Buchen von selbst spricht."""
    if regeln.unechter_split(z, n):
        return True
    if c.execute(f"SELECT 1 FROM pruefpunkt WHERE status = 'offen' AND art = 'kurs_unplausibel' AND papier_id = ? AND unterart IN ({_platz(KURSFRAGEN)})",
                 (pid, *KURSFRAGEN)).fetchone():
        return True
    from lotwise.einlesen.zuordnung import GRUND
    # eine andere Maßnahme um den Tag; dazu eine zurückgenommene Buchung dieses Splits: Der Nutzer hat ihn schon verworfen, außer sie
    # ging nur mit den Depotauszügen einer geänderten Zuordnung (ohne_auszug)
    return c.execute(f"""SELECT 1 FROM buchung WHERE ? IN (papier_id, gegen_papier_id) AND abs(julianday(datum) - julianday(?)) <= ?
                         AND (aktiv = 1 AND art IN ({_platz(MASSNAHMEN)}) OR aktiv = 0 AND art = 'split' AND verh_z * ? = verh_n * ?
                              AND coalesce((SELECT grund FROM korrektur k WHERE k.buchung_id = buchung.id AND k.feld = 'aktiv' ORDER BY k.id DESC LIMIT 1), '') <> ?)""",
                     (pid, datum, NAH, *MASSNAHMEN, n, z, GRUND)).fetchone() is not None


def _offenes_dazwischen(c, frage, pid, von, bis) -> bool:
    """Eine offene Frage zu einer anderen Maßnahme oder zu einem Kauf oder Verkauf ohne Beleg im Zeitraum (von, bis]."""
    kennungen = {k for (k,) in c.execute("""SELECT isin FROM papier WHERE id = ? UNION SELECT wkn FROM papier WHERE id = ?
                                            UNION SELECT kennung FROM papier_kennung WHERE papier_id = ?""", (pid, pid, pid)) if k}
    for papier, daten in c.execute("""SELECT papier_id, daten FROM pruefpunkt WHERE status = 'offen' AND id <> ? AND daten IS NOT NULL
                                      AND (art = 'kapitalmassnahme' OR art = 'beleg_fehlt' AND unterart IN ('kauf', 'verkauf', 'rueckzahlung'))""", (frage,)):
        d = json.loads(daten)
        u = d.get("umsatz") or {}
        tag = d.get("tag") or d.get("datum") or u.get("buchungstag")
        if tag and von < tag <= bis and (papier == pid or {d.get("isin"), u.get("isin"), u.get("wkn")} & kennungen):
            return True
    return False


def _bestaetigung(c, frage, pid, datum, z, n) -> dict | None:
    """{"depot", "davor", "danach", "belege"}, wenn die Depotauszüge genau diesen Split bestätigen, sonst None.

    In mindestens einem Depot stimmt der letzte Auszug davor mit Lotwise überein, der erste danach nennt genau das z/n-fache davon, und
    dazwischen hat sich an dem Papier nichts bewegt. Kein anderes Depot darf widersprechen; eines ohne Auszug danach sagt nichts."""
    if _gesperrt(c, pid, datum, z, n):
        return None
    v, aus = Fraction(z, n), None
    nah = [(dt.date.fromisoformat(datum) + dt.timedelta(t)).isoformat() for t in (-NAH, NAH)]
    for (depot,) in c.execute("SELECT DISTINCT depot_id FROM abgleich WHERE papier_id = ? ORDER BY depot_id", (pid,)).fetchall():
        davor, danach = c.execute("""SELECT max(CASE WHEN stichtag < ? THEN stichtag END), min(CASE WHEN stichtag >= ? THEN stichtag END)
                                     FROM bestand_bank WHERE depot_id = ?""", (datum, datum, depot)).fetchone()
        vor, nach = (c.execute("SELECT bank_e6, app_e6, status, ursache FROM abgleich WHERE depot_id = ? AND stichtag = ? AND papier_id = ?",
                               (depot, tag, pid)).fetchone() for tag in (davor, danach))
        if nach is None:                          # kein Auszug danach, oder das Papier war dann nirgends mehr da
            continue
        von = davor or nah[0]
        if nach["status"] != "abweichung" or nach["ursache"] == "recht" or abs(nach["app_e6"] * v - nach["bank_e6"]) > TOLERANZ_E6 \
                or c.execute(f"""SELECT 1 FROM buchung WHERE aktiv = 1 AND depot_id = ? AND ? IN (papier_id, gegen_papier_id) AND datum > ? AND datum <= ?
                                 AND art IN ({_platz(BEWEGT)})""", (depot, pid, von, danach, *BEWEGT)).fetchone() \
                or c.execute("""SELECT 1 FROM pruefpunkt WHERE status <> 'offen' AND coalesce(loesung, '') <> 'von selbst' AND schluessel IN (?, ?)""",
                             tuple(f"{art}:{depot}:{danach}:{pid}" for art in ("bestand_abweichung", "eingang_ohne_beleg"))).fetchone() \
                or _offenes_dazwischen(c, frage, pid, min(von, nah[0]), max(danach, nah[1])):
            return None
        if davor is None:
            continue
        if vor is None or vor["status"] not in ("ok", "hinweis") or vor["ursache"] == "recht" or abs(vor["bank_e6"] - vor["app_e6"]) > TOLERANZ_E6 \
                or vor["bank_e6"] * v != nach["bank_e6"]:
            return None
        belege = [c.execute("SELECT max(dokument_id) FROM bestand_bank WHERE depot_id = ? AND stichtag = ?", (depot, tag)).fetchone()[0] for tag in (davor, danach)]
        aus = aus or {"depot": depot, "davor": davor, "danach": danach, "belege": belege}
    if aus and n != 1:                            # aus mehreren Stücken eines: In keinem Depot darf ein Bruchstück entstehen
        vortag = _vortag(datum)
        if any((bestand(c, d, pid, vortag) * v) % 10**6 for (d,) in c.execute("SELECT id FROM depot").fetchall()):
            return None
    return aus


def selbst_buchen(c):
    """Haken für db.NACHBEWERTUNG, gleich nach dem Abgleich: offene Splitfragen, die die Bank genau bestätigt, buchen und erledigen. Je
    Papier der früheste zuerst; danach wird neu abgeglichen, denn ein späterer passt oft erst dann."""
    etwas = False
    while True:
        fertig = set()
        for r in c.execute("""SELECT p.id, p.papier_id, p.daten, x.isin FROM pruefpunkt p JOIN papier x ON x.id = p.papier_id WHERE p.status = 'offen'
                              AND p.art = 'kapitalmassnahme' AND p.unterart = 'split' ORDER BY json_extract(p.daten, '$.datum'), p.id""").fetchall():
            d = json.loads(r["daten"] or "{}")
            if r["papier_id"] in fertig or not (d.get("datum") and d.get("z") and d.get("n")):
                continue
            b = _bestaetigung(c, r["id"], r["papier_id"], d["datum"], d["z"], d["n"])
            if b is None:
                continue
            tag = dt.date.fromisoformat(b["danach"]).strftime("%d.%m.%Y")
            try:
                bid = buchen.anlegen(c, {"art": "split", "depot": b["depot"], "isin": r["isin"], "datum": d["datum"], "verh_z": d["z"], "verh_n": d["n"],
                                         "quelle": "hand", "notiz": f"Von selbst gebucht, bestätigt durch den Depotauszug vom {tag}."},
                                     [{"dokument_id": dok, "rolle": "bestaetigung"} for dok in dict.fromkeys(b["belege"])])
            except (buchen.Konflikt, buchen.Regelverstoss):       # passt nicht zu den übrigen Buchungen: bleibt eine Frage
                continue
            c.execute("""UPDATE pruefpunkt SET status = 'erledigt', loesung = ?, erledigt = strftime('%Y-%m-%dT%H:%M:%S','now'),
                         daten = json_set(daten, '$.selbst', json(?)) WHERE id = ?""",
                      (SELBST, json.dumps({"buchung": bid, "davor": b["davor"], "danach": b["danach"], "dokument": b["belege"][1]}), r["id"]))
            from lotwise.einlesen import von_selbst          # importiert diese Datei
            von_selbst.merken(c, r["id"])
            fertig.add(r["papier_id"])
        if not fertig:
            break
        etwas = True
        from lotwise.abgleich import bank
        bank.nachbewerten(c)
    if etwas:
        from lotwise.einlesen import annahme
        annahme.vormerken(c)                      # ein Verkauf kann auf die Stücke aus dem Split gewartet haben


def _von_selbst(c):
    """Zeilen (Frage, Status, Lösung, daten.selbst, Buchung in Kraft) aller je von selbst gebuchten Splits."""
    return [(r[0], r[1], r[2], json.loads(r[3]), r[4]) for r in c.execute(
        """SELECT p.id, p.status, p.loesung, json_extract(p.daten, '$.selbst'), b.aktiv FROM pruefpunkt p JOIN buchung b ON b.id = json_extract(p.daten, '$.selbst.buchung')
           AND b.art = 'split' AND b.papier_id = p.papier_id WHERE p.art = 'kapitalmassnahme' AND p.unterart = 'split'""")]


def selbst_vollstaendig(s) -> bool:
    """Ob daten.selbst alles nennt, was zu einem von selbst gebuchten Split gehört."""
    return isinstance(s, dict) and all(type(s.get(k)) is t for k, t in (("buchung", int), ("dokument", int), ("davor", str), ("danach", str)))


def ruecknahmen(c):
    """Haken für db.NACHBEWERTUNG, vor dem Abgleich: Ist die von selbst angelegte Buchung zurückgenommen, gleich auf welchem Weg, steht
    die Frage wieder da; gilt die Buchung wieder, ist die Frage wieder erledigt."""
    for frage, status, loesung, _, aktiv in _von_selbst(c):
        if loesung == SELBST and not aktiv:
            c.execute("UPDATE pruefpunkt SET status = 'offen', loesung = NULL, erledigt = NULL WHERE id = ?", (frage,))
        elif aktiv and (status == "offen" or loesung == "von selbst"):
            c.execute("UPDATE pruefpunkt SET status = 'erledigt', loesung = ?, erledigt = strftime('%Y-%m-%dT%H:%M:%S','now') WHERE id = ?", (SELBST, frage))


def vor_wieder(c, b, _grund):
    """Für buchen.VOR_WIEDER: Ein Split gilt nur wieder, wenn nicht schon ein gleicher gilt, und ein von selbst gebuchter nur, wenn er nicht anders
    gebucht und die Frage nicht anders beantwortet ist. Nach einer anderen Zuordnung nennt die Frage nur noch die neue Buchung."""
    from lotwise.einlesen.antworten import WIEDER_OEFFENBAR
    if b["art"] != "split":
        return
    r = c.execute("""SELECT id, status, loesung FROM pruefpunkt WHERE art = 'kapitalmassnahme' AND unterart = 'split'
                     AND json_extract(daten, '$.selbst.buchung') = ?""", (b["id"],)).fetchone()
    beantwortet = r is not None and r["status"] != "offen" and r["loesung"] not in (SELBST, "von selbst")
    for bid, tag, z, n in c.execute("SELECT id, datum, verh_z, verh_n FROM buchung WHERE papier_id = ? AND art = 'split' AND aktiv = 1 ORDER BY id", (b["papier_id"],)).fetchall():
        # nach einer Antwort auch mit einem anderen Verhältnis: Dann hat der Nutzer es berichtigt
        if regeln.split_nah(tag, [b["datum"]]) and (beantwortet or z * b["verh_n"] == n * b["verh_z"]):
            raise buchen.anders_gebucht(c, "Der Split", bid)
    if r is None:
        return
    if beantwortet and r["loesung"] in WIEDER_OEFFENBAR:
        raise buchen.frage_beantwortet("diesem Split", r["id"])
    c.execute("UPDATE pruefpunkt SET status = 'offen', loesung = NULL, erledigt = NULL WHERE id = ?", (r["id"],))      # ruecknahmen schließt sie


def zurueck(c, p):
    """Rückweg über die Frage: die von selbst angelegte Buchung zurücknehmen (für antworten.wieder_oeffnen)."""
    if p["loesung"] == SELBST:
        bid = (json.loads(p["daten"]).get("selbst") or {}).get("buchung")
        if c.execute("SELECT 1 FROM buchung WHERE id = ? AND aktiv = 1", (bid,)).fetchone():
            buchen.ausser_kraft(c, bid, "Von selbst gebuchter Split zurückgenommen")


def ohne_auszug(c, doks, grund) -> int:
    """Die Depotauszüge `doks` gehören nicht mehr zu ihrem Depot: Von selbst gebuchte Splits, die auf ihnen beruhen und zu deren Papier
    sonst nichts mehr gebucht ist, zurücknehmen. Bestätigen die Auszüge den Split später wieder, bucht Lotwise ihn neu. Gibt die Zahl."""
    n = 0
    for _, _, loesung, s, aktiv in _von_selbst(c):
        if loesung == SELBST and aktiv and s.get("dokument") in doks and not c.execute(
                """SELECT 1 FROM buchung b JOIN buchung x ON x.id = ? WHERE b.aktiv = 1 AND b.id <> x.id AND x.papier_id IN (b.papier_id, b.gegen_papier_id)
                   AND NOT EXISTS (SELECT 1 FROM pruefpunkt p WHERE p.loesung = ? AND json_extract(p.daten, '$.selbst.buchung') = b.id)""",
                (s["buchung"], SELBST)).fetchone():
            buchen.ausser_kraft(c, s["buchung"], grund, ueberverkauf_pruefen=False)
            n += 1
    return n


def _derselbe(a, b) -> bool:
    return a["z"] * b["n"] == a["n"] * b["z"] and regeln.split_nah(a["datum"], [b["datum"]])


def _fragen(c, pid):
    return [(r["id"], r["status"], json.loads(r["daten"])) for r in c.execute(
        """SELECT id, status, daten FROM pruefpunkt WHERE papier_id = ? AND art = 'kapitalmassnahme' AND unterart = 'split'
           AND json_extract(daten, '$.datum') IS NOT NULL ORDER BY id""", (pid,)).fetchall()]


def doppelt_gebucht(c, von, nach) -> bool:
    """Gilt an beiden Papieren derselbe Split? Zusammengeführt zählte er zweimal."""
    a, b = ([{"datum": d, "z": z, "n": n} for d, z, n in c.execute("SELECT datum, verh_z, verh_n FROM buchung WHERE papier_id = ? AND art = 'split' AND aktiv = 1", (p,))]
            for p in (von, nach))
    return any(_derselbe(x, y) for x in a for y in b)


def fragen_zusammen(c, von, nach):
    """Beim Zusammenführen gehen die Splitfragen mit. Fragen beide nach demselben Split, ruht eine davon (daten.ruht), bis getrennt wird."""
    from lotwise.einlesen import pruefliste
    dort = _fragen(c, nach)
    for frage, status, d in _fragen(c, von):
        for andere, status_dort, x in dort:
            if _derselbe(d, x):
                ruht = frage if status == "offen" else andere if status_dort == "offen" and gebucht(c, von, d) else None
                if ruht:
                    c.execute("UPDATE pruefpunkt SET daten = json_set(daten, '$.ruht', ?) WHERE id = ? AND status = 'offen'", (von, ruht))
                    pruefliste.erledigen(c, ruht)
        c.execute("UPDATE pruefpunkt SET papier_id = ? WHERE id = ?", (nach, frage))


def gebucht(c, pid, d) -> bool:
    return any(_derselbe(d, {"datum": t, "z": z, "n": n}) for t, z, n in c.execute(
        "SELECT datum, verh_z, verh_n FROM buchung WHERE papier_id = ? AND art = 'split' AND aktiv = 1", (pid,)))


def mit_frage_zurueck(c, von, ziel) -> list[int]:
    """Buchungen am Papier `ziel`, die von selbst zu einer Splitfrage des Papiers `von` entstanden sind."""
    return [b for (b,) in c.execute("""SELECT b.id FROM pruefpunkt p JOIN buchung b ON b.id = json_extract(p.daten, '$.selbst.buchung') AND b.art = 'split'
                                       WHERE p.papier_id = ? AND b.papier_id = ? AND p.schluessel LIKE ?""", (ziel, ziel, f"kapitalmassnahme:split:{von}:%"))]


def fragen_trennen(c, von, ziel):
    """Beim Trennen gehen die Splitfragen des Papiers `von` zurück, und was seit dem Zusammenführen ruhte, ist wieder offen."""
    c.execute("UPDATE pruefpunkt SET papier_id = ? WHERE papier_id = ? AND unterart = 'split' AND schluessel LIKE ?", (von, ziel, f"kapitalmassnahme:split:{von}:%"))
    c.execute("""UPDATE pruefpunkt SET status = 'offen', loesung = NULL, erledigt = NULL, daten = json_remove(daten, '$.ruht')
                 WHERE unterart = 'split' AND json_extract(daten, '$.ruht') = ?""", (von,))


def von_selbst(con) -> dict:
    """{Buchung: {"frage_id", "davor", "danach", "dokument_id"}} der Splits, die von selbst gebucht sind und gelten."""
    return {s["buchung"]: {"frage_id": frage, "davor": s["davor"], "danach": s["danach"], "dokument_id": s["dokument"]}
            for frage, _, loesung, s, aktiv in _von_selbst(con) if loesung == SELBST and aktiv and selbst_vollstaendig(s)}


def frage_zum_bestand(con, depot, pid, stichtag, bank_e6, app_e6):
    """(ID, Status, Lösung) der Splitfrage aus dem Kurslauf, die diese Abweichung erklärt: gleiches Papier, gleiches Verhältnis und ein Tag
    zwischen dem Auszug davor und diesem, mit NAH Tagen Spielraum; eine offene zuerst. Sonst None."""
    if not app_e6:
        return None
    davor = con.execute("SELECT max(stichtag) FROM bestand_bank WHERE depot_id = ? AND stichtag < ?", (depot, stichtag)).fetchone()[0]
    for r in con.execute("""SELECT id, status, loesung, daten FROM pruefpunkt WHERE papier_id = ? AND art = 'kapitalmassnahme' AND unterart = 'split'
                            ORDER BY status <> 'offen', id""", (pid,)):
        d = json.loads(r["daten"] or "{}")
        if not (d.get("datum") and d.get("z") and d.get("n")):
            continue
        nah = [(dt.date.fromisoformat(d["datum"]) + dt.timedelta(t)).isoformat() for t in (-NAH, NAH)]
        if nah[0] <= stichtag and (davor is None or davor < nah[1]) and abs(app_e6 * Fraction(d["z"], d["n"]) - bank_e6) <= TOLERANZ_E6:
            return r["id"], r["status"], r["loesung"]
    return None


def schon_gefragt(c, pid, datum, z, n) -> bool:
    """Gibt es zu diesem Split schon eine Frage? Die Quelle verschiebt den Tag manchmal um ein paar Tage."""
    for (daten,) in c.execute("SELECT daten FROM pruefpunkt WHERE papier_id = ? AND art = 'kapitalmassnahme' AND unterart = 'split'", (pid,)):
        d = json.loads(daten or "{}")
        if d.get("datum") and d.get("z") and d.get("n") and d["z"] * n == d["n"] * z and regeln.split_nah(datum, [d["datum"]]):
            return True
    return False
