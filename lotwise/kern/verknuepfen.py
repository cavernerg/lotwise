"""Handeingabe mit Beleg verknüpfen und wieder lösen.
Die Buchung behält ihre ID (= Tranchennummer), die Belegwerte gelten, die Handwerte stehen im Verlauf."""
import json

from lotwise import db
from lotwise.kern.ableitung import BELEGFELDER, NEUPRUEFUNG, STEUERARTEN, ZUGANG
from lotwise.kern.buchen import (Konflikt, NichtGefunden, Regelverstoss, SPALTE_ZU_API, _api_wert, _korrektur, _setze, _wert, grund_text,
                               _zeile, bezug_anlegen, geldsatz, kein_neuer_ueberverkauf, nicht_getrennt, nicht_zusammengefuehrt, steuersatz, ueberverkauf)
from lotwise.kern.kandidaten import KANDIDAT_QUELLEN, gruppe, richtung
from lotwise.kern.regeln import FELDER, REGELN

SUMMEN = ("stueck_e6", "brutto_ct", "stueckzinsen_ct", "gebuehren_ct", "steuern_ct", "netto_ct", "betrag_fw_brutto", "betrag_fw_netto")
BELEG_API = {SPALTE_ZU_API.get(f, f) for f in BELEGFELDER}


def _belegwerte(con, werte):
    neu, fehler = {}, {}
    for k, v in werte.items():
        if v is None:
            continue
        if k not in BELEG_API:
            fehler[k] = "kein Belegfeld"
        elif k == "art":
            if v not in REGELN:
                fehler[k] = "unbekannte Buchungsart"
            neu[k] = v
        elif k == "herkunft":
            neu[k] = v
        else:
            try:
                neu[FELDER[k][0]] = _wert(con, k, v)
            except ValueError as e:
                fehler[k] = str(e)
    if fehler:
        raise Regelverstoss("Belegwerte unvollständig oder falsch.", fehler)
    return neu


def _links(con, bid):
    """Noch wirksame Verknüpfungen (Korrekturen beleg_verknuepft) einer Buchung, älteste zuerst."""
    return [dict(r) for r in con.execute("""SELECT * FROM korrektur k WHERE buchung_id = ? AND feld = 'beleg_verknuepft'
            AND nimmt_zurueck IS NULL AND NOT EXISTS (SELECT 1 FROM korrektur r WHERE r.nimmt_zurueck = k.id) ORDER BY id""", (bid,))]


def _rollen(con, bid):
    return [r[0] for r in con.execute("SELECT rolle FROM beleg_bezug WHERE buchung_id = ? AND rolle IN ('haupt','teil')", (bid,))]


def _zusammen(teile):
    """Teilausführungen -> eine Buchung: Summen, früheste Ausführung, Mischkurs. Der Mischkurs bleibt in
    Kurswährung und Einheit des Belegs: mit Stück gewichtetes Mittel der gedruckten Kurse."""
    aus = dict(teile[-1])
    for f in SUMMEN:
        werte = [t.get(f) for t in teile]
        aus[f] = None if all(w is None for w in werte) else sum(w or 0 for w in werte)
    erste = min(teile, key=lambda t: (t.get("datum") or "", t.get("zeit") or ""))
    aus["datum"], aus["zeit"] = erste.get("datum"), erste.get("zeit")
    if all(t.get("kurs") and t.get("stueck_e6") for t in teile) and len({t.get("kurs_waehrung") for t in teile}) == 1:
        aus["kurs"] = round(sum(t["kurs"] * t["stueck_e6"] for t in teile) / aus["stueck_e6"], 6)
    elif aus.get("brutto_ct") is not None and aus.get("stueck_e6") and all(t.get("einheit", "stueck") == "stueck" and
                                                                          t.get("kurs_waehrung") in (None, "EUR") for t in teile):
        aus["kurs"] = round(aus["brutto_ct"] * 10**4 / aus["stueck_e6"], 6)
    else:
        aus.pop("kurs", None)
    return {k: v for k, v in aus.items() if v is not None}


def _passend(z, art, papier_id, was, art_wechsel=False):
    """Richtung, Vergleichsgruppe und Papier müssen zur Handeingabe passen. art_wechsel: andere Art derselben
    Geldrichtung erlaubt (Prüfantwort „gleich“ auf einen Treffer `andere_art`)."""
    geld = ("ertrag", "konto")
    if art_wechsel and (richtung(art) == richtung(z["art"]) or (richtung(art) in geld and richtung(z["art"]) in geld)):
        pass
    elif richtung(art) != richtung(z["art"]) or gruppe(art) != gruppe(z["art"]):
        raise Regelverstoss(f"{was} hat eine andere Richtung oder Art.", {"art": "passt nicht zur Buchung von Hand"})
    if papier_id != z["papier_id"]:
        raise Regelverstoss(f"{was} betrifft ein anderes Papier.", {"isin": "anderes Papier"})


def verknuepfen(con, buchung_id, dokument_id, werte, rolle="haupt", *, weitere_hand=(), extrakt_id=None, position=None,
                grund="automatisch", papier_wechsel=False, art_wechsel=False) -> dict:
    """Beleg an Handeingabe (auch Dateiimport, Altbestand) hängen. werte: Belegfelder in API-Form, auch isin, gegen_isin,
    verh_z/verh_n. rolle teil: Werte gelten erst, wenn die Stückzahl der Handeingabe erreicht ist. rolle bestaetigung:
    nur Bezug. weitere_hand: Handeingaben, die in dieser aufgehen (n:1). Andere Richtung, Gruppe oder anderes Papier: 422;
    ein anderes Papier nur mit papier_wechsel=True (vom Nutzer bestätigter Tippfehler beim Papier), eine andere Art derselben Geldrichtung nur mit
    art_wechsel=True (Antwort „gleich“ auf `andere_art`). Neuer Überverkauf: Konflikt.
    Gibt {aenderungen: [{buchung_id, feld, alt, neu}], abgeloeste_korrekturen: [id]}."""
    def fn(c):
        z = _zeile(c, buchung_id)
        if not c.execute("SELECT 1 FROM dokument WHERE id = ?", (dokument_id,)).fetchone():
            raise NichtGefunden("Dokument nicht gefunden")
        if rolle == "bestaetigung":
            bezug_anlegen(c, buchung_id, dokument_id, rolle, extrakt_id, position)
            return {"aenderungen": [], "abgeloeste_korrekturen": []}
        if rolle not in ("haupt", "teil"):
            raise Regelverstoss("Rolle haupt, teil oder bestaetigung.", {"rolle": "unbekannt"})
        rollen = _rollen(c, buchung_id)
        if z["quelle"] not in KANDIDAT_QUELLEN or not z["aktiv"] or "haupt" in rollen or (rollen and rolle != "teil"):
            raise Konflikt("Einen Beleg nimmt nur eine Buchung von Hand an, die noch keinen hat und mitzählt.", grund="kein_kandidat")
        neu = _belegwerte(c, werte)
        art, papier = neu.get("art", z["art"]), neu.get("papier_id", z["papier_id"])
        _passend(z, art, z["papier_id"] if papier_wechsel else papier, "Der Beleg", art_wechsel)
        weitere = [_zeile(c, h) for h in weitere_hand]
        if any(h["quelle"] not in KANDIDAT_QUELLEN or not h["aktiv"] or _rollen(c, h["id"]) or h["id"] == buchung_id for h in weitere):
            raise Konflikt("Nur Buchungen von Hand ohne Beleg, die mitzählen, gehen in einer Buchung auf.", grund="kein_kandidat")
        for h in weitere:
            _passend(z, h["art"], h["papier_id"], "Eine weitere Buchung von Hand")
        vorher = ueberverkauf(c)
        if art in ZUGANG:
            if neu.get("netto_ct") is not None or neu.get("brutto_ct") is not None:   # Betrag vom Beleg: seine Quelle gilt
                neu.setdefault("einstand_quelle", "abrechnung")
            if "art" in neu:
                neu["herkunft"] = art
        if art in STEUERARTEN and {"netto_ct", "brutto_ct", "steuern_ct"} & set(neu):   # wie beim Anlegen
            satz, fehler = steuersatz(art, neu.get("netto_ct", z["netto_ct"]), neu.get("brutto_ct"), neu.get("steuern_ct"), neu.get("gebuehren_ct", 0))
            if fehler:
                raise Regelverstoss("Belegwerte unvollständig oder falsch.", fehler)
            neu.update(satz or {})
        if rolle == "haupt" and {"brutto_ct", "netto_ct"} & set(neu):   # Beleg nennt Kosten immer: fehlt eine, ist sie 0
            for f in ("gebuehren_ct", "steuern_ct", "stueckzinsen_ct"):
                neu.setdefault(f, 0)
        anwenden = neu
        if rolle == "teil":
            if not z["stueck_e6"] or not neu.get("stueck_e6"):
                raise Regelverstoss("Teilbelege gibt es nur mit Stückzahl.", {"stueck": "Pflichtfeld bei Rolle teil"})
            teile = [json.loads(k["wert_neu"])["werte"] for k in _links(c, buchung_id)] + [neu]
            summe = sum(t.get("stueck_e6") or 0 for t in teile)
            if summe > z["stueck_e6"]:
                raise Konflikt("Die Teile ergeben mehr Stück als die Buchung von Hand.", grund="zu_viele_stuecke")
            anwenden = _zusammen(teile) if summe == z["stueck_e6"] else {}
        angewandt = bool(anwenden)
        # Geldsatz mit allen genannten Belegfeldern, erst danach Unverändertes streichen
        anwenden = {**anwenden, **{k: v for k, v in geldsatz(anwenden.get("art", z["art"]), z, anwenden).items() if k not in anwenden}}
        anwenden = {k: v for k, v in anwenden.items() if v != z[k]}
        abgeloest = [r[0] for r in c.execute(f"""SELECT id FROM korrektur k WHERE buchung_id = ? AND nimmt_zurueck IS NULL
                AND feld IN ({','.join('?' * len(anwenden))}) AND NOT EXISTS (SELECT 1 FROM korrektur r WHERE r.nimmt_zurueck = k.id)
                ORDER BY id""", (buchung_id, *anwenden))] if anwenden else []
        _setze(c, "buchung", buchung_id, anwenden)
        bezug_anlegen(c, buchung_id, dokument_id, rolle, extrakt_id, position)
        _korrektur(c, "beleg_verknuepft", {f: z[f] for f in BELEGFELDER},
                   {"dokumente": [dokument_id], "rolle": rolle, "werte": neu, "weitere": [h["id"] for h in weitere], "angewandt": angewandt},
                   grund, buchung_id=buchung_id)
        for h in weitere:
            _setze(c, "buchung", h["id"], {"aktiv": 0, "ersetzt_durch": buchung_id})
            _korrektur(c, "ersetzt_durch", None, buchung_id, grund, buchung_id=h["id"])
        kein_neuer_ueberverkauf(c, vorher)
        return {"aenderungen": [{"buchung_id": buchung_id, "feld": SPALTE_ZU_API.get(f, f), "alt": _api_wert(f, z[f]),
                                 "neu": _api_wert(f, v)} for f, v in anwenden.items()],
                "abgeloeste_korrekturen": abgeloest}
    return db.schreibe(con, fn)


VOR_LOESEN = []      # Prüfungen anderer Teile (c, buchung_id, dokument_id); dürfen mit Konflikt ablehnen (Einlesen)


def loesen(con, buchung_id, dokument_id, grund=None):
    """Verknüpfung lösen: Handwerte zurück (ältester Schnappschuss), alle Bezüge der Buchung zu diesem Dokument weg,
    für den Beleg ein Prüfpunkt doppelt_verdacht/geloest, die mit diesem Beleg aufgegangenen Handeingaben leben wieder
    auf. Reine Bestätigung: nur Bezug weg. Buchung, die vom Beleg selbst stammt: Konflikt 'importbuchung'.
    Spätere Korrektur an einem Belegfeld -> Konflikt 'spaetere_korrektur'."""
    grund = grund_text(grund, "Verknüpfung gelöst")

    def fn(c):
        z = _zeile(c, buchung_id)
        rollen = [r[0] for r in c.execute("SELECT rolle FROM beleg_bezug WHERE buchung_id = ? AND dokument_id = ?",
                                          (buchung_id, dokument_id))]
        if not rollen:
            raise NichtGefunden("Beleg hängt nicht an dieser Buchung")
        for pruefung in VOR_LOESEN:
            pruefung(c, buchung_id, dokument_id)
        if set(rollen) == {"bestaetigung"}:
            c.execute("DELETE FROM beleg_bezug WHERE buchung_id = ? AND dokument_id = ?", (buchung_id, dokument_id))
            return
        links = _links(c, buchung_id)
        k = next((k for k in links if dokument_id in json.loads(k["wert_neu"])["dokumente"]), None)
        if k is None:
            raise Konflikt("Die Buchung stammt aus diesem Beleg; es gibt keine Handwerte zum Zurückholen.", grund="importbuchung")
        hand, vom_beleg = json.loads(links[0]["wert_alt"]), [json.loads(x["wert_neu"])["werte"] for x in links]
        for f in ("papier_id", "gegen_papier_id"):
            if all(w.get(f) in (None, hand.get(f)) for w in vom_beleg):      # der Beleg hat das Papier nicht geändert: Es bleibt, wo es jetzt ist
                hand.pop(f, None)
            else:
                nicht_zusammengefuehrt(c, z[f], hand.get(f))
                nicht_getrennt(c, hand.get(f), links[0]["id"])
        # was beim Zusammenführen und Trennen von Papieren mitging, hat niemand an dieser Buchung geändert
        spaeter = c.execute(f"""SELECT max(id) FROM korrektur k WHERE buchung_id = ? AND id > ? AND nimmt_zurueck IS NULL
                AND NOT EXISTS (SELECT 1 FROM korrektur h WHERE h.id = k.zu_korrektur AND h.feld = 'kennung') AND grund NOT IN ({','.join('?' * len(NEUPRUEFUNG))}) AND feld IN ({','.join('?' * len(BELEGFELDER))}) AND NOT EXISTS (SELECT 1 FROM korrektur r WHERE r.nimmt_zurueck = k.id)""",
                            (buchung_id, links[0]["id"], *NEUPRUEFUNG, *BELEGFELDER)).fetchone()[0]
        if spaeter:
            raise Konflikt("Seit der Beleg zugeordnet ist, wurde ein Belegwert geändert; erst diese Korrektur zurücknehmen.",
                           grund="spaetere_korrektur", korrektur_id=spaeter)
        vorher = ueberverkauf(c)
        if hand.get("art") in STEUERARTEN and hand["netto_ct"] and hand["brutto_ct"] == hand["netto_ct"] and not hand["steuern_ct"]:
            hand.update(brutto_ct=0, steuern_ct=-hand["netto_ct"] - (hand["gebuehren_ct"] or 0))   # Handwert von früher: vor Steuern 0
        _setze(c, "buchung", buchung_id, {f: v for f, v in hand.items() if v != z[f]})
        c.execute("DELETE FROM beleg_bezug WHERE buchung_id = ? AND dokument_id = ?", (buchung_id, dokument_id))
        c.execute("UPDATE beleg_schluessel SET buchung_id = NULL WHERE dokument_id = ?", (dokument_id,))
        c.execute("UPDATE dokument SET zustand = 'pruefung' WHERE id = ?", (dokument_id,))
        c.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, dokument_id, buchung_id, papier_id, text)
                     VALUES ('doppelt_verdacht', 'geloest', ?, ?, ?, ?, 'Verknüpfung gelöst: weiterer Vorgang oder andere Buchung?')""",
                  (f"geloest:{k['id']}:{dokument_id}", dokument_id, buchung_id, z["papier_id"]))
        _korrektur(c, "beleg_verknuepft", json.loads(k["wert_neu"]), hand, grund, buchung_id=buchung_id, nimmt_zurueck=k["id"])
        for h in json.loads(k["wert_neu"]).get("weitere", []):   # keine Buchung bleibt inaktiv zurück
            k2 = c.execute("SELECT max(id) FROM korrektur WHERE buchung_id = ? AND feld = 'ersetzt_durch'", (h,)).fetchone()[0]
            _setze(c, "buchung", h, {"aktiv": 1, "ersetzt_durch": None})
            _korrektur(c, "ersetzt_durch", buchung_id, None, grund, buchung_id=h, nimmt_zurueck=k2)
        kein_neuer_ueberverkauf(c, vorher)
    return db.schreibe(con, fn)
