"""Schreibende Werkzeuge. Jedes geht über denselben Weg wie die Oberfläche (dieselben Funktionen, dieselben Prüfungen) und über
rahmen.schreibend: Schreibsperre des Kontos, Protokoll, Probelauf, Nachlauf der wartenden Belege. Was die Oberfläche vor dem Speichern
fragt (ähnliche Buchung, Kurs weit weg vom letzten), lehnt das Werkzeug ab, bis die Eingabe es ausdrücklich bestätigt."""
import base64
import binascii
import contextlib
import io
import json
import threading
import time
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, create_model

from lotwise import db, plaetze
from lotwise.einlesen import (annahme, bewegungen, depots, antworten as aw, datei_gesamt, formular, kontobuchungen, papier_selbst, pruefliste as fragen, sammelweg,
                              stapel, von_selbst)
from lotwise.kern import buchen
from lotwise.kern.ableitung import ZUGANG
from lotwise.kern.regeln import AUSWAHL, FELDER, REGELN
from lotwise.ki import dateien, folgen, formen as fo, rahmen
from lotwise.ki.lesen import AB, ANZAHL, TAG, papier_nr
from lotwise.ki.rahmen import D, F, FEHLER_FORM, G, K, N, SEITE_FORM, SEITE_VORGABE, T, W, Fehler, Je, Konflikt, NichtGefunden, Regelverstoss, seite, stand_gilt, werkzeug
from lotwise.kurse import quellen, reihen

BELEGE_S, SAMMEL_S = 1.5, 1.5       # so lange nimmt ein Aufruf weitere Belege oder Vorschläge dazu; solange wartet die Oberfläche beim Speichern
GRUND = Annotated[str, Field(min_length=3, max_length=500, description="Warum, in einem Satz für den Menschen; steht im Verlauf")]
PROBE = Annotated[bool, Field(description="true: nur zeigen, was geschähe; ändert nichts")]
STAND = Annotated[int | None, Field(description="Datenstand, auf dem der Plan beruht; hat sich seitdem etwas geändert, wird abgelehnt")]
BESTAETIGT = Annotated[bool, Field(description="true erst, wenn der Mensch diesem Schritt zugestimmt hat")]
IDS = Annotated[list[int], Field(min_length=1, max_length=100)]
GRENZE_BASE64 = 256 * 1024
WEIT_WEG = 0.2                       # ab dieser Abweichung vom nächsten Kurs warnt auch die Oberfläche


class _Streng(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _feld(name, typ, text):
    art = {"betrag": float | str, "stueck": float | str, "zahl": float, "buchung": int, "ja_nein": bool}.get(typ, str)
    if typ == "auswahl":
        art = Literal[tuple(AUSWAHL[name])]
    return (Annotated[art | None, Field(description=text + (", in Euro" if name in ("brutto", "stueckzinsen", "gebuehren", "steuern", "netto") else ""))], None)


Felder = create_model("Felder", __base__=_Streng, **{k: _feld(k, typ, text) for k, (_, typ, text) in FELDER.items()})
Buchung = create_model("Buchung", __base__=Felder, art=(Literal[tuple(REGELN)] | None, None),
                       depot=(Annotated[str | None, Field(description="Kennung aus `depots`; Pflicht bei mehreren Depots")], None))


class Stammdaten(_Streng):
    name: str | None = None
    wkn: str | None = None
    land: str | None = None
    art: Annotated[str | None, Field(description="Aktie, Fonds, ETF, Anleihe …; ein falscher Wert nennt die erlaubten")] = None
    anlageklasse: str | None = None
    branche: str | None = None
    basiswert: str | None = None
    waehrung: Annotated[str | None, Field(description="Handelswährung, z. B. EUR")] = None
    kursquelle: Literal["yahoo", "bank", "hand"] | None = None
    symbol: Annotated[str | None, Field(description="Kurssymbol bei Yahoo; Pflicht bei kursquelle yahoo")] = None
    boerse: str | None = None
    notiz: str | None = None


class Papier(Stammdaten):
    isin: str | None = None
    bankname: str | None = None


class Werte(_Streng):
    buchung: Buchung | None = None
    papier: Papier | None = None
    isin: Annotated[str | None, Field(description="vorhandenes Papier (kennung_von, anderes_papier)")] = None
    typ: Literal["isin", "wkn", "symbol", "anrecht", "name"] | None = None
    buchung_id: int | None = None
    buchung_ids: list[int] | None = None
    dokument_id: int | None = None
    depot: str | None = None
    name: str | None = None
    netto: Annotated[float | str | None, Field(description="Kaufpreis, Erlös oder Betrag in Euro, ohne Vorzeichen (wert, wert_ea, betrag)")] = None
    datum: Annotated[str | None, Field(description="Tag als JJJJ-MM-TT (anderer_tag)")] = None
    kurs: float | None = None
    tag: Annotated[str | None, Field(description="Tag des Kurses als JJJJ-MM-TT (handkurs); ohne ihn gilt der Tag der Frage")] = None
    bankkurse: bool | None = None
    position_alt: int | None = None
    zeilen: list[list[int]] | None = None
    trotzdem: bool | None = None
    bewegung: Annotated[int | None, Field(description="Zahlung auf dem Kontoauszug, aus `zeilen` der Frage")] = None
    getrennt: Annotated[bool | None, Field(description="bei `dieselbe` auf einem anderen Bankkonto: true lässt die Bankkonten getrennt")] = None


def ohne_betraege(ruf, werte):
    """Ein Zugang ohne Beträge gibt auch keine ein und leert keine (null); ein Kurs je Stück ist keiner."""
    if ruf.sichtbar:
        return
    def suche(x):
        if isinstance(x, dict):
            return [k for k, v in x.items() if k in fo.GELD] + [f for v in x.values() for f in suche(v)]
        return [f for v in x for f in suche(v)] if isinstance(x, list) else []
    if felder := suche(werte):
        raise Konflikt("Dieser Zugang sieht keine Beträge und Stückzahlen und kann deshalb auch keine eintragen. Das macht der Mensch in Lotwise.",
                       {f: "nur mit sichtbaren Beträgen" for f in felder}, grund="betraege_verborgen")


def keine_datei_mit_betraegen(ruf):
    if not ruf.sichtbar:
        raise Konflikt("Dieser Zugang sieht keine Beträge; eine solche Datei besteht daraus. Der Mensch liest sie in Lotwise ein.",
                       grund="betraege_verborgen")


def _nicht_warten():
    """Die übrigen wartenden Belege bleiben, wo sie sind (`belege_wartend` nennt ihre Zahl); echt nimmt sie der Nachlauf."""


def _antworten(ruf, frage_id, antwort, werte, grund):
    from lotwise.web import routen_pruefliste
    if ruf.probe:
        return aw.antworten(ruf.con, frage_id, antwort, werte, grund, danach=_nicht_warten)
    return routen_pruefliste.antworten_(frage_id, {"antwort": antwort, "werte": werte, "grund": grund}, ruf.con)


def _json(antwort):
    return antwort if isinstance(antwort, dict) else json.loads(antwort.body)


ERGEBNISSE = [{"frage_id": K, "ok": K, "schon": K, "geaendert": K, "buchungen": [K], "fehler": FEHLER_FORM}]


def _ergebnisse(ruf, r):
    return [{**{k: v for k, v in e.items() if k != "id" and not (ruf.probe and k == "buchungen")}, "frage_id": e["id"]} for e in r]


# --- Prüfliste ---

def _nicht_schon_gebucht(con, frage_id, werte):
    """Die Antwort „von Hand“ bucht ohne weiteren Vergleich; steht derselbe Vorgang schon im Depot, entscheidet der Mensch."""
    from lotwise.web import routen_buchungen
    buchung = formular.mit_depot(con, fragen.zeile(con, frage_id), werte)["buchung"]
    if gleich := [t["buchung_id"] for t in buchen.pruefe(con, routen_buchungen._hand(buchung), reihen.kurs_eur(con)).treffer if t["stufe"] == "passt"]:
        raise Konflikt("Dieser Vorgang steht schon im Depot: " + ", ".join(map(str, gleich[:10])) + ". Es ist nichts geschehen.", grund="aehnliche_buchung",
                       hilfe="Sieh dir die Buchung an. Ist es wirklich ein weiterer Vorgang, trägt ihn der Mensch in Lotwise ein.")


@werkzeug("Frage beantworten", {**folgen.FORM, "frage": {"id": K, "status": K, "loesung": K, "text": D}}, schreibt=True, eingreifend=True)
def frage_beantworten(ruf, frage_id: int, grund: GRUND,
                      vorschlag: Annotated[str | None, Field(max_length=40, description="Kennzeichen eines Vorschlags aus `frage`")] = None,
                      antwort: Annotated[str | None, Field(max_length=40, description="eine der `antworten` aus `frage` oder eine Antwort aus `eigene`, mit ihrem `feld` in `werte`")] = None,
                      werte: Werte | None = None, bestaetigt: BESTAETIGT = False, probe: PROBE = False, datenstand: STAND = None):
    """Eine Frage der Prüfliste beantworten (answer question). Entweder `vorschlag` (Kennzeichen aus `frage`; hat er `fehlt`, ergänze diese Felder
    in `werte`) oder `antwort` mit `werte`. Welche Werte eine Antwort braucht, steht in `anleitung` (Thema pruefliste). Lies die Frage
    vorher mit `frage`. Weißt du einen Wert nicht aus einem Beleg oder vom Menschen, frag ihn; erfinde nichts. Antworten ohne Rückweg
    (quittieren, ein Papier anlegen, eine Nummer zuordnen und andere) verlangen `bestaetigt` und das Recht dafür am Zugangsschlüssel. Viele gleichartige Fragen beantworten die Sammelwerkzeuge schneller."""
    con, werte = ruf.con, werte or {}
    ohne_betraege(ruf, werte)
    if (vorschlag is None) == (antwort is None):
        raise Regelverstoss("Entweder vorschlag oder antwort angeben.", {"vorschlag": "oder antwort"})
    if vorschlag is not None:
        p = fragen.als_api(con, fragen.zeile(con, frage_id))
        v = next((v for v in fo.vorschlaege(ruf.app, p) if v["vorschlag"] == vorschlag), None)
        if v is None:
            raise Konflikt("Diesen Vorschlag gibt es so nicht mehr. Lies die Frage neu.", {"vorschlag": "unbekannt oder geändert"}, grund="vorschlag_geaendert")
        antwort, eigene, werte = v["antwort"], werte, {**(v["werte"] or {}), **werte}
        if "buchung" in eigene:
            werte["buchung"] = {**((v["werte"] or {}).get("buchung") or {}), **eigene["buchung"]}
    if antwort == "von_hand" and isinstance(werte.get("buchung"), dict):
        _nicht_schon_gebucht(con, frage_id, werte)
    r = _antworten(ruf, frage_id, antwort, werte or None, grund)
    aus = {"frage": {k: r["pruefpunkt"].get(k) for k in ("id", "status", "loesung", "text")}}
    hinweise = [r.get("hinweis"), "Eine Zuordnung ändert der Mensch unter Einstellungen, Depots." if antwort in ("depot_neu", "depot_zu") else None]
    return {**aus, **({"hinweis": " ".join(h for h in hinweise if h)} if any(hinweise) else {})}


class SichererVorschlag(_Streng):
    frage_id: int
    vorschlag: Annotated[str, Field(max_length=40, description="Kennzeichen aus `sammelfenster` (sicher)")]


@werkzeug("Sichere Vorschläge buchen", {**folgen.FORM, "ergebnisse": ERGEBNISSE, "offen_geblieben": [K]}, schreibt=True, eingreifend=True, wiederholbar=True)
def sichere_vorschlaege_buchen(ruf, vorschlaege: Annotated[list[SichererVorschlag], Field(min_length=1, max_length=50)], probe: PROBE = False,
                               datenstand: STAND = None):
    """Vorschläge buchen, die genau zum Bestand der Bank passen (batch booking), höchstens 50 je Aufruf. Hol sie mit `sammelfenster` (art = sicher)
    und zeig sie dem Menschen. Gebucht wird in der richtigen Reihenfolge, einer nach dem anderen; hat sich ein Vorschlag inzwischen
    geändert, bleibt er offen (`geaendert`). `offen_geblieben`: die Zeit reichte nicht, ruf mit diesen noch einmal auf."""
    con, pruef, weg = ruf.con, {}, []
    for v in vorschlaege:
        p = fragen.als_api(con, fragen.zeile(con, v["frage_id"]))
        s = sammelweg._sicherer(p) if p["status"] == "offen" else None
        if p["status"] == "offen" and (s is None or fo.kennzeichen(ruf.app, s) != v["vorschlag"]):
            weg.append({"id": p["id"], "ok": False, "geaendert": True})
        else:
            pruef[p["id"]] = sammelweg._pruef(s) if s else ""
    r = sammelweg.buchen(con, list(pruef), pruef, zeit_s=SAMMEL_S) if pruef else {"ergebnisse": []}
    return {"ergebnisse": _ergebnisse(ruf, r["ergebnisse"] + weg), "offen_geblieben": r.get("offen") or []}


@werkzeug("Splits buchen", {**folgen.FORM, "ergebnisse": ERGEBNISSE}, schreibt=True, eingreifend=True, wiederholbar=True)
def splits_buchen(ruf, frage_ids: IDS, probe: PROBE = False, datenstand: STAND = None):
    """Splits aus dem Kurslauf buchen (stock splits), höchstens 100 je Aufruf. Hol sie mit `sammelfenster` (art = splits); gebucht wird nur,
    was genau zu den Beständen der Bank passt (`passt`), der Rest bleibt offen und steht mit Begründung in `ergebnisse`."""
    from lotwise.web import routen_pruefliste
    return {"ergebnisse": _ergebnisse(ruf, routen_pruefliste.splits_buchen({"ids": frage_ids}, ruf.con)["ergebnisse"])}


class OffenesPapier(_Streng):
    frage_id: int
    papier: Papier


@werkzeug("Unbekannte Papiere anlegen", {**folgen.FORM, "ergebnisse": ERGEBNISSE}, schreibt=True, eingreifend=True, zerstoert=True, wiederholbar=True)
def offene_papiere_anlegen(ruf, papiere: Annotated[list[OffenesPapier], Field(min_length=1, max_length=25)], bestaetigt: BESTAETIGT = False,
                           probe: PROBE = False, datenstand: STAND = None):
    """Papiere anlegen, auf die Belege warten (unknown securities), höchstens 25 je Aufruf. Hol sie mit `sammelfenster` (art = papiere). ISIN, WKN und
    Bankname kennt Lotwise aus den Belegen; gib einen lesbaren Namen, Art, Land, Währung und das Kurssymbol an, soweit du sie sicher
    weißt. Steht dort `recht` mit `stammpapier`, leg nichts an, sondern beantworte die Frage mit kennung_von. Die wartenden Belege laufen
    danach im Hintergrund. Für ein Papier ohne offene Frage nimm `papier_anlegen`."""
    from lotwise.web import routen_pruefliste
    r = routen_pruefliste.papiere_anlegen({"papiere": [{"id": p["frage_id"], "papier": p["papier"]} for p in papiere]}, ruf.con)
    return {"ergebnisse": _ergebnisse(ruf, r["ergebnisse"]),
            "hinweis": "Ein angelegtes Papier bleibt; ohne Buchungen hat es keine Wirkung, seine Angaben ändert papier_aendern."}


class Zuordnung(_Streng):
    frage_id: int
    antwort: Literal["depot_neu", "depot_zu", "ignorieren"]
    depot: Annotated[str | None, Field(description="bei depot_zu: Kennung aus `depots`")] = None
    name: Annotated[str | None, Field(max_length=100, description="bei depot_neu: Name des neuen Depots")] = None


@werkzeug("Nummern zuordnen", {**folgen.FORM, "ergebnisse": ERGEBNISSE}, schreibt=True, eingreifend=True, zerstoert=True)
def nummern_zuordnen(ruf, zuordnungen: Annotated[list[Zuordnung], Field(min_length=1, max_length=25)], bestaetigt: BESTAETIGT = False,
                     probe: PROBE = False, datenstand: STAND = None):
    """Neue Depot- und Kontonummern der Bank einem Depot zuordnen (map account numbers), höchstens 25 je Aufruf. Hol sie mit `sammelfenster` (art =
    zuordnungen). Das ist immer der erste Schritt: vorher bucht kein Beleg dieser Nummer. Frag den Menschen, welche Nummer wohin gehört;
    `ignorieren` heißt, dass alle Belege dieser Nummer nie gebucht werden. Die Belege laufen danach im Hintergrund."""
    aus = []

    def alle(c):
        for z in zuordnungen:
            i = z["frage_id"]
            try:
                p = fragen.zeile(c, i)
                if p["unterart"] not in ("neues_depot", "neues_konto"):
                    raise Regelverstoss("Diese Frage fragt nicht nach einer Nummer.", {"frage_id": "falsche Art"})
                aw.antworten(c, i, z["antwort"], {k: z[k] for k in ("depot", "name") if z.get(k)}, None, danach=_nicht_warten)
                aus.append({"id": i, "ok": True})
            except Fehler as f:
                aus.append({"id": i, "ok": False, "fehler": f.als_json()["fehler"]})
        if any(x["ok"] for x in aus):
            annahme.vormerken(c)
    db.schreibe(ruf.con, alle)
    return {"ergebnisse": _ergebnisse(ruf, aus), "hinweis": "Eine Zuordnung ändert der Mensch unter Einstellungen, Depots"
                                                            + ("; Ignoriertes öffnet frage_wieder_oeffnen." if ruf.zugang.ohne_rueckweg else ".")}


@werkzeug("Schreiben ablegen", {**folgen.FORM, "ergebnisse": ERGEBNISSE}, schreibt=True, eingreifend=False, wiederholbar=True)
def schreiben_ablegen(ruf, frage_ids: IDS, probe: PROBE = False, datenstand: STAND = None):
    """Schreiben der Bank ohne Buchungsinhalt ablegen (file documents), höchstens 100 je Aufruf: Werbung, Bedingungen, Hinweise. Nur Fragen aus dem
    Bereich dateien der `pruefliste`; sieh vorher mit `beleg` nach, ob wirklich kein Kauf, Verkauf oder Ertrag darin steht. Die Dateien
    bleiben auffindbar, `frage_wieder_oeffnen` nimmt es zurück."""
    from lotwise.web import routen_pruefliste
    return {"ergebnisse": _ergebnisse(ruf, routen_pruefliste.ablegen({"ids": frage_ids}, ruf.con)["ergebnisse"])}


@werkzeug("Frage wieder öffnen", folgen.FORM, schreibt=True, eingreifend=True)
def frage_wieder_oeffnen(ruf, frage_ids: IDS, probe: PROBE = False, datenstand: STAND = None):
    """Ignorierte, abgelegte oder als erledigt markierte Fragen wieder öffnen (reopen, undo ignore). Ein Depot oder Konto, das
    Lotwise von selbst zugeordnet hat, und eine ignorierte Depot- oder Kontonummer gibt es nur mit dem Recht für Schritte ohne Rückweg frei. Ist etwas gebucht, geht das hier nicht: dann
    `buchung_ausser_kraft` oder `korrektur_zuruecknehmen`. Welcher Aufruf es bei von selbst Getanem ist, sagt `frage` unter `selbst.rueckweg`; danach ist die Frage wieder offen."""
    getan = [(i, g) for i in frage_ids if (p := ruf.con.execute("SELECT * FROM pruefpunkt WHERE id = ?", (i,)).fetchone()) and (g := von_selbst.getan(ruf.con, p))]
    gebucht = [g["buchung"] for _, g in getan if g.get("buchung")]
    if gebucht:                      # die Oberfläche nimmt die Buchung mit zurück; hier braucht das die Bestätigung des Menschen
        raise Konflikt("Dazu hat Lotwise von selbst gebucht: Buchung " + ", ".join(map(str, gebucht)) + ". Es ist nichts geschehen. Nimm sie mit "
                       "buchung_ausser_kraft zurück, dann ist die Frage wieder offen.", grund="gebucht")
    papiere = [g["papier"] for _, g in getan if g["art"] == "papier"]
    if papiere:
        raise Konflikt("Dieses Papier hat Lotwise von selbst angelegt: " + ", ".join(papiere) + ". Es ist nichts geschehen. Ist es dasselbe wie ein anderes, "
                       "nimm papier_zusammenfuehren.", grund="papier_angelegt")
    arten = [a for a in ("depot", "konto") if any(g["art"] == a for _, g in getan)]
    ignoriert = [a for a in ("depot", "konto") if ruf.con.execute(f"""SELECT 1 FROM pruefpunkt WHERE id IN ({','.join('?' * len(frage_ids))}) AND unterart = ?
                                                                    AND loesung = 'ignorieren'""", (*frage_ids, f"neues_{a}")).fetchone()]
    if (arten or ignoriert) and not ruf.zugang.ohne_rueckweg and (ruf.freigabe or not ruf.probe):       # ein Probelauf zeigt dem Menschen, was geschähe
        raise rahmen.nur_oberflaeche(" ".join([*(fo.NUR_MIT_RECHT.format(a.capitalize()) for a in arten), *(fo.IGNORIERT_NUR_MIT_RECHT.format(a.capitalize()) for a in ignoriert)]))
    r = aw.wieder_oeffnen(ruf.con, frage_ids)
    return {"rueckweg": "Zurück geht es, indem die Fragen wieder gleich beantwortet werden.",
            # die Buchungen dazu entstehen mit der Antwort neu, einzeln wieder in Kraft gesetzt stünden sie doppelt da
            **({"zuruecknehmen": []} if arten else {}),
            **({"hinweis": "Eine spätere Entscheidung zu einem Kurs ist damit verworfen. Sag das dem Menschen."} if r.get("verworfen") else {})}


# --- Buchungen ---

@werkzeug("Buchung anlegen", {**folgen.FORM, "aehnliche": [{"buchung_id": K, "stufe": K, "grund": T}]}, schreibt=True, umkehrbar=True, eingreifend=False)
def buchung_anlegen(ruf, buchung: Buchung, trotz_aehnlicher: Annotated[bool, Field(description="true: anlegen, obwohl es eine ähnliche Buchung gibt; verlangt `bestaetigt`")] = False,
                    bestaetigt: BESTAETIGT = False, probe: PROBE = False, datenstand: STAND = None):
    """Eine Buchung von Hand anlegen (new booking): Kauf, Verkauf, Ertrag, Split und andere, wenn es keinen Beleg gibt. Mit Beleg nimm
    `beleg_hochladen`, zu einer offenen Frage `frage_beantworten`, für viele `import_vorschau`. Beträge in Euro aus Sicht des Anlegers:
    `netto` ist beim Kauf alles Gezahlte, beim Verkauf und Ertrag die Gutschrift; Brutto, Gebühren, Steuern und Netto müssen zusammenpassen.
    Schreib in `notiz`, woher die Angaben kommen. Gibt es schon eine ähnliche Buchung, wird abgelehnt und sie genannt. Welche Felder
    eine Art braucht, sagt der Fehler."""
    from lotwise.web import routen_buchungen
    ohne_betraege(ruf, buchung)
    if not buchung.get("art"):
        raise Regelverstoss("Buchung unvollständig.", {"art": "Pflichtfeld"})
    p = buchen.pruefe(ruf.con, routen_buchungen._hand(buchung), reihen.kurs_eur(ruf.con))
    aehnliche = [{k: t.get(k) for k in ("buchung_id", "stufe", "grund")} for t in p.treffer][:10]
    if aehnliche and not (trotz_aehnlicher or probe):
        raise Konflikt("Es gibt schon eine ähnliche Buchung: " + ", ".join(str(t["buchung_id"]) for t in aehnliche) + ". Es ist nichts geschehen. Sieh sie dir "
                       "an und zeig sie dem Menschen; sagt er, dass es ein weiterer Vorgang ist, ruf mit trotz_aehnlicher = true und bestaetigt = true auf.",
                       grund="aehnliche_buchung")
    if aehnliche and not (bestaetigt or probe):
        raise Konflikt("Eine zweite ähnliche Buchung braucht die Zustimmung des Menschen. Es ist nichts geschehen.", {"bestaetigt": "fehlt"},
                       grund="bestaetigung_fehlt", hilfe="Zeig ihm die ähnliche Buchung und ruf nach seinem Ja mit bestaetigt = true auf.")
    routen_buchungen.anlegen(daten={"buchung": buchung}, con=ruf.con)
    return {"aehnliche": aehnliche, **({"hinweis": " ".join(h["text"] for h in p.hinweise)} if p.hinweise else {})}


@werkzeug("Einzahlung oder Auszahlung eintragen", folgen.FORM, schreibt=True, umkehrbar=True, eingreifend=False)
def kontobuchung_anlegen(ruf, art: Literal["einzahlung", "auszahlung"], datum: TAG, betrag: Annotated[float | str, Field(description="ohne Vorzeichen, in der Währung des Bankkontos")],
                         bankkonto: Annotated[str, Field(min_length=1, max_length=kontobuchungen.NAME_MAX, description="Name des Bankkontos in Lotwise oder „…03“ für seine gekürzte Nummer")],
                         waehrung: Annotated[str | None, Field(description="Währung des Bankkontos, z. B. EUR; Pflicht bei einem neuen")] = None,
                         neues_bankkonto: Annotated[bool, Field(description="true: ein Bankkonto mit diesem Namen anlegen, falls es fehlt")] = False,
                         depot: Annotated[str | None, Field(description="beim neuen Bankkonto: Kennung aus `depots`; Pflicht bei mehreren Depots")] = None,
                         notiz: Annotated[str | None, Field(max_length=kontobuchungen.NOTIZ_MAX)] = None,
                         trotz_vorhandener: Annotated[bool, Field(description="true: eintragen, obwohl die Zahlung schon dazustehen scheint; verlangt `bestaetigt`")] = False,
                         bestaetigt: BESTAETIGT = False, probe: PROBE = False, datenstand: STAND = None):
    """Eine Einzahlung auf ein Bankkonto oder eine Auszahlung davon eintragen (deposit, withdrawal), wenn es keinen Kontoauszug dafür gibt. Gemeint ist
    Geld, das der Mensch von außen einzahlt oder entnimmt, nie die Bezahlung eines Kaufs. Mit Kontoauszug nimm `beleg_hochladen`, für viele
    `import_vorschau`. Steht die Zahlung schon da oder nennt ein Kontoauszug sie nicht, wird abgelehnt und gesagt, warum. Schreib in `notiz`,
    woher die Angabe kommt. Zurück geht es mit `kontobuchung_ausser_kraft`."""
    if not ruf.sichtbar:
        raise Konflikt("Dieser Zugang sieht keine Beträge und kann deshalb auch keine eintragen. Das macht der Mensch in Lotwise.",
                       {"betrag": "nur mit sichtbaren Beträgen"}, grund="betraege_verborgen")
    con = ruf.con
    try:
        konto, name, w = kontobuchungen.konto_der_datei(con, bankkonto, waehrung)
    except ValueError as e:
        raise Regelverstoss("Bankkonto nicht eindeutig.", {"bankkonto": str(e)}) from None
    if konto is None and not neues_bankkonto:
        da = [f"{buchen.zitat(depots.anzeige(n, x) if x is None else x)} ({v})" for n, x, v in con.execute("SELECT nummer, name, waehrung FROM bankkonto WHERE umfang = 'alle' ORDER BY id LIMIT 20")]
        raise Regelverstoss("Dieses Bankkonto gibt es nicht. Es ist nichts geschehen.", {"bankkonto": "unbekannt"},
                            hilfe=("Vorhanden sind " + ", ".join(da) + ". " if da else "") + "Für ein neues ruf mit neues_bankkonto = true und waehrung auf.")
    if konto is None and waehrung is None:
        raise Regelverstoss("Währung des neuen Bankkontos fehlt.", {"waehrung": "Pflichtfeld"})
    ziel = {"konto": bewegungen.kennung(konto)} if konto else {"konto_neu": {"name": name, "waehrung": w, **({"depot": depot} if depot else {})}}
    buchung = {"art": art, "datum": datum, "betrag": betrag, "notiz": notiz, **ziel}
    return _nur_mit_ja(lambda ja: kontobuchungen.anlegen(con, buchung, trotzdem=ja), trotz_vorhandener, bestaetigt, probe)


def _nur_mit_ja(tun, trotz_vorhandener, bestaetigt, probe):
    """tun(False); steht die Zahlung schon da, tun(True) nur mit Zustimmung. Im Probelauf nennt die Antwort den Hinweis."""
    try:
        tun(False)
        return {}
    except Konflikt as e:
        if e.grund not in kontobuchungen.HINWEIS:
            raise
        hinweis = kontobuchungen.HINWEIS[e.grund]
        if not (trotz_vorhandener or probe):
            raise Konflikt(hinweis + " Es ist nichts geschehen. Zeig das dem Menschen; sagt er, dass es eine weitere Zahlung ist, ruf mit trotz_vorhandener = true "
                           "und bestaetigt = true auf.", grund=e.grund) from None
        if not (bestaetigt or probe):
            raise Konflikt("Eine zweite solche Zahlung braucht die Zustimmung des Menschen. Es ist nichts geschehen.", {"bestaetigt": "fehlt"}, grund="bestaetigung_fehlt",
                           hilfe="Zeig ihm die vorhandene Zahlung und ruf nach seinem Ja mit bestaetigt = true auf.") from None
    tun(True)
    return {"hinweis": hinweis}


@werkzeug("Einzahlung oder Auszahlung zurücknehmen", folgen.FORM, schreibt=True, eingreifend=True, zerstoert=True, umkehrbar=True)
def kontobuchung_ausser_kraft(ruf, kontobuchung_id: int, grund: GRUND, wieder_in_kraft: Annotated[bool, Field(description="true: das Außerkraftsetzen zurücknehmen")] = False,
                              trotz_vorhandener: Annotated[bool, Field(description="true: wieder in Kraft setzen, obwohl dieselbe Zahlung schon dasteht")] = False,
                              bestaetigt: BESTAETIGT = False, probe: PROBE = False, datenstand: STAND = None):
    """Eine von Hand oder aus einer Datei eingetragene Einzahlung oder Auszahlung außer Kraft setzen (void deposit): Sie zählt nicht mehr, bleibt aber im
    Verlauf. Mit `wieder_in_kraft` gilt sie wieder; steht dieselbe Zahlung schon da, wird das abgelehnt. Die Nummer steht unter `kontobuchungen` in der Antwort, die sie angelegt hat, und in Fragen."""
    if not wieder_in_kraft:
        kontobuchungen.ausser_kraft(ruf.con, kontobuchung_id, grund)
        return {}
    if kontobuchungen.zeile(ruf.con, kontobuchung_id)["aktiv"]:
        raise Konflikt("Diese Buchung zählt schon mit. Es ist nichts geschehen.", grund="in_kraft")
    letzte = ruf.con.execute("SELECT max(id) FROM kontobuchung_verlauf WHERE kontobuchung_id = ? AND ereignis = 'ausser_kraft'", (kontobuchung_id,)).fetchone()[0]
    return _nur_mit_ja(lambda ja: kontobuchungen.zuruecknehmen(ruf.con, kontobuchung_id, letzte, grund, trotzdem=ja), trotz_vorhandener, bestaetigt, probe)


@werkzeug("Buchung ändern", folgen.FORM, schreibt=True, eingreifend=True)
def buchung_korrigieren(ruf, buchung_id: int, aenderungen: Felder, grund: GRUND, probe: PROBE = False, datenstand: STAND = None):
    """Einzelne Felder einer Buchung ändern (edit booking); nur die genannten Felder, null leert ein Feld. Jede Änderung steht mit Grund im Verlauf
    und lässt sich zurücknehmen. Art und Depot lassen sich nicht ändern: dann `buchung_ausser_kraft` und neu anlegen. Einen fehlenden
    Kaufpreis trägt `einstand_eintragen` ein."""
    from lotwise.web import routen_buchungen
    ohne_betraege(ruf, aenderungen)
    if not aenderungen:
        raise Regelverstoss("Keine Änderung genannt.", {"aenderungen": "mindestens ein Feld"})
    routen_buchungen.korrigieren(buchung_id, {"aenderungen": aenderungen, "grund": grund}, ruf.con)
    return {}


@werkzeug("Buchung zurücknehmen", folgen.FORM, schreibt=True, eingreifend=True, zerstoert=True, umkehrbar=True)
def buchung_ausser_kraft(ruf, buchung_id: int, grund: GRUND, bestaetigt: BESTAETIGT = False, probe: PROBE = False, datenstand: STAND = None):
    """Eine falsche oder doppelte Buchung außer Kraft setzen (void, delete booking): sie zählt nicht mehr, bleibt aber im Verlauf. Zeig dem Menschen
    vorher mit `probe`, was sich am Bestand ändert. Zurück geht es mit `korrektur_zuruecknehmen`. Stammt die Buchung aus einem Import, der
    ganz falsch war, nimm `import_zuruecknehmen`."""
    from lotwise.web import routen_buchungen
    routen_buchungen.ausser_kraft(buchung_id, {"grund": grund}, ruf.con)
    return {}


@werkzeug("Korrektur zurücknehmen", folgen.FORM, schreibt=True, eingreifend=True)
def korrektur_zuruecknehmen(ruf, korrektur_id: int, grund: GRUND, probe: PROBE = False, datenstand: STAND = None):
    """Eine Änderung an einer Buchung oder einem Papier zurücknehmen (undo change), auch das Außerkraftsetzen. Die Nummer steht unter `korrekturen` in
    `buchung` und `papier` oder unter `zuruecknehmen` in der Antwort des Werkzeugs, das geändert hat."""
    from lotwise.web import routen_buchungen
    r = routen_buchungen.ruecknahme(korrektur_id, {"grund": grund}, ruf.con)
    return {"rueckweg": "Zurück geht es, indem die Änderung noch einmal gemacht wird.", **({"hinweis": r["hinweis"]} if r.get("hinweis") else {})}


@werkzeug("Kaufpreis eintragen", folgen.FORM, schreibt=True, eingreifend=True)
def einstand_eintragen(ruf, buchung_id: int, einstand: Annotated[float | str, Field(description="Euro für die ganze Buchung, nicht je Stück")], grund: GRUND,
                       laut_steuerunterlage: Annotated[bool, Field(description="true: der Wert stammt aus Steuerbescheinigung oder Abrechnung")] = False,
                       probe: PROBE = False, datenstand: STAND = None):
    """Den Kaufpreis (Einstand, cost basis) eines Zugangs eintragen, bei einer Auslieferung den Erlös, wenn er fehlt oder falsch ist, etwa nach einem Depotübertrag.
    Andere Buchungen ändert `buchung_korrigieren`.
    Nenne im Grund, woher der Wert stammt. Eine offene Frage dazu ist damit beantwortet. Den Wert muss ein Beleg oder der Mensch nennen;
    rechne ihn nicht aus einem Depotauszug, der mehr als sieben Tage später liegt."""
    from lotwise.web import routen_buchungen
    ohne_betraege(ruf, {"netto": einstand})
    try:
        if not Decimal(str(einstand)).is_finite():
            raise InvalidOperation
    except InvalidOperation:
        raise Regelverstoss("Kaufpreis als Zahl erwartet.", {"einstand": "z. B. 1234.56"}) from None
    con = ruf.con
    art = buchen.als_api(con, buchung_id)["art"]
    if art not in ZUGANG and art != "auslieferung":
        raise Regelverstoss("Diese Buchung hat keinen Kaufpreis. Es ist nichts geschehen.", {"buchung_id": f"{art}, nur was ins Depot kam oder ohne Verkauf abging"},
                            hilfe="Beträge anderer Buchungen ändert buchung_korrigieren.")
    offen = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND art = 'einstand_offen' AND buchung_id = ?", (buchung_id,)).fetchone()
    if offen:
        _antworten(ruf, offen[0], "wert_ea" if laut_steuerunterlage else "wert", {"netto": einstand}, grund)
    else:
        routen_buchungen.korrigieren(buchung_id, {"grund": grund, "aenderungen": {
            "netto": einstand, **({"einstand_quelle": "steuer"} if laut_steuerunterlage else {})}}, con)
    return {}


# --- Import ---

INHALT = Annotated[str | None, Field(max_length=700_000, description="CSV als Text, wenn du sie selbst geschrieben hast")]
DATEI = Annotated[str | None, Field(max_length=40, description="`datei_id` einer hochgeladenen Datei")]
FORMAT = Literal["lotwise", "pp-depot", "pp-konto", "wealthfolio"] | None


class Optionen(_Streng):
    dezimal: Literal["komma", "punkt"] | None = None
    datum: Literal["tag_monat", "monat_tag"] | None = None
    einheit: str | None = None
    waehrung: str | None = None
    betrag_kurs: str | None = None
    betraege: Annotated[dict[str, float] | None, Field(description="eigener Betrag je Zeile der Datei, {\"2\": 812.40}, statt einer Antwort zu betrag_kurs")] = None
    umtausch: str | None = None


assert set(stapel.OPTIONEN) <= set(Optionen.model_fields), "neue Frage des Imports: hier nachtragen"


def _quelle(ruf, datei_id, inhalt, vorschau_id=None):
    if sum(x is not None for x in (datei_id, inhalt, vorschau_id)) != 1:
        raise Regelverstoss("Genau eine Quelle angeben.", {"datei_id": "oder inhalt" + (" oder vorschau_id" if vorschau_id else "")})
    if inhalt is not None:
        return {"daten": inhalt.encode(), "name": "import.csv"}
    return ruf.app.state.ki_ablage.holen(ruf.zugang.konto_id, vorschau_id or datei_id)


def _csv(ruf, quelle, format, optionen):
    if quelle["daten"][:4] == b"PK\x03\x04":
        raise Regelverstoss("Hier geht nur CSV. Belege als ZIP nimmt beleg_hochladen; einen Gesamtexport spielt der Mensch in Lotwise ein.", {"datei_id": "CSV erwartet"})
    return stapel.lesen(quelle["daten"], format, optionen or None, ruf.app.state.konfig.zeitzone)


def _platz_nehmen(ruf, daten):
    """Für eine große Datei ein großer Platz, wie in der Oberfläche; vor der Schreibsperre genommen, am Ende des Aufrufs frei. Warten dürfen
    nur wenige (_darf_warten), und nicht lange: Jeder Wartende hält einen der Threads, die sich alle Konten teilen."""
    if n := stapel.einheiten(len(daten)):
        platz = contextlib.ExitStack()
        try:
            with _darf_warten(ruf) as warten:
                platz.enter_context(plaetze.platz(n, aufraeumen=True, hoechstens=rahmen.SPERRE_WARTEN_S if warten else 0))
        except plaetze.Belegt:
            raise Konflikt("Gerade verarbeitet Lotwise schon eine große Datei. Es ist nichts geschehen; versuch es in einer Minute noch einmal.",
                           grund="beschaeftigt") from None
        ruf.danach = platz.close


def _uebernehmen_vorher(ruf, datei_id=None, inhalt=None, vorschau_id=None, **_):
    keine_datei_mit_betraegen(ruf)
    _platz_nehmen(ruf, _quelle(ruf, datei_id, inhalt, vorschau_id)["daten"])


def _vorschau_vorher(ruf, datei_id=None, inhalt=None, format=None, optionen=None, **_):
    """Vor der Schreibsperre: Datei lesen, Stammdaten zu unbekannten Papieren suchen (nur die ISIN geht hinaus, wie in der Oberfläche)."""
    from lotwise.web.routen_import import _vorschlaege
    keine_datei_mit_betraegen(ruf)
    q = _quelle(ruf, datei_id, inhalt)
    _platz_nehmen(ruf, q["daten"])
    ruf.mehr = {"q": q, "datei": (d := _csv(ruf, q, format, optionen)),
                "vorschlaege": _vorschlaege(ruf.app, ruf.nutzer, d, getattr(ruf.app.state, "netz", quellen.holen))}


NEUES_PAPIER = {**fo.STAMMDATEN, "name": N}


@werkzeug("Datei prüfen", {
    "vorschau_id": K, "format": K, "schon_importiert": K, "summen": Je(K), "ueberverkauf": [{"nr": K, "buchung_id": K, "fehlend": G}],
    "verloren": [T], "fragen": [{"frage": K, "text": D, "beispiel": D, "antworten": [K], "zeilen": [{"nr": K, "betrag": G, "errechnet": G}]}],
    "zeilen": [{"nr": K, "ergebnis": K, "grund": D, "spalte": W, "hinweise": [D], "buchung": {**fo.WERTE_BUCHUNG, "betrag": G, "waehrung": K, "bankkonto": D, "notiz": D},
                "treffer": [{"buchung_id": K, "kontobuchung": K, "bewegung": K, "zeile": K, "stufe": K, "grund": T}], "vorschlaege": [NEUES_PAPIER]}], **SEITE_FORM},
    liste="zeilen", sperre=True, vorher=_vorschau_vorher)
def import_vorschau(ruf, datei_id: DATEI = None, inhalt: INHALT = None, format: FORMAT = None, optionen: Optionen | None = None,
                    nur: Literal["alle", "neu", "doppelt_verdacht", "schon_gebucht", "nicht_lesbar", "papier_unbekannt", "uebersprungen"] = "alle",
                    ab: AB = 0, anzahl: ANZAHL = SEITE_VORGABE):
    """Eine CSV-Datei prüfen, ohne etwas zu speichern (import preview): je Zeile, ob sie neu, schon gebucht, verdächtig doppelt oder nicht lesbar ist.
    Liest die Lotwise-CSV aus `import_vorlage` sowie Exporte von Portfolio Performance und Wealthfolio. Stehen `fragen` in der Antwort (etwa
    Komma oder Punkt), ruf noch einmal mit `optionen` auf ({frage: antwort}). `vorschau_id` reicht `import_uebernehmen`, so musst du die
    Datei nicht wiederholen; sie gilt eine halbe Stunde und nur, solange sich nichts ändert."""
    q, d = ruf.mehr["q"], ruf.mehr["datei"]
    r = stapel.vorschau(ruf.con, d, ruf.mehr["vorschlaege"])
    teil, blatt = seite([z for z in r["zeilen"] if nur in ("alle", z["ergebnis"])], ab, anzahl)
    kennung = ruf.app.state.ki_ablage.legen(ruf.zugang.konto_id, q["name"], q["daten"], format=d.format, optionen=optionen, stand=r["datenstand"],
                                              verdacht={z["nr"]: _treffer(z) for z in r["zeilen"] if z.get("treffer")})
    return {**r, "zeilen": teil, "vorschau_id": kennung, **blatt}


class ImportPapier(Papier):
    isin: str


def _treffer(zeile):
    """Womit sich eine Zeile überschneidet: Buchungen und andere Zeilen der Datei."""
    return {(k, t[k]) for t in zeile.get("treffer") or [] for k in ("buchung_id", "kontobuchung", "bewegung", "zeile") if t.get(k) is not None} | {("stufe", t.get("stufe")) for t in zeile.get("treffer") or []}


def _nie_doppelt(ruf, verdacht, bestaetigt):
    """Prüfung der gewählten Zeilen auf dem Stand, auf dem gebucht wird: Seit der Vorschau kann der Nachlauf denselben Vorgang aus einem Beleg
    gebucht haben. Schon Gebuchtes nie; Verdächtiges nur, wenn die Vorschau genau diesen Verdacht gezeigt und der Mensch zugestimmt hat."""
    def pruefen(zeilen):
        if doppelt := [z for z in zeilen if z["ergebnis"] == "schon_gebucht"]:
            raise Konflikt("Einige Zeilen sind schon gebucht. Es ist nichts geschehen; wähle nur die übrigen.", grund="schon_gebucht",
                           felder={f"zeile {z['nr']}": f"schon gebucht (eingelesene Datei {z['stapel_treffer']})" if z.get("stapel_treffer") else "schon gebucht" for z in doppelt[:50]},
                           hilfe="Ist es wirklich ein zweiter gleicher Vorgang, trägt ihn der Mensch in Lotwise ein.")
        zweifel = [z for z in zeilen if z["ergebnis"] == "doppelt_verdacht"]
        if neu := [z for z in zweifel if not _treffer(z) <= verdacht.get(z["nr"], set())]:
            raise Konflikt("Zu einigen Zeilen gibt es eine ähnliche Buchung, die deine Vorschau nicht zeigt. Es ist nichts geschehen.", grund="veraltet",
                           felder={f"zeile {z['nr']}": "ähnliche Buchung vorhanden" for z in neu[:50]},
                           hilfe="Ruf import_vorschau noch einmal auf, zeig dem Menschen die ähnlichen Buchungen und nimm dann die neue vorschau_id.")
        if zweifel and not (bestaetigt or ruf.probe):
            raise Konflikt("Verdächtig doppelte Zeilen brauchen die Zustimmung des Menschen. Es ist nichts geschehen.", grund="bestaetigung_fehlt",
                           felder={f"zeile {z['nr']}": "ähnliche Buchung vorhanden" for z in zweifel[:50]},
                           hilfe="Zeig ihm die ähnlichen Buchungen und ruf nach seinem Ja mit bestaetigt = true auf.")
    return pruefen


@werkzeug("Datei einlesen", {**folgen.FORM, "stapel": {"id": K, "format": K, "buchungen": K}}, schreibt=True, eingreifend=True, wiederholbar=True, umkehrbar=True, vorher=_uebernehmen_vorher)
def import_uebernehmen(ruf, vorschau_id: Annotated[str | None, Field(max_length=40, description="aus `import_vorschau`")] = None, datei_id: DATEI = None,
                       inhalt: INHALT = None, format: FORMAT = None, optionen: Optionen | None = None,
                       auswahl: Annotated[list[int] | None, Field(max_length=10_000, description="Zeilennummern; leer: alle neuen Zeilen")] = None,
                       papiere: Annotated[list[ImportPapier] | None, Field(max_length=1000, description="neue Papiere dieser Zeilen, wie unter "
                                                                           "`vorschlaege` vorgeschlagen und geprüft")] = None,
                       bestaetigt: BESTAETIGT = False, probe: PROBE = False, datenstand: STAND = None):
    """Zeilen einer CSV-Datei buchen (import), am besten mit `vorschau_id` aus `import_vorschau`. Ohne `auswahl` nur Zeilen mit dem Ergebnis neu; eine
    verdächtig doppelte Zeile nimmst du nur ausdrücklich dazu, mit `vorschau_id` und `bestaetigt`, wenn der Mensch sagt, dass es ein weiterer Vorgang
    ist. Schon gebuchte Zeilen lehnt Lotwise ab und nennt sie, auch wenn sie erst nach der Vorschau aus einem Beleg gebucht wurden. Neue Papiere
    musst du unter `papiere` nennen. Alle Zeilen oder keine."""
    keine_datei_mit_betraegen(ruf)
    q = _quelle(ruf, datei_id, inhalt, vorschau_id)
    if vorschau_id is not None:
        if "stand" not in q:
            raise Regelverstoss("Das ist eine datei_id, keine vorschau_id.", {"vorschau_id": "aus import_vorschau"})
        format, optionen = q["format"], optionen or q["optionen"]
    stand_gilt(ruf, q.get("stand", ruf.datenstand), ruf.datenstand)     # danach zählt der jetzige: eingeordnet werden die Zeilen neu
    r = stapel.uebernehmen(ruf.con, _csv(ruf, q, format, optionen), pruefen=_nie_doppelt(ruf, q.get("verdacht") or {}, bestaetigt), auswahl=auswahl, datenstand=ruf.datenstand,
                           papiere={str(i): {k: v for k, v in p.items() if v is not None} for i, p in enumerate(papiere or [])},
                           kurs_eur=reihen.kurs_eur(ruf.con))
    return {"stapel": {**r["stapel"], "id": None if ruf.probe else r["stapel"]["id"]}}


@werkzeug("Eingelesene Datei zurücknehmen", folgen.FORM, schreibt=True, eingreifend=True, zerstoert=True)
def import_zuruecknehmen(ruf, stapel_id: Annotated[int, Field(description="`stapel_id` einer Buchung aus dem Import")], grund: GRUND, bestaetigt: BESTAETIGT = False,
                         probe: PROBE = False, datenstand: STAND = None):
    """Einen ganzen Import löschen (undo import): alle Buchungen aus dieser Datei und die Papiere und Depots, die nur er angelegt hat;
    seine Einzahlungen und Auszahlungen sind danach außer Kraft. Geht nur
    bei einem Import, dessen Buchungen alle dieser Zugangsschlüssel angelegt hat; jeden anderen löscht der Mensch in Lotwise. Das lässt sich nicht
    zurücknehmen, nur durch einen neuen Import derselben Datei. Zeig dem Menschen vorher mit `probe`, wie viele Buchungen verschwinden."""
    stapel.stapel_api(ruf.con, stapel_id)                  # gibt es ihn?
    def fremd(art, wo):          # nicht von diesem Schlüssel angelegt; dieselbe Datei können Mensch und KI-Programm nacheinander importieren
        return ruf.con.execute(f"""SELECT 1 FROM {art} x WHERE {wo} = ? AND NOT EXISTS (SELECT 1 FROM ki_ziel z JOIN ki_vorgang v ON v.id = z.vorgang_id
                                   WHERE z.art = '{art}' AND z.ziel_id = x.id AND z.neu = 1 AND v.zugang = ?) LIMIT 1""", (stapel_id, ruf.zugang.id)).fetchone()
    if fremd("stapel", "id") or fremd("buchung", "stapel_id") or fremd("kontobuchung", "stapel_id"):
        raise Konflikt("Diesen Import hat nicht oder nicht allein dieser Zugang angelegt. Es ist nichts geschehen.", grund="nur_oberflaeche",
                       hilfe="Der Mensch kann ihn in Lotwise unter Einstellungen, Daten zurücknehmen. Einzelne Buchungen setzt "
                       "buchung_ausser_kraft außer Kraft.")
    stapel.zuruecknehmen(ruf.con, stapel_id, grund)
    return {"zuruecknehmen": [], "hinweis": "Zurück geht es nur, indem dieselbe Datei noch einmal importiert wird."}


# --- Belege ---

def _beleg_vorher(ruf, datei_id=None, inhalt_base64=None, dateiname=None, **_):
    """Vor der Schreibsperre: Datei holen und lesen. Der Platz zum Lesen gilt bis zum Ende des Aufrufs, wie bei „Neu lesen“."""
    from lotwise.web import schutz
    from lotwise.web.routen_dokumente import _vorlesen, leseplatz
    from lotwise.web.routen_import import _art, _ohne_sperre
    if (datei_id is None) == (inhalt_base64 is None):
        raise Regelverstoss("Entweder datei_id oder inhalt_base64 angeben.", {"datei_id": "oder inhalt_base64"})
    plaetze = contextlib.ExitStack()
    plaetze.enter_context(leseplatz(ruf.zugang.konto_id))
    ruf.danach = plaetze.close
    if datei_id is not None:
        ablage = ruf.app.state.ki_ablage
        if ablage.groesse(ruf.zugang.konto_id, datei_id) > schutz.GROSS_AB:       # sie liegt gleich ganz im Speicher: wie ein großer Upload
            platz = ruf.app.state.schutz.gross
            if not platz.acquire(timeout=rahmen.SPERRE_WARTEN_S):
                raise Konflikt("Gerade verarbeitet Lotwise schon eine große Datei. Es ist nichts geschehen; versuch es in einer Minute noch einmal.",
                               grund="beschaeftigt")
            plaetze.callback(platz.release)
        q = ablage.holen(ruf.zugang.konto_id, datei_id)
        name, daten = dateiname or q["name"], q["daten"]
    else:
        try:
            name, daten = dateiname or "beleg.pdf", base64.b64decode(inhalt_base64, validate=True)
        except (binascii.Error, ValueError):
            raise Regelverstoss("Inhalt ist kein Base64.", {"inhalt_base64": "ungültig"}) from None
    if daten[:4] == b"PK\x03\x04":
        if _art(io.BytesIO(daten), None) == "gesamt":
            raise Regelverstoss("Das ist ein Gesamtexport. Den spielt der Mensch in Lotwise ein.", {"datei_id": "PDF oder ZIP mit PDF erwartet"})
        ruf.mehr = {"zip": True, "vorlagen": _ohne_sperre(ruf.app, ruf.nutzer, datei_gesamt.belege_lesen, daten, _belege(ruf), getattr(ruf.app.state, "lesen", None))}
    else:
        ruf.mehr = {"vorlagen": _vorlesen(ruf.app, ruf.nutzer, [(name, daten)], getattr(ruf.app.state, "lesen", None))}


def _weiter(ruf):
    """Ob beim Hochladen mehrerer Belege noch einer dazu darf: nach jedem auf die Uhr gesehen, und nie mehr, als der Probelauf vorher prüfte."""
    bis, hoechstens = time.monotonic() + BELEGE_S, ruf.mehr.get("geprueft")
    return lambda neu: time.monotonic() < bis and (hoechstens is None or neu < hoechstens)


def _belege(ruf):
    from lotwise.web.app import belege
    return belege(ruf.nutzer)


NACHLAUF_WARTEN_S = 15        # so lange wartet die Antwort auf das, was wartende Belege danach im Hintergrund auslösen
HOECHSTENS_WARTEN = 4         # über alle Konten; die Hälfte der Threads (server.THREADS) bleibt für alles andere frei
_WARTET = threading.Lock()


@contextlib.contextmanager
def _darf_warten(ruf):
    """Je Konto wartet höchstens ein Aufruf auf den Nachlauf oder den Platz für eine große Datei (True), über alle Konten höchstens HOECHSTENS_WARTEN; die übrigen antworten sofort.
    Jeder wartende hält einen der Threads, die sich alle Konten teilen."""
    with _WARTET:
        if not hasattr(ruf.app.state, "ki_wartet"):
            ruf.app.state.ki_wartet = set()
        wartet = ruf.app.state.ki_wartet
        warten = ruf.nutzer.id not in wartet and len(wartet) < HOECHSTENS_WARTEN
        if warten:
            wartet.add(ruf.nutzer.id)
    try:
        yield warten
    finally:
        if warten:
            with _WARTET:
                wartet.discard(ruf.nutzer.id)


def _von_selbst(ruf, aus):
    """Nach dem Freigeben der Schreibsperre: den Nachlauf abwarten und nennen, was durch dieses Hochladen samt ihm von selbst geschah."""
    from lotwise.web import nachlauf
    from lotwise.web.app import oeffne
    if ruf.danach:                       # der Platz zum Lesen ist schon wieder frei für andere
        ruf.danach()
        ruf.danach = None
    vorher = ruf.mehr["selbst_vorher"]
    con = oeffne(ruf.app, ruf.nutzer)
    try:
        with _darf_warten(ruf) as warten:
            bis = time.monotonic() + (NACHLAUF_WARTEN_S if warten else 0)
            while (laeuft := bool(db.einstellung(con, "wartende_bis", None)) or nachlauf.laeuft(ruf.app, ruf.nutzer)) and time.monotonic() < bis:
                time.sleep(0.05)
        ruf.con = con
        neu = {i: a for i, (a, _) in von_selbst.alle(con).items() if i not in vorher}
        getan = [{"frage_id": i, **fo.selbst(ruf, fragen.als_api(con, fragen.zeile(con, i)))} for i in sorted(neu, reverse=True)]
        offen = {i for (i,) in con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen'")}
        wartend = fragen.wartende_ids(con)
        neue = [dict(con.execute("SELECT id, art, text FROM pruefpunkt WHERE id = ?", (i,)).fetchone()) for i in sorted(offen - ruf.mehr["offen_vorher"] - wartend)]
        noch = ["Ein Teil läuft noch im Hintergrund: Was dabei von selbst geschieht, zeigt danach pruefliste mit bereich = von_selbst."] if laeuft else []
        return {**aus, "von_selbst": von_selbst.zahlen(neu.values()), "von_selbst_getan": getan, "fragen_neu": neue[:folgen.HOECHSTENS],
                "fragen_wartend": len((offen & wartend) - ruf.mehr["offen_vorher"]), "belege_wartend": annahme.wartend(con), "datenstand": db.datenstand(con),
                "ergebnisse": [{**z, "pruefpunkte": [p for p in z.get("pruefpunkte") or [] if p["id"] in offen]} for z in aus["ergebnisse"]],
                "hinweis": " ".join([*noch, aus["hinweis"]])}
    finally:
        con.close()


@werkzeug("Beleg hochladen", {
    **folgen.FORM, "summen": Je(K), "von_selbst": Je(K), "von_selbst_getan": [{"frage_id": K, **fo.SELBST}], "dateien": K, "neu": K, "schon_vorhanden": K, "offen_geblieben": K,
    "ergebnisse": [{"datei": D, "ergebnis": K, "dokument_id": K, "buchungen": [K], "pruefpunkte": [{"id": K, "art": K, "text": D}], "fassung_von": K, "ausser_kraft": [K],
                    "belegart": K, "grund": D}]}, schreibt=True, eingreifend=True, wiederholbar=True, vorher=_beleg_vorher, nachher=_von_selbst, liste="ergebnisse")
def beleg_hochladen(ruf, datei_id: DATEI = None,
                    inhalt_base64: Annotated[str | None, Field(max_length=GRENZE_BASE64 * 4 // 3 + 4, description="nur für kleine Dateien bis 256 KB")] = None,
                    dateiname: Annotated[str | None, Field(max_length=200)] = None, probe: PROBE = False, datenstand: STAND = None):
    """Ein PDF der Bank oder ein ZIP mit PDF einlesen (upload document): Abrechnungen, Erträge, Konto- und Depotauszüge. Übertrag die Datei vorher mit
    `datei_uebertragen` (nur in der Desktop-App) oder über die Adresse aus `datei_upload_anfordern` und gib hier die `datei_id` an. Lotwise liest, bucht
    oder stellt eine Frage; dieselbe Datei noch einmal ändert nichts. `von_selbst_getan` nennt, was dadurch ohne Frage geschah (Depot, Konto, Papier, Split, Kontozeile), je mit
    `rueckweg`, dem Aufruf, der es zurücknimmt. Passt der Beleg zu einer Buchung von Hand, ersetzt er deren Werte dauerhaft: das verlangt
    das Recht für Schritte ohne Rückweg. Aus einem großen ZIP kommt je Aufruf nur ein Teil herein (`offen_geblieben`). Wartende Belege laufen im Hintergrund weiter (`zustand`).
    Du siehst danach nur die gelesenen Werte (`beleg`), nie die Datei."""
    con = ruf.con
    ruf.mehr |= {"selbst_vorher": set(von_selbst.alle(con)), "offen_vorher": {i for (i,) in con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen'")}}
    if ruf.mehr.get("zip"):
        shas = {v.sha for v in ruf.mehr["vorlagen"]}
        bekannt = annahme.bekannte(con, list(shas))
        r = datei_gesamt.belege_uebernehmen(con, ruf.mehr["vorlagen"], _belege(ruf), trocken=ruf.probe, weiter=_weiter(ruf))
        mehr = {"neu": len(shas - bekannt), "schon_vorhanden": len(bekannt) - r["angehaengt"] - r["nicht_angehaengt"]}
    else:
        mehr = {}
        r = annahme.uebernehmen(con, ruf.mehr["vorlagen"], _belege(ruf), trocken=ruf.probe, weiter=_weiter(ruf))
    zeilen = r["dateien"]
    offen = sum(z["ergebnis"] == "offen" for z in zeilen)
    if ruf.probe:
        ruf.mehr["geprueft"] = sum(z["ergebnis"] not in ("offen", "abgewiesen", "schon_vorhanden") for z in zeilen)
    if ruf.probe:
        zeilen = [{**{k: v for k, v in z.items() if k not in ("dokument_id", "buchungen")},
                   "pruefpunkte": [{**p, "id": None} for p in z.get("pruefpunkte") or []]} for z in zeilen]
    gezeigt = zeilen[:50]
    return {"summen": r["summen"], "von_selbst": r["von_selbst"], "dateien": len(zeilen), **mehr, "offen_geblieben": offen, "ergebnisse": gezeigt,
            "hinweis": (f"{offen} Belege sind noch nicht eingelesen, die Zeit reichte nicht: Ruf noch einmal mit derselben Datei auf, bis offen_geblieben 0 ist. "
                        if offen else "")
            + ("Zu mindestens einem Beleg gibt es Buchungen, die außer Kraft sind (`ausser_kraft`): Sie zählen nicht mit. Sag das dem Menschen. "
               if any(z.get("ausser_kraft") for z in zeilen) else "") + ("Es sind mehr Dateien; die Belege listet belege. " if len(zeilen) > 50 else "")
            + "Einen ganzen Beleg löscht nur der Mensch in Lotwise; seine Buchungen setzt buchung_ausser_kraft außer Kraft."}


def _neu_lesen_vorher(ruf, beleg_id, **_):
    """Vor der Schreibsperre: das Lesen dauert bei einer großen PDF Sekunden. Der Platz gilt bis zum Ende des Aufrufs, wie in der Oberfläche."""
    from lotwise.web.app import oeffne
    from lotwise.web.routen_dokumente import leseplatz
    platz = contextlib.ExitStack()
    platz.enter_context(leseplatz(ruf.zugang.konto_id))
    ruf.danach = platz.close
    con = oeffne(ruf.app, ruf.nutzer)
    try:
        ruf.mehr = {"gelesen": annahme.datei_lesen(con, beleg_id, _belege(ruf), getattr(ruf.app.state, "lesen", None))}
    finally:
        con.close()


@werkzeug("Beleg neu lesen", {**folgen.FORM, "geaendert": K}, schreibt=True, eingreifend=True, wiederholbar=True, vorher=_neu_lesen_vorher)
def beleg_neu_lesen(ruf, beleg_id: int, probe: PROBE = False, datenstand: STAND = None):
    """Einen schon hochgeladenen Beleg noch einmal lesen (re-read document), etwa nach einer neuen Lotwise-Version oder nach einem Fehler. Gebuchtes wird
    nie still geändert: weichen die Werte ab, entsteht eine Frage."""
    ruf.vermerk.auch("dokument", beleg_id)
    r = annahme.neu_lesen(ruf.con, beleg_id, _belege(ruf), gelesen=ruf.mehr["gelesen"])
    return {"geaendert": r["geaendert"]}


# --- Papiere und Kurse ---

@werkzeug("Papier anlegen", folgen.FORM, schreibt=True, eingreifend=True, zerstoert=True)
def papier_anlegen(ruf, papier: Papier, bestaetigt: BESTAETIGT = False, probe: PROBE = False, datenstand: STAND = None):
    """Ein Wertpapier anlegen (new security), auf das noch kein Beleg wartet; `isin` ist Pflicht. Wartet schon eine Frage, nimm `offene_papiere_anlegen`.
    Angelegt sind nur Stammdaten, gekauft ist damit nichts."""
    from lotwise.web import routen_papiere
    _json(routen_papiere.anlegen({"papier": papier}, ruf.con))
    return {"hinweis": "Ein angelegtes Papier bleibt; ohne Buchungen hat es keine Wirkung, seine Angaben ändert papier_aendern."}


class Kennung(_Streng):
    kennung: Annotated[str, Field(max_length=40)]
    typ: Literal["isin", "wkn", "symbol", "anrecht", "name"]


@werkzeug("Papier ändern", folgen.FORM, schreibt=True, eingreifend=True)
def papier_aendern(ruf, papier: Annotated[str, Field(max_length=20, description="ISIN oder WKN")], grund: GRUND, aenderungen: Stammdaten | None = None,
                   kennungen_neu: Annotated[list[Kennung] | None, Field(max_length=20, description="weitere Kennungen, z. B. eine frühere ISIN")] = None,
                   bestaetigt: BESTAETIGT = False, probe: PROBE = False, datenstand: STAND = None):
    """Stammdaten eines Wertpapiers ändern (edit security): Name, Kurssymbol, Kursquelle, Art, Land, Branche, Währung, Notiz; nur die genannten Felder.
    Ein neues Symbol wirkt beim nächsten Kurslauf. Jede Änderung lässt sich einzeln zurücknehmen, eine neue Kennung nicht: sie
    verlangt `bestaetigt`."""
    from lotwise.web import routen_papiere
    if not aenderungen and not kennungen_neu:
        raise Regelverstoss("Keine Änderung genannt.", {"aenderungen": "mindestens ein Feld"})
    isin = papier_nr(ruf.con, papier)[1]
    routen_papiere.aendern(isin, {"felder": aenderungen or {}, "kennungen_neu": kennungen_neu or [], "grund": grund}, ruf.con)
    return {"hinweis": "Die neue Kennung bleibt am Papier."} if kennungen_neu else {}


@werkzeug("Papiere durchgesehen", {**folgen.FORM, "geaendert": K}, schreibt=True, eingreifend=False, wiederholbar=True)
def papiere_durchgesehen(ruf, papiere: Annotated[list[Annotated[str, Field(max_length=20)]], Field(min_length=1, max_length=200, description="ISIN oder WKN")],
                         durchgesehen: Annotated[bool, Field(description="false: wieder als ungeprüft zeigen")] = True, probe: PROBE = False, datenstand: STAND = None):
    """Papiere, die Lotwise aus einem Beleg selbst angelegt hat (`ungeprueft` in `papiere`), als durchgesehen vermerken (confirm securities). Vorher zeigst du
    dem Menschen Name, Art und Land. Falsche Angaben ändert `papier_aendern`; ist es ein vorhandenes Papier, nimm `papier_zusammenfuehren`."""
    isins = [papier_nr(ruf.con, p)[1] for p in papiere]
    n = papier_selbst.bestaetigen(ruf.con, isins, durchgesehen)
    zurueck = {"werkzeug": "papiere_durchgesehen", **({} if ruf.probe else {"eingaben": {"papiere": isins, "durchgesehen": not durchgesehen}})}
    return {"geaendert": n, "zuruecknehmen": [zurueck] if n else []}


@werkzeug("Papiere zusammenführen", folgen.FORM, schreibt=True, eingreifend=True)
def papier_zusammenfuehren(ruf, papier: Annotated[str, Field(max_length=20, description="ISIN des Papiers, das im anderen aufgeht")],
                           mit: Annotated[str, Field(max_length=20, description="ISIN des Papiers, das bleibt")], grund: GRUND, probe: PROBE = False, datenstand: STAND = None):
    """`papier` ist dasselbe Wertpapier wie `mit` (merge securities), etwa nach einer neuen ISIN: Alle Buchungen, Depotauszüge und Kennungen gehen zu `mit`,
    auch künftige Belege. Hat die Bank die Stücke umgetauscht, ist das ein Vorgang (`buchung_anlegen`) und kein Fall hierfür. `papier_trennen`
    stellt alles wieder her."""
    (pid, isin), ziel = papier_nr(ruf.con, papier), papier_nr(ruf.con, mit)[1]
    hand = papier_selbst.handkurse(ruf.con, pid)
    papier_selbst.zusammenfuehren(ruf.con, papier, ziel, grund)           # wie genannt: Ist es schon aufgegangen, wird abgelehnt
    return {"zuruecknehmen": [{"werkzeug": "papier_trennen", **({} if ruf.probe else {"eingaben": {"papier": isin}})}],
            **({"hinweis": "Kurse, die für das Papier von Hand eingetragen sind, bleiben bei ihm und zählen erst nach dem Trennen wieder."} if hand else {})}


@werkzeug("Papiere trennen", folgen.FORM, schreibt=True, eingreifend=True)
def papier_trennen(ruf, papier: Annotated[str, Field(max_length=20, description="ISIN des aufgegangenen Papiers")], probe: PROBE = False, datenstand: STAND = None):
    """Ein Zusammenführen zurücknehmen (split merged securities): Buchungen, Depotauszüge und Kennungen gehen zu `papier` zurück, auch was seither aus
    Belegen mit dessen ISIN kam. Welche Papiere aufgegangen sind, steht bei `papier` unter `zusammengefuehrt`."""
    r = papier_selbst.trennen(ruf.con, papier)
    eingaben = {"papier": r["isin"], "mit": r["von"]}
    return {"zuruecknehmen": [{"werkzeug": "papier_zusammenfuehren", **({} if ruf.probe else {"eingaben": eingaben})}]}


@werkzeug("Kurs von Hand", {**folgen.FORM, "kurs": {"datum": K, "kurs": K, "waehrung": K}, "kurs_vorher": {"datum": K, "kurs": K, "waehrung": K},
                            "naechster_kurs": {"datum": K, "kurs": K, "waehrung": K}, "abweichung": K}, schreibt=True, eingreifend=True, zerstoert=True)
def kurs_von_hand(ruf, papier: Annotated[str, Field(max_length=20, description="ISIN oder WKN")], datum: Annotated[str, Field(pattern=r"^\d{4}-\d\d-\d\d$")],
                  kurs: Annotated[float, Field(gt=0, description="je Stück, in `waehrung`")], grund: GRUND,
                  waehrung: Annotated[str | None, Field(max_length=3, description="Vorgabe: Handelswährung des Papiers")] = None,
                  trotz_abweichung: Annotated[bool, Field(description="true: der Kurs stimmt, obwohl er über 20 % vom nächsten abweicht")] = False,
                  bestaetigt: BESTAETIGT = False, probe: PROBE = False, datenstand: STAND = None):
    """Einen Kurs je Stück für einen Tag eintragen (manual price), wenn die Kursquelle keinen oder einen falschen liefert. Er geht jedem anderen Kurs
    vor und ersetzt einen früheren Handkurs desselben Tages; der steht dann unter `kurs_vorher`. Löschen kann ihn nur der Mensch in Lotwise, du
    kannst ihn nur ersetzen. Ist das Symbol falsch, ändere es mit `papier_aendern`."""
    from lotwise.web import routen_kurse
    con = ruf.con
    pid, isin = papier_nr(con, papier)
    waehrung = waehrung or con.execute("SELECT waehrung FROM papier WHERE id = ?", (pid,)).fetchone()[0]

    def zeile(wo, *w):
        r = con.execute(f"SELECT datum, kurs, waehrung FROM kurs WHERE papier_id = ? AND {wo} LIMIT 1", (pid, *w)).fetchone()
        return dict(r) if r else None
    alt = zeile("datum = ? AND quelle = 'hand'", datum)
    nah = zeile("NOT (datum = ? AND quelle = 'hand') AND status IN ('ok','korrigiert','vorlaeufig') AND waehrung = ? "
                "ORDER BY abs(julianday(datum) - julianday(?)), datum DESC", datum, waehrung, datum)
    weg = None if nah is None else round(kurs / nah["kurs"] - 1, 4)
    if weg is not None and abs(weg) > WEIT_WEG and not (trotz_abweichung or probe):
        raise Konflikt(f"Der Kurs weicht um {weg * 100:.0f} % vom Kurs am {nah['datum']} ab. Es ist nichts geschehen. Prüfe Währung und Stückelung; stimmt er, ruf mit "
                       "trotz_abweichung = true auf.", grund="kurs_weicht_ab")
    ruf.vermerk.auch("papier", pid)
    routen_kurse.handkurs({"kurs": {"isin": isin, "datum": datum, "kurs": kurs, "waehrung": waehrung}, "grund": grund}, con, ruf.app.state.konfig)
    rueckweg = {} if alt else {"hinweis": "Löschen kann einen Kurs von Hand nur der Mensch auf der Seite des Papiers; du kannst ihn nur ersetzen."}
    return {"kurs": {"datum": datum, "kurs": kurs, "waehrung": waehrung}, "kurs_vorher": alt, "naechster_kurs": nah, "abweichung": weg, **rueckweg}


@werkzeug("Adresse zum Hochladen", {"adresse": F, "gueltig_minuten": K, "befehl": F}, schreibt=True, eingreifend=False, ohne_daten=True)
def datei_upload_anfordern(ruf):
    """Eine Adresse holen, an die du genau eine Datei vom Rechner des Menschen schicken kannst (upload URL), zehn Minuten gültig, höchstens 50 MB.
    Führe `befehl` mit dem Pfad der Datei aus; die Antwort nennt die `datei_id` für `beleg_hochladen` oder `import_vorschau`. Nur wenn du Befehle
    auf dem Rechner ausführen kannst; in der Desktop-App nimm `datei_uebertragen`."""
    adresse = f"{ruf.app.state.konfig.basis_url}/mcp/datei/{ruf.app.state.ki_ablage.adresse(ruf.zugang.id)}"
    return {"adresse": adresse, "gueltig_minuten": dateien.ADRESSE_S // 60, "befehl": f'curl -sS -F "datei=@PFAD" {adresse}'}
