"""Nachlauf wartender Belege im Hintergrund: höchstens einer je Konto. Ein weiterer Anstoß während eines Laufs setzt nur ein
Merkzeichen; der laufende Durchgang beginnt danach noch einmal. Jeder Abschnitt hält die Schreibsperre des Kontos höchstens
rund annahme.ZIEL_S; dazwischen kommen Anfragen des Nutzers dran."""
import contextlib
import logging
import threading

from lotwise import db
from lotwise.einlesen import annahme
from lotwise.web.app import oeffne, schreibsperre

log = logging.getLogger("lotwise.web")
_SPERRE = threading.Lock()
MERKEN = 10_000                       # so viele Stände zurück


def _zustand(app):
    if not hasattr(app.state, "nachlauf"):
        app.state.nachlauf = {}
    return app.state.nachlauf


def anstossen(app, n, warten=False):
    """Nachlauf für das Konto n starten oder, wenn er schon läuft, vormerken. warten: im aufrufenden Thread laufen (Tests)."""
    with _SPERRE:
        z = _zustand(app).setdefault(n.id, {"laeuft": False, "nochmal": False, "laeufe": 0})
        if z["laeuft"]:
            z["nochmal"] = True
            return False
        z["laeuft"], z["nochmal"] = True, False
    if warten:
        _lauf(app, n, z)
    else:
        threading.Thread(target=_lauf, args=(app, n, z), name=f"nachlauf-{n.id}", daemon=True).start()
    return True


def laeuft(app, n) -> bool:
    with _SPERRE:
        return _zustand(app).get(n.id, {}).get("laeuft", False)


def nur_nachlauf(app, n, von, bis) -> bool:
    """Ob jede Änderung nach Stand `von` bis Stand `bis` von einem Nachlauf stammt: dann hat seit `von` kein anderer etwas geändert.
    Gemerkt nur im Speicher; nach einem Neustart gilt eine solche Änderung als fremd."""
    with _SPERRE:
        eigene = _zustand(app).get(n.id, {}).get("staende", ())
        return von < bis and all(s in eigene for s in range(von + 1, bis + 1))


@contextlib.contextmanager
def _abschnitt(app, n, c, z):
    """Schreibsperre des Kontos; merkt sich die Stände, die in dieser Zeit entstanden sind (niemand sonst schreibt dann)."""
    with schreibsperre(app, n):
        vorher = db.datenstand(c)
        try:
            yield
        finally:
            neu = range(vorher + 1, db.datenstand(c) + 1)
            with _SPERRE:
                z["staende"] = {s for s in z.get("staende", ()) if s > vorher - MERKEN} | set(neu)


def _lauf(app, n, z):
    try:
        while True:
            z["laeufe"] += 1
            c = oeffne(app, n)
            try:
                annahme.wartende(c, abschnitt="auto", sperre=lambda: _abschnitt(app, n, c, z), konto=n.id)
            finally:
                c.close()
            with _SPERRE:
                if not z["nochmal"]:
                    z["laeuft"] = False
                    return
                z["nochmal"] = False
    except Exception as e:
        log.error("nachlauf klasse=%s", type(e).__name__)
        with _SPERRE:
            z["laeuft"] = False
