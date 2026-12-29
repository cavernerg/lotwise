// Eingabefenster (#formular): getippte, noch nicht gespeicherte Werte gehen nicht ohne Rückfrage verloren, egal ob Esc,
// Zurück-Geste oder „Abbrechen“ (alle Fenster schließen dafür mit close('ab')). Reine Auswahl (Häkchen, Filter) zählt nicht.
import { $, el, ersetze } from '../dom.js';
import { T } from '../texte.js';
import { hinweis, knopf } from './bausteine.js';
import { fokusMerken, fokusVerloren, fokusZurueck } from './fokus.js';

const FELD = 'input:not([type=checkbox]):not([type=radio]):not([type=file]),textarea,select';
const geaendert = f => f.tagName === 'SELECT' ? [...f.options].some(o => o.selected !== o.defaultSelected) && f.value !== '' : f.value !== f.defaultValue;
export const getippt = dlg => [...dlg.querySelectorAll('[data-getippt]')].some(f => f.isConnected && geaendert(f));

export function dialogSchutz(dlg = $('formular')) {
  const zu = dlg.close.bind(dlg), auf = dlg.showModal.bind(dlg);
  // Hat sich die Seite hinter dem offenen Fenster neu gezeichnet, gibt es den auslösenden Knopf nicht mehr: gleichen wiederfinden
  let ausloeser = null;
  dlg.showModal = () => { if (!dlg.open) ausloeser = fokusMerken(); auf(); };
  dlg.addEventListener('close', () => {
    if (dlg.open) return;   // kommt verspätet: das Fenster ist schon wieder offen
    dlg.removeAttribute('aria-labelledby'); dlg.removeAttribute('aria-describedby');      // der Titel gehört zum nächsten Inhalt
    const a = ausloeser; ausloeser = null;
    if (fokusVerloren()) fokusZurueck(a || (() => null));
  });
  const merken = e => { if (e.target.matches(FELD)) e.target.dataset.getippt = '1'; };
  dlg.addEventListener('input', merken, true);
  dlg.addEventListener('change', merken, true);
  const frage = () => dlg.querySelector('.verwerfen');
  const weiter = () => { const f = frage(); if (!f) return; f.remove(); const v = dlg.fokusVorher; if (v && v.isConnected) v.focus(); };
  const fragen = () => {
    if (frage()) { weiter(); return; }
    dlg.fokusVorher = document.activeElement;
    const bleiben = knopf(T.verwerfen.weiter, { onclick: weiter }, 'haupt');
    const box = hinweis('verwerfen', 'of', T.meldung.hinweis, el('b', null, T.verwerfen.frage), [knopf(T.verwerfen.ja, { onclick: () => zu('ab') }, 'leise'), bleiben], { role: 'alertdialog', 'aria-label': T.verwerfen.frage });
    const fuss = dlg.querySelector('.fuss');
    if (fuss) fuss.before(box); else dlg.append(box);
    box.scrollIntoView({ block: 'nearest' }); bleiben.focus();
  };
  dlg.close = wert => { if (wert === 'ab' && dlg.open && getippt(dlg)) fragen(); else zu(wert); };
  // Esc schon als Taste abfangen: ein zweites Esc hintereinander schlösse das Fenster sonst ohne cancel-Ereignis
  dlg.addEventListener('keydown', e => { if (e.key === 'Escape' && !e.defaultPrevented && getippt(dlg)) { e.preventDefault(); fragen(); } });
  dlg.addEventListener('cancel', e => { if (e.target === dlg && !e.defaultPrevented && getippt(dlg)) { e.preventDefault(); if (!frage()) fragen(); } });
}
// Ungesendete Eingaben auf der Seite selbst (nicht in einem Fenster): nur was wirklich anders dasteht als zuvor. Die Auswahl im
// Import zählt nicht, seine Vorschau übersteht den Wechsel ohnehin.
const offeneFelder = () => [...document.querySelectorAll('#seite [data-geaendert]')].filter(f => !f.closest('.import-bereich')
  && (f.type === 'checkbox' ? f.checked !== f.defaultChecked : f.type !== 'radio' && geaendert(f)));
// Darf die Seite weg? Sonst dieselbe Frage wie beim Schließen eines Fensters; weiter() erst nach „Verwerfen“
export function verlassenFragen(weiter) {
  const felder = offeneFelder(), dlg = $('nachfrage');
  if (!felder.length) return true;
  if (dlg.open) dlg.close();
  const bleiben = knopf(T.verwerfen.weiter, { onclick: () => { dlg.close('ab'); felder[0].focus(); } }, 'haupt');
  ersetze(dlg, el('form', { method: 'dialog' }, el('h2', { id: 'h-nachfrage' }, T.verwerfen.frage), el('p', null, T.verwerfen.seite),
    el('div', { class: 'fuss' }, knopf(T.verwerfen.ja, { onclick: () => { dlg.close('ok'); for (const f of felder) delete f.dataset.geaendert; weiter(); } }, 'leise'), bleiben)));
  dlg.showModal(); bleiben.focus();
  return false;
}
// Eingaben, die ein Neuaufbau der Seite kosten würde: ein offenes Formular oder geänderte, noch nicht gesendete Felder
export const ungesichert = () => !!document.querySelector('dialog.formular[open], #seite [data-geaendert]');
// Was nur im Speicher dieses Tabs steht (Rest eines Uploads, Vorschau eines Imports): Es übersteht ein Neuzeichnen, aber kein Verlassen der Seite
const WARTENDES = new Set();
export const wartendes = da => WARTENDES.add(da);
export const wartetHier = () => [...WARTENDES].some(da => da());
// Abgemeldet, aber hier wartet noch etwas: Dieses Fenster verdeckt alles (app.css), bis app.js es wieder wegnimmt. Vom Depot ist nichts mehr zu
// sehen, und verloren geht auch nichts
export function warteblatt() {
  if ($('warteblatt')) return;
  const dlg = el('dialog', { class: 'formular', id: 'warteblatt', 'aria-labelledby': 'h-warteblatt', onkeydown: e => { if (e.key === 'Escape') e.preventDefault(); }, oncancel: e => e.preventDefault() },
    el('form', { method: 'dialog' }, el('h2', { id: 'h-warteblatt' }, T.rahmen.blattTitel), el('p', null, T.rahmen.blatt), el('p', null, T.rahmen.blattWeg),
      el('div', { class: 'fuss' }, knopf(T.rahmen.blattVerwerfen, { onclick: () => location.replace('/anmeldung/') }, 'leise'),
        el('a', { class: 'knopf haupt', href: '/anmeldung/', target: '_blank', rel: 'noopener' }, T.rahmen.blattAnmelden))));
  document.body.append(dlg);
  dlg.showModal();
}
