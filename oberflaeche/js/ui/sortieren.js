// Sortierbare Spaltenköpfe, in jeder Tabelle gleich: Der Name ist ein Knopf, ▲ und ▼ zeigen die Richtung, ein zweiter Klick dreht sie um.
// o = { sort, dir: 'auf' | 'ab', setze(schluessel, dir) }
import { el } from '../dom.js';
import { T } from '../texte.js';
import { erkl, erklAn } from './erklaerung.js';

// Knopf im Kopf; was die Spalte bedeutet, steht beim Darüberfahren und bei Fokus, der Klick sortiert
export function sortKnopf(o, k, text, erklaerung, zusatz) {
  const b = el('button', { type: 'button', onclick: () => o.setze(k, o.sort === k ? (o.dir === 'ab' ? 'auf' : 'ab') : o.erste && o.erste[k] || 'ab') },
    text, o.sort === k ? (o.dir === 'auf' ? ' ▲' : ' ▼') : '', zusatz ? el('span', { class: 'sub' }, zusatz) : null);
  return erklaerung ? erklAn(b, erklaerung) : b;
}
export const richtung = (o, ...ks) => ks.includes(o.sort) ? (o.dir === 'auf' ? 'ascending' : 'descending') : null;
// Kopfzeile aus [{ k (ohne: nicht sortierbar), text, klasse, erkl }]
export const kopfZellen = (o, spalten) => spalten.map(s => el('th', { scope: 'col', class: s.klasse, 'aria-sort': s.k && o ? richtung(o, s.k) : null },
  s.k && o ? el('span', { class: 'th-in' }, sortKnopf(o, s.k, s.text, s.erkl)) : s.erkl ? erkl(s.text, s.erkl) : s.text));
// Zeilen nach dem gewählten Wert; Leeres steht immer hinten, bei Gleichstand bleibt die Reihenfolge
export function sortiert(l, o, wert) {
  const f = o.dir === 'auf' ? 1 : -1, leer = v => v == null || v === '';
  return l.map((x, i) => [wert[o.sort](x), i, x]).sort(([a, i], [b, j]) => leer(a) || leer(b) ? leer(a) - leer(b) || i - j
    : f * (typeof a === 'number' ? a - b : String(a).localeCompare(String(b), 'de', { numeric: true })) || i - j).map(x => x[2]);
}
// Am Handy ist der Kopf der Tabelle verborgen: dieselbe Wahl als Liste. spalten wie bei kopfZellen
// ohneWahl: wie die Reihenfolge heißt, solange nichts gewählt ist
export const sortWahl = (o, spalten, id, ohneWahl = null) => el('select', { class: 'feld nur-schmal', id, 'aria-label': T.kaeufe.sortiert, onchange: e => { if (e.target.value) o.setze(...e.target.value.split('|')); } },
  o.sort ? null : el('option', { value: '', selected: true }, ohneWahl),
  spalten.filter(s => s.k).flatMap(s => ['auf', 'ab'].filter(d => (o.sort === s.k && o.dir === d) || d === (o.erste && o.erste[s.k] || 'ab')).map(d =>
    el('option', { value: s.k + '|' + d, selected: o.sort === s.k && o.dir === d }, T.kaeufe.sortiertNach(s.text, d === (o.erste && o.erste[s.k] || 'ab') ? '' : d)))));
