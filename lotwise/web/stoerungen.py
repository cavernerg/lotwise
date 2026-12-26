"""Konten, bei denen nach einem Update etwas offen ist; nur im Arbeitsspeicher, jeder Versuch setzt oder löscht seinen Eintrag.

art: „neupruefung“ (Neuprüfung oder Nachtragen gescheitert, das Konto bleibt benutzbar; gesetzt vom Zeitplan) oder „geschlossen“ (das
Depot lässt sich nicht öffnen oder umstellen; gesetzt von web.app.oeffne). Gelesen von GET /api/status, den Fehlerantworten zu
geschlossenen Konten und dem Herzschlag."""


def merken(app, nutzer, art):
    app.state.stoerungen[nutzer.id] = (nutzer.name, art)


def weg(app, nutzer):
    app.state.stoerungen.pop(nutzer.id, None)


def nur(app, ids):
    """Gelöschte Konten vergessen."""
    for i in set(app.state.stoerungen) - set(ids):
        app.state.stoerungen.pop(i, None)


def arten(app) -> set:
    return {art for _, art in list(app.state.stoerungen.values())}


def liste(app, nutzer) -> list[dict]:
    """Was dieser Nutzer sehen darf: sein eigenes Konto, der Verwalter alle; das eigene zuerst."""
    if nutzer is None:
        return []
    aus = [{"konto": i, "name": name, "eigen": i == nutzer.id, "art": art} for i, (name, art) in list(app.state.stoerungen.items())
           if nutzer.verwalter or i == nutzer.id]
    return sorted(aus, key=lambda x: (not x["eigen"], x["konto"]))
