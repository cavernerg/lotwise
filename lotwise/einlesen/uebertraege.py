"""Überträge zwischen eigenen Depots nach jedem Schreibvorgang (Haken): Was der Nutzer von Hand eingetragen hat, gilt; weicht es vom
Kaufpreis oder Kaufdatum im alten Depot ab, entsteht eine Frage. Ist der Kaufpreis aus dem alten Depot bekannt, ist die Frage „Kaufpreis
fehlt“ erledigt. Gerechnet wird in kern/ableitung.py (_einliefern); hier ändert sich keine Buchung ohne Antwort des Nutzers."""
import json

from lotwise.einlesen import pruefliste
from lotwise.kern import buchen
from lotwise.kern.ableitung import UEBERTRAG_TAGE, ableiten
from lotwise.zahlen import euro

UNTERART = "uebertrag_abweichung"
KAUFDATUM_GETRENNT = "Kaufdatum und Eingangstag getrennt"      # Grund der Neuprüfung (nachpruefung.kaufdatum_getrennt)
_geld = lambda ct: f"{euro(ct):,.2f} €".translate(str.maketrans(",.", ".,"))        # noqa: E731
_tag = lambda t: f"{t[8:10]}.{t[5:7]}.{t[:4]}"                                       # noqa: E731


def nachbewerten(c):
    # nur, wenn es etwas zu vergleichen gibt: die Ableitung kostet, und dieser Haken läuft nach jedem Schreibvorgang
    noetig = c.execute("""SELECT 1 FROM buchung e WHERE e.aktiv = 1 AND e.art = 'einlieferung' AND e.storno_von IS NULL
                          AND (e.einstand_quelle = 'eigen' OR e.ex_tag IS NOT NULL OR e.netto_ct IS NULL)
                          AND EXISTS (SELECT 1 FROM buchung a WHERE a.aktiv = 1 AND a.art = 'auslieferung' AND a.depot_id <> e.depot_id) LIMIT 1""").fetchone()
    berichte = ableiten(c, buchen.kein_kurs).uebertraege if noetig else []
    gilt = set()
    for b in berichte:
        bid, papier = b["buchung_id"], c.execute("SELECT papier_id FROM buchung WHERE id = ?", (b["buchung_id"],)).fetchone()[0]
        if b["bekannt"]:
            offen = c.execute("SELECT id FROM pruefpunkt WHERE schluessel = ? AND status = 'offen'", (f"einstand_offen:buchung:{bid}",)).fetchone()
            if offen:
                pruefliste.erledigen(c, offen[0])
        if not b["abweichung"]:
            continue
        schluessel = f"einstand_offen:uebertrag:{bid}:{b['eigen_ct']}:{b['tag_eigen']}:{b['alt_ct']}"      # anderer Wert, neue Frage
        gilt.add(schluessel)
        hier = [_geld(b["eigen_ct"])] if b["eigen_ct"] is not None else []
        dort = [_geld(b["alt_ct"])] if b["eigen_ct"] is not None else []
        if b["tag_eigen"]:
            hier.append(f"Kaufdatum {_tag(b['tag_eigen'])}")
            dort.append("Kaufdatum " + (_tag(b["tage"][0]) if len(b["tage"]) == 1 else f"{_tag(b['tage'][0])} bis {_tag(b['tage'][-1])}" if b["tage"] else "unbekannt"))
        pruefliste.anlegen(c, "einstand_offen", schluessel,
                           f"Diese Stücke kamen aus einem deiner eigenen Depots. Von dir eingetragen: {', '.join(hier)}. Laut altem Depot: "
                           f"{', '.join(dort)}. Bis du antwortest, gilt deine Buchung.", unterart=UNTERART, buchung_id=bid, papier_id=papier,
                           daten={k: b[k] for k in ("auslieferung_id", "alt_ct", "eigen_ct", "tage", "tag_eigen")})
    for pid, schluessel in c.execute("SELECT id, schluessel FROM pruefpunkt WHERE status = 'offen' AND unterart = ?", (UNTERART,)).fetchall():
        if schluessel not in gilt:
            pruefliste.erledigen(c, pid)


def antworten(c, p, antwort, grund):
    """uebernehmen: Es gelten Kaufpreis und Kaufdatum des alten Depots (die eigene Angabe bleibt im Verlauf). stimmt: Der Eintrag bleibt."""
    if antwort == "uebernehmen":
        quelle = c.execute("SELECT einstand_quelle FROM buchung WHERE id = ?", (p["buchung_id"],)).fetchone()[0]
        buchen.korrigieren(c, p["buchung_id"], {"kaufdatum": None, **({"einstand_quelle": "rechnerisch"} if quelle == "eigen" else {})}, grund)
        return [p["buchung_id"]]
    return []


def entschieden(c, p, neu, grund):
    """wert: Ein dritter Kaufpreis gilt. Er weicht wieder vom alten Depot ab; die Frage dazu gilt damit als beantwortet und kommt nicht."""
    d = json.loads(p["daten"])
    buchen.korrigieren(c, p["buchung_id"], neu, grund)
    ct = c.execute("SELECT netto_ct FROM buchung WHERE id = ?", (p["buchung_id"],)).fetchone()[0]
    schluessel = f"einstand_offen:uebertrag:{p['buchung_id']}:{ct}:{d['tag_eigen']}:{d['alt_ct']}"
    if schluessel != p["schluessel"]:
        pid = pruefliste.anlegen(c, "einstand_offen", schluessel, p["text"], unterart=UNTERART, buchung_id=p["buchung_id"], papier_id=p["papier_id"],
                                 daten={**d, "eigen_ct": ct})
        pruefliste.erledigen(c, pid, "wert")


def kaufdatum_trennen(c):
    """Eingänge, deren Datum der Nutzer mehr als UEBERTRAG_TAGE nach vorn gesetzt hat (bis Regelfassung 22 der Weg, das echte Kaufdatum
    einzutragen): Eingangstag laut Beleg zurück, das eingetragene Datum als Kaufdatum. Als Korrektur, einzeln zurücknehmbar. Wo dadurch
    mehr verkauft wäre als da ist (Verkauf vor dem Eingangstag), bleibt es, wie es ist."""
    for bid, datum, erst in c.execute("""SELECT b.id, b.datum, (SELECT k.wert_alt FROM korrektur k WHERE k.buchung_id = b.id AND k.feld = 'datum'
                AND k.nimmt_zurueck IS NULL AND NOT EXISTS (SELECT 1 FROM korrektur r WHERE r.nimmt_zurueck = k.id) ORDER BY k.id LIMIT 1)
            FROM buchung b WHERE b.aktiv = 1 AND b.art = 'einlieferung' AND b.ex_tag IS NULL AND b.storno_von IS NULL ORDER BY b.id""").fetchall():
        eingang = json.loads(erst) if erst else None
        if not eingang or c.execute("SELECT julianday(?) - julianday(?)", (eingang, datum)).fetchone()[0] <= UEBERTRAG_TAGE:
            continue
        try:
            buchen.korrigieren(c, bid, {"datum": eingang, "kaufdatum": datum}, KAUFDATUM_GETRENNT)
        except buchen.Fehler:
            continue
