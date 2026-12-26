# Schwachstellen melden

Melde eine Schwachstelle bitte **nicht** als öffentliches Issue, sondern vertraulich über GitHub: im Repository auf
„Security“, dann „Report a vulnerability“. Die Meldung sehen nur du und die Betreuer des Projekts. Englisch geht auch
(reports in English are welcome).

Hilfreich sind:

- die Version (in Lotwise unter „Einstellungen“) und wie Lotwise läuft (Image `ghcr.io/cavernerg/lotwise` oder
  selbst gebaut, Reverse Proxy, SSO),
- die Schritte, mit denen sich das Problem zeigt, am besten mit dem Musterdepot (`uv run python tools/muster_server.py`),
- was jemand damit erreichen kann.

Hänge nie echte Belege, Datenbanken, Sicherungen oder Exporte an, auch nicht in einer vertraulichen Meldung.

## Welche Versionen Korrekturen bekommen

Nur die neueste veröffentlichte Version. Ältere bekommen keine eigenen Korrekturen; aktualisiere auf die neueste.

## Was bekannt und so gewollt ist

- Wer den Server oder den Docker-Host verwaltet, kann alle Daten lesen. Die Konten schützen die Nutzer voreinander, nicht
  vor dem Betreiber.
- Datenbank, Sicherungen und Gesamtexport sind nicht verschlüsselt; sie gehören auf einen verschlüsselten Datenträger.
- Ohne https gehen Passwörter lesbar durchs Netz. Wie du Lotwise absicherst, steht in [docs/anmeldung.md](docs/anmeldung.md).

Schwachstellen in PyMuPDF oder einem anderen Paket meldest du bitte dort. Hier zählt, wenn Lotwise dadurch angreifbar ist.
