// Tooltip an Diagrammen (Maus und Tastatur).
import { $, el, ersetze } from '../dom.js';

export function ttZeigen(x, y, inhalt) {
  const tt = $('ttip');
  ersetze(tt, inhalt);
  tt.hidden = false;
  const w = tt.offsetWidth, h = tt.offsetHeight;
  let lx = x + 14, ly = y + 14;
  if (lx + w > innerWidth - 8) lx = x - w - 14;
  if (lx < 8) lx = 8;
  if (ly + h > innerHeight - 8) ly = y - h - 14;
  if (ly < 8) ly = 8;
  tt.style.left = lx + 'px'; tt.style.top = ly + 'px';
}
export const ttWeg = () => { const tt = $('ttip'); if (tt) tt.hidden = true; };
// Zeile im Tooltip: Name (mit Farbmarke), Wert; wertKlasse 'kurs' für Kurse je Stück (bleiben beim Verbergen sichtbar)
export const ttZ = (name, wert, farbklasse, wertKlasse) => el('div', { class: 'tr' }, el('span', null, farbklasse ? el('i', { class: farbklasse }) : null, name), el('b', { class: wertKlasse }, wert));
export const ttK = text => el('div', { class: 'tk' }, text);
