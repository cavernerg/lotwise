// Leiste für Suche und Filter über einer Liste: überall dieselbe Folge (Ansicht oder Zeitraum, Suche, bis zu zwei offene Filter,
// „Filter“ für alles Weitere, Sortierung, Ausgaben leise rechts), darunter jeder gesetzte Filter als Schildchen. Filtern tut die Seite.
import { el } from '../dom.js';
import { knopf } from './bausteine.js';
import { T } from '../texte.js';

const mitTeil = (teil, k) => { if (k) k.dataset.teil = teil; return k; };
export const leiste = ({ ansicht, suche, filter = [], mehr, sortierung, ausgabe = [] }, klasse = '') => {
  const aus = ausgabe.filter(Boolean);
  return el('div', { class: ('werkzeug leiste ' + klasse).trim() }, mitTeil('ansicht', ansicht), mitTeil('suche', suche), filter.map(f => mitTeil('filter', f)), mitTeil('mehr', mehr),
    mitTeil('sortierung', sortierung), aus.length ? mitTeil('ausgabe', el('div', { class: 'rechts' }, aus)) : null);
};
// Suchfeld, entprellt: suchen(text) schreibt die Suche in die Adresse. Wird die Seite dabei neu gezeichnet, geht das Tippen im neuen
// Feld weiter. Die Taste „/“ (app.js) findet es an data-suche.
export function suchFeld({ id, wert, platz, name, suchen, warte = 200 }) {
  const feld = el('input', { type: 'search', class: 'feld suche', id, placeholder: platz, value: wert, 'aria-label': name, 'aria-keyshortcuts': '/', 'data-suche': '', autocomplete: 'off' });
  let uhr;
  feld.oninput = () => {
    feld.defaultValue = feld.value;   // eine Suche ist keine Eingabe: beim Verlassen keine Rückfrage
    clearTimeout(uhr);
    uhr = setTimeout(() => {
      if (!feld.isConnected) return;
      suchen(feld.value);
      const neu = document.getElementById(id);
      if (neu && neu !== feld) { neu.focus(); neu.setSelectionRange(neu.value.length, neu.value.length); }
    }, warte);
  };
  return feld;
}
// Knopf „Filter“ mit der Zahl der gesetzten Filter; auf: ein Feld darunter statt eines Fensters klappt auf und zu
export const filterKnopf = (id, n, onclick, auf) => knopf(T.filterleiste.filter(n), { id, onclick, 'aria-expanded': auf == null ? null : String(auf) });
// Gesetzte Filter: liste [{ text, weg, name }] (null fällt weg); zurueck() nimmt alle auf einmal zurück; ohne zurueck
// (es passt nichts) steht dieser Weg in der leeren Ansicht darunter
export function schildchen(liste, zurueck) {
  const l = liste.filter(Boolean);
  if (!l.length) return null;
  // das Schildchen verschwindet gleich: der Fokus geht vorher zum nächsten Bedienteil, das bleibt
  const dann = tun => () => { const b = [...document.querySelectorAll('#seite .leiste :is(select,button)[id]'), document.querySelector('#seite [data-suche]')].find(k => k && k.checkVisibility()); if (b) b.focus({ preventScroll: true }); tun(); };
  return el('div', { class: 'chips', role: 'group', 'aria-label': T.filterleiste.gesetzt },
    l.map(c => el('span', { class: 'chip' }, c.text, el('button', { type: 'button', 'aria-label': c.name, onclick: dann(c.weg) }, '×'))),
    zurueck ? knopf(T.filterleiste.zurueck, { 'data-teil': 'zurueck', onclick: dann(zurueck) }, 'leise') : null);
}
// ein Filter mit Namen und Wert, z. B. „Land: USA“
export const filterChip = (name, wert, weg) => ({ text: name + ': ' + wert, weg, name: T.filterleiste.weg(name, wert) });
export const suchChip = (q, weg) => q ? { text: T.filterleiste.suche(q), weg, name: T.filterleiste.sucheWeg } : null;
