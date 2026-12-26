// Einstellung, die sofort gilt: Haken oder Auswahl ohne „Speichern“ (docs/gestaltung.md, Abschnitt 8).
import { el } from '../dom.js';
import { fehlerAmKnopf } from './felder.js';
import { toast } from './meldung.js';

// knoten: der Haken oder die Auswahl. speichern(wert) → Text der Meldung oder [Text, rückgängig]; ohne Rückgabe sieht man die Wirkung
// selbst. neu(): was danach neu zu laden ist. Scheitert das Speichern, springt die Wahl zurück, und der Grund steht daneben.
export function sofort(knoten, speichern, neu) {
  const felder = () => [...knoten.querySelectorAll('input')], stand = () => felder().map(x => x.checked);
  let vorher = stand();
  knoten.addEventListener('change', async e => {
    const x = e.target, { name, value } = x, gewaehlt = x.type === 'checkbox' ? x.checked : value;
    const alt = knoten.parentElement && knoten.parentElement.querySelector(':scope > .am-knopf');
    if (alt) alt.remove();
    for (const f of felder()) { delete f.dataset.geaendert; f.disabled = true; }   // sofort gespeichert: beim Verlassen keine Rückfrage
    const fertig = () => felder().forEach(f => { f.disabled = false; f.defaultChecked = f.checked; });
    const fokus = () => { const y = document.querySelector(`input[name="${name}"]` + (x.type === 'checkbox' ? '' : `[value="${CSS.escape(value)}"]`)); if (y && (document.activeElement === document.body || !document.activeElement.isConnected)) y.focus({ preventScroll: true }); };
    try {
      const m = await speichern(gewaehlt);
      if (m) toast(...[m].flat());
      vorher = stand();
      fertig();
    } catch (f) {
      felder().forEach((y, i) => { y.checked = vorher[i]; });
      fertig();
      fehlerAmKnopf(f, knoten);
      fokus();
      return;
    }
    try { if (neu) await neu(); } catch (f) { fehlerAmKnopf(f, knoten); }
    fokus();
  });
  return knoten;
}
// Ein Haken, der sofort gilt
export const schalter = (name, text, an, props, speichern, neu) => sofort(el('label', { class: 'schalter' }, el('input', { type: 'checkbox', name, checked: an, ...props }), text), speichern, neu);
