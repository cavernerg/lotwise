"""Jede Seite bei 1440 und 390 px, hell und dunkel: lädt, keine Konsolenfehler, keine fremden Anfragen, kein waagerechtes
Scrollen; Fotos zum Ansehen (LOTWISE_FOTOS)."""
import pytest

from tests.oberflaeche.tempo import eichung, pruefe, zeichnungen

SEITEN = ["#/uebersicht", "#/kaeufe?g=kauf", "#/kaeufe", "#/papier/ZZ00POLA0004", "#/charts", "#/charts/vergleich", "#/ertraege", "#/belege", "#/belege?t=alle",
          "#/abgleich", "#/einstellungen", "#/einstellungen/papiere", "#/einstellungen/berechnung", "#/einstellungen/benachrichtigungen", "#/einstellungen/daten", "#/konto", "#/konten", "#/mehr", "#/kaeufe?k=3", "#/papier/ZZ00GIBTS0000", "#/umsaetze", "#/einstellungen/mcp"]


@pytest.mark.parametrize("breite,schema", [(1440, "light"), (1440, "dark"), (390, "light"), (390, "dark")])
def test_alle_seiten(seite, breite, schema):
    s = seite(breite, schema)
    for adresse in SEITEN:
        s.oeffne(adresse)                                   # wartet, bis keine Anfrage mehr läuft
        s.sauber()
        name = adresse.strip("#/").replace("/", "-").replace("?", "-").replace("=", "-").replace("&", "-")
        if adresse in ("#/uebersicht", "#/kaeufe?g=kauf", "#/kaeufe?k=3", "#/belege", "#/abgleich", "#/papier/ZZ00POLA0004") or schema == "light":
            s.foto(name)


def test_erste_anzeige_ohne_warten(seite):
    """Erneutes Öffnen der Übersicht (Module aus dem Cache): Gerüst vor den Zahlen, die Anfragen fürs erste Bild gleichzeitig
    und je einmal, einmal gerechnet und gezeichnet; die Zeit bis zur Anzeige im Verhältnis zu einer Eichmessung im selben Lauf
    (tempo.py), damit ein ausgelasteter Rechner nicht zufällig rot macht, dazu eine weite feste Grenze."""
    s = seite()
    p = s.oeffne("#/uebersicht")
    eich = eichung(p)
    zeiten = []
    for _ in range(3):
        p.goto("about:blank")
        p.goto(s.basis + "/#/uebersicht")
        p.locator("#depotwert").wait_for()
        zeiten.append(p.evaluate("performance.now()"))
        s.ruhig()
        assert zeichnungen(p) == 1 and zeichnungen(p, "lotwise:geruest") >= 1
        api = p.evaluate("""performance.getEntriesByType('resource').map(e => [new URL(e.name), e.startTime, e.responseEnd])
          .filter(([u]) => u.pathname.startsWith('/api/')).map(([u, a, b]) => [u.pathname + u.search, a, b])""")
        namen = [a[0] for a in api]
        assert len(namen) == len(set(namen)), namen
        depot = next(a for a in api if a[0] == "/api/depot")
        for n in ("/api/status", "/api/einstellungen", "/api/depots"):    # nicht erst nach dem Depot
            assert next(a for a in api if a[0] == n)[1] < depot[2], (n, api)
        assert not [n for n in namen if n.startswith("/api/dokumente")], namen            # die Übersicht zeigt keine Belege mehr
    eich = min(eich, eichung(p))
    print(f"erste Anzeige {[round(t) for t in zeiten]} ms, Eichung {eich:.0f} ms")
    pruefe("erste Anzeige", min(zeiten), eich, 60, 5000)
