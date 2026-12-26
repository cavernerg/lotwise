"""Attrappe einer Kursquelle tagsüber mit Drehbuch: was an welchem Platz gehandelt wurde. Dieselbe Schnittstelle wie ein Modul unter
lotwise/kurse/tag/; jeder Abruf kostet eine Anfrage an das eingespritzte Netz. Alles erfunden."""
import datetime as dt

from lotwise.kurse.tag import Abruf, Abruffehler, Bedingungen, Kurs


class Tagesquelle:
    NAME, KENNUNG = "Erfundene Börse", "erfunden"
    HOSTS = ("boerse.example.org",)
    PLAETZE = ("Tradegate", "Xetra", "Frankfurt")
    WAEHRUNG = "EUR"
    MAX_JE_ABRUF, MAX_JE_TAG, KLEINSTER_TAKT, VERZOEGERUNG_MIN, ABSTAND_S = 100, 3000, 300, 15, 0
    BEDINGUNGEN = Bedingungen("https://boerse.example.org/bedingungen", "2026-12", "Kostenlos, solange du nichts weitergibst.")

    def __init__(self):
        self.handel = {p: {} for p in self.PLAETZE}      # platz -> {isin: (preis, waehrung, zeit)}
        self.aufrufe = []                                # (platz, gesuchte ISIN)
        self.fehler = {}                                 # platz -> Fehlerklasse
        self.still = set()                               # Plätze ganz ohne Handel (Feiertag)

    def setze(self, platz, isin, preis, zeit, waehrung="EUR"):
        """zeit: Sekunden seit 1970."""
        self.handel[platz][isin] = (preis, waehrung, dt.datetime.fromtimestamp(zeit, dt.UTC))

    def abrufen(self, platz, isins, geladen, von, netz):
        self.aufrufe.append((platz, set(isins)))
        erg = Abruf()
        try:
            netz(f"https://boerse.example.org/{platz}")
            if self.fehler.get(platz):
                raise Abruffehler(self.fehler[platz])
        except Abruffehler as e:
            erg.fehler = e.klasse
            return erg
        erg.handel, erg.bis = platz not in self.still, von + dt.timedelta(minutes=30)      # Dateien bis vor einer Viertelstunde
        for i in isins:
            if i in self.handel[platz] and self.handel[platz][i][2] >= von:
                erg.kurse[i] = Kurs(i, *self.handel[platz][i], platz)
        return erg
