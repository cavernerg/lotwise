"""Belege, die hochgeladen, aber noch nicht gebucht sind (Papier, Depot oder Summe nicht geklärt, Original fehlt …). Passt einer zu einer
Kontozeile, so wie er nach dem Buchen zu ihr passte, wartet die Zeile auf ihn, statt nach ihm zu fragen; ebenso nennt ein Verkauf ohne
Bestand den Kauf, der schon da ist. `fuer_frage` sagt, welcher Beleg das ist und welche Frage ihn aufhält."""
import datetime as dt
import json
from decimal import Decimal as D

from lotwise import lesestand
from lotwise.einlesen import depots, pruefliste, schluessel
from lotwise.kern import buchen, kandidaten
from lotwise.kern.ableitung import ZUGANG

UNTERART = "beleg_wartet"
BELEGARTEN = ("wertpapierabrechnung", *schluessel.ERTRAG)
STORNOZEILE = ("ertrag_storno", "storno_sonst")
TOLERANZ = D("0.01")           # wie konto.BETRAG_TOLERANZ: gleiche Belegnummer, Betrag höchstens so weit daneben
ALS_ZUGANG = {"ueberverkauf": "Wartet auf den Kauf oder Eingang, den du schon hochgeladen hast.",
              "eingang": "Wartet auf den Eingang, nach dem eine andere Frage fragt."}
_PLATZ = ",".join("?" * len(BELEGARTEN))
WARTEND = f"zustand = 'pruefung' AND fassung_von IS NULL AND belegart IN ({_PLATZ})"


def zahl(c) -> int:
    return c.execute(f"SELECT count(*) FROM dokument WHERE {WARTEND}", BELEGARTEN).fetchone()[0]


def wartet(c, dok) -> bool:
    return c.execute(f"SELECT 1 FROM dokument WHERE id = ? AND {WARTEND}", (dok, *BELEGARTEN)).fetchone() is not None


def _tag(v):
    return v.get("valuta") or v.get("zahltag") or v.get("datum")


def vorgaenge(c, nur=None) -> list[dict]:
    """Je Vorgang eines wartenden Belegs, was eine Kontozeile von ihm nennen kann. nur: diese Belege."""
    aus = []
    auswahl = "" if nur is None else f" AND d.id IN ({','.join('?' * len(nur))})"
    for dok, daten in c.execute(f"""SELECT d.id, x.daten FROM dokument d JOIN extrakt x ON x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = d.id)
                                    WHERE {WARTEND}{auswahl} ORDER BY d.id""", (*BELEGARTEN, *(nur or []))):
        e = json.loads(daten)
        s = e.get("schluessel") or {}
        for v in e.get("vorgaenge") or []:
            aus.append({"dok": dok, "depot": e.get("depot_nummer"), "nummer": s.get("belegnummer"),
                        "teile": {t.get("beleg"): t.get("betrag_eur") for t in v.get("teilausfuehrungen") or [] if t.get("beleg")}, "v": v,
                        "konto": (depots.nummer(v.get("buchungskonto")), v.get("valuta")), "kennungen": {k for k in (v.get("isin"), v.get("wkn")) if k}})
    return aus


def index(c) -> dict:
    """{"nummer": {Belegnummer: […]}, "konto": {(Konto, Valuta): […]}, "kennung": {Kennung: […]}} aller wartenden Belege."""
    aus = {"nummer": {}, "konto": {}, "kennung": {}}
    for x in vorgaenge(c):
        for was, schl in (("nummer", {x["nummer"], *x["teile"]} - {None}), ("konto", [x["konto"]]), ("kennung", x["kennungen"])):
            for k in schl:
                aus[was].setdefault(k, []).append(x)
    return aus


def _betrag(x, euro_konto):
    """Betrag, den das Konto für diesen Vorgang zeigen wird, in Kontowährung; None, wenn der Beleg ihn nicht nennt."""
    v = x["v"]
    w = v.get("konto_betrag") or ((v.get("endbetrag_eur") or v.get("netto_eur")) if euro_konto else (v.get("endbetrag") or v.get("netto")))
    return abs(D(str(w))) if w else None


def _abstand(a, b):
    return abs((dt.date.fromisoformat(a) - dt.date.fromisoformat(b)).days) if a and b else None


def zu(c, holen, e, u, depot, arten, vergeben, geschwister=()):
    """Der wartende Beleg zu dieser Kontozeile oder None: Belegnummer, sonst Konto, Valuta und Betrag, sonst Papier, Tag (±5) und Betrag.
    holen: liefert `index`. arten: Buchungsarten, die zu der Zeile passen. vergeben: {Beleg: (Auszug, Position)}, die schon auf ihn warten;
    ein Beleg steht nur für eine Zeile. geschwister: übrige Zeilen des Auszugs ohne Partner; Teilausführungen zählen zusammen."""
    ich, betrag = (e["dok"], u["position"]), abs(D(str(u["betrag"])))
    euro = (e["auszug"].get("waehrung") or "EUR") == "EUR"
    ix = holen()

    def passt(x):
        return (x["v"].get("art") in arten and bool(x["v"].get("storno")) == (u["kategorie"] in STORNOZEILE)
                and (depots.depot_zu(c, x["depot"]) if x["depot"] else None) in (None, depot))

    def frei(x):
        return vergeben.get(x["dok"], ich) == ich
    teilbar = u["kategorie"] in ("kauf", "verkauf")
    if u.get("belegnummer"):
        for x in filter(passt, ix["nummer"].get(u["belegnummer"], [])):
            soll = x["teile"].get(u["belegnummer"])
            soll = abs(D(str(soll))) if soll else _betrag(x, euro)
            if teilbar and soll is not None and betrag < soll * (1 - TOLERANZ):
                return x["dok"]                          # Teilausführung: mehrere Zeilen nennen dieselbe Nummer
            if frei(x) and (soll is None or abs(soll - betrag) <= TOLERANZ * soll):
                return x["dok"]
    am_konto = [x for x in ix["konto"].get((depots.nummer(e["auszug"].get("konto")), u["valuta"]), []) if passt(x)]
    for x in am_konto:
        if frei(x) and _betrag(x, euro) == betrag:
            return x["dok"]
    if teilbar:
        gruppe = [g for g in geschwister if g["kategorie"] == u["kategorie"] and g["valuta"] == u["valuta"]
                  and (g.get("isin") or g.get("wkn")) == (u.get("isin") or u.get("wkn"))]
        summe = sum(abs(D(str(g["betrag"]))) for g in gruppe)
        for x in am_konto if len(gruppe) > 1 else ():
            if _betrag(x, euro) == summe and vergeben.get(x["dok"], ich)[0] == ich[0]:
                return x["dok"]
    for k in (u.get("isin"), u.get("wkn")):
        for x in ix["kennung"].get(k, []) if k else ():
            n = _abstand(_tag(x["v"]), u.get("valuta") or u["buchungstag"])
            if passt(x) and frei(x) and _betrag(x, euro) == betrag and n is not None and n <= kandidaten.TAGE:
                return x["dok"]
    return None


# --- Verweis an der Frage ---

def haelt_auf(c, dok) -> int | None:
    """Die offene Frage, die diesen Beleg aufhält: seine eigene, sonst die gemeinsame zu Depot oder Papier; eine, die auf den Nutzer wartet,
    vor einer, die sich von selbst löst."""
    from lotwise.einlesen.buchen_aus_extrakt import jungster_extrakt
    _, e = jungster_extrakt(c, dok)
    schl = {f"neues_depot:{depots.nummer((e or {}).get('depot_nummer'))}"}
    schl |= {f"unbekanntes_papier:{v.get('isin') or v.get('wkn')}" for v in (e or {}).get("vorgaenge") or []}
    r = c.execute(f"""SELECT id, unterart FROM pruefpunkt WHERE status = 'offen' AND (dokument_id = ? OR schluessel IN ({','.join('?' * len(schl))})
                      OR unterart = 'ueberverkauf' AND EXISTS (SELECT 1 FROM json_each(pruefpunkt.daten, '$.belege') j WHERE j.value = ?)) ORDER BY id""",
                  (dok, *sorted(schl), dok)).fetchall()
    r = sorted(r, key=lambda x: (x[1] in pruefliste.HINTERGRUND, x[0]))
    return r[0][0] if r else None


def _verweis(c, dok, frage) -> dict:
    """antwort_noetig: Die Frage, die alles aufhält, löst sich nicht von selbst; erst der Nutzer bringt es weiter."""
    return {"dokument_id": dok, "frage_id": frage, "antwort_noetig": frage is not None and frage not in lesestand.merken(c, "wartende_fragen", lambda: pruefliste.wartende_ids(c))}


def _zugang(c, p, daten):
    """Zu einem Verkauf ohne Bestand: (wartender Beleg über einen Zugang dieses Papiers, None) oder (None, Frage nach einem Eingang)."""
    kennungen = {r[0] for r in c.execute("SELECT isin FROM papier WHERE id = ? UNION SELECT kennung FROM papier_kennung WHERE papier_id = ?",
                                         (p["papier_id"], p["papier_id"]))}
    for x in lesestand.merken(c, "wartende_belege", lambda: vorgaenge(c)):
        if x["v"].get("art") in ZUGANG and not x["v"].get("storno") and x["kennungen"] & kennungen \
                and (depots.depot_zu(c, x["depot"]) if x["depot"] else None) in (None, daten.get("depot")):
            return x["dok"], None
    r = c.execute("""SELECT id FROM pruefpunkt WHERE status = 'offen' AND art = 'eingang_ohne_beleg' AND papier_id = ? AND id <> ?
                     AND schluessel LIKE ? ORDER BY id LIMIT 1""", (p["papier_id"], p["id"], f"eingang_ohne_beleg:{daten.get('depot')}:%")).fetchone()
    return None, r and r[0]


def fuer_frage(c, p) -> dict:
    """Felder der Prüfliste zu einer offenen, wartenden Frage: `wartet_beleg` (_verweis) oder None, dazu gegebenenfalls ein
    genauerer Satz `wartet_auf`."""
    if p["status"] != "offen" or p["unterart"] not in (UNTERART, "ueberverkauf"):
        return {"wartet_beleg": None}
    daten = json.loads(p["daten"] or "{}")
    if p["unterart"] == UNTERART:
        dok = daten.get("beleg")
        return {"wartet_beleg": _verweis(c, dok, haelt_auf(c, dok))} if dok and wartet(c, dok) else {"wartet_beleg": None}
    if p["papier_id"] is None:
        return {"wartet_beleg": None}
    dok, frage = _zugang(c, p, daten)
    if dok is None and frage is None:
        return {"wartet_beleg": None}
    return {"wartet_beleg": _verweis(c, dok, haelt_auf(c, dok) if dok else frage),
            "wartet_auf": ALS_ZUGANG["ueberverkauf" if dok else "eingang"]}
