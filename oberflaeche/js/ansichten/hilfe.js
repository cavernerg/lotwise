// Hilfe: eine kurze Seite für den Einstieg. Die Punkte unter „Was wo steht“ kommen aus der Navigation selbst, die Wörter aus dem
// Wörterbuch (T.woerter): So heißt hier alles wie dort.
import { el, ersetze } from '../dom.js';
import { STATUS } from '../daten.js';
import { adresse, seitenLink } from '../zustand.js';
import { T } from '../texte.js';
import { abschnitt } from '../ui/bausteine.js';
import { SEITEN, kopf } from '../ui/rahmen.js';
import { rechnung } from '../ui/rechnung.js';

const teil = (k, ...inhalt) => abschnitt('h-hilfe-' + k, T.hilfe[k], null, inhalt);
// Die drei Striche unter einer Summe, je an einer kleinen erfundenen Rechnung
const BEISPIELE = {
  belegt: { zeilen: [['kaufpreis', -1000, 'grund'], ['wert', 1150, 'neutral'], ['dividenden', 40]], summe: ['gewinn', 190] },
  einfach: { zeilen: [['maerz', 12, null, true], ['juni', 13, null, true]], summe: ['zusammen', 25] },
  offen: { zeilen: [['kaufpreis', -500, 'grund'], ['wert', 560, 'neutral'], ['steuern', null]], summe: ['gewinn', 60] },
};
const beispiel = ([art, { zeilen, summe }]) => el('figure', { class: 'hf-beispiel' }, rechnung({ name: T.hilfe.striche[art], balken: false,
  zeilen: zeilen.map(([n, wert, a, zugang]) => ({ name: T.hilfe.zeile[n], wert, art: a, zugang, leer: wert == null ? T.hilfe.fehlt : undefined })),
  summe: { name: T.hilfe.zeile[summe[0]], wert: summe[1], strich: { art, grund: null }, vorzeichen: true } }), el('figcaption', null, T.hilfe.striche[art]));

export function hilfe(box) {
  const h = T.hilfe, quelle = STATUS && STATUS.quellcode;
  const schritt = (s, href) => el('li', null, el('b', null, s.titel), el('span', { class: 'block' }, s.text, ' ', el('a', { href }, s.link)));
  const woerter = Object.values(T.woerter).map(w => { const i = w.text.indexOf(': '); return [w.text.slice(0, i), w.text.slice(i + 2)]; }).sort((a, b) => a[0].localeCompare(b[0], 'de'));
  const extern = (href, text) => el('a', { href, target: '_blank', rel: 'noopener' }, text);
  ersetze(box, kopf(T.seiten.hilfe, null), el('div', { class: 'es-inhalt hilfeseite' },
    teil('wasTitel', h.was.map(t => el('p', null, t))),
    teil('schritteTitel', el('ol', { class: 'schritte' },
      schritt(h.schritte.hochladen, seitenLink('belege')), schritt(h.schritte.fragen, adresse('belege', '', { k: '', sel: '', p: '', b: '', t: 'pruefen', st: 'alle', pa: '' })), schritt(h.schritte.ansehen, seitenLink('uebersicht')))),
    teil('rechnungTitel', Object.entries(BEISPIELE).map(beispiel), el('p', null, h.gepunktet), el('p', null, h.hinweise)),
    teil('wo', el('dl', { class: 'wo' }, SEITEN.map(k => el('div', null, el('dt', null, el('a', { href: seitenLink(k) }, T.seiten[k])), el('dd', null, k === 'einstellungen' && STATUS && STATUS.ki !== false ? h.mitKi : h.punkte[k]))))),
    teil('woerterTitel', el('details', { class: 'auf woerter' }, el('summary', null, h.woerterZeigen(woerter.length)), el('dl', { class: 'wo' }, woerter.map(([w, t]) => el('div', null, el('dt', null, w), el('dd', null, t)))))),
    teil('fragenTitel', [...h.fragen, ...(STATUS && STATUS.ki !== false ? h.fragenKi : [])].map(([frage, antwort]) => el('details', { class: 'auf' }, el('summary', null, frage), el('p', null, antwort)))),
    teil('tastenTitel', el('p', { class: 'satz' }, h.tastenText), el('table', { class: 't hf-tasten', 'aria-label': h.tastenTitel }, el('tbody', null, h.tasten.map(([t, was]) => el('tr', null, el('th', { scope: 'row' }, el('kbd', null, t)), el('td', null, was)))))),
    teil('quelleTitel', el('p', null, T.einst.ueberText((STATUS && STATUS.version) || '')), el('p', null, el('a', { class: 'allein', href: '/anmeldung/lizenz.txt', target: '_blank', rel: 'noopener' }, T.einst.lizenz), quelle ? [' · ', extern(quelle, h.quellcode)] : null))));
}
