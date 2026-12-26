"""Attrappe des Boten für Tests: zeichnet jeden Versand auf (Adresse, Titel, Text), kann scheitern, hängen oder eine
Ausnahme werfen. Nie Netz."""
import threading

from lotwise.meldungen.bote import Ergebnis


class BoteAttrappe:
    def __init__(self, fehlerklasse=None, ausnahme=None):
        self.gesendet = []                  # [(adresse, titel, text)]
        self.fehlerklasse = fehlerklasse    # gesetzt: jeder Versand scheitert mit dieser Klasse
        self.ausnahme = ausnahme            # gesetzt: jeder Versand wirft sie
        self.haengen = None                 # threading.Event: Versand wartet, bis es gesetzt ist
        self.trocken = False
        self.begonnen = threading.Event()
        self.aufrufe = 0                    # jeder begonnene Versand, auch einer, der hängt oder wirft

    def senden(self, adresse, titel, text, dienst=None, verwalter=False):
        self.aufrufe += 1
        self.begonnen.set()
        if self.haengen is not None:
            self.haengen.wait(30)
        if self.ausnahme is not None:
            raise self.ausnahme
        self.gesendet.append((adresse, titel, text))
        if self.fehlerklasse:
            return Ergebnis(False, self.fehlerklasse)
        return Ergebnis(True, None)
