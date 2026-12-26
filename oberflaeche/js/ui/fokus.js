// Der Fokus übersteht das Neuzeichnen: vor dem Zeichnen merken, wo er stand, danach dasselbe Element (gleiche Kennung, gleiche
// Kaufnummer oder gleiche Beschriftung) wiederfinden. Listen, die erst laden, bekommen kurz Zeit; gibt es das Element nicht
// mehr (z. B. weil die Frage beantwortet ist), geht der Fokus zum nächsten Schritt, sonst zum Inhalt – nie an den Seitenanfang.
import { $ } from '../dom.js';

// data-name: Ein Knopf, der gerade sendet, zeigt ein anderes Wort (ui/senden.js); wiedergefunden wird er unter seinem eigenen
const name = n => (n.dataset.name || n.getAttribute('aria-label') || (n.matches('input,select,textarea') ? n.name : n.textContent) || '').replace(/[▲▼]/g, '').trim();
export const kaufElement = k => document.querySelector(`#seite [data-k="${CSS.escape(k)}"]`);

export function fokusMerken() {
  const a = document.activeElement, w = a && a.closest('#seite');
  if (!w || a === w) return null;
  const { id, tagName } = a, k = a.dataset.k, t = name(a);
  if (id) return () => $(id);
  if (k) return () => kaufElement(k);
  const gleiche = () => [...$('seite').querySelectorAll(tagName)].filter(x => name(x) === t);
  const nr = gleiche().indexOf(a);
  return () => gleiche()[nr] || null;
}
// Fokus verloren: auf dem Seitenkörper oder (wenige Millisekunden lang nach dem Schließen) noch in einem schon geschlossenen Fenster
export const fokusVerloren = () => { const a = document.activeElement; return !a || a === document.body || !!a.closest('dialog:not([open])'); };
let uhr = null;
export function fokusZurueck(suche) {
  clearInterval(uhr);
  let ziel = null, ruhig = 0, n = 0;
  const setze = k => { if (k) { k.focus({ preventScroll: true }); if (document.activeElement === k) ziel = k; } };
  setze(suche());
  // bis die Seite ruhig ist: eine späte Antwort kann das Element noch einmal ersetzen
  uhr = setInterval(() => {
    const weg = fokusVerloren();
    if (weg ? ziel && ziel.isConnected : document.activeElement !== ziel) { clearInterval(uhr); return; }   // Nutzer hat weitergemacht
    if (weg) { ziel = null; setze(suche()); }
    ruhig = document.documentElement.hasAttribute('data-anfragen') ? 0 : ruhig + 1;
    if (ruhig < 3 && ++n < 50) return;
    clearInterval(uhr);
    if (!ziel) setze($('naechsterSchritt') || $('main'));
  }, 100);
}
