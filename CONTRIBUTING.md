# Mitmachen

Fehler meldest du als Issue, Schwachstellen vertraulich (siehe [SECURITY.md](SECURITY.md)). Willst du etwas Größeres
ändern, frag vorher in einem Issue nach. Englisch geht auch (issues and pull requests in English are welcome).

## Bauen und testen

Du brauchst Python 3.13, [uv](https://docs.astral.sh/uv/), Node.js 22 oder neuer und für die Browsertests Google Chrome.

```sh
uv sync
uv run python tools/muster_server.py              # App mit dem erfundenen Musterdepot auf http://127.0.0.1:8765
uv run pytest tests/test_db_schema.py             # eine Testdatei
uv run pytest --ignore=tests/oberflaeche          # ohne den großen Teil der Browsertests
uv run pytest -n auto -m "not messung"            # alles außer den Zeitmessungen, auf mehrere Prozesse verteilt
uv run pytest -m messung                          # die Zeitmessungen, allein
node --test tests/js                              # Tests der Rechenwege im Browser
uv run python tools/pruefen.py                    # alles, wie vor einer Veröffentlichung: der eine Befehl für alle Prüfungen
```

`tools/pruefen.py` verteilt die Tests auf gut ein Drittel der Kerne; mit `PYTEST_XDIST_AUTO_NUM_WORKERS=4` nimmst du weniger. Jeder
Prozess hat eigene Server, Ports und Ordner. Ein Test, der prüft, wie lange etwas dauert, bekommt `@pytest.mark.messung`: Er
läuft danach allein, sonst misst er die anderen Tests mit. Warte in Browsertests auf einen Zustand, nie auf die Zeit.

Lotwise nimmt die Schriften des Geräts. Wie es mit einer anderen aussieht, prüfst du, ohne sie zu installieren:
`LOTWISE_SCHRIFT=/pfad/DejaVuSans.ttf uv run pytest tests/oberflaeche -m "not messung" -n auto`. Scheitert ein Browsertest, liegt ein
Bildschirmfoto davon in `tests/oberflaeche/fotos/fehler`. Der Browser der Tests spricht Deutsch, gleich, welche Sprache dein Rechner hat; mit
`LOTWISE_BROWSERSPRACHE=en-US` fahren dieselben Tests in einem englischen.

Das Image baust du mit `docker compose -f compose.yml -f compose.build.yml build`. Damit Docker es statt des
veröffentlichten startet, steht in `.env` die Zeile `LOTWISE_IMAGE=lotwise:local`.

## Was ein Beitrag braucht

- **Nur erfundene Daten.** Tests, Beispiele und Bildschirmfotos enthalten nie echte Belege, Namen, Kontonummern oder Beträge,
  auch nicht geschwärzt. Papiere bekommen eine ISIN ab `ZZ`, Belege erzeugt `tests/muster/pdf.py`, Adressen enden auf
  `example.org`. Liest Lotwise einen Beleg falsch, bau seinen Aufbau mit erfundenen Werten nach.
- **Einen Test**, der ohne deine Änderung scheitert.
- **Die Beschreibung dazu:** Was Nutzer bemerken, steht in `CHANGELOG.md` und, wenn es dort hingehört, in beiden READMEs und
  in `docs/`. Routen und Antworten des Servers stehen in `lotwise/api_formate.md`.
- **Bei Änderungen an der Oberfläche die Gestaltungsrichtlinie.** Lies vorher [docs/gestaltung.md](docs/gestaltung.md) und hake am Ende
  die Prüfliste darin ab. Sie gilt für jede Seite, jedes Fenster und jeden sichtbaren Text.
- **Neue Pakete nur, wenn es ohne nicht geht.** Danach `betrieb/requirements.txt` neu erzeugen (der Befehl steht in
  `betrieb/Dockerfile`) und das Paket mit seiner Lizenz in `NOTICE.md` eintragen.

Dein Beitrag steht wie Lotwise unter der [AGPL-3.0](LICENSE).
