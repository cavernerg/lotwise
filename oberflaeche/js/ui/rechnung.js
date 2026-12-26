// Baustein „Rechnung“: Zeilen mit rechtsbündigen Beträgen, dazwischen ein Wasserfall aus Balken, darunter Strich und Summe.
// Welcher Strich dort steht, entscheidet allein strich() in rechnen.js. Beträge gehen nur über die Formatierer (Beträge verbergen).
import { el, svg } from '../dom.js';
import { betrag, cls, datum, eur, waehrung as zeichen } from '../format.js';
import { T } from '../texte.js';
import { seitenLink } from '../zustand.js';
import { belegAdresse, belegWeg } from './beleg.js';
import { kaufLink } from './rahmen.js';

const BREIT = 1000, SICHTBAR = 3;
// Anfang und Breite jedes Balkens (0 bis 1000): jeder beginnt, wo der vorige aufhört; der Maßstab reicht vom kleinsten zum größten
// Zwischenstand, 0 gehört immer dazu. null: nichts zu zeigen (eine Zeile oder lauter Nullen).
export function stufen(zeilen) {
  const werte = zeilen.map(z => z.wert || 0);
  if (werte.length < 2 || werte.every(v => !v)) return null;
  let s = 0;
  const stand = [0, ...werte.map(v => s += v)], lo = Math.min(...stand), hi = Math.max(...stand), X = v => (v - lo) / (hi - lo || 1) * BREIT;
  return werte.map((v, i) => {
    if (!v) return { von: X(stand[i]), breite: 0 };
    const breite = Math.max(SICHTBAR, X(Math.max(stand[i], stand[i + 1])) - X(Math.min(stand[i], stand[i + 1])));
    return { von: Math.min(X(Math.min(stand[i], stand[i + 1])), BREIT - breite), breite };
  });
}

// Geht die Rechnung auf? Verglichen wird ungerundet. Geht sie nicht auf oder fehlt ein Betrag, wird der Strich gestrichelt; angepasst
// wird nie eine Zeile.
export function geprueft(zeilen, summe, strich) {
  const offen = { ...strich, art: 'offen', grund: strich.art === 'offen' ? strich.grund : 'unbekannt', n: strich.n || 1 };
  if (zeilen.some(z => z.wert == null) || summe == null) return offen;
  if (Math.abs(zeilen.reduce((s, z) => s + z.wert, 0) - summe) <= 0.005 + 1e-9) return strich;
  console.error('Rechnung geht nicht auf');              // ohne Beträge: die Konsole ist kein Ort für sie
  return offen;
}

// Der Satz zum Strich, auch für Vorleseprogramme; '' wenn nichts zu sagen ist
export function strichSatz(s) {
  if (s.art === 'belegt') return s.bis ? T.re.belegtBis(datum(s.bis)) : T.re.belegt;
  if (!s.grund) return '';
  const k = s.grund === 'abgleich' && s.abweichung ? 'abweichung' : s.grund;
  if (k === 'preisFehlt' && s.erloese) return T.re.preisUndErloes(s.n, s.erloese);
  const t = T.re[k];
  return (typeof t === 'function' ? t(s.grund === 'kurs' ? s.datum && datum(s.datum) : s.grund === 'belegFehlt' ? s.fehlt : s.n) : t) + (s.mehr && s.art === 'offen' ? T.re.mehr : '');
}
// Wohin, um es zu beheben: { text, href } oder null
export function strichWeg(s) {
  const text = s.art === 'offen' && T.re.weg[s.grund], wo = s.wo || {};
  const href = { frage: () => seitenLink('belege'), kurs: () => seitenLink('einstellungen', 'h-pap'), konto: () => seitenLink('umsaetze'), vorlaeufig: () => seitenLink('umsaetze'), abgleich: () => seitenLink('abgleich'),
    probe: () => wo.beleg ? belegAdresse(wo.beleg) : wo.id && kaufLink(wo.id, wo.isin) }[s.grund] || (() => wo.id && kaufLink(wo.id, wo.isin));
  const ziel = text && href();
  return ziel ? { text: typeof text === 'function' ? text(s.n) : text, href: ziel, ...(s.grund === 'probe' && wo.beleg ? { beleg: wo.beleg } : {}) } : null;
}
let nr = 0;
// Der Satz sichtbar, mit dem Weg, nur am gestrichelten Strich; die beiden anderen erklärt die Zahl selbst. VOR strichEl()/rechnung() mit
// demselben strich aufrufen: Dann verweist die Zahl auf ihn (aria-describedby) und liest ihn nicht ein zweites Mal vor. hier: Führt der
// Weg dahin, wo man schon ist, bleibt er weg. gross: im gelben Marker (große Zahl der Übersicht).
export function strichHinweis(s, { hier = '', gross = false } = {}) {
  const text = s.art === 'offen' && strichSatz(s), weg = text && strichWeg(s);
  if (!text) return null;
  s.satzId = 'strich-' + (++nr);
  return el('p', { class: 're-satz' }, el(gross ? 'mark' : 'span', { id: s.satzId }, text, gross ? '.' : null), gross ? null : '.',
    weg && weg.href !== hier ? [' ', weg.beleg ? belegWeg(weg.beleg) : el('a', { href: weg.href }, weg.text)] : null);
}
// derselbe Satz als Zusatz unter einer Summe
export const strichZusatz = (s, opt) => { const p = strichHinweis(s, opt); return p ? [...p.childNodes] : null; };
// Eine Zahl mit ihrem Strich, auch außerhalb einer Rechnung (große Zahl der Übersicht, Kennzahl der Papierseite)
export function strichEl(s, ...kinder) {
  const text = strichSatz(s);
  if (text && s.art !== 'offen') {                       // Erklärung wie am Wort (ui/erklaerung.js): Maus, Fokus, Finger
    const id = 'strich-' + (++nr);
    return [el('span', { class: 'r wort' + (s.art === 'belegt' ? ' belegt' : ''), role: 'button', tabindex: '0', 'data-erkl': id, 'aria-describedby': [s.satzId, id].filter(Boolean).join(' '), 'aria-expanded': 'false' }, kinder),
      el('span', { class: 'erkl-text', id }, text)];
  }
  return [el('span', { class: 'r' + (s.art === 'offen' ? ' offen' : ''), 'aria-describedby': s.satzId }, kinder),
    text && !s.satzId ? el('span', { class: 'nur-vorlesen' }, ' ', text) : null];
}

// Gewinn blau, Verlust rot, wie der Balken daneben; das Vorzeichen steht immer dabei. Eigenes Geld und Offenes bleiben dunkel.
const farbe = (z, i) => (i > 0 || z.zugang) && ['plus', 'minus'].includes(balkenArt(z)) ? ' ' + cls(z.wert) : '';
const balkenArt = z => z.offen ? 'offen' : z.art || (z.wert < 0 ? 'minus' : 'plus');
// zeilen: [{ name, sub, wert, art, leer, offen, id, klasse }], summe: { name, wert, strich, sub, vorzeichen } oder null.
// zugang: auch die erste Zeile ist ein Gewinn (mit Plus und Farbe).
// art: 'grund' (erste Zeile, ohne Plus) | 'plus' | 'minus' | 'offen' | 'neutral'; ohne Angabe nach dem Vorzeichen.
// farbig: false, wo Beträge weder Gewinn noch Verlust sind (Kaufpreis aus Kurs und Gebühren).
export function rechnung({ zeilen, summe = null, balken = true, farbig = true, dez = 2, waehrung = 'EUR', name, id }) {
  if (!name) throw new Error('Rechnung ohne Namen');
  const text = (v, plus) => waehrung === 'EUR' ? eur(v, dez, plus) : (plus && v > 0 ? '+' : '') + betrag(v, dez) + ' ' + zeichen(waehrung);
  const st = balken ? stufen(zeilen) : null;
  const kopf = (n, sub) => el('th', { scope: 'row', role: 'rowheader' }, n, sub ? el('span', { class: 'sub' }, sub) : null);
  const zeile = (z, i) => el('tr', { role: 'row', id: z.id, class: z.klasse },
    kopf(z.name, z.sub),
    st ? el('td', { class: 'w', role: 'cell', 'aria-hidden': 'true' }, svg('svg', { viewBox: `0 0 ${BREIT} 14`, preserveAspectRatio: 'none', focusable: 'false' },
      st[i].breite ? svg('rect', { class: 'w-' + balkenArt(z), x: st[i].von.toFixed(1), y: 0, width: st[i].breite.toFixed(1), height: 14 }) : null)) : null,
    el('td', { class: 'n', role: 'cell' }, z.wert != null ? el('span', { class: z.offen ? 'betrag offen' : 'betrag' + (farbig ? farbe(z, i) : '') }, text(z.wert, (i > 0 || !!z.zugang) && z.art !== 'grund'), z.offen ? el('span', { class: 'nur-vorlesen' }, ', ', T.re.offen) : null)
      : z.leer ? el('span', { class: 'leer-text' }, z.leer) : el('span', { class: 'platz' }, el('span', { class: 'nur-vorlesen' }, T.re.fehlt))));
  return el('table', { class: 're' + (st ? '' : ' ohne-balken'), role: 'table', 'aria-label': name, id }, el('tbody', { role: 'rowgroup' }, zeilen.map(zeile),
    summe ? el('tr', { class: 'su', role: 'row' }, kopf(summe.name, summe.sub), st ? el('td', { class: 'w', role: 'cell', 'aria-hidden': 'true' }) : null,
      el('td', { class: 'n', role: 'cell' }, strichEl(geprueft(zeilen, summe.wert, summe.strich || { art: 'einfach', grund: null }), summe.vorzeichen && farbig ? el('span', { class: cls(summe.wert) }, text(summe.wert, true)) : text(summe.wert, !!summe.vorzeichen)))) : null));
}
