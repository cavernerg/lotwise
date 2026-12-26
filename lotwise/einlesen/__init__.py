"""Einlesen von Bankbelegen. Hängt die Nachbewertung an: erst die Verweise auf neu gebuchte Belege (verweise.py), der Abgleich samt den Splits, die er bestätigt (splits.py), dann Kontoumsätze und Käufe ohne Abrechnung,
zurückgenommene Buchungen aus Kontozeilen (selbst.py),
die Suche nach Lücken (offen.py), dann die Einzahlungen und Auszahlungen von Hand
(kontobuchungen.py), zuletzt die Einordnung der Kontobewegungen (einordnung.py)."""
from lotwise import db
from lotwise.abgleich import bank
from lotwise.einlesen import buchen_aus_extrakt, einordnung, konto, kontobuchungen, massnahmen, offen, selbst, uebertraege, verweise
from lotwise.kern import buchen, verknuepfen

from lotwise.kurse import splits

for _haken in (verweise.umhaengen, splits.ruecknahmen, bank.nachbewerten, splits.selbst_buchen, konto.nachbewerten, selbst.nachbewerten, massnahmen.nachbewerten,
               uebertraege.nachbewerten, offen.nachbewerten, splits.nachbewerten,
               kontobuchungen.abgleichen, einordnung.nachbewerten):
    if _haken not in db.NACHBEWERTUNG:
        db.NACHBEWERTUNG.append(_haken)
if buchen_aus_extrakt.loesen_pruefen not in verknuepfen.VOR_LOESEN:
    verknuepfen.VOR_LOESEN.append(buchen_aus_extrakt.loesen_pruefen)
for _pruefung in (selbst.vor_wieder, splits.vor_wieder):
    if _pruefung not in buchen.VOR_WIEDER:
        buchen.VOR_WIEDER.append(_pruefung)
