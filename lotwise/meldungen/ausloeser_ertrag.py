"""Auslöser der Gruppe Erträge, für alle Papiere oder eines:
- ertrag_eingang: Dividende, Ausschüttung, Kupon oder Kapitalrückzahlung ist gebucht, aus Beleg, Import oder von Hand; nur
  Buchungen nach dem Anlegen der Regel und höchstens FRISCH_TAGE alt. Ein Anlass je Buchung; wird ein Beleg neu gebucht (neue
  Nummer, die alte Buchung außer Kraft), gilt der Anlass der ersten Buchung weiter.
- ertrag_ausgeblieben: abgleich.erwartet, im täglichen Termin-Lauf am Ersten nach dem Monat danach; Anlass je Papier und Monat."""
import datetime as dt

from lotwise.abgleich import erwartet
from lotwise.meldungen import db as mdb
from lotwise.meldungen.ausloeser_daten import _grenze, _ohne_z
from lotwise.meldungen.ausloeser_kurs import nur, papier, ziel_papier
from lotwise.meldungen.melder import AUSLOESER, Anlass, Ausloeser, Pruefung


def angelegt_am(regel, k) -> dt.date:
    return mdb.zeit_aus(regel["angelegt"]).astimezone(k.zone).date()


def einrichten(dcon, ziel_id, par, k):
    nur(par)
    if ziel_id is None:
        return None, {}
    p = ziel_papier(dcon, ziel_id)
    return p["isin"], {"papier": p["name"]}


def _eingang(dcon, regel, k):
    p = papier(dcon, regel["ziel_id"]) if regel["ziel"] == "papier" else None
    if regel["ziel"] == "papier" and p is None:
        return Pruefung(zustand="verwaist")
    # erste: die früheste Buchung desselben Ertrags, die außer Kraft ist (neu gebuchter Beleg), sonst die Buchung selbst
    return [Anlass(f"ertrag:buchung:{r['erste']}", {"papier": r["name"], "isin": r["isin"], "ertrag": r["art"], "betrag": r["netto_ct"] / 100,
                                                    "datum": r["datum"]})
            for r in dcon.execute(f"""SELECT * FROM (SELECT b.*, p.name, p.isin, coalesce((SELECT min(a.id) FROM buchung a WHERE a.depot_id = b.depot_id AND a.papier_id = b.papier_id
                                          AND a.datum = b.datum AND a.art = b.art AND a.aktiv = 0 AND a.id < b.id), b.id) erste
                                        FROM buchung b JOIN papier p ON p.id = b.papier_id
                                        WHERE b.aktiv = 1 AND b.storno_von IS NULL AND p.ist_index = 0 AND b.erstellt >= :seit
                                        AND b.art IN ({','.join(f"'{a}'" for a in erwartet.ERWARTET)}) AND (:papier IS NULL OR b.papier_id = :papier)
                                        AND NOT EXISTS (SELECT 1 FROM buchung s WHERE s.storno_von = b.id AND s.aktiv = 1)) x
                                      WHERE (SELECT erstellt FROM buchung WHERE id = x.erste) >= :seit ORDER BY id""",
                                  {"seit": max(_ohne_z(regel["angelegt"]), _grenze(k)), "papier": p["id"] if p else None})]


def _ausgeblieben(dcon, regel, k):
    p = papier(dcon, regel["ziel_id"]) if regel["ziel"] == "papier" else None
    if regel["ziel"] == "papier" and p is None:
        return Pruefung(zustand="verwaist")
    termin = k.heute.replace(day=1)
    if termin < angelegt_am(regel, k):
        return []
    monat = erwartet.monat_plus(termin.isoformat()[:7], -2)
    if "ausgeblieben" not in k.merk:
        k.merk["ausgeblieben"] = erwartet.ausgeblieben(dcon, monat)
    aus = []
    for pid in k.merk["ausgeblieben"]:
        if p is None or p["id"] == pid:
            isin, name = dcon.execute("SELECT isin, name FROM papier WHERE id = ?", (pid,)).fetchone()
            aus.append(Anlass(f"ausgeblieben:{isin}:{monat}", {"papier": name, "isin": isin, "monat": monat}, termin=termin))
    return aus


AUSLOESER.update({
    "ertrag_eingang": Ausloeser("ertrag", _eingang, nach_nachlauf=True, ziele=("alle", "papier"), einrichten=einrichten,
                                beispiel=lambda par, heute: {"ertrag": "dividende", "betrag": 100.0}),
    "ertrag_ausgeblieben": Ausloeser("ertrag", _ausgeblieben, wann="termine", nach_nachlauf=True, ziele=("alle", "papier"), einrichten=einrichten,
                                     beispiel=lambda par, heute: {"monat": erwartet.monat_plus(heute.isoformat()[:7], -2)}),
})
