// DOM nur über el()/svg() und textContent (CSP: keine Inline-Skripte, keine style-Attribute; Maße über CSSOM `stil`).
// „Beträge verbergen“: jeder Text und title/aria-label läuft hier durch ohneBetraege (außer in Elementen der Klasse „kurs“).
import { VERBORGEN, ohneBetraege } from './format.js';

const SVGNS = 'http://www.w3.org/2000/svg';

function setze(n, props) {
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === 'stil') { for (const [p, w] of Object.entries(v)) n.style.setProperty(p, w); continue; }
    if (k === 'style') throw new Error('style-Attribut verboten');
    if (k.startsWith('on') && typeof v === 'function') { n.addEventListener(k.slice(2), v); continue; }
    if (k === 'text') { n.textContent = v; continue; }
    if (k === 'wert') { n.value = v; continue; }
    n.setAttribute(k, v === true ? '' : VERBORGEN.an && (k === 'title' || k === 'aria-label') ? ohneBetraege(String(v)) : String(v));
  }
}
function anhaengen(n, kinder) {
  for (const k of kinder.flat(Infinity)) {
    if (k == null || k === false || k === '') continue;
    n.append(k instanceof Node ? k : document.createTextNode(VERBORGEN.an && !(n.classList && n.classList.contains('kurs')) ? ohneBetraege(String(k)) : String(k)));
  }
  return n;
}
export function el(tag, props, ...kinder) {
  const n = document.createElement(tag);
  setze(n, props);
  return anhaengen(n, kinder);
}
export function svg(tag, props, ...kinder) {
  const n = document.createElementNS(SVGNS, tag);
  setze(n, props);
  return anhaengen(n, kinder);
}
export const ersetze = (n, ...kinder) => { n.replaceChildren(); return anhaengen(n, kinder); };
export const $ = id => document.getElementById(id);
export const ikon = (name, gr = 18) => svg('svg', { width: gr, height: gr, 'aria-hidden': 'true', focusable: 'false' }, svg('use', { href: '#i-' + name }));
