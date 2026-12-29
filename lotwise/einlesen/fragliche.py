"""Vorhandene Buchungen, die einem Vorschlag gleichen, den Lotwise nie mit einem Klick anbietet. Ein Treffer ist ein Verdacht, kein Beweis: geändert wird nichts, der Nutzer entscheidet.

erkennen() ist der eine Ort der Erkennung: tools/einklick_bestand.py zählt damit (nur lesend), der einmalige Schritt der Neuprüfung
legt mit anlegen() je Frage aus fragen() einen Prüfpunkt an. antworten() setzt die Antworten darauf um (Aufruf aus antworten.py)."""
import json
from decimal import Decimal as D

from lotwise.einlesen import annahme, buchen_aus_extrakt as bx, konto, papiervorschlag, pruefliste, sammelweg, selbst, vorschlaege, zuordnung
from lotwise.kern import buchen, verknuepfen
from lotwise.kern.ableitung import FESTGESCHRIEBEN, KEIN_KORRIGIERT, NEUPRUEFUNG
from lotwise.kern.buchen import Konflikt, Regelverstoss, zitat
from lotwise.kurse.stammdaten import BANKNAME_RECHT

MUSTER = ("kauf_doppelt", "kaufpreis_als_steuer", "anrecht_fremdes_papier", "fremdwaehrung_als_euro", "gutschrift_ohne_art")
# Muster mit einer Frage in der Prüfliste: Unterart des Prüfpunkts (Art kapitalmassnahme)
FRAGEN = {"kaufpreis_als_steuer": "steuer_pruefen", "anrecht_fremdes_papier": "anrecht_pruefen", "gutschrift_ohne_art": "gutschrift_pruefen"}
TEXT = {"kaufpreis_als_steuer": "Diese Belastung ist als Steuer zu einer Kapitalmaßnahme gebucht. Der Betrag passt eher zum Preis neuer Stücke. "
                                "Stimmt die Buchung?",
        "gutschrift_ohne_art": "Diese Gutschrift ist als Kapitalrückzahlung gebucht; die Bank nennt keine Art. Stimmt die Buchung?"}
# Korrekturen mit diesen Gründen schreibt die App selbst; sie zählen nicht als Bearbeitung durch den Nutzer
VON_DER_APP = (*NEUPRUEFUNG, FESTGESCHRIEBEN, buchen.ZUM_BEZUG, sammelweg.GRUND, selbst.GRUND, selbst.BELEG_DA, zuordnung.GRUND, konto.BERICHTIGT, konto.UNKLAR,
               konto.MIT_IGNORIERT)


# --- Erkennung (nur lesend) ---

def _ct(x):
    try:
        return abs(round(D(str(x)) * 100))
    except (ArithmeticError, ValueError):
        return None


def _betraege(b):
    return {abs(b[k]) for k in ("netto_ct", "brutto_ct", "steuern_ct", "gebuehren_ct") if b[k]}


def _nur_erstes_wort(name, papier):
    """Nur das erste Wort ist gleich, der vollständige Name passt nicht."""
    firma, namen = papiervorschlag.firma(name or ""), papiervorschlag.namen(papier["name"], papier["bankname"])
    wort = firma.split(" ")[0]
    return len(wort) >= 3 and firma not in namen and any(n.startswith(wort) for n in namen)


def _vorgaenge(con):
    """Jede Kontozeile und jeder Vorgang eines Belegs mit den wirksamen, nicht stornierten Buchungen daraus:
    (Dokument, Position, Zeile, Währung, ist Kontozeile, [Buchungen])."""
    aus = {}
    for r in con.execute("""SELECT z.dokument_id, ifnull(z.position, 1) AS position, z.rolle, b.* FROM beleg_bezug z JOIN buchung b ON b.id = z.buchung_id
            WHERE b.aktiv = 1 AND b.storno_von IS NULL AND NOT EXISTS (SELECT 1 FROM buchung s WHERE s.storno_von = b.id AND s.aktiv = 1)"""):
        aus.setdefault((r["dokument_id"], r["position"]), []).append(r)
    for dok, belegart, daten in con.execute("""SELECT d.id, d.belegart, x.daten FROM dokument d
            JOIN extrakt x ON x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = d.id) WHERE d.fassung_von IS NULL ORDER BY d.id"""):
        e = json.loads(daten)
        if belegart == "kontoauszug":
            for u in e.get("konto_umsaetze") or []:
                if b := aus.get((dok, u.get("position"))):
                    yield dok, u["position"], u, u.get("waehrung") or (e.get("auszug") or {}).get("waehrung"), True, b
        elif len(e.get("vorgaenge") or []) == 1 and (b := aus.get((dok, 1))):
            yield dok, 1, e["vorgaenge"][0], None, False, b


def _aus_beleg(con):
    """Buchungen, die aus einem Beleg kommen (nicht aus einem Kontoauszug)."""
    return {r[0] for r in con.execute("SELECT DISTINCT z.buchung_id FROM beleg_bezug z JOIN dokument d ON d.id = z.dokument_id "
                                      "WHERE z.rolle IN ('haupt', 'teil') AND d.belegart <> 'kontoauszug'")}


def erkennen(con) -> dict:
    """{"treffer": {Muster: {Buchung: {"zeile": (Dokument, Position), "kennungen", "name", "papier", "stueck"}}},
    "zuordnungen": {Kennung: {"papier", "name"}}} (gespeicherte Zuordnungen Anrecht → Papier, deren Name nur im ersten Wort passt)."""
    papiere = {r["id"]: r for r in con.execute("SELECT id, isin, wkn, name, bankname FROM papier")}
    rechte = {r[0]: r[1] for r in con.execute("SELECT kennung, papier_id FROM papier_kennung WHERE typ = 'anrecht' ORDER BY kennung")}
    aus_beleg = _aus_beleg(con)
    treffer = {k: {} for k in MUSTER}
    namen = {k: n for k, n in con.execute("SELECT kennung_roh, name_roh FROM bestand_bank WHERE name_roh IS NOT NULL")}

    vorgaenge = list(_vorgaenge(con))
    for _, _, u, *_ in vorgaenge:
        for k in (u.get("isin"), u.get("wkn")):
            if k and u.get("name"):
                namen.setdefault(k, u["name"])
    for dok, position, u, waehrung, kontozeile, buchungen in vorgaenge:
        eigene = [k for k in (u.get("isin"), u.get("wkn")) if k]
        name = u.get("name") or next((namen[k] for k in eigene if k in namen), None)
        for b in buchungen:
            bid, papier = b["id"], papiere.get(b["papier_id"])
            t = {"zeile": (dok, position), "kennungen": eigene, "name": name, "papier": b["papier_id"], "stueck": u.get("stueck")}
            if papier and not {papier["isin"], papier["wkn"]} & set(eigene) and (b["rolle"] != "bestaetigung" or bid not in aus_beleg) \
                    and (any(k in rechte for k in eigene) or BANKNAME_RECHT.search(u.get("name") or "")) and _nur_erstes_wort(name, papier):
                treffer["anrecht_fremdes_papier"][bid] = t
            if not kontozeile or bid in aus_beleg or b["quelle"] not in ("import", "hand"):
                continue                                   # der Auszug bestätigt eine Buchung, die anderswoher kommt
            betrag, belastung = _ct(u.get("betrag")), str(u.get("betrag") or "").startswith("-")
            erste = konto.buchung_zur_nummer(con, u)
            if erste is not None and erste != bid:
                a = con.execute("SELECT art, netto_ct FROM buchung WHERE id = ?", (erste,)).fetchone()
                if a["art"] == b["art"] and a["netto_ct"] != b["netto_ct"]:
                    treffer["kauf_doppelt"][bid] = t
            if b["art"] == "steuer" and belastung and b["papier_id"]:
                massnahme = vorschlaege._massnahme_gebucht(con, b["papier_id"], b["depot_id"], b["datum"], vorschlaege.STEUER_NACH_TAGEN)
                if massnahme:
                    einstand = con.execute("SELECT netto_ct FROM buchung WHERE id = ?", (massnahme["id"],)).fetchone()[0]
                    if (u.get("vorschlag") or {}).get("art") == "bezug" or (einstand and betrag and 0.8 <= betrag / abs(einstand) <= 1.25):
                        treffer["kaufpreis_als_steuer"][bid] = t
            if waehrung not in (None, "EUR") and betrag and betrag in _betraege(b) and b["waehrung_fw"] is None:
                treffer["fremdwaehrung_als_euro"][bid] = t
            if b["art"] == "kapitalrueckzahlung" and vorschlaege.unklare_gutschrift({"umsatz": u, "vorschlag": u.get("vorschlag")}):
                treffer["gutschrift_ohne_art"][bid] = t
    return {"treffer": treffer, "zuordnungen": {k: {"papier": p, "name": namen[k]} for k, p in rechte.items()
                                                if k in namen and _nur_erstes_wort(namen[k], papiere[p])}}


def _vom_nutzer_bearbeitet(con):
    """Buchungen mit einer wirksamen Korrektur, die nicht die App selbst geschrieben hat."""
    return {r[0] for r in con.execute(f"""SELECT DISTINCT buchung_id FROM korrektur k WHERE buchung_id IS NOT NULL AND nimmt_zurueck IS NULL
            AND feld NOT IN ({','.join('?' * len(KEIN_KORRIGIERT))}) AND grund NOT IN ({','.join('?' * len(VON_DER_APP))})
            AND NOT EXISTS (SELECT 1 FROM korrektur r WHERE r.nimmt_zurueck = k.id)""", (*KEIN_KORRIGIERT, *VON_DER_APP))}


def fragen(con, erkannt=None) -> list[dict]:
    """Je Frage {"muster", "schluessel", "papier", "buchungen", "zeilen", "kennung", "name", "stueck"}: je Buchung eine, bei Anrechten je
    Zuordnung eine. Nicht dabei: vom Nutzer bearbeitete Buchungen und alles, was er auf eine solche Frage schon entschieden hat."""
    erkannt = erkannt or erkennen(con)
    bearbeitet = _vom_nutzer_bearbeitet(con)
    entschieden, zeilen_entschieden = set(), set()
    for schluessel, daten in con.execute(f"""SELECT schluessel, daten FROM pruefpunkt WHERE status <> 'offen' AND loesung <> 'von selbst'
            AND art = 'kapitalmassnahme' AND unterart IN ({','.join('?' * len(FRAGEN))})""", tuple(FRAGEN.values())):
        entschieden.add(schluessel)
        zeilen_entschieden |= {tuple(z) for z in json.loads(daten)["zeilen"]}
    aus = {}

    def frage(muster, kennung, papier, name=None):
        s = f"kapitalmassnahme:{FRAGEN[muster]}:{kennung}"
        return aus.setdefault(s, {"muster": muster, "schluessel": s, "papier": papier, "buchungen": [], "zeilen": [], "kennung": None, "name": name,
                                  "stueck": None})

    for muster in ("kaufpreis_als_steuer", "gutschrift_ohne_art"):
        for bid, t in erkannt["treffer"][muster].items():
            if bid not in bearbeitet and t["zeile"] not in zeilen_entschieden:
                f = frage(muster, bid, t["papier"])
                f["stueck"] = t["stueck"]
                f["buchungen"].append(bid)
                f["zeilen"].append(list(t["zeile"]))
    rechte, gebucht = erkannt["zuordnungen"], set()
    for bid, t in erkannt["treffer"]["anrecht_fremdes_papier"].items():
        k = next((k for k in t["kennungen"] if k in rechte and rechte[k]["papier"] == t["papier"]), None)
        gebucht.add(k)
        if bid in bearbeitet or t["zeile"] in zeilen_entschieden:
            continue
        # ohne passende gespeicherte Zuordnung geht es nur um die Buchungen: je Recht und Papier eine Frage
        ohne = f"{next(iter(t['kennungen']), None) or papiervorschlag.firma(t['name'])}:{t['papier']}"
        f = frage("anrecht_fremdes_papier", k or ohne, t["papier"], t["name"])
        f["kennung"] = k
        f["buchungen"].append(bid)
        f["zeilen"].append(list(t["zeile"]))
    for k, z in rechte.items():
        if k not in gebucht:                               # noch nichts gebucht: die Zuordnung gilt aber für künftige Zeilen
            frage("anrecht_fremdes_papier", k, z["papier"], z["name"])["kennung"] = k
    return [f for s, f in aus.items() if s not in entschieden]


def anlegen(c):
    """Je Frage ein Prüfpunkt; wiederholbar (Schlüssel). Ohne dokument_id: der Beleg selbst ist entschieden."""
    for f in fragen(c):
        text = TEXT.get(f["muster"])
        if text is None:
            papier = c.execute("SELECT name FROM papier WHERE id = ?", (f["papier"],)).fetchone()[0]
            text = f"Das Anrecht {zitat(f['name'])} ist dem Papier {zitat(papier)} zugeordnet; der Name stimmt nur im ersten Wort überein. Stimmt die Zuordnung?"
        pruefliste.anlegen(c, "kapitalmassnahme", f["schluessel"], text, unterart=FRAGEN[f["muster"]], papier_id=f["papier"],
                           buchung_id=f["buchungen"][0] if len(f["buchungen"]) == 1 else None,
                           daten={k: f[k] for k in ("buchungen", "zeilen", "kennung", "name", "stueck")})


# --- Antworten ---

def antworten(c, p, antwort, werte, grund) -> list[int]:
    """stimmt: nichts ändert sich. andere_art: Buchung außer Kraft, die neue am selben Beleg. anderes_papier: Zuordnung und
    Buchungen umhängen. zuruecknehmen: Buchungen außer Kraft (und Zuordnung weg), die ursprünglichen Fragen kommen neu."""
    if antwort == "stimmt":
        return []
    d = json.loads(p["daten"])
    ids = [b for b in d["buchungen"] if c.execute("SELECT 1 FROM buchung WHERE id = ? AND aktiv = 1 AND papier_id = ?", (b, p["papier_id"])).fetchone()]
    if d["buchungen"] and not ids:
        raise Konflikt("Die Buchung ist inzwischen geändert oder zurückgenommen; mit „Stimmt so“ ist die Frage erledigt.", grund="schon_geaendert")
    if antwort == "andere_art":
        return _ersetzen(c, ids[0], (werte or {}).get("buchung"), grund)
    if antwort == "anderes_papier":
        isin = (werte or {}).get("isin")
        ziel = buchen.papier_id(c, isin) if isinstance(isin, str) else None
        if ziel is None or ziel == p["papier_id"]:
            raise Regelverstoss("Bitte ein anderes Papier wählen.", {"isin": "Pflichtfeld" if not isin else "unbekannt" if ziel is None else "wie bisher"})
        zuordnen(c, d["kennung"], p["papier_id"], ziel, grund)
        for bid in ids:
            buchen.korrigieren(c, bid, {"isin": isin}, grund)
        return ids
    if p["unterart"] == FRAGEN["anrecht_fremdes_papier"]:  # zuerst die Zuordnung: ein Beleg soll danach nach dem Papier fragen
        zuordnen(c, d["kennung"], p["papier_id"], None, grund)
    for bid in ids:
        _zuruecknehmen(c, bid, grund)
    if d["kennung"]:
        _papier_neu_fragen(c, d["kennung"], d["name"])
    return []


def _bezuege(c, bid):
    return c.execute("""SELECT z.dokument_id, z.extrakt_id, z.position, d.belegart FROM beleg_bezug z JOIN dokument d ON d.id = z.dokument_id
                        WHERE z.buchung_id = ? ORDER BY z.rolle = 'bestaetigung', z.id""", (bid,)).fetchall()


def _ersetzen(c, bid, buchung, grund):
    if not isinstance(buchung, dict):
        raise Regelverstoss("buchung fehlt.", {"buchung": "Pflichtfeld"})
    (dok, extrakt_id, position, _), *weitere = _bezuege(c, bid)
    buchen.ausser_kraft(c, bid, grund)
    c.execute("DELETE FROM beleg_bezug WHERE buchung_id = ?", (bid,))
    neu = bx.beleg_buchen(c, buchung, dok, extrakt_id, position=position)["buchungen"]
    for d, x, pos, _ in weitere if neu else []:
        c.execute("INSERT OR IGNORE INTO beleg_bezug(buchung_id, dokument_id, extrakt_id, position, rolle) VALUES (?,?,?,?, 'bestaetigung')",
                  (neu[0], d, x, pos))
    return neu


def _zuruecknehmen(c, bid, grund):
    """Buchung außer Kraft; ihre Kontozeilen werden wieder zur Frage, ihr Beleg wird neu entschieden."""
    for k in verknuepfen._links(c, bid):                   # Handeingabe mit Beleg: der Beleg bekommt dabei seine eigene Frage
        for dok in json.loads(k["wert_neu"])["dokumente"]:
            verknuepfen.loesen(c, bid, dok, grund)
    depot = c.execute("SELECT depot_id FROM buchung WHERE id = ?", (bid,)).fetchone()[0]
    bezuege, aus_beleg = _bezuege(c, bid), bid in _aus_beleg(c)
    buchen.ausser_kraft(c, bid, grund)
    c.execute("DELETE FROM beleg_bezug WHERE buchung_id = ?", (bid,))
    for dok, _, position, belegart in bezuege:
        if belegart != "kontoauszug":
            c.execute("DELETE FROM beleg_schluessel WHERE dokument_id = ?", (dok,))
            c.execute("UPDATE dokument SET zustand = 'pruefung', grund = NULL WHERE id = ?", (dok,))
            annahme.versuchen(c, dok)
        elif not aus_beleg:                                # sonst findet die Zeile die neue Buchung des Belegs von selbst
            konto.neu_fragen(c, dok, position, depot, ZURUECK)


ZURUECK = "Du hast die Buchung zurückgenommen."


def zuordnen(c, kennung, alt, neu, grund):
    """Zuordnung des Rechts (samt seiner WKN aus der Frage nach dem Papier) von einem Papier zum anderen; neu None: lösen."""
    if not kennung:
        return
    r = c.execute("SELECT daten FROM pruefpunkt WHERE schluessel = ?", (f"unbekanntes_papier:{kennung}",)).fetchone()
    d = json.loads(r[0] or "{}") if r else {}
    for k in {kennung, d.get("isin"), d.get("wkn")} - {None}:
        for (typ,) in c.execute("SELECT typ FROM papier_kennung WHERE kennung = ? AND papier_id = ? AND typ IN ('anrecht', 'wkn')", (k, alt)).fetchall():
            if neu is None:
                c.execute("DELETE FROM papier_kennung WHERE typ = ? AND kennung = ?", (typ, k))
            else:
                c.execute("UPDATE papier_kennung SET papier_id = ? WHERE typ = ? AND kennung = ?", (neu, typ, k))
                buchen._korrektur(c, "kennung", None, {"kennung": k, "typ": typ}, grund, papier_id=neu)
            buchen._korrektur(c, "kennung", {"kennung": k, "typ": typ}, None, grund, papier_id=alt)
        c.execute("UPDATE bestand_bank SET papier_id = ? WHERE kennung_roh = ? AND papier_id = ?", (neu, k, alt))


def _papier_neu_fragen(c, kennung, name):
    s = f"unbekanntes_papier:{kennung}"
    r = c.execute("SELECT id FROM pruefpunkt WHERE schluessel = ?", (s,)).fetchone()
    if r is None:
        pruefliste.anlegen(c, "unbekanntes_papier", s, "Unbekanntes Papier: anlegen oder einem vorhandenen zuordnen?",
                           daten={"isin": kennung if len(kennung) == 12 else None, "wkn": None if len(kennung) == 12 else kennung,
                                  "bankname": name, "wartet": True})
        return
    c.execute("UPDATE pruefpunkt SET status = 'offen', loesung = NULL, erledigt = NULL, papier_id = NULL WHERE id = ?", (r[0],))
    pruefliste.wieder_offen(c, r[0], "Du hast die Zuordnung zurückgenommen.")
