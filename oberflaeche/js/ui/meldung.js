// Meldung unten mit optionalem „Rückgängig“; Fehlertexte aus Antworten der API.
import { $, el, ersetze } from '../dom.js';
import { datum } from '../format.js';
import { T } from '../texte.js';

let uhr, T_EL = null;
const toastEl = () => T_EL || (T_EL = $('toast'));
// über einem offenen Dialog wäre die Meldung sonst nicht bedienbar (alles außerhalb ist inert): in den obersten Dialog hängen
export function toastAnheften() {
  const t = toastEl(), oben = [...document.querySelectorAll('dialog[open]')].pop() || document.body;
  if (t.parentElement !== oben) oben.append(t);
}
export function toast(text, rueck, knopfText = T.meldung.rueckgaengig) {
  const t = toastEl();
  const k = rueck ? el('button', { type: 'button', 'data-schreibt': knopfText === T.meldung.rueckgaengig ? '' : null, onclick: async () => {
    t.hidden = true; await rueck();
    // der Knopf ist weg: Hat der Weg zurück nichts gewählt, geht es am Titel der Seite weiter
    const h = document.activeElement === document.body && document.querySelector('#seite h1');
    if (h) { h.tabIndex = -1; h.focus({ preventScroll: true }); }
  } }, knopfText) : null;
  ersetze(t, el('span', null, text), k);
  toastAnheften();
  t.hidden = false;
  // die Zeit steht, solange die Maus darüber ist oder der Fokus darin, und beginnt danach neu
  const zu = () => { clearTimeout(uhr); uhr = setTimeout(() => { t.hidden = true; }, rueck ? 9000 : 6000); };
  t.onmouseenter = () => clearTimeout(uhr);
  t.onmouseleave = () => { if (!t.contains(document.activeElement)) zu(); };
  if (!t.dataset.haelt) { t.dataset.haelt = '1'; t.addEventListener('focusin', () => clearTimeout(uhr)); t.addEventListener('focusout', () => { if (!t.matches(':hover')) t.neu(); }); }
  t.neu = zu;
  zu();
}
// Text für einen Fehler der API (Codes und Gründe aus api_formate.md 0)
// Feldfehler des Servers ({feld: text}) in Sätzen: fehlende Pflichtfelder als Bitte, andere als „Feld: Grund“; nie der rohe Feldname
const istPflicht = v => /^(Pflichtfeld|fehlt)/.test(String(v || ''));
export function felderText(felder, beschriftung = {}) {
  const name = k => beschriftung[k] || T.felder[k] || k;
  const e = Object.entries(felder || {});
  const pflicht = e.filter(([, v]) => istPflicht(v)).map(([k]) => T.feldPflicht[k] || T.feldPflichtAllg(name(k)));
  const andere = e.filter(([, v]) => !istPflicht(v)).map(([k, v]) => name(k) + ': ' + v);
  return [...pflicht, andere.length ? T.meldung.regelFelder(andere.join('; ')) : null].filter(Boolean).join(' ');
}
// die genannten Felder im Formular markieren (bis zur nächsten Eingabe) und das erste in den Blick nehmen
export function felderMarkieren(felder, wurzel, fokus = true) {
  if (!wurzel || !felder) return;
  let erstes = null;
  for (const k of Object.keys(felder)) {
    const f = wurzel.querySelector(`[name="${k}"]`);
    if (!f) continue;
    f.classList.add('fehler'); f.setAttribute('aria-invalid', 'true');
    // Nennt der Server einen Grund, steht er unter dem Feld; bei einem Zahlenfeld im vorhandenen Platz dafür
    const v = felder[k], text = typeof v !== 'string' ? '' : istPflicht(v) ? T.feldPflicht[k] || T.feldPflichtAllg(T.felder[k] || k) : v, alt = f.getAttribute('aria-describedby');
    const grund = text ? el('span', { class: 'feldfehler', id: 'ff-' + k }, text) : null;
    if (f.serverfehler) f.serverfehler();
    if (grund) { f.after(grund); f.setAttribute('aria-describedby', [alt, grund.id].filter(Boolean).join(' ')); }
    const weg = f.serverfehler = () => {
      f.classList.remove('fehler'); f.removeAttribute('aria-invalid'); f.serverfehler = null;
      if (grund) { grund.remove(); if (alt) f.setAttribute('aria-describedby', alt); else f.removeAttribute('aria-describedby'); }
    };
    f.addEventListener('input', weg, { once: true }); f.addEventListener('change', weg, { once: true });
    erstes = erstes || f;
  }
  if (erstes && fokus) erstes.focus();
}
export function fehlerText(e) {
  if (!e) return T.meldung.unbekannt;
  if (e.unklar) return T.meldung.unklar;
  if (e.code === 'offline') return e.lesend ? T.meldung.offline : T.rahmen.gesperrt;
  if (e.code === 'abgelaufen') return T.meldung.abgelaufen;
  const zuerst = ((e.daten || {}).fehler || {}).zuerst;
  if (e.code === 'konflikt' && zuerst && zuerst.length) return T.meldung.konflikt.erstZurueck(zuerst.map(z => T.fragen.vom(T.art[z.art] || z.art, datum(z.datum))));
  if (e.code === 'konflikt') return T.meldung.konflikt[e.grund] || e.text || T.meldung.konflikt.allgemein;
  if (e.code === 'regel') return Object.keys(e.felder || {}).length ? felderText(e.felder) : (e.text || T.meldung.regel);
  if (e.code === 'nicht_gefunden') return T.meldung.nichtGefunden;
  if (e.code === 'anmeldung') return T.meldung.anmeldung;
  if (e.grund === 'grosser_upload') return T.meldung.grosserUpload;
  if (e.grund === 'neu_lesen') return T.meldung.lesenBelegt;
  if (e.code === 'bremse') return T.meldung.bremse(e.warten || (e.daten && e.daten.fehler && e.daten.fehler.warten));
  if (e.status === 507) return T.meldung.speicherVoll;
  if (e.status === 408) return T.meldung.zuLangsam;
  if (e.code === 'verboten') return T.meldung.verboten;
  if (e.status === 413) return T.meldung.zuGross;
  return e.text ? e.text + (e.kennung ? ' (' + e.kennung + ')' : '') : e.lesend ? T.meldung.internLesen : T.meldung.intern;
}
