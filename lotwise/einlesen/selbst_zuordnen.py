"""Depot- und Kontofragen, die die Belege selbst beantworten, und der Weg zurück.

Das erste Depot: Gibt es noch keines, legt Lotwise für eine gelesene Depotnummer eines an. Bei mehreren unbekannten Nummern
gilt die mit den meisten Belegen, bei Gleichstand die kleinste; so hängt das Ergebnis nicht an der Reihenfolge der Dateien.
Die übrigen bleiben Fragen. Ein Konto: Nennen alle Belege mit diesem Buchungskonto dasselbe Depot, gehört es dorthin. Nennt
später ein Beleg ein anderes, wird die Zuordnung wieder zur Frage, wie nach „Zurücknehmen“; das erste Depot bleibt.

Die Antwort steht wie jede andere an ihrer Frage (loesung „von selbst“, daten.selbst.depot). Was der Nutzer zurückgenommen
oder geändert hat (die alte Frage trägt dann „#…“ im Schlüssel) und was er einmal ignoriert hatte (daten.war_ignoriert an der
wieder geöffneten Frage), ordnet Lotwise nie wieder von selbst zu."""
import json
import sqlite3

from lotwise import db
from lotwise.einlesen import depots, pruefliste

SELBST = "von selbst"
NAME = "Eigenes Depot"


def _offen(c, unterart):
    """{Nummer: Frage-ID} der offenen Fragen."""
    return {s.split(":", 1)[1]: i for i, s in c.execute(
        "SELECT id, schluessel FROM pruefpunkt WHERE status = 'offen' AND unterart = ? AND schluessel NOT LIKE '%#%'", (unterart,))
        if s.split(":", 1)[1].isdigit()}


def _zurueckgenommen(c, muster) -> bool:
    """Hat der Nutzer eine solche Zuordnung schon einmal aufgehoben oder die Nummer ignoriert? `folge`: nur mit einem Depot zusammen aufgehoben."""
    return c.execute("""SELECT 1 FROM pruefpunkt WHERE schluessel LIKE ? AND json_extract(daten, '$.folge') IS NULL
                        OR schluessel LIKE ? AND json_extract(daten, '$.war_ignoriert') = 1""", (muster + "#%", muster)).fetchone() is not None


def _extrakte(c):
    from lotwise.einlesen.zuordnung import NUTZER_IGNORIERT
    return [json.loads(d) for (d,) in c.execute(
        """SELECT x.daten FROM dokument d JOIN extrakt x ON x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = d.id)
           WHERE d.fassung_von IS NULL AND NOT (d.zustand = 'ignoriert' AND coalesce(d.grund, '') IN (?, ?))""", NUTZER_IGNORIERT)]


def _erstes_depot(c):
    """(Frage-ID, Nummer, Name) für das Depot, das von selbst entsteht, sonst None."""
    offen = _offen(c, "neues_depot")
    if not offen or c.execute("SELECT 1 FROM depot").fetchone() or _zurueckgenommen(c, "neues_depot:%"):
        return None
    belege = dict.fromkeys(offen, 0)
    for e in _extrakte(c):
        for n in depots._nummern(e) & belege.keys():
            belege[n] += 1
    n = min(offen, key=lambda n: (-belege[n], int(n)))
    # der Name, den auch das Fenster zum Zuordnen vorschlägt: bei mehreren neuen Nummern nach den Endziffern
    return offen[n], n, NAME if len(offen) == 1 else "Depot " + depots.maskiert(n)


def _genannt(c, konten):
    """{Konto: Depotnummern, die die Belege mit diesem Buchungskonto nennen}."""
    aus = {}
    for e in _extrakte(c):
        if depot := depots.nummer(e.get("depot_nummer")):
            for v in e.get("vorgaenge") or []:
                if (k := depots.nummer(v.get("buchungskonto"))) in konten:
                    aus.setdefault(k, set()).add(depot)
    return aus


def _konten(c):
    """[(Frage-ID, Nummer, Depot-ID)] der offenen Konten, zu denen alle Belege dasselbe Depot nennen."""
    offen = {n: i for n, i in _offen(c, "neues_konto").items() if not _zurueckgenommen(c, f"neues_konto:{n}")}
    if not offen or not c.execute("SELECT 1 FROM depot").fetchone():
        return []
    aus = []
    for n, nummern in _genannt(c, offen).items():
        ziele = {depots.depot_zu(c, x) for x in nummern}
        if len(ziele) == 1 and not ziele & {None, depots.IGNORIERT} and depots.konto_zu(c, n) is None:
            aus.append((offen[n], n, ziele.pop()))
    return aus


def _widerlegt(c):
    """Fragen der von selbst zugeordneten Konten, zu denen ein Beleg inzwischen ein anderes Depot nennt. Nummern, deren
    Zuordnung der Nutzer selbst geändert hat, zählen nicht, und Konten, zu deren Belegen er schon etwas entschieden hat, bleiben."""
    zugeordnet = {}
    for r in c.execute("""SELECT * FROM pruefpunkt WHERE unterart = 'neues_konto' AND loesung = ? AND schluessel NOT LIKE '%#%'""",
                       (SELBST,)).fetchall():
        n = r["schluessel"].split(":", 1)[1]
        depot = (json.loads(r["daten"] or "{}").get("selbst") or {}).get("depot")
        if depot and depots.konto_zu(c, n) == depot:
            zugeordnet[n] = r, depot
    if not zugeordnet:
        return []
    from lotwise.einlesen import von_hand, zuordnung
    return [zugeordnet[n][0] for n, nummern in _genannt(c, zugeordnet).items()
            if any(depots.depot_zu(c, x) != zugeordnet[n][1] and not _zurueckgenommen(c, f"neues_depot:{x}") for x in nummern)
            and not von_hand.entschieden(c, zuordnung._belege(c, n))]


def _vermerken(c, pid, depot):
    from lotwise.einlesen import von_selbst
    von_selbst.merken(c, pid)
    c.execute("UPDATE pruefpunkt SET daten = json_set(coalesce(daten, '{}'), '$.selbst', json_object('depot', ?)) WHERE id = ?", (depot, pid))
    pruefliste.erledigen(c, pid, SELBST)


def _zuordnen(c):
    if erstes := _erstes_depot(c):
        pid, n, name = erstes
        _vermerken(c, pid, depots.depot_zuordnen(c, n, "depot_neu", {"name": name}))
    for pid, n, depot in _konten(c):
        depots.konto_zuordnen(c, n, depot)
        _vermerken(c, pid, depot)
    from lotwise.einlesen import annahme
    annahme.vormerken(c)      # wie nach einer Antwort: die Selbstkontrolle meldet Belege, die noch drankommen, nicht als Lücke


def zuordnen(con) -> bool:
    """Vor jedem Durchgang durch die wartenden Belege, also erst, wenn alle Dateien eines Uploads gelesen sind. Gibt, ob etwas geschah."""
    from lotwise.einlesen import annahme, zuordnung
    etwas = False
    for frage in _widerlegt(con):
        try:
            db.schreibe(con, lambda c: (zuruecknehmen(c, frage, widerlegt=True), annahme.vormerken(c)))
            etwas = True
        except zuordnung.Konflikt:
            pass                            # an den Buchungen wurde von Hand gearbeitet: Die Zuordnung gilt weiter
    if _erstes_depot(con) or _konten(con):        # nur dann schreiben: der Datenstand ändert sich sonst ohne Grund
        db.schreibe(con, _zuordnen)
        etwas = True
    return etwas


def zuruecknehmen(c, p, widerlegt=False):
    """Derselbe Weg wie „wieder freigeben“ in den Einstellungen; die Frage kommt beim nächsten Durchgang wieder. Mit einem
    Depot gehen die Konten, die Lotwise ihm von selbst zugeordnet hat, und das Depot selbst, wenn nie etwas darin stand.
    widerlegt: Lotwise tut es selbst, weil ein neuer Beleg etwas anderes sagt; das steht dann an der alten Frage (ki.dauerhaft)."""
    from lotwise.einlesen import zuordnung
    art, nummer = p["schluessel"].split("_", 1)[1].split(":", 1)
    depot = json.loads(p["daten"])["selbst"]["depot"]

    def freigeben(art_, nummer_):
        frage = f"neues_{art_}:{nummer_}"
        alt = c.execute("SELECT id FROM pruefpunkt WHERE schluessel = ?", (frage,)).fetchone()[0]
        zuordnung.aendern(c, depots._kennung(art_, nummer_), zuordnung.FREI, nachlauf=lambda: None)
        # sofort wieder offen: Belege, die noch auf eine andere Frage warten, werden sonst nicht neu entschieden
        c.execute("""INSERT INTO pruefpunkt (art, unterart, schluessel, dokument_id, text, daten)
                     SELECT art, unterart, ?, dokument_id, text, json_remove(daten, '$.selbst') FROM pruefpunkt WHERE id = ?""",
                  (frage, alt))

    if art == "konto":
        freigeben(art, nummer)
        if widerlegt:
            c.execute("UPDATE pruefpunkt SET daten = json_set(daten, '$.widerlegt', 1) WHERE id = ?", (p["id"],))
        return
    for i, s, d in c.execute("""SELECT id, schluessel, daten FROM pruefpunkt WHERE unterart = 'neues_konto' AND loesung = ?
                                AND schluessel NOT LIKE '%#%'""", (SELBST,)).fetchall():
        n = s.split(":", 1)[1]
        if (json.loads(d or "{}").get("selbst") or {}).get("depot") != depot or depots.konto_zu(c, n) != depot:
            continue
        freigeben("konto", n)
        c.execute("UPDATE pruefpunkt SET daten = json_set(daten, '$.folge', 1) WHERE id = ?", (i,))
    if depots.depot_zu(c, nummer) != depot:
        raise zuordnung.Konflikt("Diese Zuordnung wurde inzwischen geändert.", grund="zurueckgenommen")
    freigeben(art, nummer)
    if depot in db.einstellung(c, "verrechnungskonten", {}).values() or \
            c.execute("SELECT 1 FROM depot WHERE id = ? AND bank_nummern <> '[]'", (depot,)).fetchone():
        return
    try:
        db.schreibe(c, lambda c: c.execute("DELETE FROM depot WHERE id = ?", (depot,)))
    except sqlite3.IntegrityError:
        pass                                  # im Verlauf stehen Buchungen dieses Depots: es bleibt leer bestehen
