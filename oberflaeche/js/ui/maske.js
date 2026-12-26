// Gemeinsamer Teil aller Eingabefenster (docs/gestaltung.md 6): öffnen, Satz am Feld, Zusammenfassung über dem Knopf, der Knopf beim
// Warten. formDialog und rueckfrage (ansichten/aktionen.js) setzen darauf auf, ebenso die Fenster mit eigener Hülle (eingabe.js,
// einordnen.js, hinzufuegen.js). Ein Eintrag der Prüfung heißt { feld, name, satz }: Name des Felds im Formular, sein Name in der
// Zusammenfassung (ohne: die Beschriftung), der Satz darunter. falsch: dort steht etwas, es stimmt nur nicht; ohne satz sagt das
// Zahlenfeld selbst, was daran nicht stimmt.
import { ApiFehler } from '../api.js';
import { el, ersetze } from '../dom.js';
import { T } from '../texte.js';
import { fokusMerken, fokusVerloren, fokusZurueck } from './fokus.js';
import { nurLesen } from './sperre.js';

const alleFelder = (form, name) => [...form.querySelectorAll(`[name="${CSS.escape(name)}"]`)];
// Beschriftung eines Felds ohne Erklärung, Hilfe und „(freiwillig)“
function nameVon(form, name) {
  const f = alleFelder(form, name)[0], traeger = f && (f.closest('label:not(.schalter)') || f.closest('fieldset'));
  const text = traeger && (traeger.querySelector(':scope > legend, :scope > span') || {}).cloneNode?.(true);
  if (!text) return traeger && traeger.getAttribute('aria-label') || T.felder[name] || name;
  for (const n of text.querySelectorAll('.erkl-text')) n.remove();
  return text.textContent.replace(' ' + T.ein.freiwillig, '').trim();
}

// Fenster öffnen oder neu füllen. Der Titel (titelId) benennt es für Vorlesehilfen; ohne fokus ist das erste Feld dran.
const FELD = 'input:not([hidden],[type=hidden],:disabled),select:not(:disabled),textarea:not(:disabled)';
// Beim Schließen geht der Fokus dorthin, wo das erste Fenster aufging, auch wenn eines auf das andere folgte (der Browser fände nur das alte Fenster)
let AUSLOESER = null, SUCHE = null;
const zurueckZumAusloeser = () => {
  if (!fokusVerloren()) return;
  if (AUSLOESER && AUSLOESER.isConnected) AUSLOESER.focus();
  else if (SUCHE) fokusZurueck(SUCHE);                         // die Seite hat sich inzwischen neu gezeichnet
};
export function oeffnen(dlg, { klasse = '', titelId, beschreibung = null, inhalt, fokus = null }) {
  dlg.className = ('formular ' + klasse).trim();
  dlg.setAttribute('aria-labelledby', titelId);
  if (beschreibung) dlg.setAttribute('aria-describedby', beschreibung); else dlg.removeAttribute('aria-describedby');
  ersetze(dlg, inhalt);
  dlg.onclose = null; dlg.oncancel = null; dlg.returnValue = '';
  if (!dlg.open) {
    const a = document.activeElement;
    if (a && a !== document.body && !a.closest('dialog')) { AUSLOESER = a; SUCHE = fokusMerken(); }
    dlg.addEventListener('close', zurueckZumAusloeser, { once: true });
    dlg.showModal();
  }
  dlg.scrollTop = 0;
  const erstes = fokus || [...inhalt.querySelectorAll(FELD)].find(f => f.getClientRects().length) || inhalt.querySelector('.fuss button.haupt');
  if (erstes) erstes.focus();
}

// Satz am Feld, bis dort etwas geändert wird; ein zugeklappter Teil mit dem Feld geht auf. Zurück: das Feld
export function amFeld(form, name, satz) {
  const felder = alleFelder(form, name), f = felder.find(x => x.getClientRects().length) || felder[0];
  if (!f) return null;
  for (let d = f.closest('details'); d && form.contains(d); d = d.parentElement.closest('details')) d.open = true;
  if (f.serverfehler) f.serverfehler();
  if (!satz) { f.dataset.beruehrt = '1'; if (f.pruefe) f.pruefe(); return f; }
  const gruppe = f.type === 'radio' || f.type === 'checkbox' ? f.closest('fieldset') : null, ort = gruppe || f.closest('label') || f.parentElement;
  const id = 'fehlt-' + name, s = el('span', { class: 'feldfehler hz-fehlt', id }, satz), legende = gruppe && gruppe.querySelector(':scope > legend');
  if (legende) legende.after(s); else if (gruppe) gruppe.prepend(s); else ort.append(s);
  const beschrieben = x => (x.getAttribute('aria-describedby') || '').split(' ').filter(i => i && i !== id);
  f.setAttribute('aria-describedby', [...beschrieben(f), id].join(' '));
  f.setAttribute('aria-invalid', 'true'); f.classList.add('fehler');
  const weg = f.serverfehler = () => {
    ort.removeEventListener('input', weg); ort.removeEventListener('change', weg);
    f.serverfehler = null; s.remove(); f.classList.remove('fehler'); f.removeAttribute('aria-invalid');
    const rest = beschrieben(f);
    if (rest.length) f.setAttribute('aria-describedby', rest.join(' ')); else f.removeAttribute('aria-describedby');
    if (f.pruefe) f.pruefe(true);
  };
  ort.addEventListener('input', weg); ort.addEventListener('change', weg);
  return f;
}

// Einmal beim Knopf: wie viel noch fehlt und nicht stimmt; was es ist, steht am Feld. zeige(l) nennt es, zeige([]) räumt es weg.
export function zusammenfassung(id = 'esFehlt') {
  const knoten = el('p', { class: 'fehlertext es-fehlt', id, role: 'status' });
  const zeige = (l, form = null) => {
    const namen = falsch => [...new Set(l.filter(x => !!x.falsch === falsch).map(x => x.name || nameVon(form, x.feld)))], fehlt = namen(false), falsch = namen(true);
    const satz = [fehlt.length ? T.ein.esFehlt(fehlt.length) : null, falsch.length ? T.ein.bittePruefen(falsch.length) : null].filter(Boolean).join(' ');
    if (knoten.textContent !== satz) knoten.textContent = satz;
  };
  return { knoten, zeige };
}
// Alles Beanstandete zeigen, in der Reihenfolge der Felder; der Fokus geht ins erste
export function beanstanden(form, l, summe) {
  const ort = x => alleFelder(form, x.feld)[0];
  const da = [...l].sort((a, b) => { const x = ort(a), y = ort(b); return !x || !y || x === y ? 0 : x.compareDocumentPosition(y) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1; });
  summe.zeige(da, form);
  const erstes = da.map(x => amFeld(form, x.feld, x.satz)).find(Boolean);
  if (erstes) erstes.focus();
}

// Was der Server zu einzelnen Feldern sagt ({feld: Grund}), aufgeteilt: am: Einträge für Felder dieses Formulars; rest: alles andere.
// namen: heißt ein Feld im Formular anders als beim Server, { passwort: 'neu' }
const istPflicht = v => /^(Pflichtfeld|fehlt)/.test(v);
export function vomServer(form, felder, namen = {}) {
  const am = [], rest = {};
  for (const [k, v] of Object.entries(felder || {})) {
    const feld = namen[k] || k, grund = String(v ?? '');
    if (!alleFelder(form, feld).length) { rest[k] = v; continue; }
    const satz = istPflicht(grund) ? T.feldPflicht[k] || T.feldPflichtAllg(nameVon(form, feld)) : !grund || /^[a-z_]+$/.test(grund) || v === true ? T.ein.amFeldFalsch
      : grund[0].toUpperCase() + grund.slice(1) + (/[.!?]$/.test(grund) ? '' : '.');
    am.push({ feld, satz, falsch: !istPflicht(grund) });
  }
  return { am, rest };
}
// Von einem Fenster selbst geworfen: wirkt wie eine Ablehnung des Servers mit einem Satz am Feld
export const feldFehler = felder => new ApiFehler(422, { code: 'regel', felder });

// Bausteine für pruefen(fd): ein leeres Textfeld; ein Zahlenfeld (zahlFeld), das leer ist oder keine brauchbare Zahl enthält
export const leerPruefen = (fd, feld, satz) => String(fd.get(feld) || '').trim() ? [] : [{ feld, satz }];
export const zahlPruefen = (f, name, satz) => { const r = f.lesen(); return r.ok ? [] : [{ feld: f.input.name, name, satz: r.leer ? satz : null, falsch: !r.leer }]; };

// Kurze Hilfe direkt unter einem Feld (label mit einem Eingabefeld); eine lange Erklärung gehört ans Wort (erkl)
export function mitHilfe(label, text) {
  const f = label.querySelector('input,select,textarea'), id = 'hilfe-' + f.name;
  f.setAttribute('aria-describedby', [f.getAttribute('aria-describedby'), id].filter(Boolean).join(' '));
  return el('div', { class: 'mit-hilfe' }, label, el('p', { class: 'hilfe', id }, text));
}

// Beim Warten ist der Knopf gesperrt und sagt, was geschieht. Gesperrt heißt aria-disabled, nicht disabled: So behält er den Fokus.
// data-name: sein eigenes Wort, unter dem ihn fokus.js wiederfindet. Zurück: die Rückstellung
const halt = e => { e.preventDefault(); e.stopImmediatePropagation(); };
export const sendet = k => k.getAttribute('aria-busy') === 'true';
export function warten(k, wort) {
  const inhalt = [...k.childNodes], label = k.getAttribute('aria-label');
  k.dataset.name = (label || k.textContent).trim();
  k.setAttribute('aria-busy', 'true'); k.setAttribute('aria-disabled', 'true');
  k.removeAttribute('aria-label'); k.replaceChildren(wort);
  k.addEventListener('click', halt, true);             // auch Eingabe- und Leertaste und Enter in einem Feld des Formulars
  return () => {
    k.removeEventListener('click', halt, true);
    k.replaceChildren(...inhalt); k.removeAttribute('aria-busy'); delete k.dataset.name;
    if (label) k.setAttribute('aria-label', label);
    // Ist die Verbindung inzwischen weg, bleibt er gesperrt, bis sperre.js ihn freigibt
    if (nurLesen() && k.matches('[data-schreibt]')) k.dataset.gesperrt = ''; else k.removeAttribute('aria-disabled');
  };
}
// Fuß: die Zusammenfassung über den Knöpfen, links leise der Weg zurück, rechts die eine Tat
export const fuss = (summe, zurueck, tat) => el('div', { class: 'fuss' }, summe && summe.knoten, zurueck, tat);
