"""Ist aller Text am Handy ganz zu sehen? Gemessen wird jede gezeichnete Zeile gegen den Bereich, den man wirklich sieht: das Fenster
und jeden Vorfahren, der abschneidet oder in sich schiebt. Ein Vergleich mit dem Rahmen des Fensters genügt nicht, denn ein
Rollbereich darin ist schmaler und verdeckt, was über seinen Rand ragt; auch scrollWidth des Fensters bleibt dann klein."""

BREITEN = (390, 320)
# Hier schiebt man mit Absicht waagerecht; alles andere muss ohne Schieben zu lesen sein
SCHIEBT = {
    ".reiter": "Reiter stehen in einer Zeile; der verblasste Rand zeigt, dass es weitergeht.",
    ".blatt-scroll": "Der Ausschnitt eines Belegs bleibt in lesbarer Größe.",
}

ABGESCHNITTEN = """([breite, schiebt]) => {
  const aus = new Set(), r = document.createRange(), offen = [...document.querySelectorAll('dialog[open]')].pop(), gang = document.createTreeWalker(offen || document.body, NodeFilter.SHOW_TEXT);
  const kurz = k => k.tagName.toLowerCase() + (k.id ? '#' + k.id : '') + (typeof k.className === 'string' && k.className ? '.' + k.className.trim().split(/\\s+/).join('.') : '');
  for (let n; (n = gang.nextNode());) {
    const v = n.parentElement;
    if (!n.data.trim() || !v.checkVisibility({ visibilityProperty: true, opacityProperty: true }) || v.closest('.vh,.nur-vorlesen,script,style,option,svg') || schiebt && v.closest(schiebt)) continue;
    let links = 0, rechts = breite, wer = 'Bildschirm', weg = false;
    for (let k = v; k && k !== document.body; k = k.parentElement) {
      const c = getComputedStyle(k);
      if (c.overflowX !== 'visible' && c.display !== 'inline') {
        const l = k.getBoundingClientRect().left + k.clientLeft, e = l + k.clientWidth;
        weg ||= c.textOverflow === 'ellipsis' || k.clientWidth <= 1;      // mit … gekürzt: der Name steht ganz am Ziel; ein Punkt breit: nur für Vorleser
        if (e < rechts) { rechts = e; wer = kurz(k); }
        if (l > links) links = l;
      }
      if (c.position === 'fixed') break;
    }
    if (weg) continue;
    r.selectNodeContents(n);
    const zu = Math.max(...[...r.getClientRects()].filter(z => z.width > 0.5).map(z => Math.max(z.right - rechts, links - z.left)));
    if (zu > 1) aus.add(`„${n.data.replace(/\\s+/g, ' ').trim().slice(0, 60)}“ in ${kurz(v)} ragt ${Math.round(zu)} px über ${wer}`);
  }
  return [...aus]; }"""


def abgeschnitten(p, breiten=BREITEN):
    """Texte, die bei diesen Breiten nicht ganz zu sehen sind, als Sätze; danach ist das Fenster wieder so breit wie vorher."""
    vorher, aus = p.viewport_size, []
    for b in breiten:
        if p.viewport_size["width"] != b:
            p.set_viewport_size({"width": b, "height": vorher["height"]})
        p.evaluate("() => new Promise(f => requestAnimationFrame(() => requestAnimationFrame(f)))")
        aus += [f"{b} px: {t}" for t in p.evaluate(ABGESCHNITTEN, [b, ",".join(SCHIEBT)])]
    p.set_viewport_size(vorher)
    return aus
