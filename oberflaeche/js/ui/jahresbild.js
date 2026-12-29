// Dividenden und Zinsen je Jahr: dasselbe Bild und dieselbe Tabelle auf „Dividenden & Zinsen“ und kleiner in der Übersicht.
import { el } from '../dom.js';
import { PLATZ_Z, VERBORGEN, eur, kompakt, nf0 } from '../format.js';
import { ertragJahre, istZahlung } from '../rechnen.js';
import { T } from '../texte.js';
import { B, aufklapper } from './bausteine.js';
import { schmal } from './breite.js';
import { saeulen } from './diagramme.js';
import { ttK, ttZ } from './tooltip.js';

const da = v => Math.abs(v) >= 0.005;
// ertragJahre() mit dem, was die Rechnung braucht: stZ Steuern (vor Steuern − Spesen − ausgezahlt), spZ Spesen; extra sind
// Steuern und Gebühren ohne Auszahlung, etwa die Vorab-Steuer auf Fonds.
export function zahlungsJahre(gef) {
  const spesen = new Map();
  for (const r of gef) for (const e of r.ertIn) if (istZahlung(e)) { const y = e.datum.slice(0, 4); spesen.set(y, (spesen.get(y) || 0) + (e.gebuehren || 0)); }
  return ertragJahre(gef).map(([y, a]) => { const spZ = spesen.get(y) || 0; return [y, { ...a, spZ, stZ: a.b - a.n - spZ }]; });
}
const summe = (j, k) => j.reduce((s, x) => s + x[1][k], 0);
// Säulen: unten blau ausgezahlt (Zahl darin, wo Platz ist), oben schraffiert, was abging; die Namen stehen an der letzten Säule
export function jahresBild(box, j, hoehe = 240) {
  const E = T.ertr, eng = schmal(), kurz = eng || box.clientWidth < 440, abzug = da(summe(j, 'spZ')) ? E.abzugSpesen : E.steuer;
  saeulen(box, { titel: E.bild(j[0][0], j[j.length - 1][0], eur(j[0][1].n), eur(j[j.length - 1][1].n)), hoehe: eng ? 200 : hoehe, kat: j.map(([y]) => kurz ? '’' + y.slice(2) : y), fmt: kompakt,
    stapel: [{ name: E.ausgezahlt, farbe: 's1', werte: j.map(x => x[1].n) }, { name: abzug, farbe: 's2', muster: true, werte: j.map(x => Math.max(0, x[1].b - x[1].n)) }],
    tip: i => { const a = j[i][1]; return [ttK(j[i][0]), ttZ(E.ausgezahlt, eur(a.n), 'b-s1'), ttZ(abzug, eur(a.b - a.n), 'b-muster'), ttZ(E.vorSteuern, eur(a.b)), ttZ(E.zahlungen, String(a.z)), da(a.sach) ? ttZ(E.sachwerte, eur(a.sach)) : null]; },
    zahl: eng ? null : i => VERBORGEN.an ? PLATZ_Z : nf0.format(j[i][1].n) });
}
// Dieselben Zahlen als Tabelle, aufklappbar
export function jahresTabelle(j) {
  const E = T.ertr, x = k => da(summe(j, k));
  const sp = [['b', E.vorSteuern], ['stZ', E.steuer], ...(x('spZ') ? [['spZ', E.spesen]] : []), ['n', E.ausgezahltSumme], ...(x('extra') ? [['extra', E.ohneAuszahlung]] : []), ...(x('sach') ? [['sach', E.sachwerte]] : [])];
  return aufklapper('zahlen', E.zahlenZeigen, el('div', { class: 'tab-scroll' }, el('table', { class: 't stapeln' }, el('caption', { class: 'vh' }, E.jeJahr),
    el('thead', null, el('tr', null, el('th', { scope: 'col' }, E.jahr), sp.map(([, t]) => el('th', { scope: 'col', class: 'n' }, t)))),
    el('tbody', null, j.map(([y, a]) => el('tr', null, el('th', { scope: 'row' }, y), sp.map(([k, t]) => el('td', { class: 'n', 'data-sp': t }, B(a[k])))))))), { class: 'dv-zahlen' });
}
