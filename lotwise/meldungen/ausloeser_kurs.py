"""Auslöser der Gruppe Kurs, je Regel ein Papier; geprüft nach dem Kurslauf und nach Änderungen am Depot, mit Schlusskursen:
- kurs_marke: Schlusskurs über oder unter einer Marke in Handelswährung (Anleihen in Prozent) oder in Euro; Abstand zum
  Zurücksetzen in Prozent der Marke. Nach einem Split wird die Marke umgerechnet.
- kurs_tag: Veränderung zum vorigen Schlusskurs ab x Prozent, nach oben oder unten; ein Anlass je Handelstag.
- kurs_hoch_abstand: der Schlusskurs liegt ab x Prozent unter dem höchsten seit dem ersten offenen Kauf (Euro, splitbereinigt),
  nach einer Abspaltung oder einem Bezug seit diesem Tag.
Geprüft wird jeder Kurstag seit der letzten Auswertung (regel.merk.bis), der letzte immer noch einmal: Ein Kurs, der erst verdächtig
war und bestätigt wird, und mehrere nachgeholte Tage melden so mit ihrem Tag; älter als ALT_TAGE meldet nur noch der letzte Kurs.
Gemeldet wird erst ein Schlusskurs, der jünger ist als der letzte beim Anlegen (Parameter ab): Den kannte der Nutzer schon.
Kurse aus eigenen Belegen sind keine Schlusskurse. Ohne Bestand, ohne Kurs oder bei anderer Währung als der Marke ruht die Regel;
gibt es das Papier nicht mehr, ist sie verwaist.
Kapitalmaßnahmen (massnahmen): Solange zu dem Papier eine Frage dazu offen ist, ruht die Regel; was bis zur Klärung geschah, wird
nicht nachgemeldet (merk.still). Eine gebuchte erklärt den Kurs desselben Tages; er ändert nur still den Zustand.
Während wartende Belege laufen, warten auch diese Regeln: Der Bestand steht noch nicht fest.
Tagsüber (*_tagsueber, lotwise/kurse/tag): derselbe Zustand und dieselben Schlüssel mit dem letzten Handel an einem Börsenplatz statt
eines Schlusskurses. merk.tagsueber ist der Tag dieses Handels: Ältere Schlusskurse ändern den Zustand danach nicht mehr, sonst setzte
der Kurs von gestern eine Regel zurück, die heute schon gemeldet hat."""
import bisect
import datetime as dt
import math
from dataclasses import dataclass

from lotwise.kern import buchen
from lotwise.kern.ableitung import ableiten
from lotwise.kern.buchen import Ungueltig
from lotwise.kurse.regeln import SPLIT_TAGE, SPRUNG
from lotwise.kurse.reihen import eur_je
from lotwise.meldungen import regeln
from lotwise.meldungen.melder import AUSLOESER, Anlass, Ausloeser, Pruefung

NAHE_TAGE = 5           # so weit dürfen zwei Schlusskurse auseinanderliegen, damit es eine Tagesveränderung ist (Feiertage)
ALT_TAGE = 7            # so lange nach einem Kurstag meldet er noch (ein bestätigter Sprung kommt nach Feiertagen erst Tage später)
MAX_ABSTAND = 20


def zahl(p, name, vorgabe, von, bis):
    """Zahl aus den Parametern, von < Wert <= bis (von = 0 beim Abstand einschließlich)."""
    w = p.get(name, vorgabe)
    if isinstance(w, bool) or not isinstance(w, (int, float)) or not math.isfinite(w) or not von < w <= bis:
        raise Ungueltig(f"{name} ist keine gültige Zahl.", felder={name: "ungueltig"})
    return w


def nur(p, *namen):
    fremd = [k for k in p if k not in namen]
    if fremd:
        raise Ungueltig("Unbekannter Parameter.", felder={str(k): "unbekannt" for k in fremd})


def papier(dcon, kennung):
    """Zeile des Papiers (auch über eine frühere ISIN) oder None; Vergleichsindizes sind kein Papier."""
    pid = buchen.papier_id(dcon, kennung) if isinstance(kennung, str) else None
    return dcon.execute("SELECT id, isin, name, waehrung FROM papier WHERE id = ?", (pid,)).fetchone() if pid is not None else None


def ziel_papier(dcon, ziel_id):
    p = papier(dcon, ziel_id)
    if p is None:
        raise Ungueltig("Papier nicht gefunden.", felder={"ziel_id": "unbekannt"})
    return p


def offene(dcon, k):
    """{ISIN: offene Tranchen}, einmal je Auswertung gerechnet."""
    if "offene" not in k.merk:
        aus = k.merk["offene"] = {}
        for t in k.merk["rechner"].tranchen if "rechner" in k.merk else ableiten(dcon, buchen.kein_kurs).tranchen:
            if t["rest"] > 0:
                aus.setdefault(t["isin"], []).append(t)
    return k.merk["offene"]


def rechner(dcon, k):
    """Kennzahlen wie die Oberfläche (ausgabe/kennzahlen.py) am heutigen Tag; der Melder merkt sie sich."""
    if "rechner" not in k.merk:
        k.merk["rechner"] = k.melder.rechner(dcon, k)
    return k.merk["rechner"]


def fehlende(offen):
    """Fakten zu dem, was im Gewinn fehlt (offen aus Rechner.offene): Zahl der Papiere ohne Kaufpreis und der übrigen ohne Erlös."""
    preis = {x["t"]["isin"] for x in offen if x["t"]["einstand_offen"]}
    erloes = {x["t"]["isin"] for x in offen} - preis
    return {name: len(x) for name, x in (("ohne_kaufpreis", preis), ("ohne_erloes", erloes)) if x}


def massnahmen(dcon, k):
    """(ISIN mit einer offenen Frage zu einer Kapitalmaßnahme, {ISIN: Tage einer Kapitalmaßnahme, die den Kurs erklärt}). Ein Split
    gehört nicht dazu: Er ist in den Kursen verrechnet. Eine von der Kursquelle gemeldete Abspaltung zählt auch, wenn nichts zu buchen war."""
    if "massnahmen" not in k.merk:
        offen = {r[0] for r in dcon.execute("SELECT p.isin FROM pruefpunkt f JOIN papier p ON p.id = f.papier_id "
                                            "WHERE f.status = 'offen' AND f.art = 'kapitalmassnahme'")}
        tage = {}
        for isin, tag in dcon.execute("""
                SELECT p.isin, coalesce(b.ex_tag, b.datum) FROM buchung b JOIN papier p ON p.id IN (b.papier_id, b.gegen_papier_id)
                WHERE b.aktiv = 1 AND b.storno_von IS NULL AND b.art IN ('abspaltung', 'sachdividende', 'bezug', 'bezugsrecht', 'kennungswechsel')
                  AND NOT EXISTS (SELECT 1 FROM buchung s WHERE s.storno_von = b.id AND s.aktiv = 1)
                UNION SELECT p.isin, json_extract(f.daten, '$.datum') FROM pruefpunkt f JOIN papier p ON p.id = f.papier_id
                WHERE f.art = 'kapitalmassnahme' AND f.unterart = 'unechter_split' AND json_extract(f.daten, '$.datum') IS NOT NULL"""):
            tage.setdefault(isin, []).append(tag)
        k.merk["massnahmen"] = offen, tage
    return k.merk["massnahmen"]


def frage_offen(dcon, k, isin) -> bool:
    """Ruht eine Kursregel tagsüber, weil zu dem Papier eine Frage zu einer Kapitalmaßnahme offen ist oder der Abgleich mit der Bank einen
    Split vorschlägt? Ein Split 5:4 sähe sonst aus wie ein Rückgang um 20 %."""
    if "split_offen" not in k.merk:
        k.merk["split_offen"] = {r[0] for r in dcon.execute("SELECT p.isin FROM pruefpunkt f JOIN papier p ON p.id = f.papier_id "
                                                            "WHERE f.status = 'offen' AND json_extract(f.daten, '$.vorschlag.art') = 'split'")}
    return isin in massnahmen(dcon, k)[0] or isin in k.merk["split_offen"]


def stille_tage(dcon, k, isin, pid):
    """Kurstage, deren Veränderung eine Kapitalmaßnahme erklärt: der erste Kurs ab ihrem Tag, dazu Tage, an denen ein Split im Kurs
    schon da, aber erst Tage später gebucht ist (oder umgekehrt), und der Tag danach."""
    if ("still", isin) not in k.merk:
        kk = _kurse(dcon, k)
        tage, (_, falsch) = kk.punkte(pid)[0], _schluss(kk, pid)
        aus = set(falsch)
        for t in massnahmen(dcon, k)[1].get(isin, ()):
            aus.update(tage[bisect.bisect_left(tage, t):][:1])
        for t in falsch:
            aus.update(tage[bisect.bisect_right(tage, t):][:1])
        k.merk["still", isin] = aus
    return k.merk["still", isin]


def _kurse(dcon, k):
    if "kurse" not in k.merk:
        from lotwise.kurse.reihen import _Kurse
        k.merk["kurse"] = _Kurse(dcon, rueckfall=True)       # dieselben Kurse wie die Anzeige
    return k.merk["kurse"]


def _schluss(kk, pid):
    """([(Tag, Schlusskurs je Stück heutiger Stückelung, Währung)], falsche Tage) in Handelswährung; Anleihen in Prozent ('%'). Ohne
    Kurse aus eigenen Belegen. Falsch: Rund um einen gebuchten Split passt die Stückelung eines Kurses nicht zu seinem Tag, er liegt
    um das Verhältnis des Splits neben dem Kurs davor."""
    prozent, (gruppen, quellen) = pid in kk.prozent, kk._gruppen(pid)
    reihe = sorted((t, round(w / float(kk.pap.faktor(pid, t)), 6), "%" if prozent else waehrung)
                   for waehrung, (tage, werte) in gruppen.items() for t, w in zip(tage, werte) if quellen.get(t) != "beleg")
    falsch, nah = set(), lambda x: SPRUNG[0] <= x <= SPRUNG[1]
    for split, f in kk.pap.splits.get(pid, ()):
        von, bis = ((dt.date.fromisoformat(split) + dt.timedelta(n)).isoformat() for n in (-SPLIT_TAGE, SPLIT_TAGE))
        vorher = [w for t, w, _ in reihe if t < von][-1:]
        falsch |= {t for t, w, _ in reihe if vorher and von <= t <= bis and not nah(x := w / vorher[0]) and (nah(x * float(f)) or nah(x / float(f)))}
    return [x for x in reihe if x[0] not in falsch], falsch


def letzter_schluss_eur(dcon, k, pid, vor):
    """(Tag, Schlusskurs in Euro heutiger Stückelung) des letzten Schlusskurses vor diesem Tag oder None."""
    kk = _kurse(dcon, k)
    reihe = [x for x in _schluss(kk, pid)[0] if x[0] < vor]
    eur = kk(pid, reihe[-1][0]) if reihe else None
    return (reihe[-1][0], eur) if eur else None


def in_euro(dcon, preis, waehrung, tag):
    je = eur_je(dcon, waehrung, tag)
    return preis * je if je else None


def ruht(k, letzter=""):
    """Frage zu einer Kapitalmaßnahme offen: Was bis heute geschah, meldet auch später nicht."""
    tag = max(k.heute.isoformat(), letzter)
    return Pruefung(zustand="ruht", merk={"bis": tag, "still": tag})


def neue_tage(regel, k, tage, stille=()):
    """[(Kurstag, ob er nur still den Zustand ändert)] seit der letzten Auswertung; der letzte geprüfte Tag ist noch einmal dabei. Leer:
    seit dem Anlegen gibt es keinen neuen Kurs."""
    merk = regel["merk"]
    ab, bis, still = max(regel["parameter"].get("ab") or "", merk.get("nach", "")), merk.get("bis"), merk.get("still") or ""
    if not tage or tage[-1] <= ab:
        return []
    grenze = (k.heute - dt.timedelta(ALT_TAGE)).isoformat()
    von = max(bisect.bisect_right(tage, bis) - 1, 0) if bis else len(tage) - 1
    return [(t, t <= still or t in stille) for t in tage[von:] if t > ab and (t >= grenze or t == tage[-1])]


def schwellen(regel, tage, wert_am, s, richtung, abstand):
    """Die Schwelle über alle neuen Tage; wert_am(Tag) -> (Wert, Fakten). Ohne jeden Wert ruht die Regel."""
    zustand, nummer, anlaesse, wert = regeln.zustand_der_schwelle(regel), regel["ausloesungen"], [], None
    tage = [x for x in tage if x[0] >= regel["merk"].get("tagsueber", "")]
    for tag, still in tage:
        neu, fakten = wert_am(tag)
        if neu is None:
            continue
        wert = round(neu, 6)
        zustand, ausloesen, _ = regeln.schwelle(zustand, wert, s, richtung, abstand)
        if ausloesen and not still:
            nummer += 1
            anlaesse.append(Anlass(regeln.anlass_marke(nummer), fakten, zaehlt=True))
            if regel["einmalig"]:
                break
    if tage and wert is None:
        return Pruefung(zustand="ruht")
    return Pruefung(anlaesse, zustand, wert, {"bis": tage[-1][0]} if tage else {})


def _lage(dcon, regel, k):
    """(Papier, Kurse, Schlusskurse, neue Tage) oder die fertige Pruefung, wenn es nichts zu prüfen gibt."""
    p = papier(dcon, regel["ziel_id"])
    if p is None:
        return Pruefung(zustand="verwaist")
    if p["isin"] not in offene(dcon, k):
        return Pruefung(zustand="ruht", merk={"bis": k.heute.isoformat()})
    kk = _kurse(dcon, k)
    reihe, _ = _schluss(kk, p["id"])
    tage = [t for t, *_ in reihe]
    if p["isin"] in massnahmen(dcon, k)[0]:
        return ruht(k, tage[-1] if tage else "")
    if not reihe:
        return Pruefung(zustand="ruht")
    return p, kk, reihe, neue_tage(regel, k, tage, stille_tage(dcon, k, p["isin"], p["id"]))


# --- tagsüber ---
@dataclass(frozen=True)
class _Tagsueber:
    p: object                            # Papier
    kk: object                           # Kurse wie in der Anzeige
    reihe: list                          # Schlusskurse
    tag: str                             # Handelstag des Kurses
    eur: float                           # Kurs in Euro
    fakten: dict


def _lage_tagsueber(dcon, regel, k, kurs):
    """Was eine Regel für einen Kurs tagsüber braucht, oder None: Sie bleibt, wie sie ist, bis zur Auswertung am Abend. Das gilt überall, wo
    sie auch abends ruht oder nichts meldet. Verglichen wird mit den Schlusskursen vor dem Handelstag: Was für ihn selbst schon gespeichert
    ist, hat ein Nachholen am Mittag gebracht. Nach dem Kurslauf am Abend fragt lauf.py nicht mehr.
    kurs: {preis, waehrung, zeit (UTC), platz, verzoegert (Minuten)}"""
    p, merk = papier(dcon, regel["ziel_id"]), regel["merk"]
    if p is None or p["isin"] not in offene(dcon, k) or kurs["zeit"] <= regel["angelegt"]:
        return None
    zeit = dt.datetime.fromisoformat(kurs["zeit"]).astimezone(k.zone)
    kk, tag = _kurse(dcon, k), zeit.date().isoformat()
    reihe = [x for x in _schluss(kk, p["id"])[0] if x[0] < tag]
    if not reihe or frage_offen(dcon, k, p["isin"]) or any(reihe[-1][0] < t <= tag for t in massnahmen(dcon, k)[1].get(p["isin"], ())):
        return None
    if tag <= max(merk.get("nach") or "", merk.get("still") or ""):
        return None
    eur = in_euro(dcon, kurs["preis"], kurs["waehrung"], tag)
    return eur and _Tagsueber(p, kk, reihe, tag, eur, {
        "papier": p["name"], "isin": p["isin"], "datum": tag, "tagsueber": True, "kurs": kurs["preis"], "waehrung": kurs["waehrung"],
        "platz": kurs["platz"], "uhrzeit": f"{zeit:%H:%M}", "verzoegert": kurs["verzoegert"]})


def ungewoehnlich(dcon, regel, k, kurs):
    """(Schlüssel, Fakten) der Meldung über einen bestätigten Sprung oder None, wenn diese Regel gerade auch sonst nichts prüfte."""
    lage = _lage_tagsueber(dcon, regel, k, kurs)
    return lage and (f"ungewoehnlich:{lage.p['isin']}:{lage.tag}", {**lage.fakten, "prozent": kurs["prozent"]})


def _schwelle_tagsueber(regel, lage, wert, fakten, s, richtung, abstand):
    zustand, ausloesen, _ = regeln.schwelle(regeln.zustand_der_schwelle(regel), round(wert, 6), s, richtung, abstand)
    anlass = [Anlass(regeln.anlass_marke(regel["ausloesungen"] + 1), {**lage.fakten, **fakten}, zaehlt=True)] if ausloesen else []
    return Pruefung(anlass, zustand, merk={"tagsueber": lage.tag})


# --- Marke ---
def _marke(dcon, regel, k):
    lage = _lage(dcon, regel, k)
    if isinstance(lage, Pruefung):
        return lage
    (p, kk, reihe, tage), par = lage, regel["parameter"]
    kurse, eur = {t: (w, waehrung) for t, w, waehrung in reihe}, par["einheit"] == "eur"
    if (kk(p["id"], reihe[-1][0]) is None if eur else reihe[-1][2] != par["waehrung"]):
        return Pruefung(zustand="ruht")
    marke = _marke_heute(kk, p, regel)

    def wert_am(tag):
        kurs, waehrung = (kk(p["id"], tag), "EUR") if eur else kurse[tag]
        return kurs if waehrung == par["waehrung"] else None, {"papier": p["name"], "isin": p["isin"], "richtung": par["richtung"], "marke": marke,
                                                               "kurs": kurs, "waehrung": waehrung, "datum": tag}
    return schwellen(regel, tage, wert_am, marke, par["richtung"], marke * par["abstand"] / 100)


def _marke_heute(kk, p, regel):
    """Die Marke in heutiger Stückelung."""
    par = regel["parameter"]
    return round(par["marke"] / float(kk.pap.faktor(p["id"], par.get("ab") or regel["angelegt"][:10])), 6)


def _marke_tagsueber(dcon, regel, k, kurs):
    lage, par = _lage_tagsueber(dcon, regel, k, kurs), regel["parameter"]
    if lage is None or kurs["waehrung"] != par["waehrung"]:
        return None
    marke = _marke_heute(lage.kk, lage.p, regel)
    return _schwelle_tagsueber(regel, lage, kurs["preis"], {"richtung": par["richtung"], "marke": marke}, marke, par["richtung"], marke * par["abstand"] / 100)


def _marke_einrichten(dcon, ziel_id, par, k):
    nur(par, "marke", "richtung", "einheit", "abstand")
    p = ziel_papier(dcon, ziel_id)
    kk = _kurse(dcon, k)
    reihe, _ = _schluss(kk, p["id"])
    tag, kurs, waehrung = reihe[-1] if reihe else (None, None, "%" if p["id"] in kk.prozent else p["waehrung"])
    richtung, einheit = par.get("richtung", "ueber"), par.get("einheit", "handel")
    if richtung not in regeln.RICHTUNGEN:
        raise Ungueltig("Richtung ist ueber oder unter.", felder={"richtung": "ungueltig"})
    if einheit not in ("handel", "eur"):
        raise Ungueltig("Einheit ist handel oder eur.", felder={"einheit": "ungueltig"})
    if waehrung in ("EUR", "%"):
        einheit = "handel"                                   # Euro ist dasselbe; Anleihen notieren in Prozent
    if einheit == "eur":
        kurs, waehrung = (kk(p["id"], tag) if tag else None), "EUR"
    marke = zahl(par, "marke", None if kurs is None else round(kurs, 2) or kurs, 0, 1e9)
    return p["isin"], {"marke": marke, "richtung": richtung, "einheit": einheit, "abstand": _abstand(par, 2),
                       "waehrung": waehrung, "papier": p["name"], "ab": tag}


def _abstand(par, vorgabe):
    return 0 if par.get("abstand") == 0 and par["abstand"] is not False else zahl(par, "abstand", vorgabe, 0, MAX_ABSTAND)


def _marke_beispiel(par, heute):
    return {"richtung": par["richtung"], "marke": par["marke"], "kurs": par["marke"], "waehrung": par["waehrung"]}


# --- Tagesveränderung ---
def _tag(dcon, regel, k):
    lage = _lage(dcon, regel, k)
    if isinstance(lage, Pruefung):
        return lage
    p, _, reihe, tage = lage
    ab, anlaesse, prozent = regel["parameter"]["prozent"], [], None
    vorige = {t1: (dt.date.fromisoformat(t0), k0, w0) for (t0, k0, w0), (t1, *_) in zip(reihe, reihe[1:])}
    kurse = {t: (w, waehrung) for t, w, waehrung in reihe}
    for tag, still in tage:
        heute, (kurs, waehrung) = dt.date.fromisoformat(tag), kurse[tag]
        vor, alt, w0 = vorige.get(tag, (None, None, None))
        if still or w0 != waehrung or (heute - vor).days > NAHE_TAGE or (k.heute - heute).days > ALT_TAGE:
            continue
        prozent = round((kurs / alt - 1) * 100, 6)
        if abs(prozent) >= ab:
            anlaesse.append(Anlass(regeln.anlass_tag(heute), {"papier": p["name"], "isin": p["isin"], "prozent": prozent, "grenze": ab, "datum": tag}))
    return Pruefung(anlaesse, "scharf", prozent, {"bis": tage[-1][0]} if tage else {})


def _tag_tagsueber(dcon, regel, k, kurs):
    lage, ab = _lage_tagsueber(dcon, regel, k, kurs), regel["parameter"]["prozent"]
    if lage is None or (dt.date.fromisoformat(lage.tag) - dt.date.fromisoformat(lage.reihe[-1][0])).days > NAHE_TAGE:
        return None
    alt = lage.kk(lage.p["id"], lage.reihe[-1][0])
    if not alt:
        return None
    prozent = round((lage.eur / alt - 1) * 100, 6)
    fakten = {**lage.fakten, "prozent": prozent, "grenze": ab, **({"umgerechnet": True} if lage.reihe[-1][2] != kurs["waehrung"] else {})}
    return Pruefung([Anlass(regeln.anlass_tag(dt.date.fromisoformat(lage.tag)), fakten)] if abs(prozent) >= ab else [])


def _letzter_tag(dcon, p, k):
    reihe, _ = _schluss(_kurse(dcon, k), p["id"])
    return reihe[-1][0] if reihe else None


def _tag_einrichten(dcon, ziel_id, par, k):
    nur(par, "prozent")
    p = ziel_papier(dcon, ziel_id)
    return p["isin"], {"prozent": zahl(par, "prozent", 5, 0, 100), "papier": p["name"], "ab": _letzter_tag(dcon, p, k)}


# --- Abstand zum höchsten Schlusskurs seit dem Kauf ---
def _hoch(dcon, regel, k):
    lage = _lage(dcon, regel, k)
    if isinstance(lage, Pruefung):
        return lage
    (p, kk, schluss, tage), par = lage, regel["parameter"]
    reihe, massnahme = _seit_kauf(dcon, k, p, kk, schluss)
    if not reihe:                                            # noch kein Schlusskurs seit dem Kauf
        return Pruefung(zustand=regeln.zustand_der_schwelle(regel))

    def wert_am(tag):
        bisher = [x for x in reihe if x[0] <= tag]
        if not bisher:
            return None, {}
        hoch_tag, hoch = max(bisher, key=lambda x: x[1])
        wert = round((1 - bisher[-1][1] / hoch) * 100, 6)
        return wert, {"papier": p["name"], "isin": p["isin"], "prozent": wert, "datum": tag, "hoch_datum": hoch_tag,
                      **massnahme}
    return schwellen(regel, tage, wert_am, par["prozent"], "ueber", par["abstand"])


def _seit_kauf(dcon, k, p, kk, schluss):
    """([(Tag, Schlusskurs in Euro)] seit dem ersten offenen Kauf oder der letzten Kapitalmaßnahme danach, deren Tag als Fakt)."""
    seit, alle = min(t["kaufdatum"] for t in offene(dcon, k)[p["isin"]]), [t for t, *_ in schluss]
    neu_ab = max((alle[i] for t in massnahmen(dcon, k)[1].get(p["isin"], ()) if (i := bisect.bisect_left(alle, t)) < len(alle)), default="")
    gut = set(alle)
    return ([(t, w) for t, w in zip(*kk.punkte(p["id"])[:2]) if t >= max(seit, neu_ab) and t in gut], {"massnahme": neu_ab} if neu_ab > seit else {})


def _hoch_tagsueber(dcon, regel, k, kurs):
    lage, par = _lage_tagsueber(dcon, regel, k, kurs), regel["parameter"]
    reihe, massnahme = _seit_kauf(dcon, k, lage.p, lage.kk, lage.reihe) if lage else ([], {})
    if not reihe:
        return None
    hoch_tag, hoch = max(reihe, key=lambda x: x[1])
    wert = max(round((1 - lage.eur / hoch) * 100, 6), 0)
    return _schwelle_tagsueber(regel, lage, wert, {"prozent": wert, "hoch_datum": hoch_tag, **massnahme}, par["prozent"], "ueber", par["abstand"])


def _hoch_einrichten(dcon, ziel_id, par, k):
    nur(par, "prozent", "abstand")
    p = ziel_papier(dcon, ziel_id)
    return p["isin"], {"prozent": zahl(par, "prozent", 10, 0, 99.9), "abstand": _abstand(par, 1), "papier": p["name"],
                       "ab": _letzter_tag(dcon, p, k)}


AUSLOESER.update({
    "kurs_marke": Ausloeser("kurs", _marke, einmalig=True, nach_nachlauf=True, ziele=("papier",), einrichten=_marke_einrichten, beispiel=_marke_beispiel,
                              tagsueber=_marke_tagsueber),
    "kurs_tag": Ausloeser("kurs", _tag, nach_nachlauf=True, ziele=("papier",), einrichten=_tag_einrichten,
                          beispiel=lambda par, heute: {"prozent": par["prozent"], "grenze": par["prozent"]}, tagsueber=_tag_tagsueber),
    "kurs_hoch_abstand": Ausloeser("kurs", _hoch, einmalig=True, nach_nachlauf=True, ziele=("papier",), einrichten=_hoch_einrichten,
                                   beispiel=lambda par, heute: {"prozent": par["prozent"], "hoch_datum": heute.isoformat()}, tagsueber=_hoch_tagsueber),
})
