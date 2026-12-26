"""Kurse tagsüber für Papiere mit Bestand und scharfer Kursregel: verzögert, nur für Meldungen und die Seite des Papiers.

Sie stehen nur in meldungen.sqlite (kurs_tag, quellplatz), nie bei den Schlusskursen; Rendite, Summen und Export sehen sie nicht.
Eine Quelle ist ein Modul mit
  KENNUNG, NAME, HOSTS             kurzer Schlüssel, Name für die Oberfläche, Rechner, die sie abfragt
  PLAETZE                          Handelsplätze in der Reihenfolge, in der ein Papier seinen Platz bekommt (Zeiten: handelszeiten.py)
  WAEHRUNG                         Währung, in der sie Kurse liefert; Marken in einer anderen prüft tagsüber niemand
  MAX_JE_ABRUF, MAX_JE_TAG         Obergrenzen der Anfragen je Lauf und je Tag; ABSTAND_S Pause zwischen zwei Anfragen
  KLEINSTER_TAKT, VERZOEGERUNG_MIN Sekunden zwischen zwei Läufen, Minuten hinter dem Handel
  BEDINGUNGEN                      ohne Bestätigung eines Verwalters (zustimmung.py) geht keine Anfrage hinaus
  abrufen(platz, isins, geladen, von, netz) -> Abruf   wirft nie Abruffehler, sondern nennt ihn in Abruf.fehler
Der Ablauf (Ziele, Plätze, Grenzen, Rückfall, Speichern) steht in lauf.py."""
import datetime as dt
from dataclasses import dataclass, field

FRISCH_MIN = 45              # so alt darf der Handel höchstens sein, damit ein Kurs etwas auslöst; weiter zurück wird nichts geholt


class Abruffehler(Exception):
    """klasse: 429 | http | netz | ziel | umleitung | zu_gross | format | grenze | ohne_zustimmung. Nie eine Adresse."""

    def __init__(self, klasse):
        super().__init__(klasse)
        self.klasse = klasse


@dataclass(frozen=True)
class Bedingungen:
    link: str
    fassung: str
    satz: str


@dataclass(frozen=True)
class Kurs:
    isin: str
    preis: float
    waehrung: str
    zeit: dt.datetime            # Handelszeit, UTC
    platz: str


@dataclass
class Abruf:
    kurse: dict = field(default_factory=dict)      # ISIN -> Kurs
    geladen: set = field(default_factory=set)      # erledigte Teile (Minuten), die nie wieder geladen werden
    handel: bool = False                           # an diesem Platz wurde überhaupt etwas gehandelt (sonst: Feiertag?)
    bis: dt.datetime | None = None                 # so weit ist der Handel in diesem Abruf gelesen; None: keinen Teil gelesen
    fehler: str | None = None
