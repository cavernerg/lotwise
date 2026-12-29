"""Formularfelder je Prüfpunkt (api_formate 1.5): Depot der Frage und fertig vorbelegte Antworten (vorschlaege).

Das Depot der Frage gilt für jede Antwort mit einer Buchung, die keins mitbringt. Ein Vorschlag ohne `fehlt` muss sich
unverändert buchen lassen."""
import json

from lotwise.einlesen import depots
from lotwise.kern.buchen import genannt


def _depots(c):
    return [{"id": i, "name": n} for i, n in c.execute("SELECT id, name FROM depot ORDER BY name, id")]


def _gueltig(c, d):
    return d if d and d != depots.IGNORIERT and c.execute("SELECT 1 FROM depot WHERE id = ?", (d,)).fetchone() else None


WOHER = {"frage": "die Frage zu diesem Depot gehört", "beleg": "der Beleg die Nummer dieses Depots nennt", "konto": "das Bankkonto zu diesem Depot gehört",
         "auszug": "der Depotauszug zu diesem Depot gehört", "buchung": "die Buchung in diesem Depot steht"}


def depot_der_frage(c, p) -> str | None:
    return _depot_und_grund(c, p)[0]


def _depot_und_grund(c, p) -> tuple[str | None, str | None]:
    """Depot der Frage, dazu woher es bekannt ist (Schlüssel in WOHER): daten.depot, Depot des Belegs, des Kontos (Auszug), des Bestandsberichts, der Buchung, aus dem Schlüssel
    (Abgleich, Überverkauf), sonst das einzige Depot; nicht eindeutig: None."""
    daten = p["daten"] if isinstance(p["daten"], dict) else json.loads(p["daten"] or "{}")
    if p.get("unterart") in ("ohne_depot", "ohne_papier"):
        return None, None                     # genau danach fragt sie
    if (d := _gueltig(c, daten.get("depot"))):
        return d, "frage"
    dok = p.get("dokument_id")
    if dok:
        from lotwise.einlesen.buchen_aus_extrakt import jungster_extrakt
        _, e = jungster_extrakt(c, dok)
        e = e or {}
        if (d := _gueltig(c, depots.depot_zu(c, e.get("depot_nummer")))):
            return d, "beleg"
        if e.get("belegart") == "kontoauszug" or (e.get("auszug") or {}).get("konto"):
            if (d := _gueltig(c, depots.konto_zu(c, (e.get("auszug") or {}).get("konto")))):
                return d, "konto"
        r = c.execute("SELECT DISTINCT depot_id FROM bestand_bank WHERE dokument_id = ?", (dok,)).fetchall()
        if len(r) == 1 and (d := _gueltig(c, r[0][0])):
            return d, "auszug"
    if p.get("buchung_id"):
        r = c.execute("SELECT depot_id FROM buchung WHERE id = ?", (p["buchung_id"],)).fetchone()
        if r and (d := _gueltig(c, r[0])):
            return d, "buchung"
    teile = (p.get("schluessel") or "").split(":")
    for t in teile[1:4]:
        if (d := _gueltig(c, t)):
            return d, "frage"
    alle = [x["id"] for x in _depots(c)]
    return (alle[0] if len(alle) == 1 else None), None


def felder(c, p) -> dict:
    """depot, depots, depot_hinweis, vorschlaege für als_api."""
    d, woher = _depot_und_grund(c, p)
    alle = _depots(c)
    aus = {"depot": d, "depots": [x for x in alle if x["id"] == d] if d else alle,
           "depot_hinweis": None if len(alle) < 2 else f"Vorgeschlagen, weil {WOHER[woher]}." if d else
           "Welches Depot es ist, steht nicht fest: " + " oder ".join(x["name"] for x in alle) + "."}
    from lotwise.einlesen import vorschlaege
    aus["vorschlaege"] = vorschlaege.fuer(c, p, d)
    return aus


def mit_depot(c, p, werte):
    """werte.buchung ohne depot: Depot der Frage einsetzen; nicht eindeutig: 422 mit den möglichen Depots."""
    b = (werte or {}).get("buchung")
    if not isinstance(b, dict) or b.get("depot") or p.get("unterart") == "neu_gelesen":     # dort steht die Buchung schon in ihrem Depot
        return werte
    d = depot_der_frage(c, p)
    if d is None:
        from lotwise.kern.buchen import Regelverstoss
        alle = _depots(c)
        if len(alle) > 1:
            raise Regelverstoss("Depot fehlt: bitte ein Depot wählen.", {"depot": "Pflichtfeld: " + ", ".join(genannt(x["id"]) for x in alle)})
        return werte
    return {**werte, "buchung": {**b, "depot": d}}
