"""Helfer der Tests aus der Sicht eines Neulings: alle Texte einer Seite einsammeln, auch Beschriftungen und Erklärungen."""
SEITEN = ["#/uebersicht", "#/kaeufe?g=kauf", "#/kaeufe", "#/kaeufe?k=10", "#/charts", "#/charts/vergleich", "#/ertraege", "#/belege", "#/abgleich", "#/umsaetze", "#/umsaetze?uf=a%3Dliste", "#/umsaetze?uf=a%3Dkonten", "#/meldungen",
          "#/einstellungen/depots", "#/einstellungen/papiere", "#/einstellungen/berechnung", "#/einstellungen/benachrichtigungen", "#/einstellungen/daten", "#/einstellungen/mcp", "#/einstellungen/darstellung", "#/einstellungen/ueber", "#/konto", "#/konten"]

TEXTE_JS = """() => {
  const aus = [], w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (w.nextNode()) { const e = w.currentNode.parentElement; if (e && !e.closest('script,style')) aus.push(w.currentNode.data); }
  for (const e of document.querySelectorAll('body *')) for (const a of ['title', 'aria-label', 'placeholder']) if (e.getAttribute(a)) aus.push(e.getAttribute(a));
  return aus.filter(t => t.trim());
}"""


def texte(page):
    """Alles, was die Seite sagt: Textknoten (auch zugeklappt), title, aria-label, Platzhalter."""
    return page.evaluate(TEXTE_JS)


def funde(page, *woerter):
    """Texte mit einem der Wörter; „In der Fachsprache …“ im Wörterbuch darf sie nennen."""
    return [t for t in texte(page) if any(w in t.split("In der Fachsprache")[0] for w in woerter)]
