// Was alle Sammelfenster („viele Fälle auf einmal“) gleich haben: Einleitung, der Haken „Alle auswählen“ über der Liste, der Fuß mit
// der Zahl links und die Rückfrage beim Schließen mitten im Lauf. Den Ablauf (Senden, Wiederholen, Nachsehen) hat jedes Fenster selbst.
import { $, el, ersetze } from '../dom.js';
import { T } from '../texte.js';
import { hinweis, knopf } from './bausteine.js';
import { erklAn, erklLoesen } from './erklaerung.js';
import { oeffnen } from './maske.js';

export const einleitung = text => el('p', { class: 'muted klein' }, text);
const sammelFuss = (zahl, ...knoepfe) => el('div', { class: 'fuss' }, zahl, knoepfe);
// Die gemeinsame Hülle: Titel ohne Anzahl (die steht am Knopf), Einleitung, Stand, „Alle auswählen“, die Liste, der Fuß. Beim Öffnen liegt
// der Fokus auf dem Titel, denn die Liste lädt noch. Zurück: das Fenster und sein Formular
export function sammelFenster({ titel, text, stand = null, alle = null, inhalt, zahl, knoepfe, klasse = 'papiere-dlg' }) {
  const dlg = $('formular'), h = el('h2', { id: 'h-formular', tabindex: '-1' }, titel);
  const form = el('form', { method: 'dialog', novalidate: true, onsubmit: e => e.preventDefault() }, h, text ? [].concat(text).map(einleitung) : null, stand, alle, inhalt, sammelFuss(zahl, ...knoepfe));
  oeffnen(dlg, { klasse: `breit ${klasse} sammel fester-fuss`, titelId: 'h-formular', inhalt: form, fokus: h });
  return { dlg, form };
}
// Zahl links im Fuß und der Hauptknopf dazu: ohne Auswahl ist er gesperrt, und der Grund steht als Erklärung an ihm. Solange
// der Lauf arbeitet, ist er auch mit Auswahl gesperrt
export function auswahlStand(zahl, haupt, n, laeuft = false) {
  zahl.textContent = T.sammel.ausgewaehlt(n);
  haupt.disabled = !n || laeuft;
  if (n || laeuft) erklLoesen(haupt); else erklAn(haupt, T.sammel.erst);
}
// ein Haken für viele: an, wenn alle Zeilen an sind, dazwischen, wenn ein Teil an ist, auch weil sich eine Zeile nicht auswählen lässt
export function hakenStand(haken, an, von, gesamt = von) {
  haken.checked = von > 0 && an === gesamt; haken.indeterminate = an > 0 && an < gesamt; haken.disabled = !von;
}
// waehlbar(): die Haken, die sich gerade auswählen lassen; gesamt(): wie viele Zeilen offen sind, auch die gesperrten; setze(an) wählt alle
// oder, wenn schon alle wählbaren gewählt sind, keinen. stand() nach jeder Änderung aufrufen
export function alleHaken(waehlbar, setze, gesamt = () => waehlbar().length) {
  const haken = el('input', { type: 'checkbox', disabled: true, onchange: () => setze(!waehlbar().every(x => x.checked)) });
  return { knoten: el('label', { class: 'schalter sammel-alle' }, haken, el('span', null, T.sammel.alle)),
    stand: () => { const h = waehlbar(); hakenStand(haken, h.filter(x => x.checked).length, h.length, gesamt()); } };
}
// Schließen mitten im Lauf nur nach Rückfrage; was schon erledigt ist, bleibt. laeuft(): arbeitet der Lauf?, anhalten(): nach dem Paket Schluss
export function schliessenFragen(dlg, band, frage, laeuft, anhalten) {
  const schliessen = () => {
    if (!laeuft()) { dlg.close('ab'); return; }
    ersetze(band, hinweis('', 'ca', T.sammel.laeuft, frage, [
      knopf(T.sammel.schliessenJa, { onclick: () => { anhalten(); ersetze(band, el('p', { class: 'muted klein' }, T.sammel.haeltAn)); } }),
      knopf(T.sammel.weiterlaufen, { onclick: () => ersetze(band) }, 'leise')]));
  };
  dlg.oncancel = e => { if (laeuft()) { e.preventDefault(); schliessen(); } };
  return schliessen;
}
// Ein Paket einer Sammelaufgabe senden, für alle Sammelfenster gleich: bis zu drei Versuche. Bleibt die Antwort aus (Abbruch am Proxy,
// Verbindung weg), zuerst nachsehen, was der Server schon erledigt hat, dann mit dem Rest weiter.
//   senden(teil)     schickt das Paket und wertet die Antwort aus
//   offene()         Kennungen, die der Server noch offen hat; id(z): Kennung einer Zeile
//   erledigt(z)      der Server hat z erledigt, nur seine Antwort fehlte
//   nochmal(versuch) vor jedem weiteren Versuch; angehalten(): dann keinen weiteren
// Zurück: null (gesendet), { fehler } (abgelehnt, mit Grund) oder { stumm: true } (dreimal keine Antwort)
export async function paketSenden(teil, { senden, offene, id, erledigt, nochmal, angehalten = () => false }) {
  for (let versuch = 1; teil.length; versuch++) {
    try { await senden(teil); return null; }
    catch (e) {
      if (!e.unklar && e.status !== 0) return { fehler: e };
      try {
        const offen = await offene();
        teil.filter(z => !offen.has(id(z))).forEach(erledigt);
        teil = teil.filter(z => offen.has(id(z)));
      } catch (e2) { /* auch das Nachsehen ging nicht: noch einmal versuchen */ }
      if (!teil.length) return null;
      if (versuch >= 3 || angehalten()) return { stumm: true };
      nochmal(versuch + 1);
      await new Promise(r => setTimeout(r, versuch * 2000));
    }
  }
  return null;
}
