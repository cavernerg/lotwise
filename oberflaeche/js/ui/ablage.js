// Belege hochladen, überall gleich: die gestrichelte Fläche mit „Belege hochladen“, leise daneben „Ganzen Ordner auswählen“ und dem
// Satz zum Ziehen. Jeder Knopf öffnet gleich die Dateiauswahl; Fortschritt und Ergebnis stehen auf der Seite der Belege.
import { el } from '../dom.js';
import { mit } from '../laden.js';
import { ausAuswahl } from '../ordner.js';
import { T } from '../texte.js';
import { gehe } from '../zustand.js';
import { knopf } from './bausteine.js';

const mitFinger = () => matchMedia('(pointer: coarse)').matches;
// ganzer Ordner mit Unterordnern (webkitdirectory); auf Geräten ohne Ordnerwahl (Handy) kein Knopf
const ordnerGeht = () => 'webkitdirectory' in HTMLInputElement.prototype && !mitFinger();
export const zuDenBelegen = () => gehe({ k: '', t: 'pruefen', p: '' }, false, 'belege', '');
const laden = dateien => { zuDenBelegen(); mit('belege', m => m.hochladen(dateien)); };

function dateiFeld(ordner, dann, id = null) {
  const feld = el('input', { type: 'file', multiple: true, id, class: 'vh', tabindex: '-1', 'aria-hidden': 'true', accept: ordner ? null : 'application/pdf,.pdf' });
  if (ordner) feld.webkitdirectory = true;
  feld.onchange = () => { const f = [...feld.files]; feld.value = ''; if (f.length) dann(ordner ? ausAuswahl(f) : f); };
  return feld;
}
// Dateiauswahl von überall
export function waehlen(ordner = false, dann = laden) {
  const feld = dateiFeld(ordner, f => { feld.remove(); dann(f); });
  feld.oncancel = () => feld.remove();
  document.body.append(feld); feld.click();
}
// Knopf, der die Dateiauswahl öffnet; bestimmte Belege beim Namen (text). id: das Dateifeld steht fest daneben
export function wahlKnopf({ text = T.ablage.hochladen, art = '', ordner = false, dann = laden, id } = {}) {
  const feld = id ? dateiFeld(ordner, dann, id) : null;
  return [knopf(text, { 'data-schreibt': '', onclick: () => feld ? feld.click() : waehlen(ordner, dann) }, art), feld];
}
// Beide Knöpfe nebeneinander; ids: Namen der beiden Dateifelder
export const wahlKnoepfe = ({ art = 'haupt', dann, ids = [] } = {}) => [wahlKnopf({ art, dann, id: ids[0] }), ordnerGeht() ? wahlKnopf({ text: T.ablage.ordner, art: 'leise', ordner: true, dann, id: ids[1] }) : null];
// Die Fläche; art '' statt 'haupt', wenn die Ansicht schon einen Hauptknopf hat
export const ablage = ({ art, dann, ids, ...props } = {}) => el('div', { class: 'ablage', ...props }, el('div', { class: 'knopfreihe' }, wahlKnoepfe({ art, dann, ids })),
  mitFinger() ? null : el('p', null, T.ablage.ziehen));
// Dateien und Ordner dürfen auf den ganzen bereich gezogen werden; marke zeigt es. Die Einträge gibt es nur im Ereignis selbst, danach
// ist dataTransfer leer.
export function ziehen(bereich, marke, vorher = zuDenBelegen) {
  const mitDateien = e => e.dataTransfer && [...e.dataTransfer.types].includes('Files');
  bereich.ondragover = e => { if (mitDateien(e)) { e.preventDefault(); marke.classList.add('drueber'); } };
  bereich.ondragleave = e => { if (!(e.relatedTarget instanceof Node && bereich.contains(e.relatedTarget))) marke.classList.remove('drueber'); };
  bereich.ondrop = e => {
    if (!mitDateien(e)) return;
    e.preventDefault(); marke.classList.remove('drueber');
    const eintraege = [...(e.dataTransfer.items || [])].filter(i => i.kind === 'file').map(i => i.webkitGetAsEntry && i.webkitGetAsEntry()).filter(Boolean), dateien = [...e.dataTransfer.files];
    if (!eintraege.length && !dateien.length) return;
    vorher();
    mit('hinzufuegen', m => m.gezogenes(eintraege, dateien));
  };
}
