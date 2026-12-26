"""Zwischenstand einer Leseanfrage: teure Zwischenergebnisse (Buchungen je Papier für den Bestand, Kursspeicher,
Splitvorschläge) werden innerhalb von `abschnitt(con)` je Verbindung einmal gerechnet statt je Prüfpunkt neu.

Ein Abschnitt ist ein Lese-Schnappschuss (BEGIN … ROLLBACK, wie GET /api/depot): alles darin sieht denselben Stand der
Datenbank, also stimmen gemerkte Ergebnisse für den ganzen Abschnitt. Schreibt jemand auf derselben Verbindung (total_changes
ändert sich), rechnet jeder Aufruf wieder neu. Außerhalb eines Abschnitts (Schreibwege, Hintergrundarbeiten) ändert sich nichts:
jeder Aufruf rechnet wie bisher."""
import contextlib

_AENDERUNGEN = object()


@contextlib.contextmanager
def abschnitt(con):
    """Lese-Schnappschuss mit Zwischenstand. Verschachtelt: der äußere gilt. Nur für reines Lesen (am Ende ROLLBACK)."""
    if getattr(con, "lesestand", None) is not None:
        yield
        return
    eigen = not con.in_transaction
    if eigen:
        con.execute("BEGIN")
    try:
        con.lesestand = {_AENDERUNGEN: con.total_changes}
    except AttributeError:            # schlichte sqlite3-Verbindung (nicht aus db.oeffnen): ohne Zwischenstand
        pass
    try:
        yield
    finally:
        if getattr(con, "lesestand", None) is not None:
            con.lesestand = None
        if eigen:
            con.execute("ROLLBACK")


def gemerkt(con, schluessel):
    """Was `merken` in diesem Abschnitt schon gerechnet hat, sonst None."""
    stand = getattr(con, "lesestand", None)
    return None if stand is None or stand[_AENDERUNGEN] != con.total_changes else stand.get(schluessel)


def merken(con, schluessel, fn):
    """fn() einmal je Abschnitt und Schlüssel; außerhalb eines Abschnitts oder nach einem Schreibvorgang auf der Verbindung
    jedes Mal neu."""
    stand = getattr(con, "lesestand", None)
    if stand is None or stand[_AENDERUNGEN] != con.total_changes:
        return fn()
    if schluessel not in stand:
        stand[schluessel] = fn()
    return stand[schluessel]
