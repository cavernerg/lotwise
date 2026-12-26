// Eingabefelder für Zahlen mit Rückfrage bei mehrdeutiger Schreibweise (1.080), Feldfehler, Fehlerband im Dialog.
import { el, ersetze } from '../dom.js';
import { VERBORGEN, zahlText } from '../format.js';
import { leseZahl } from '../zahl.js';
import { T } from '../texte.js';
import { fehlerBand, haken, knopf } from './bausteine.js';
import { fehlerText, toast } from './meldung.js';

// Ein Zahlenfeld. art: betrag | stueck | kurs. beiAenderung wird nach jeder Eingabe gerufen.
// .lesen() → {ok, wert} | {ok:false, leer} | {ok:false, ...}; .ok(pflicht) → ob speicherbar
// Tausenderpunkt nur mit Nachkommastellen: „1.200,00“ ist eindeutig, „10.000“ wäre selbst wieder mehrdeutig
const feldText = (v, d) => v == null ? '' : new Intl.NumberFormat('de-DE', { useGrouping: d > 0 || !Number.isInteger(v), minimumFractionDigits: d, maximumFractionDigits: Math.max(d, 6) }).format(v);
export function zahlFeld({ name, art = 'betrag', label, wert = null, platz = '', pflicht = false, beiAenderung = () => {}, klasse = '', geld = false }) {
  const input = el('input', { class: 'feld ' + klasse, name, inputmode: 'decimal', autocomplete: 'off', placeholder: platz, value: feldText(wert, art === 'stueck' ? 0 : 2), 'aria-describedby': 'fz-' + name });
  // „Beträge verbergen“: ein vorbelegter Betrag (nicht Kurs, nicht Verhältnis) ist unleserlich (app.css); wer hineinklickt,
  // ersetzt ihn beim Tippen und sieht dann nur die eigene Eingabe. geld: auch eine später gesetzte Vorgabe ist ein Betrag
  let alt = null;
  const verdecken = () => {
    input.classList.add('geheim');
    if (alt != null) { alt = input.value; return; }
    alt = input.value;
    input.addEventListener('focus', () => setTimeout(() => { if (VERBORGEN.an && input.classList.contains('geheim')) input.select(); }));   // erst jetzt prüfen: wer schnell tippt, verliert sonst die erste Ziffer
    input.addEventListener('beforeinput', () => { if (VERBORGEN.an && input.classList.contains('geheim')) input.select(); });   // nie nur einen Teil aufdecken
    input.addEventListener('input', () => input.classList.toggle('geheim', input.value === alt));   // auch nach „Rückgängig“ wieder unleserlich
  };
  const geheim = wert != null && art !== 'kurs' && !/^verh_/.test(name);
  if (geheim) verdecken();
  // wer den Wert ändern will, darf ihn an diesem Feld aufdecken
  const zeigen = geheim && VERBORGEN.an ? el('button', { type: 'button', class: 'knopf leise mini feld-zeigen', onclick: () => { input.classList.remove('geheim'); zeigen.remove(); input.focus(); } }, art === 'stueck' ? T.app.stueckZeigen : T.app.betragZeigen) : null;
  const frage = el('div', { class: 'rueckfrage', id: 'fz-' + name, 'aria-live': 'polite' });
  const pruefe = tippt => {
    const r = leseZahl(input.value, art);
    // beim Tippen noch nichts beanstanden; was schon dasteht, verschwindet, sobald die Zahl stimmt
    const amFeld = !!input.serverfehler;      // ein Satz am Feld (ui/maske.js) gilt, bis dort etwas geändert wird
    if (tippt === true && !r.ok && !r.mehrdeutig && !frage.childElementCount && !amFeld) { input.classList.remove('fehler'); input.removeAttribute('aria-invalid'); frage.dataset.zustand = ''; return r; }
    input.classList.toggle('fehler', amFeld || !r.ok && (!r.leer || (pflicht && input.dataset.beruehrt === '1')));
    input.setAttribute('aria-invalid', String(amFeld || !r.ok && !r.leer));
    const zustand = input.value + '|' + (r.mehrdeutig ? 'm' : r.fehler || '');
    if (frage.dataset.zustand === zustand) return r;   // nicht neu bauen: sonst verschwindet der Knopf unter dem Klick (blur)
    frage.dataset.zustand = zustand;
    if (r.mehrdeutig) {
      const [a, b] = r.mehrdeutig, wort = (v, d) => art === 'stueck' ? T.ein.mehrStueck(zahlText(v, d)) : zahlText(v, d);
      // Klasse „kurs“: Die eigene Eingabe bleibt auch bei verborgenen Beträgen lesbar, sonst ließe sich nicht wählen
      const nimm = (v, d) => el('button', { type: 'button', class: 'knopf klein kurs', onclick: () => { input.value = feldText(v, 0); pruefe(); beiAenderung(); input.focus(); } }, wort(v, d));
      ersetze(frage, el('span', { class: 'kurs' }, T.ein.mehrdeutig(wort(b, 0), wort(a, 2))), ' ', nimm(b, 0), nimm(a, 2));
    } else if (r.fehler) ersetze(frage, el('span', { class: 'feldfehler' }, T.felder_ui.fehler[r.fehler]));
    else ersetze(frage);
    return r;
  };
  input.addEventListener('input', () => { pruefe(true); beiAenderung(); });
  input.pruefe = pruefe;
  input.addEventListener('blur', () => { input.dataset.beruehrt = '1'; pruefe(); });
  const knoten = label == null ? el('span', { class: 'zahlfeld' }, input, zeigen, frage) : el('label', null, el('span', null, label), input, zeigen, frage);
  return { knoten, input, frage, lesen: () => leseZahl(input.value, art), pruefe,
    ok: () => { const r = leseZahl(input.value, art); return r.ok || (!pflicht && r.leer); },
    wert: () => { const r = leseZahl(input.value, art); return r.ok ? r.wert : null; },
    setze: v => { input.value = feldText(v, art === 'stueck' ? 0 : 2); if (geld) verdecken(); pruefe(); } };
}
// hilfe: ein Satz unter dem Feld
export const textFeld = (name, label, { hilfe = null, ...props } = {}) => el('label', null, el('span', null, label), el('input', { class: 'feld', name, maxlength: name === 'grund' ? '500' : null, ...props }), hilfe ? el('span', { class: 'hilfe' }, hilfe) : null);
export const auswahl = (name, label, optionen, wert, props = {}) => el('label', null, el('span', null, label),
  el('select', { class: 'feld', name, ...props }, optionen.map(([w, t]) => el('option', { value: w, selected: w === wert }, t))));
// Auswahl mit Erklärsatz: ein Punkt (oder Haken) je Zeile, der Name in normaler Schrift, darunter leise der Zusatz. Die Vorgabe steht
// zuerst und heißt so. titel ist die legend; steht er schon als Überschrift darüber, liest ihn nur das Vorleseprogramm (stumm).
export const option = (eingabe, name, zusatz, vorgabe = false) => el('label', { class: 'option' }, eingabe,
  el('span', null, el('span', { class: 'option-name' }, name, vorgabe ? ' ' + T.feld.vorgabe : null), zusatz ? el('span', { class: 'es-zusatz' }, zusatz) : null));
export const optionen = (titel, punkte, { stumm = false, ...props } = {}) => el('fieldset', { class: 'optionen', ...props }, el('legend', { class: stumm ? 'vh' : null }, titel), punkte);
// Fehlerband im Dialog: Eingaben bleiben stehen
// Laden misslungen, überall gleich: was fehlt, der Grund und „Noch einmal“ (docs/gestaltung.md, Abschnitt „Zustände“)
export const ladeFehler = (was, e, nochmal) => el('div', { class: 'fehlerband lade-fehler', role: 'alert' }, haken('fe', T.meldung.fehler), el('span', null, was, ' ', fehlerText(e)),
  knopf(T.meldung.nochEinmal, { onclick: nochmal }));
// Eine Handlung ist misslungen: der Grund steht bei dem Knopf, der sie ausgelöst hat. Ist er nicht mehr da, unten als Meldung.
let AUSLOESER = null;
if (typeof document !== 'undefined') for (const art of ['click', 'change']) document.addEventListener(art, e => { const k = e.target.closest && e.target.closest('button,a,input,select'); if (k) AUSLOESER = k; }, true);
export function fehlerAmKnopf(e, k = AUSLOESER) {
  const menue = k && k.closest('.bn-mehr'), sicht = menue || k;
  if (!sicht || !sicht.isConnected || !sicht.getClientRects().length) { toast(fehlerText(e)); return; }
  const ort = sicht.closest('td,th,li,dd') || sicht.closest('.knopfreihe,.werkzeug,.fuss,label,p') || sicht, band = fehlerBand(fehlerText(e)), innen = ort.matches('td,th,li,dd');
  band.classList.add('am-knopf');
  const alt = innen ? ort.querySelector(':scope > .am-knopf') : ort.nextElementSibling;
  if (alt && alt.matches('.am-knopf')) alt.remove();
  if (innen) ort.append(band); else ort.after(band);
  k.addEventListener('click', () => band.remove(), { once: true });
}
export { fehlerBand };
