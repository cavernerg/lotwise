// Tafel „Bankkonten“ (Seite „Konten“, Ansicht „Konten und Regeln“).
import { el, ersetze } from '../dom.js';
import { api } from '../api.js';
import { liste } from '../daten.js';
import { T } from '../texte.js';
import { adresse } from '../zustand.js';
import { VERBORGEN, betrag, datum, eur } from '../format.js';
import { abschnitt, knopf, leereAnsicht, marke, mehrKnopf } from '../ui/bausteine.js';
import { fehlerAmKnopf, ladeFehler, textFeld } from '../ui/felder.js';
import { leerPruefen } from '../ui/maske.js';
import { erkl } from '../ui/erklaerung.js';
import { senden } from '../ui/senden.js';
import { mit } from '../laden.js';
import { formDialog, neuLaden, rueckfrage, zurueckholen } from './aktionen.js';

// Bankkonten (api_formate 17): Endung, Währung, Depot, Name (änderbar), Zahl der Umsätze; Ausblenden mit den Zahlen der Vorschau
// (was verloren geht, was bleibt, wahlweise auch die Auszüge löschen), Wiedereinblenden. Die volle Nummer steht hier nicht.
export function bankkontenTafel() {
  const box = el('div', { class: 'k-rand' });
  bankkonten(box);
  const tafel = abschnitt('h-bk', T.bankkonten.titel, T.bankkonten.schutz, box);
  tafel.id = 'bankkonten';
  return tafel;
}
async function bankkonten(box) {
  try {
    const [{ bankkonten: da }, { depots }, { zuordnungen }] = await Promise.all([liste('/api/bankkonten'), liste('/api/depots'), liste('/api/einlesen/zuordnungen')]);
    // Eine Kontonummer, die bisher nur auf Abrechnungen steht, hat noch keine Zeilen, gehört aber schon zu einem Depot
    const l = [...da, ...zuordnungen.filter(z => z.art === 'konto' && !da.some(k => k.zuordnung === z.id)).map(z => ({ id: z.id, nummer: z.nummer, depot: z.ziel, zuordnung: z.id, nur: true }))];
    const zuordnen = k => { const z = zuordnungen.find(x => x.id === k.zuordnung); return z ? knopf(T.bankkonten.depotAendern, { class: 'knopf leise mini', 'data-schreibt': '', 'aria-label': `${T.bankkonten.depotAendern}: ${k.nummer}${k.waehrung ? ' ' + k.waehrung : ''}`, onclick: () => mit('einstellungen', m => m.zuordnungAendern(z, depots)) }) : null; };
    const name = id => (depots.find(d => d.id === id) || {}).name || id;
    ersetze(box, l.length ? el('div', { class: 'tab-scroll' }, el('table', { class: 't umbruch stapeln', id: 'bankkontenTab' }, el('caption', { class: 'vh' }, T.bankkonten.titel),
      el('thead', null, el('tr', null, Object.entries(T.bankkonten.sp).map(([k, t]) => el('th', { scope: 'col', class: k === 'zeilen' ? 'n' : '' }, t)), el('th', { scope: 'col' }, el('span', { class: 'vh' }, T.einst.sp.aktion)))),
      el('tbody', null, l.map(k => el('tr', { 'data-id': k.id }, el('th', { scope: 'row', class: 'num bk-nr' }, k.ohne_nummer ? T.bankkonten.ohneNummer : k.nummer), el('td', { 'data-sp': T.bankkonten.sp.waehrung }, k.waehrung || '–'),
        el('td', { 'data-sp': T.bankkonten.sp.depot }, k.depot ? name(k.depot) : erkl(marke('ne', T.bankkonten.ohneDepot), T.bankkonten.ohneDepotErkl)), el('td', { 'data-sp': T.bankkonten.sp.name }, k.name || el('span', { class: 'muted' }, T.umsaetze.kontoKurz(k.nummer))),
        el('td', { 'data-sp': T.bankkonten.sp.auszuege }, k.bereiche && k.bereiche.length ? [T.bankkonten.vonBis(datum(k.bereiche[0][0]), datum(k.bereiche[k.bereiche.length - 1][1])), k.luecken.length ? el('span', { class: 'sub' }, T.bankkonten.mitLuecken) : null] : '–'),
        el('td', { class: 'n', 'data-sp': T.bankkonten.sp.zeilen }, k.nur ? T.bankkonten.keineAuszuege : k.umfang === 'aus' ? marke('ne', T.bankkonten.ausgeblendet) : k.zeilen.toLocaleString('de-DE')),
        el('td', null, k.nur ? zuordnen(k) : [bkKnopf(k, k.name ? T.bankkonten.umbenennen : T.bankkonten.benennen, bankkontoName, 'name-'), k.umfang === 'aus' ? bkKnopf(k, T.bankkonten.einblenden, einblenden, 'bk-') : bkKnopf(k, T.bankkonten.ausblenden, ausblenden, 'bk-'), zuordnen(k)])))))) : leereAnsicht('klein', { satz: T.bankkonten.keine }));
  } catch (e) { ersetze(box, ladeFehler(T.laden.bankkonten, e, () => bankkonten(box))); }
}
// Vorgelesen nennt jeder Knopf sein Bankkonto; data-k: aus „Ausblenden“ wird „Wieder einblenden“, der Fokus bleibt an der Stelle
const bkKnopf = (k, text, fn, art) => knopf(text, { class: 'knopf leise mini', 'data-schreibt': '', 'data-k': art + k.id, 'aria-label': `${text}: ${T.umsaetze.kontoName(k.nummer, k.waehrung, k.ohne_nummer ? k.name : null)}`, onclick: e => fn(k, e.currentTarget) });
const bkPfad = k => '/api/bankkonten/' + encodeURIComponent(k.id);
const nummer = k => T.umsaetze.kontoName(k.nummer, k.waehrung);
const gegenstand = k => k.ohne_nummer ? T.umsaetze.kontoName(k.nummer, k.waehrung, k.name) : T.bankkonten.gegenstand(nummer(k), k.name);
function bankkontoName(k) {
  // Ohne Nummer ist der Name das Einzige, woran man es erkennt: Dort darf er nicht leer sein
  formDialog({ titel: k.name ? T.bankkonten.umbenennenTitel : T.bankkonten.benennenTitel, unter: gegenstand(k), inhalt: textFeld('name', k.ohne_nummer ? T.bankkonten.namePflicht : T.bankkonten.name, { value: k.name || '', maxlength: 60, autocomplete: 'off', hilfe: k.ohne_nummer ? null : T.bankkonten.nameHilfe }), speichernText: T.akt.namenSpeichern,
    pruefen: fd => k.ohne_nummer ? leerPruefen(fd, 'name', T.feldPflicht.name) : [],
    speichern: async fd => { await api(bkPfad(k), { methode: 'PUT', daten: { name: String(fd.get('name') || '').trim() || null } }); return T.bankkonten.umbenannt; } });
}
// Alle Einzahlungen und Auszahlungen von Hand mit ihrem Stand, auch zurückgenommene und solche, zu denen eine Frage offen ist: In den
// Kontobewegungen stehen sie dann nicht. Ohne solche Buchungen bleibt die Tafel weg.
export function kontobuchungenTafel() {
  const box = el('div', { hidden: true }), K = T.kontobuchung;
  const stand = b => !b.aktiv ? K.stand.weg : b.bestaetigt ? K.stand.bestaetigt : b.frage ? el('a', { href: adresse('belege', '', { t: 'pruefen', p: String(b.frage) }) }, K.stand.frage) : K.stand.zaehlt;
  const geld = b => { const v = b.art === 'auszahlung' ? -b.betrag : b.betrag; return b.waehrung === 'EUR' ? eur(v, 2, true) : (v > 0 && !VERBORGEN.an ? '+' : '') + betrag(v) + ' ' + b.waehrung; };
  const pfad = '/api/kontobuchungen?aktiv=alle&je_seite=50', koerper = el('tbody'), fuss = el('div', { class: 'fuss-z' });
  const reihe = b => el('tr', null, el('th', { scope: 'row' }, datum(b.datum)), el('td', { 'data-sp': K.sp.art }, T.umsaetze.art[b.art]), el('td', { 'data-sp': K.sp.konto }, b.konto_name), el('td', { class: 'n', 'data-sp': K.sp.betrag }, geld(b)),
    el('td', { 'data-sp': K.sp.stand }, stand(b)), el('td', null, knopf(b.aktiv ? T.einordnen.aendern : K.ansehen, { class: 'knopf leise mini', 'data-schreibt': '', 'aria-label': `${b.aktiv ? T.einordnen.aendern : K.ansehen}: ${T.umsaetze.art[b.art]}, ${datum(b.datum)}`,
      onclick: () => mit('kontobuchung', m => m.kontobuchungOeffnen(b.id)) })));
  // Weitere Stücke hängt der Knopf an; „Weniger zeigen“ geht auf das erste zurück
  function zeige(d, erste) {
    const n = koerper.rows.length, beginnen = () => { ersetze(koerper); zeige(erste, erste); fuss.firstChild.focus(); };
    koerper.append(...d.buchungen.map(reihe));
    if (n) koerper.rows[n].querySelector('button').focus();
    const rest = d.anzahl - koerper.rows.length;
    fuss.hidden = d.anzahl <= erste.buchungen.length;
    ersetze(fuss, d.anzahl > erste.buchungen.length ? mehrKnopf(!d.weiter, T.zeigen.aeltere(Math.min(50, rest)), () => liste(pfad + '&ab=' + encodeURIComponent(d.weiter)).then(neu => zeige(neu, erste), fehlerAmKnopf), beginnen) : null);
  }
  liste(pfad).then(d => {
    if (!d.anzahl) return;
    box.hidden = false;
    ersetze(box, abschnitt('h-kb', K.tafel, null, el('div', { class: 'tab-scroll' }, el('table', { class: 't umbruch stapeln', id: 'kbTafel' }, el('caption', { class: 'vh' }, K.tafel),
      el('thead', null, el('tr', null, Object.entries(K.sp).map(([k, t]) => el('th', { scope: 'col', class: k === 'betrag' ? 'n' : '' }, t)), el('th', { scope: 'col' }, el('span', { class: 'vh' }, T.einst.sp.aktion)))),
      koerper)), fuss));
    zeige(d, d);
  }).catch(e => { box.hidden = false; ersetze(box, ladeFehler(T.laden.kontobuchungen, e, () => box.replaceWith(kontobuchungenTafel()))); });
  return box;
}
const einblenden = (k, knopfE) => senden(knopfE, T.wartet.einblenden, async () => {
  const r = await api(bkPfad(k), { methode: 'PUT', daten: { umfang: 'alle' } });
  return { text: T.bankkonten.eingeblendet(r.bankkonto.zeilen), rueck: zurueckholen(() => api(bkPfad(k), { methode: 'PUT', daten: { umfang: 'aus' } })), danach: neuLaden };
});
// Erst die Vorschau holen, dann fragt das Fenster
const ausblenden = (k, knopfE) => senden(knopfE, T.allg.laedt, async () => {
  const v = await api(bkPfad(k) + '?vorschau=1', { methode: 'PUT', daten: { umfang: 'aus', auszuege_loeschen: true } });
  setTimeout(() => ausblendenDialog(k, v));            // danach: der Knopf ist dann wieder frei und bekommt beim Schließen den Fokus
});
function ausblendenDialog(k, v) {
  const g = v.geloescht, a = v.auszuege;
  const loeschen = el('label', { class: 'schalter' + (a.loeschbar ? '' : ' aus') }, el('input', { type: 'checkbox', name: 'auszuege', id: 'auszuegeLoeschen', disabled: !a.loeschbar }),
    T.bankkonten.auszuegeLoeschen(a.anzahl));
  rueckfrage({ frage: T.bankkonten.ausblendenTitel(g.zeilen), gegenstand: gegenstand(k), folge: T.bankkonten.verlust(g.eigene_angaben, g.regeln), zurueck: T.bankkonten.zurueck,
    bleibt: erkl(T.bankkonten.bleibt, T.bankkonten.bleibtMehr), mehr: [loeschen,
      a.loeschbar && a.ohne_waehrung ? el('p', { class: 'hilfe', id: 'ohneWaehrung', 'data-satz': 'folge' }, T.bankkonten.ohneWaehrung(a.ohne_waehrung)) : null,
      a.loeschbar ? el('p', { class: 'hilfe', 'data-satz': 'folge' }, T.bankkonten.sicherungen) : el('p', { class: 'hilfe', id: 'nichtLoeschbar' }, T.bankkonten.nichtLoeschbar(a.gebucht))],
    tat: T.bankkonten.ausblendenKnopf(g.zeilen), wartet: T.wartet.ausblenden,
    tun: async fd => {
      const r = await api(bkPfad(k), { methode: 'PUT', daten: { umfang: 'aus', auszuege_loeschen: fd.get('auszuege') === 'on' } });
      return T.bankkonten.ausgeblendetFertig(r.geloescht.zeilen, r.geloescht.dokumente);
    } });
}
