"""Meldungen: Lotwise meldet Ereignisse eines Kontos über Dienste des Nutzers (Apprise).

Alles liegt je Konto in nutzer/<id>/meldungen.sqlite (db.py), nicht in depot.sqlite: Auswertung und Versand zählen den
Datenstand nie hoch und stehen nicht im Gesamtexport. Kein Schreibweg der depot.sqlite ruft hier etwas auf; ausgewertet und
gesendet wird im Zeitplan (melder.py) mit eigener Leseverbindung. Zugangsdaten der Meldewege liegen verschlüsselt
(geheim.py), versendet wird nur über bote.py nach der Zielprüfung."""
