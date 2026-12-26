"""Auslöser der Gruppe Termine, im täglichen Termin-Lauf:
- kauf_jahrestag: Ein offener Kauf (auch ein anderer Zugang) wird ein Jahr alt; für alle oder für einen. Nur Jahrestage ab dem Anlegen
  der Regel; ein verpasster geht bis TERMIN_TAGE „verspätet“ hinaus, danach nur in den Verlauf (Melder). Ein Anlass je
  Buchung; ein neu gebuchter Kauf (neue Nummer, die alte Buchung außer Kraft) behält den der ersten. Die Regel für einen
  Kauf ist danach erledigt; verkauft: ruht; Buchung weg: verwaist.
- rueckblick: am ersten Tag nach einem Monat oder Quartal dessen Gewinn, Erträge und Wert am Ende, mit den Zahlen der Übersicht
  für diesen Zeitraum (nach Steuern und mit Erträgen); einmal je Zeitraum, nur solche, die nach dem Anlegen der Regel enden. Was
  ohne Kurse nur geschätzt wäre oder an einer offenen Frage zu einer Kapitalmaßnahme hängt, fehlt; der Text sagt es."""
import datetime as dt

from lotwise.kern import buchen
from lotwise.kern.buchen import Ungueltig
from lotwise.meldungen.ausloeser_ertrag import angelegt_am
from lotwise.meldungen.ausloeser_kurs import NAHE_TAGE, _kurse, fehlende, massnahmen, nur, offene, rechner
from lotwise.meldungen.melder import AUSLOESER, Anlass, Ausloeser, Pruefung

_GLEICH = "a.depot_id = b.depot_id AND a.papier_id = b.papier_id AND a.art = b.art AND a.datum = b.datum AND a.stueck_e6 = b.stueck_e6"


def ein_jahr_spaeter(tag) -> dt.date:
    d = dt.date.fromisoformat(tag)
    try:
        return d.replace(year=d.year + 1)
    except ValueError:                                       # 29. Februar: das Jahr ist am 1. März voll
        return dt.date(d.year + 1, 3, 1)


def kauf_heute(dcon, bid):
    """Buchung, die heute für diesen Kauf steht (nach einer Neuprüfung eine neue Nummer), oder None: gelöscht oder storniert."""
    r = dcon.execute(f"""SELECT id FROM buchung WHERE id = ?1 AND aktiv = 1 UNION ALL
                         SELECT max(a.id) FROM buchung a, buchung b WHERE b.id = ?1 AND a.aktiv = 1 AND a.id > b.id AND {_GLEICH}""", (bid,)).fetchone()
    if r is None or r[0] is None or dcon.execute("SELECT 1 FROM buchung WHERE storno_von = ? AND aktiv = 1", (r[0],)).fetchone():
        return None
    return r[0]


def papiername(dcon, isin):
    return dcon.execute("SELECT name FROM papier WHERE isin = ?", (isin,)).fetchone()[0]


def _anlass(dcon, t):
    erste = dcon.execute(f"SELECT coalesce(min(a.id), ?1) FROM buchung a, buchung b WHERE b.id = ?1 AND a.aktiv = 0 AND a.id < b.id AND {_GLEICH}",
                         (t["buchung_id"],)).fetchone()[0]
    weiterer = "" if t["id"] == t["buchung_id"] else f":{t['kaufdatum']}"      # mehrere Käufe, die in einem Übertrag hierherkamen
    return Anlass(f"jahrestag:buchung:{erste}{weiterer}", {"papier": papiername(dcon, t["isin"]), "isin": t["isin"], "buchung_id": t["buchung_id"], "datum": t["kaufdatum"],
                                                 "kauf": t["herkunft"] in ("kauf", "ohne_beleg")}, termin=ein_jahr_spaeter(t["kaufdatum"]))


def _jahrestag(dcon, regel, k):
    offen = {t["id"]: t for liste in offene(dcon, k).values() for t in liste}
    if regel["ziel"] == "alle":
        ab = angelegt_am(regel, k)
        return [_anlass(dcon, t) for _, t in sorted(offen.items()) if ab <= ein_jahr_spaeter(t["kaufdatum"]) <= k.heute
                and not (t.get("uebertrag") and ein_jahr_spaeter(t["kaufdatum"]).isoformat() <= t["datum"])]     # der Tag fiel noch ins alte Depot
    bid = kauf_heute(dcon, int(regel["ziel_id"]))
    if bid is None:
        return Pruefung(zustand="verwaist")
    t = offen.get(bid)
    if t is None:
        return Pruefung(zustand="ruht")
    if ein_jahr_spaeter(t["kaufdatum"]) > k.heute:
        return Pruefung(zustand="scharf")
    return Pruefung([_anlass(dcon, t)], "erledigt")


def _einrichten(dcon, ziel_id, par, k):
    nur(par)
    if ziel_id is None:
        return None, {}
    t = next((t for liste in offene(dcon, k).values() for t in liste if str(t["id"]) == str(ziel_id)), None)
    if t is None:
        raise Ungueltig("Kauf nicht gefunden oder schon verkauft.", felder={"ziel_id": "unbekannt"})
    if ein_jahr_spaeter(t["kaufdatum"]) < k.heute:
        raise Ungueltig("Der Kauf ist schon älter als ein Jahr.", felder={"ziel_id": "vorbei"})
    return str(t["buchung_id"]), {"papier": papiername(dcon, t["isin"]), "datum": t["kaufdatum"]}


def _beispiel(par, heute):
    try:
        vor = heute.replace(year=heute.year - 1)
    except ValueError:
        vor = dt.date(heute.year - 1, 2, 28)
    return {"datum": par.get("datum") or vor.isoformat(), "kauf": True}


# --- Rückblick ---
def _zeitraum(erster, zeitraum):
    """(Kennung, erster und letzter Tag) des Monats oder Quartals, das vor dem Monatsersten endete; None: das Quartal läuft noch."""
    if zeitraum == "quartal" and erster.month % 3 != 1:
        return None
    ende = erster - dt.timedelta(1)
    von = ende.replace(day=1, month=ende.month - 2 if zeitraum == "quartal" else ende.month)
    return f"{ende.year}-Q{ende.month // 3}" if zeitraum == "quartal" else ende.isoformat()[:7], von.isoformat(), ende.isoformat()


def _unbelegt(dcon, k, rs, von, ende):
    """(Papiere ohne Kurs kurz vor Beginn, ohne Kurs kurz vor Ende, mit offener Frage zu einer Kapitalmaßnahme) unter den gehaltenen."""
    def ohne_kurs(isins, tag):
        ab, fehlt = (dt.date.fromisoformat(tag) - dt.timedelta(NAHE_TAGE)).isoformat(), set()
        for i in isins:
            if not any(ab <= t <= tag for t in _kurse(dcon, k).punkte(buchen.papier_id(dcon, i))[0]):
                fehlt.add(i)
        return fehlt
    vorher = {x["t"]["isin"] for x in rs if not x["neu"] and x["start_stk"] > 0}
    danach = {x["t"]["isin"] for x in rs if x["end_stk"] > 0}
    abend = (dt.date.fromisoformat(von) - dt.timedelta(1)).isoformat()
    return ohne_kurs(vorher, abend), ohne_kurs(danach, ende), massnahmen(dcon, k)[0] & (vorher | danach)


def _rueckblick(dcon, regel, k):
    termin = k.heute.replace(day=1)
    if regel["parameter"]["zeitraum"] == "quartal":          # auch ein verpasster Quartalstermin kommt noch, höchstens verspätet
        termin = termin.replace(month=(termin.month - 1) // 3 * 3 + 1)
    if termin <= angelegt_am(regel, k):
        return []
    kennung, von, bis = _zeitraum(termin, regel["parameter"]["zeitraum"])
    r, ende = rechner(dcon, k), bis
    bis = min(bis, r.stand)
    von = min(von, bis)
    rs, offen = r.berechne(von, bis), r.offene(von, bis)
    if not rs and not offen:                                               # nichts gehalten und nichts eingegangen
        return []
    z = r.kopfzahlen(rs, offen, r.ohne_papier_summe(von, bis))
    vorher, danach, fragen = _unbelegt(dcon, k, rs + offen, von, ende)
    fakten = {"zeitraum": kennung, "ertrag_eur": z["ertraege_alle"], **fehlende(offen)}
    if rs and not any(_unbelegt(dcon, k, rs, von, ende)):      # was nur im Depotwert zählt, hält den Gewinn nicht auf
        fakten |= {"gewinn_eur": z["gewinn"], "gewinn_pct": None if z["rendite"] is None else z["rendite"] * 100}
    if not (danach or fragen):
        fakten["wert_eur"] = z["depotwert"]
    if not (vorher or fragen):
        fakten["wert_vorher_eur"] = z["depotwert_anfang"]
    fakten |= {name: len(x) for name, x in (("ohne_kurs", vorher | danach), ("offene_fragen", fragen)) if x}
    return [Anlass(f"rueckblick:{kennung}", fakten, termin=termin)]


def _rueckblick_einrichten(dcon, ziel_id, par, k):
    nur(par, "zeitraum")
    if par.get("zeitraum", "monat") not in ("monat", "quartal"):
        raise Ungueltig("Zeitraum ist monat oder quartal.", felder={"zeitraum": "ungueltig"})
    return None, {"zeitraum": par.get("zeitraum", "monat")}


def _rueckblick_beispiel(par, heute):
    erster = heute.replace(day=1)
    if par["zeitraum"] == "quartal":
        erster = erster.replace(month=(erster.month - 1) // 3 * 3 + 1)
    return {"zeitraum": _zeitraum(erster, par["zeitraum"])[0], "gewinn_eur": 1000.0, "gewinn_pct": 1.0, "ertrag_eur": 100.0,
            "wert_eur": 101000.0, "wert_vorher_eur": 100000.0}


AUSLOESER.update({
    "rueckblick": Ausloeser("termine", _rueckblick, wann="termine", nach_nachlauf=True, einrichten=_rueckblick_einrichten, beispiel=_rueckblick_beispiel),
    "kauf_jahrestag": Ausloeser("termine", _jahrestag, wann="termine", nach_nachlauf=True, ziele=("alle", "kauf"), einrichten=_einrichten,
                                beispiel=_beispiel),
})
