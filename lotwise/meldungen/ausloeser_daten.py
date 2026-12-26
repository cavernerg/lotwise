"""Auslöser der Gruppe Daten: was im Konto passiert, ohne Kurse und ohne Rechnung.

- beleg_gebucht: ein Dokument ist gebucht; Anlass je Dokument. Grundstand beim Anlegen: alle Dokumente, die da schon gebucht
  sind; ein offener Beleg meldet, sobald er gebucht ist. Eine Neuprüfung, die alte Belege neu bucht, meldet nichts: ihr
  Anlass steht im Grundstand oder wurde schon gemeldet, und db.aufraeumen behält ihn auch, wenn der Verlauf gelöscht wird.
  Was Lotwise beim Hochladen samt Nachlauf von selbst tut (einlesen/von_selbst.py: Depot, Konten, Papiere, Splits, Kontozeilen), ist
  je Auswertung ein einziger Anlass mit seinen Zahlen. Die Regel merkt sich, bis wohin sie es gemeldet hat. Was sonst von selbst
  geschieht, meldet der Melder ohne Regel (selbst_melden) und schickt es an die Empfänger dieser Regel.
  Frisch ist ein Beleg nach seinem Eingang oder nach der jüngsten Buchung daraus (dokument selbst kennt nur `eingang`).
- pruefpunkt_neu: offene Frage, die nach dem Anlegen der Regel entstand (pruefpunkt.erstellt); Anlass je Frage. Was sich
  von selbst löst (pruefliste.HINTERGRUND), meldet sich nicht, wie es auch nirgends mitzählt. Nach
  einer Neuprüfung (neue Regelfassung) tragen die Fragen den Vermerk „nach dem Update“ und gehen gesammelt hinaus.
- abgleich: neuer Stichtag eines Depots mit Ergebnis („alles stimmt“ oder Zahl der Abweichungen); Anlass je Depot und
  Stichtag, Grundstand: alle Stichtage, die es schon gibt.
- kurse_veraltet: Zustandsregel nach derselben Regel wie GET /api/status (Papiere im Bestand, deren letzter Kurs zu alt
  ist, siehe kurse/reihen.veraltet); meldet einmal und setzt zurück, wenn keines mehr veraltet ist.
- kurslauf_fehler, sicherung_fehler: Ergebnis des Laufs je Konto, nur nach dem Lauf; ein Fehler bei konten.sqlite oder der
  Liste erlaubter Server geht nur an Verwalter. Ein Anlass je Tag.
Belege, Fragen und Abgleich warten, solange wartende Belege laufen oder die Neuprüfung fällig ist (dann gesammelt).
Nur Dinge der letzten FRISCH_TAGE Tage. Vergleichsindizes sind unsichtbar."""
import datetime as dt

from lotwise import db as depot_db
from lotwise.einlesen import pruefliste, von_selbst
from lotwise.meldungen import regeln
from lotwise.meldungen.melder import AUSLOESER, Anlass, Ausloeser, Pruefung

FRISCH_TAGE = 30


def _grenze(k):
    """Älteste Zeit (UTC, ohne Z wie in depot.sqlite), die noch zählt."""
    return (k.jetzt - dt.timedelta(days=FRISCH_TAGE)).strftime("%Y-%m-%dT%H:%M:%S")


def _ohne_z(text):
    return (text or "").rstrip("Z")


# --- Beleg gebucht ---
def _belege_grundstand(dcon, regel, k):
    return [Anlass(regeln.anlass_kennung("dokument", *r)) for r in dcon.execute("SELECT id, eingang FROM dokument WHERE zustand = 'gebucht'")]


def _von_selbst(dcon, regel, k):
    """(höchstens ein Anlass, neuer Merker) für alles, was Lotwise seit der letzten Meldung von selbst getan hat, frühestens seit es die Regel
    gibt. Der Merker nennt den letzten Zeitpunkt und die Fragen aus dieser Sekunde: Zur selben Sekunde kann noch etwas dazukommen."""
    bis, dabei = regel["merk"].get("selbst") or (_ohne_z(regel["angelegt"]), [])
    ohne = {i for _, i in (depot_db.einstellung(dcon, von_selbst.MELDEN, None) or {}).get("fragen", ())}
    neu = {i: x for i, x in von_selbst.alle(dcon, max(bis, _grenze(k))).items() if i not in ohne and (i not in dabei or x[1] > bis)}
    if not neu:
        return [], {}
    ende = max(am for _, am in neu.values())
    merk = [ende, sorted({i for i, (_, am) in neu.items() if am == ende} | (set(dabei) if ende == bis else set()))]
    return [Anlass(f"selbst:{ende}:{len(merk[1])}", {"selbst": von_selbst.zahlen(a for a, _ in neu.values())})], {"selbst": merk}


def _belege(dcon, regel, k):
    selbst, merk = _von_selbst(dcon, regel, k)
    return Pruefung([Anlass(regeln.anlass_kennung("dokument", r[0], r[1]), {"beleg": r[2], "datum": r[3]})
            for r in dcon.execute("""SELECT id, eingang, belegart, belegdatum FROM dokument d WHERE zustand = 'gebucht' AND (eingang >= ?1
                                     OR EXISTS (SELECT 1 FROM beleg_bezug x JOIN buchung b ON b.id = x.buchung_id
                                                WHERE x.dokument_id = coalesce(d.fassung_von, d.id) AND b.erstellt >= ?1)) ORDER BY id""",
                                  (_grenze(k),))] + selbst, merk=merk)


# --- neue Frage ---
def _fragen(dcon, regel, k):
    seit = max(_ohne_z(regel["angelegt"]), _grenze(k))
    aus, selbst = [], pruefliste.wartende_ids(dcon)
    for i, erstellt, name in dcon.execute("""SELECT p.id, p.erstellt, pa.name FROM pruefpunkt p LEFT JOIN papier pa ON pa.id = p.papier_id
                                   WHERE p.status = 'offen' AND p.erstellt >= ? AND coalesce(pa.ist_index, 0) = 0 ORDER BY p.id""", (seit,)):
        if i in selbst:
            continue
        fakten = {"pruefpunkt_id": i}
        if name:
            fakten["papier"] = name
        if k.nach_update:
            fakten["nach_update"] = True
        aus.append(Anlass(regeln.anlass_kennung("pruefpunkt", i, erstellt), fakten))
    return aus


# --- Abgleich ---
def _abgleich_grundstand(dcon, regel, k):
    return [Anlass(f"abgleich:{d}:{s}") for d, s in dcon.execute("SELECT DISTINCT depot_id, stichtag FROM abgleich")]


def _abgleich(dcon, regel, k):
    ab = (k.heute - dt.timedelta(days=FRISCH_TAGE)).isoformat()
    return [Anlass(f"abgleich:{d}:{s}", {"stichtag": s, "abweichungen": n})
            for d, s, n in dcon.execute("""SELECT depot_id, stichtag, sum(status = 'abweichung') FROM abgleich WHERE stichtag >= ?
                                           GROUP BY depot_id, stichtag ORDER BY stichtag, depot_id""", (ab,))]


# --- Kurse veraltet ---
def _veraltet(dcon, regel, k):
    from lotwise.kurse import reihen
    n = reihen.anzahl_veraltet(dcon, k.heute.isoformat())
    zustand, ausloesen, _ = regeln.schwelle(regel["zustand"] if regel["zustand"] != "pausiert" else (regel["zustand_vor"] or "scharf"),
                                            n, 1, "ueber", 0.5)     # ab einem veralteten Papier, zurück bei keinem
    anlaesse = [Anlass(regeln.anlass_marke(regel["ausloesungen"] + 1), {"anzahl": n}, zaehlt=True)] if ausloesen else []
    return Pruefung(anlaesse, zustand, n)


# --- Läufe ---
def _kurslauf(dcon, regel, k):
    if k.grund != "kurse" or (k.melder.kurslauf_ergebnis or {}).get(str(k.nutzer.id)) != "fehler":
        return []
    return [Anlass(f"kurslauf:{k.heute.isoformat()}")]


def _sicherung(dcon, regel, k):
    if k.grund != "sicherung":
        return []
    erg = k.melder.sicherung_ergebnis or []
    eigen = [e for e in erg if e.get("ziel") == f"nutzer-{k.nutzer.id}" and e.get("ergebnis") == "fehler"]
    aus = [Anlass(f"sicherung:{k.heute.isoformat()}", {"datei": eigen[0].get("art", "depot")})] if eigen else []
    for ziel in ("konten", "meldungen-server") if k.nutzer.verwalter else ():
        if any(e.get("ziel") == ziel and e.get("ergebnis") == "fehler" for e in erg):
            aus.append(Anlass(f"sicherung:{ziel}:{k.heute.isoformat()}", {"datei": ziel}))
    return aus


AUSLOESER.update({
    "beleg_gebucht": Ausloeser("daten", _belege, _belege_grundstand, nach_nachlauf=True),
    "pruefpunkt_neu": Ausloeser("daten", _fragen, nach_nachlauf=True),
    "abgleich": Ausloeser("daten", _abgleich, _abgleich_grundstand, nach_nachlauf=True),
    "kurse_veraltet": Ausloeser("daten", _veraltet, einmalig=True),
    "kurslauf_fehler": Ausloeser("daten", _kurslauf),
    "sicherung_fehler": Ausloeser("daten", _sicherung),
})
