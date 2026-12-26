// Papiere, die Lotwise selbst angelegt hat: gesammelt durchsehen und bestätigen, mit einem anderen Papier zusammenführen und wieder
// trennen. Alles davon lässt sich mit einem Klick zurücknehmen, darum fragt nichts nach.
import { el, ersetze } from '../dom.js';
import { api, sende } from '../api.js';
import { liste } from '../daten.js';
import { T } from '../texte.js';
import { knopf } from '../ui/bausteine.js';
import { erkl } from '../ui/erklaerung.js';
import { ladeFehler } from '../ui/felder.js';
import { senden } from '../ui/senden.js';
import { alleHaken, auswahlStand, sammelFenster } from '../ui/sammel.js';
import { formDialog, neuLaden, zurueckholen } from './aktionen.js';
import { papierWahl } from './eingabe.js';

const adresse = (isin, tat) => `/api/papiere/${encodeURIComponent(isin)}/${tat}`;

export async function durchsichtDialog() {
  const status = el('p', { class: 'muted klein', role: 'status' }, T.durchsicht.laedt), koerper = el('tbody'), zahl = el('span', { class: 'sammel-zahl' });
  let zeilen = [];
  const gewaehlt = () => zeilen.filter(z => z.haken.checked);
  const alle = alleHaken(() => zeilen.map(z => z.haken), an => { zeilen.forEach(z => { z.haken.checked = an; }); stand(); });
  const haupt = knopf(T.durchsicht.bestaetigen(0), { disabled: true, 'data-schreibt': '', onclick: () => senden(haupt, T.wartet.speichern, async () => {
    const isins = gewaehlt().map(z => z.p.isin);
    await sende('/api/papiere/bestaetigen', { isins });
    dlg.close('ok');
    return { text: T.durchsicht.bestaetigt(isins.length), rueck: zurueckholen(() => sende('/api/papiere/bestaetigen', { isins, bestaetigt: false })), danach: neuLaden };
  }) }, 'haupt');
  const stand = () => { const n = gewaehlt().length; auswahlStand(zahl, haupt, n); haupt.textContent = T.durchsicht.bestaetigen(n); alle.stand(); };
  const sp = T.durchsicht.sp;
  const { dlg } = sammelFenster({ titel: T.durchsicht.titel, text: null, stand: status, alle: alle.knoten, zahl, knoepfe: [knopf(T.akt.abbrechen, { onclick: () => dlg.close('ab') }, 'leise'), haupt],
    inhalt: el('div', { class: 'tab-scroll' }, el('table', { class: 't papiere' }, el('thead', null, el('tr', null, el('th', { class: 'wahl' }, sp.wahl),
      [sp.name, sp.isin, sp.art, sp.land, sp.symbol].map(x => el('th', { scope: 'col' }, x)), el('th', null, el('span', { class: 'vh' }, sp.aktion)))), koerper)) });
  const zeile = p => {
    const haken = el('input', { type: 'checkbox', 'aria-label': T.durchsicht.haken(p.name), onchange: stand }), feld = (wort, wert) => el('td', { 'data-sp': wort }, wert || '–');
    return { p, haken, tr: el('tr', null, el('td', { class: 'wahl' }, haken), el('td', { class: 'p-name' }, p.name), el('td', { 'data-sp': sp.isin }, el('span', { class: 'num' }, p.isin)),
      feld(sp.art, p.art), feld(sp.land, p.land), feld(sp.symbol, p.symbol),
      el('td', null, knopf(T.durchsicht.zusammenTitel, { class: 'knopf leise mini', 'aria-label': `${T.durchsicht.zusammenTitel} ${p.name}`, 'data-schreibt': '', onclick: () => zusammenDialog(p) }))) };
  };
  const holen = async () => {
    try {
      zeilen = (await liste('/api/papiere')).papiere.filter(p => p.ungeprueft).sort((a, b) => a.name.localeCompare(b.name, 'de')).map(zeile);
      ersetze(koerper, zeilen.map(z => z.tr)); status.textContent = zeilen.length ? '' : T.durchsicht.keine; stand();
    } catch (e) { ersetze(status, ladeFehler(T.laden.papiere, e, holen)); }
  };
  stand();
  await holen();
}

// p geht in einem anderen Papier auf; „Rückgängig“ trennt sie wieder
export function zusammenDialog(p) {
  let mit = '';
  // gleich bei der Wahl neu prüfen: Verschwände der Satz am Fuß erst beim Druck auf den Knopf, rutschte der unter dem Finger weg
  const wahl = papierWahl({ label: T.durchsicht.mit, id: 'mitPapier', name: 'mit', gewaehlt: i => { mit = i; if (i) wahl.knoten.dispatchEvent(new Event('change', { bubbles: true })); } });
  const hinweis = el('div');
  formDialog({ titel: T.durchsicht.zusammenTitel, unter: `${p.name}, ${p.isin}`, inhalt: wahl.knoten, danach: hinweis, speichernText: T.durchsicht.zusammen,
    pruefen: () => !mit ? [{ feld: 'mit', satz: T.durchsicht.waehlen }] : mit === p.isin ? [{ feld: 'mit', satz: T.durchsicht.selbst }] : [],
    speichern: async () => {
      await sende(adresse(p.isin, 'zusammenfuehren'), { mit });
      return { text: T.durchsicht.fertig, rueck: zurueckholen(() => sende(adresse(p.isin, 'trennen'), {})) };
    } });
  api('/api/papiere/' + encodeURIComponent(p.isin)).then(({ handkurse: n }) => {
    if (n) ersetze(hinweis, el('p', { class: 'muted klein' }, erkl(T.durchsicht.handkurse, T.durchsicht.handkurseWarum(n)), ' ', T.durchsicht.handkurseBleiben));
  }).catch(() => { /* ohne die Angabe bleibt das Fenster, wie es ist */ });
}

// Knöpfe im Fenster „Papier ändern“: zusammenführen und, was schon zusammengeführt ist, wieder trennen
export function zusammenKnoepfe(p, verbunden, dlg) {
  const trennen = x => { const k = knopf(T.durchsicht.trennen(x.name), { 'data-schreibt': '', onclick: () => senden(k, T.wartet.speichern, async () => {
    await sende(adresse(x.isin, 'trennen'), {});
    dlg.close('ok');
    return { text: T.durchsicht.getrennt, rueck: zurueckholen(() => sende(adresse(x.isin, 'zusammenfuehren'), { mit: p.isin })), danach: neuLaden };
  }) }, 'leise'); return k; };
  return el('div', { class: 'knopfreihe' }, knopf(T.durchsicht.zusammenTitel, { 'data-schreibt': '', onclick: () => zusammenDialog(p) }, 'leise'), verbunden.map(trennen));
}
