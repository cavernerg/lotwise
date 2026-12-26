"""Zeitmessung für Tempo-Tests, die auf einem beschäftigten Rechner nicht zufällig rot werden: jede Zeit wird mit einer
Eichmessung im selben Browser und Lauf verglichen (DOM bauen, Layout, Rechnen; ein ausgelasteter Rechner verlangsamt beide),
dazu eine weite feste Obergrenze gegen grobe Ausreißer. Die Eichung läuft vor und nach der Messung, es zählt die kleinere."""

EICH_JS = """() => {
  const t = performance.now(), box = document.createElement('div');
  for (let i = 0; i < 2000; i++) { const r = document.createElement('div'); r.textContent = 'Zeile ' + i + ' ' + (i * 1.2345).toFixed(2); box.append(r); }
  document.body.append(box); box.offsetHeight;
  let x = 0; for (let i = 1; i < 300000; i++) x += Math.pow(1 + 1 / i, -0.5);
  box.remove();
  return performance.now() - t + (x < 0 ? 1 : 0);
}"""


def eichung(page, n=3):
    """Millisekunden der Eichaufgabe (die schnellste von n)."""
    return min(page.evaluate(EICH_JS) for _ in range(n))


def zeichnungen(page, art="lotwise:gezeichnet"):
    """Wie oft die App seit dem Laden mit Daten gezeichnet hat (Marken aus app.js)."""
    return page.evaluate(f"performance.getEntriesByName({art!r}).length")


def pruefe(name, ms, eich, faktor, grenze):
    """ms darf höchstens faktor × Eichung und nie mehr als grenze Millisekunden sein."""
    assert ms <= faktor * eich, f"{name}: {ms:.0f} ms > {faktor} × Eichung {eich:.0f} ms"
    assert ms <= grenze, f"{name}: {ms:.0f} ms > {grenze} ms"
