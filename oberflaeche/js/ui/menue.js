// Knopf „Mehr“ am Ende einer Zeile mit den selteneren Handlungen. eintraege: [Text, tun(knopf)] (ändert etwas, bei „nur lesen“ gesperrt;
// was sofort sendet, zeigt das mit senden() am Knopf „Mehr“, denn das Menü ist dann schon zu) oder
// ein fertiger Verweis. vorab: was darüber steht; text: statt „Mehr“ am Knopf; beimOeffnen() lädt nach. Pfeiltasten wandern, Esc und ein Klick daneben schließen;
// nach der Wahl steht der Fokus wieder am Knopf, den das Neuzeichnen über data-k wiederfindet.
import { el } from '../dom.js';
import { T } from '../texte.js';
import { knopf } from './bausteine.js';

export function zeilenMenue(name, schluessel, eintraege, { text = T.meldungen.mehr, vorab = null, beimOeffnen = () => {} } = {}) {
  const id = 'menue-' + schluessel;
  const daneben = e => { if (!huelle.contains(e.target)) zu(); };
  const zu = (fokus = false) => { feld.hidden = true; auf.setAttribute('aria-expanded', 'false'); document.removeEventListener('pointerdown', daneben); if (fokus) auf.focus(); };
  const feld = el('span', { class: 'bn-menue', id, hidden: true }, vorab, eintraege.filter(Boolean).map(x => x instanceof Node ? x
    : el('button', { type: 'button', 'data-schreibt': '', onclick: () => { zu(true); x[1](auf); } }, x[0])));
  const auf = knopf(text, { class: 'knopf leise mini', 'data-k': id, 'aria-label': T.meldungen.mehrZu(text, name), 'aria-expanded': 'false', 'aria-controls': id, onclick: () => {
    if (!feld.hidden) { zu(); return; }
    feld.hidden = false; auf.setAttribute('aria-expanded', 'true');
    document.addEventListener('pointerdown', daneben);
    beimOeffnen();
  } });
  // Auch ein fertiger Knopf im Menü: erst „Mehr“ den Fokus, dorthin kehrt er nach seinem Fenster zurück
  feld.addEventListener('click', e => { if (e.target.closest('button')) auf.focus(); }, true);
  const huelle = el('span', { class: 'bn-mehr', onkeydown: e => {
    if (feld.hidden) return;
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); zu(true); }
    const schritt = { ArrowDown: 1, ArrowUp: -1 }[e.key], alle = [...feld.querySelectorAll('button,a')];
    if (schritt) { e.preventDefault(); alle[(alle.indexOf(document.activeElement) + schritt + alle.length + (schritt < 0 && document.activeElement === auf ? 1 : 0)) % alle.length].focus(); }
  }, onfocusout: e => { if (e.relatedTarget && !huelle.contains(e.relatedTarget)) zu(); } }, auf, feld);
  return huelle;
}
