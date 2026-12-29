"""Formen der Antworten: welche Felder ein KI-Programm sieht und von welcher Sorte sie sind (filter.py). Was hier nicht steht, geht
nicht hinaus. Dazu die kleinen Umformungen, die mehrere Werkzeuge brauchen."""
import hashlib
import hmac
import json

from lotwise.einlesen import depots, sammelweg, schluessel
from lotwise.ki.filter import D, G, K, N, T, W, Je, kennung

GELD = ("stueck", "brutto", "stueckzinsen", "gebuehren", "steuern", "netto", "betrag_fw_brutto", "betrag_fw_netto")
WERTE_BUCHUNG = {**{k: K for k in ("depot", "art", "isin", "datum", "zeit", "ex_tag", "kaufdatum", "datum_von", "datum_bis", "einheit", "kurs", "kurs_waehrung",
                                    "devisenkurs", "waehrung_fw", "fx_quelle", "einstand_quelle", "herkunft", "unterart", "verh_z", "verh_n",
                                    "gegen_isin", "gehoert_zu", "storno_von", "beleg_erwartet")}, **{k: G for k in GELD}}
BUCHUNG = {**WERTE_BUCHUNG, "id": K, "name": N, "quelle": K, "aktiv": K, "ersetzt_durch": K, "stapel_id": K, "selbst_gebucht": K,
           "belege": [{"dokument_id": K, "rolle": K}], "korrekturen": K}
KONTOBUCHUNG = {**{k: K for k in ("id", "art", "datum", "waehrung", "aktiv")}, "betrag": G, "bankkonto": D, "notiz": D}      # Einzahlung, Auszahlung
STAMMDATEN = {**{k: K for k in ("isin", "art", "anlageklasse", "waehrung", "kursquelle")}, **{k: W for k in ("wkn", "land", "branche", "symbol", "boerse")}}
PAPIER = {**STAMMDATEN,
          "name": N, "bankname": N, "basiswert": N, "bestand": G, "kursstand": {"datum": K, "quelle": K}, "kurs_veraltet": K, "ungeprueft": K}
VERMERK = {"zugang": D, "werkzeug": K, "zeit": K, "neu": K}
KORREKTUR = {"id": K, "buchung_id": K, "isin": K, "feld": K, "alt": W, "neu": W, "betrag_alt": G, "betrag_neu": G, "text_alt": D, "text_neu": D,
             "grund": D, "nimmt_zurueck": K, "zurueckgenommen_durch": K, "erstellt": K}
TEXTFELDER = ("notiz", "name", "bankname", "basiswert")
UMSATZ = {"position": K, "buchungstag": K, "valuta": K, "betrag": G, "waehrung": K, "kategorie": K, "stueck": G, "isin": K, "wkn": K, "name": N,
          "vorgang": D}
WERTE = {"buchung": WERTE_BUCHUNG, "netto": G, "kurs": K, "isin": K, "wkn": K, "typ": K, "buchung_id": K, "buchung_ids": [K], "dokument_id": K,
         "depot": K, "name": D, "papier": PAPIER, "trotzdem": K, "bewegung": K}
VORSCHLAG = {"vorschlag": K, "titel": T, "antwort": K, "werte": WERTE, "fehlt": [K], "hinweis": T, "einklick": K, "empfohlen": K, "geschaetzt": [K],
             "bucht": WERTE_BUCHUNG, "zu": {"art": K, "datum": K, "stueck": G, "netto": G, "beleg": K, "weicht_ab": [K]}}
# Eine Angabe aus Quelle oder Eintrag einer Frage: Ihr Wert steht je nach Art in einem eigenen Feld, damit jede Art ihre Sorte hat
ANGABE = {"feld": K, "typ": K, "wert": K, "betrag": G, "name": N, "vorgang": D, "text": D, "waehrung": K, "abweichend": K, "grund": T, "bezeichnung": D}
BELEGE = [{"id": K, "dateiname": D}]
# Was Lotwise von selbst getan hat (einlesen/von_selbst.py), und der Aufruf, der es zurücknimmt: für alle fünf Arten hier
SELBST = {"art": K, "depot": K, "papier": K, "buchung": K, "rueckweg": {"werkzeug": K, "eingaben": {"buchung_id": K, "frage_ids": [K], "papier": K}, "fehlt": [K], "hinweis": T}}
# Der Text einer Frage ist von Lotwise, nennt aber manchmal den Namen eines Papiers mitten im Satz
FRAGE_KURZ = {"id": K, "art": K, "unterart": K, "bereich": K, "text": D, "isin": K, "name": N, "dokument_id": K, "buchung_id": K, "erstellt": K,
              "wartet": K, "antworten": [K], "einklick": K, "selbst": SELBST}
FRAGE = {**FRAGE_KURZ, "status": K, "loesung": K, "erledigt": K, "wartet_auf": T, "wartet_beleg": {"dokument_id": K, "frage_id": K, "antwort_noetig": K}, "depot": K, "depots": [{"id": K, "name": D}], "depot_hinweis": D,
         "wieder_offen": {"am": K, "grund": D}, "ki": VERMERK, "vorschlaege": [VORSCHLAG],
         "quelle": {"art": K, "dokumente": BELEGE, "angaben": [ANGABE]}, "eintrag": {"eintraege": [{"art": K, "buchung_id": K, "dokumente": BELEGE, "angaben": [ANGABE]}], "weitere": K},
         "eigene": [{"antwort": K, "feld": K, "typ": K}],
         "daten": {**{k: K for k in ("isin", "wkn", "stammpapier", "waehrung", "tag", "depot", "datum", "datum_von", "datum_bis", "stichtag", "von",
                                     "bis", "anzahl", "position", "nummer", "konto", "ursache", "z", "n", "anschaffung")}, "quelle": T, "kennung": W,
                   "stichtage": [K], "bank": G, "app": G, "stueck": G, "bankname": N, "name": N, "grund": T, "gruende": [D], "felder": Je(T),
                   "kontobuchung": K, "buchungstag": K, "betrag": G, "art": K, "bankkonto_name": D, "ziel_name": D,
                   "kandidaten": [{"buchung_id": K, "stufe": K}],
                   "zeilen": [{"dokument_id": K, "position": K, "bewegung": K, "buchungstag": K, "betrag": G, "waehrung": K}], "buchungen": [K], "belege": [K],
                   "umsatz": UMSATZ, "buchung": WERTE_BUCHUNG, "proben": [{"name": T, "soll": G, "ist": G, "ok": K}],
                   "herkunft": {"symbol": W, "namen": [N], "boerse": W},
                   "selbst": {"davor": K, "danach": K, "dokument": K}}}


def kennzeichen(app, vorschlag) -> str:
    """Kennzeichen eines Vorschlags: ändert er sich, passt es nicht mehr, und nichts wird gebucht. Mit einem Geheimnis dieses
    Starts gebildet, damit sich daraus kein verborgener Betrag errechnen lässt."""
    return kennung(hmac.new(app.state.ki_geheim, sammelweg._pruef(vorschlag).encode(), hashlib.sha256).digest()[:6])


def vorschlaege(app, p):
    return [{**v, "vorschlag": kennzeichen(app, v)} for v in p.get("vorschlaege") or []]


def namen(con) -> dict:
    return dict(con.execute("SELECT isin, name FROM papier").fetchall())


def _angaben(x):
    """Quelle oder Eintrag mit jedem Wert unter dem Namen seiner Sorte."""
    def eine(a):
        typ, feld = a["typ"], a["feld"]
        if a.get("privat") and a["wert"] is not None:          # den Text privater Zahlungen gibt es im KI-Zugang nicht
            a = {**a, "wert": None, "grund": "nur auf dem Kontoauszug zu lesen"}
        unter = "betrag" if typ in ("betrag", "stueck") else "wert" if typ != "text" else "name" if feld in ("name", "anrecht", "zuordnung") else "vorgang" if feld == "text" else "text"
        return {**{k: v for k, v in a.items() if k != "wert"}, unter: a["wert"]}
    return {**x, "angaben": [eine(a) for a in x["angaben"]]}


def frage(ruf, p, namen_) -> dict:
    """Prüfpunkt (als_api) für `frage`: gleiche Form für alle Arten, Umsatztext nur bei Wertpapierzeilen."""
    d = dict(p.get("daten") or {})
    d["kandidaten"] = [k if isinstance(k, dict) else {"buchung_id": k} for k in d.get("kandidaten") or []]
    d["zeilen"] = [z if isinstance(z, dict) else {"dokument_id": z[0], "position": z[1]} for z in d.get("zeilen") or []]
    if isinstance(d.get("umsatz"), dict) and not schluessel.relevant(d["umsatz"]):
        d["umsatz"] = {k: v for k, v in d["umsatz"].items() if k not in ("vorgang", "name")}
    if p.get("quelle"):
        p = {**p, "quelle": _angaben(p["quelle"]), "eintrag": {**p["eintrag"], "eintraege": [_angaben(e) for e in p["eintrag"]["eintraege"]]}}
    return {**p, "selbst": selbst(ruf, p), "name": namen_.get(p.get("isin")), "daten": {k: v for k, v in d.items() if v not in (None, [], {})},
            "vorschlaege": vorschlaege(ruf.app, p), "einklick": sammelweg._sicherer(p) is not None}


_WER = "zurücknehmen kann es der Mensch in der Oberfläche oder ein Schlüssel mit dem Recht für Schritte ohne Rückweg."
NUR_MIT_RECHT = "Das {} hat Lotwise von selbst zugeordnet; " + _WER
IGNORIERT_NUR_MIT_RECHT = "Die Nummer dieses {}s wird nicht verwendet; " + _WER
NUR_MENSCH = "Zurücknehmen kann das nur der Mensch in Lotwise, unter Belege bei den erledigten Fragen."


def selbst(ruf, p) -> dict | None:
    """`selbst` einer Frage mit dem Werkzeug, das es zurücknimmt, wenn dieser Schlüssel das darf; sonst steht dort, dass nur der Mensch es kann.
    Gebuchtes geht nur über die Buchung zurück: Dort bestätigt es der Mensch."""
    s = p.get("selbst")
    if not s:
        return None
    hinweis = NUR_MIT_RECHT.format(s["art"].capitalize()) if s["art"] in ("depot", "konto") and not ruf.zugang.ohne_rueckweg else \
        NUR_MENSCH if ruf.zugang.recht != "schreiben" else None
    if hinweis:
        return {**s, "rueckweg": {"werkzeug": None, "eingaben": {}, "fehlt": [], "hinweis": hinweis}}
    if s.get("buchung"):
        weg = {"werkzeug": "buchung_ausser_kraft", "eingaben": {"buchung_id": s["buchung"]}, "fehlt": ["grund"]}
    elif s["art"] == "papier":
        weg = {"werkzeug": "papier_zusammenfuehren", "eingaben": {"papier": s["papier"]}, "fehlt": ["mit", "grund"]}
    else:
        weg = {"werkzeug": "frage_wieder_oeffnen", "eingaben": {"frage_ids": [p["id"]]}, "fehlt": []}
    return {**s, "rueckweg": weg}


def korrektur(k) -> dict:
    """Korrektur mit Werten nach Sorte: Betrag und Stückzahl getrennt von Texten und dem Rest."""
    art = "betrag_" if k["feld"] in GELD else "text_" if k["feld"] in TEXTFELDER else ""
    aus = {f: k[f] for f in ("id", "buchung_id", "isin", "feld", "grund", "nimmt_zurueck", "zurueckgenommen_durch", "erstellt")}
    return {**aus, f"{art}alt": _einfach(k["wert_alt"]), f"{art}neu": _einfach(k["wert_neu"])}


def _einfach(w):
    return w.get("kennung", json.dumps(sorted(w))) if isinstance(w, dict) else w


def nummer(roh):
    return depots.maskiert(roh) if roh else None
