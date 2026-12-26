// Knopf, der ohne Fenster sofort etwas sendet (docs/gestaltung.md, Abschnitt 6): Solange die Antwort aussteht, ist er gesperrt und nennt
// die Tat („Wird eingelesen …“; warten, ui/maske.js). Der Erfolg steht unten als Meldung, der Fehler am Knopf; danach ist er wieder frei.
import { toast } from './meldung.js';
import { knopf } from './bausteine.js';
import { fehlerAmKnopf } from './felder.js';
import { sendet, warten } from './maske.js';
import { kaufElement } from './fokus.js';

const warte = ms => new Promise(f => setTimeout(f, ms));

// Mit einem vorhandenen Knopf (Absenden eines Formulars, „Mehr“ einer Zeile). tun() sendet und gibt zurück, was danach geschieht: nichts,
// den Text der Meldung oder { text, rueck (Rückgängig), danach (zeichnet die Seite neu) }. worte(e): eigener Text für einen Fehler.
export async function senden(k, wort, tun, { worte = null } = {}) {
  if (sendet(k)) return;
  const abschnitt = k.closest('section[aria-labelledby]'), frei = warten(k, wort);
  try {
    const r = await tun(), { text = null, rueck, danach } = typeof r === 'string' ? { text: r } : r || {};
    if (text) toast(text, rueck);
    if (danach) await danach();
    frei();
    // Neu gezeichnet, und niemand hat den Fokus übernommen: zum selben Knopf. Er kommt vielleicht erst mit einer späteren Antwort; erst
    // wenn die Seite ruhig ist und es ihn nicht mehr gibt, geht der Fokus zur Überschrift des Abschnitts
    for (let ruhig = 0, n = 0; !k.isConnected && document.activeElement === document.body && n < 100; n++) {
      const gleicher = k.dataset.k && kaufElement(k.dataset.k);
      if (gleicher) { gleicher.focus({ preventScroll: true }); return; }
      ruhig = document.documentElement.hasAttribute('data-anfragen') ? 0 : ruhig + 1;
      if (ruhig < 3) { await warte(50); continue; }
      const h = abschnitt && document.getElementById(abschnitt.getAttribute('aria-labelledby')) || document.querySelector('#seite h1');
      if (h) { h.tabIndex = -1; h.focus({ preventScroll: true }); }
      return;
    }
  } catch (e) {
    frei();
    fehlerAmKnopf(worte ? Object.assign(new Error(), { code: 'x', text: worte(e) }) : e, k);
  }
}
export const sendeKnopf = (text, wort, tun, { worte, ...props } = {}, art = '') =>
  knopf(text, { 'data-schreibt': '', ...props, onclick: e => senden(e.currentTarget, wort, () => tun(e), { worte }) }, art);
