// Ein Kauf (oder mehrere zusammen) als Auszug in der Seite: was er gebracht hat als Rechnung, Rendite und Vergleich daneben, darunter
// weitere Angaben, Handlungen und Änderungen. kaufInhalt() und auswahlInhalt() liefern Elemente; wo sie stehen, sagt die Seite.
import { $, el, ersetze } from '../dom.js';
import { D, E, depotName, depotsMitTranchen, papier } from '../daten.js';
import { cls, datum, dauer, eur, heute, nf0, nf1, nf2, pct, stk, zeitpunkt } from '../format.js';
import { annahme, geschaetzt, gruppe, kauftag, kursFehlt, offeneRechnen, ohneLinie, strich, vonHand } from '../rechnen.js';
import { S, adresse, gehe } from '../zustand.js';
import { T } from '../texte.js';
import { sende } from '../api.js';
import { ladeFehler } from '../ui/felder.js';
import { sendeKnopf } from '../ui/senden.js';
import { B, aufklapper, kasten, knopf, laedtText, leereAnsicht, nachtragen, paEl, sobaldOffen } from '../ui/bausteine.js';
import { schmal } from '../ui/breite.js';
import { belegAdresse, belegAnhaengen, belegOder, belegWeg } from '../ui/beleg.js';
import { linien } from '../ui/diagramme.js';
import { erkl } from '../ui/erklaerung.js';
import { rechnung, strichZusatz } from '../ui/rechnung.js';
import { ttK, ttZ } from '../ui/tooltip.js';
import { indexName, indexSatz, kaufLink } from '../ui/rahmen.js';
import { belegKommtNicht, buchungZuruecknehmen, einstandDialog, erloesDialog, handkursDialog, holeKorrekturen, loesenDialog, neuLaden } from './aktionen.js';
import { eingabeDialog, meldenKnopf } from '../laden.js';
import { gegenIndex, kaufkurs, keinBelegKommt, kursText, menge, nachSplit, reihe, stueckZu, vergleichLink } from './kaeufe.js';

// Escape schließt den Auszug. Erklärung am Wort, Menü und Fenster gehen vor; sie halten das Ereignis an oder merken es als erledigt.
addEventListener('keydown', e => {
  if (e.key !== 'Escape' || e.defaultPrevented || !S.k || !$('kaufAuszug') || document.querySelector('dialog[open]') || e.target.closest?.('input,select,textarea')) return;
  e.preventDefault();
  gehe({ k: '' });
});

// Nur ein Teil dessen, was es gibt, oder anders als geflossen gerechnet: Der Doppelstrich gilt dann nicht
export const teilmenge = (ZR, filter = false) => !!ZR.von || ZR.bis < D.stand || S.steuer !== '1' || S.div !== '1' || filter;

// Knopf, der einen Teil auf- und zuklappt; was offen ist, übersteht das Neuzeichnen
const AUF = new Set();
function klappe(schluessel, auf, zu, fuellen, art = null) {
  const box = el('div', { class: 'ka-klapp', id: 'ka-' + schluessel }), b = el('button', { type: 'button', class: art || 'ka-link', 'aria-controls': box.id });
  const stelle = an => { b.setAttribute('aria-expanded', String(an)); b.textContent = an ? zu : auf; box.hidden = !an; if (an && !box.firstChild) fuellen(box); };
  b.onclick = () => { const an = !AUF.has(schluessel); an ? AUF.add(schluessel) : AUF.delete(schluessel); stelle(an); };
  stelle(AUF.has(schluessel));
  return [b, box];
}
const ezb = x => x.fx === 'ezb' && !(x.korrigiert || []).includes('netto');
const betragVon = a => S.steuer === '1' ? a.netto : a.brutto - (a.gebuehren || 0);
const ertragVon = e => S.steuer === '1' ? e.netto : e.brutto;
const steuerWort = () => S.steuer === '1' ? T.kauf.nach : T.kauf.vor;
const abgangName = (a, isin) => { const art = a.uebertrag ? 'uebertrag' : a.art; return art in T.kauf.abgangArt ? T.kauf.abgang(menge(isin, a.stueck), T.kauf.abgangArt[art]) : T.kauf.abgangSonst(menge(isin, a.stueck), T.art[art] || art); };
const belegStand = (x, r, tag) => belegOder(x, { papier: papier(r.t.isin).name, tag });
const kaufBeleg = t => t.ohne_beleg ? null : belegWeg(t.beleg, { papier: papier(t.isin).name, tag: kauftag(t) });
// Zahlungen einzeln, die neuesten zuerst: { d, text, v, x: Buchung mit Beleg }
const zahlungen = l => box => ersetze(box, el('ul', { class: 'ka-zahlungen' }, l.sort((a, b) => a.d < b.d ? 1 : a.d > b.d ? -1 : 0).map(z => el('li', null, el('span', { class: 'num nw' }, datum(z.d)),
  el('span', null, reihe([z.text, ezb(z.x) ? T.kauf.ezb : null, belegStand(z.x, z.r, z.d)])), B(z.v)))));
const summe = (rs, k) => rs.reduce((s, r) => s + r[k], 0);

function abgangZeilen(rs, schluessel, vor) {
  const l = rs.flatMap(r => r.abgIn.map(a => ({ r, a })));
  if (l.length <= 3 && rs.length === 1) return l.map(({ a }) => ({ name: abgangName(a, rs[0].t.isin), wert: betragVon(a), sub: [T.kauf.am(datum(a.datum)), ', ', steuerWort(), ezb(a) ? ', ' + T.kauf.ezb : '', '. ', belegStand(a, rs[0], a.datum)] }));
  if (!l.length) return [];
  const [knopfAlle, box] = klappe(schluessel + '-abgang', T.kauf.alleZeigen, T.kauf.weniger, zahlungen(l.map(({ r, a }) => ({ d: a.datum, text: vor(r) + abgangName(a, r.t.isin), v: betragVon(a), x: a, r }))));
  return [{ name: rs.length === 1 ? T.kauf.nVerkaeufe(l.length, menge(rs[0].t.isin, l.reduce((s, x) => s + x.a.stueck, 0))) : T.kauf.verkaeufe, wert: l.reduce((s, x) => s + betragVon(x.a), 0),
    sub: [rs.length === 1 ? T.kauf.inMalen(l.length) : T.kauf.nZahlungen(l.length), ', ', steuerWort(), '. ', knopfAlle, box] }];
}
function ertragZeilen(rs, schluessel, vor) {
  const l = S.div === '1' ? rs.flatMap(r => r.ertIn.map(e => ({ r, e }))) : [];
  if (!l.length) return [];
  const [knopfAlle, box] = klappe(schluessel + '-ertrag', T.kauf.alleZeigen, T.kauf.weniger, zahlungen(l.map(({ r, e }) => ({ d: e.datum, text: vor(r) + (T.art[e.typ] || e.typ), v: ertragVon(e), x: e, r }))));
  const wert = summe(rs, 'ertraege');
  return [{ name: wert < 0 ? T.kauf.ausschuettungenSteuern : T.kauf.ausschuettungen, wert, sub: [T.kauf.nZahlungen(new Set(l.map(x => x.e.buchung_id ?? x.e)).size), ', ', steuerWort(), '. ', knopfAlle, box] }];
}
function notizen(g, n, ohneKurs) {
  const idx = indexName(), gi = gegenIndex(g), p = (...x) => el('p', null, x);
  if (ohneKurs) return el('div', { class: 'ka-notiz' }, p(T.kauf.haltedauerSatz(dauer(Math.round(g.tage)))));
  return el('div', { class: 'ka-notiz' },
    g.rendite == null ? null : p(el('span', { class: 'ka-gross ' + cls(g.rendite) }, pct(g.rendite)), ' ', erkl(T.kauf.insgesamt, T.erkl.sp.rendite)),
    g.tage < 365 || E.pa(g) == null ? null : p(el('span', { class: 'ka-gross ' + cls(E.pa(g)) }, pct(E.pa(g))), ' ', erkl(T.kauf.imJahr, T.erkl.sp.pa)),
    p(T.kauf.haltedauerSatz(dauer(Math.round(g.tage)))),
    g.tage < 365 ? p(T.kaeufe.sortNamen.pa, ': ', paEl(g, E.pa(g))) : null,
    gi && idx ? p(indexSatz(gi.diff, idx, [T.kauf.indexErkl(eur(gi.index, 0, true)), gi.fehlt ? ' ' + T.kauf.indexTeil(gi.n, n, eur(gi.gewinn, 0, true)) : null])) : null);
}

// ---------- ein Kauf ----------
export function kaufInhalt(K, id) {
  const r = K.alle.find(x => String(x.t.id) === String(id)), offen = r ? null : D.tranchen.find(t => String(t.id) === String(id) && (t.einstand == null || t.einstand_offen || t.erloes_offen));
  const o = offen && offeneRechnen(E, [offen], K.OPT)[0];
  if (!r && !o) return [K.ZR.von ? leereAnsicht('zeitraum', { satz: T.kauf.nichtImZeitraum, zurueck: () => gehe({ zr: 'seit' }) }) : leereAnsicht('klein', { satz: T.kauf.nichtImDepot })];
  return r ? gezaehlt(K, r) : ohneGewinn(K, o);
}
// Kaufpreis und Zurückbekommen sind Geld, das nur den Platz wechselt: Tinte. Farbe trägt allein der Gewinn
const neutral = zeilen => zeilen.map(z => ({ art: 'neutral', ...z }));
function wertZeile(r, ZR) {
  const t = r.t, ks = D.kursstand[t.isin], ende = ZR.bis < D.stand;
  return r.endStk > 0 ? [{ name: ende ? T.kauf.warWert(menge(t.isin, r.endStk), datum(ZR.bis)) : T.kauf.istWert(menge(t.isin, r.endStk)), wert: r.wert,
    sub: r.kursEnde == null ? T.kaeufe.zumKaufpreis : [T.kauf.zu, el('span', { class: 'kurs' }, kursText(t.isin, r.kursEnde)), !ende && ks && ks.datum ? T.kauf.kursTag(datum(ks.datum)) : ''] }] : [];
}
// Zusatz zum Kaufpreis: Stückzahl, Kurs, Gebühren, bei Schätzung oder eigener Angabe die Quelle, dazu die Abrechnung
function preisZusatz(t) {
  const quelle = geschaetzt(t) || t.einstand_quelle === 'eigen' ? [T.quelle[t.einstand_quelle], '. '] : null;
  return [reihe([[stueckZu(t), t.gebuehren > 0 ? T.kauf.undGebuehren(eur(t.gebuehren)) : ''], nachSplit(t)]), '. ', quelle, ezb(t) ? T.kauf.ezb + '. ' : '', kaufBeleg(t)];
}
// Zeilen und Gewinn einer Rechnung; ohne Kurs (null) steht beim Gewinn „–“
export const mitGewinn = (zeilen, wert, strich, sub) => wert == null ? { zeilen: [...zeilen, { name: T.kauf.gewinn, wert: null, leer: '–', klasse: 'su', sub }] }
  : { zeilen, summe: { name: T.kauf.gewinn, wert, strich, vorzeichen: true, sub } };
function gezaehlt(K, r) {
  const t = r.t, ZR = K.ZR, s = strich({ umfang: 'kauf', tranchen: [t], papiere: D.papiere, kursstand: D.kursstand, teilmenge: teilmenge(ZR) });
  const satz = strichZusatz(s, { hier: kaufLink(t.id, t.isin) }), idx = indexName(), vor = () => '';
  const zeilen = [...wertZeile(r, ZR), ...abgangZeilen([r], t.id, vor), ...ertragZeilen([r], t.id, vor),
    r.imZeitraum ? { name: T.kauf.kaufpreis, wert: -r.einsatz, sub: preisZusatz(t) } : { name: T.kauf.wertBeginn(datum(ZR.von)), wert: -r.einsatz, sub: T.kauf.wertBeginnText }];
  const kursBox = r.tage >= 20 ? el('div', { class: 'diagramm', id: 'cKauf', tabindex: '0', role: 'img', 'aria-label': T.kauf.kursAria }) : null;
  if (kursBox) queueMicrotask(() => { if (kursBox.isConnected) sobaldOffen(kursBox, b => kasten(b, kb => kursBild(kb, r, ZR, t, idx))); });   // erst im Blatt hat das Bild eine Breite
  return [el('div', { class: 'ka-spalten' },
    el('div', null, el('h3', null, T.kauf.gebracht), rechnung({ name: T.kauf.gebracht, balken: false, ...mitGewinn(neutral(zeilen), kursFehlt(r) ? null : r.gewinn, s, satz) }), hinweise(r), angaben(r, ZR)),
    el('div', null, notizen(r, 1, kursFehlt(r)), kursBox ? el('section', { class: 'ka-bild' }, el('h3', { class: 'kurs' }, T.kauf.kursTitel), kursBox, schmal() || ohneLinie([r], [], r) ? null : el('p', { class: 'klein' }, el('a', { href: vergleichLink('kauf', String(t.id), t.depot) }, T.charts.verweis.vergleich))) : el('p', { class: 'muted klein' }, T.kauf.zuKurz))),
  handlungen(t, r)];
}
const preisKnopf = t => knopf(T.kauf.einstandEintragen, { onclick: () => einstandDialog(t), 'data-schreibt': '' });
// Kauf ohne Kaufpreis oder Erlös: was bekannt ist, steht da; wo etwas fehlt, bleibt der Platz leer, und kein Gewinn wird gerechnet
function ohneGewinn(K, r) {
  const t = r.t, preis = t.einstand != null && !t.einstand_offen, abgang = t.erloes_offen ? r.abgIn.map(a => ({ name: abgangName(a, t.isin), wert: null, sub: [T.kauf.am(datum(a.datum)), '. ', belegStand(a, r, a.datum)] })) : abgangZeilen([r], t.id, () => '');
  const zeilen = [...wertZeile(r, K.ZR).map(z => r.kursEnde == null ? { ...z, wert: null, sub: null } : z), ...abgang, ...ertragZeilen([r], t.id, () => ''),
    { name: T.kauf.kaufpreis, wert: preis ? -t.einstand : null, sub: [menge(t.isin, t.stueck), '. ', kaufBeleg(t)] }, { name: T.kauf.gewinn, wert: null, klasse: 'su' }];
  return [el('div', { class: 'ka-spalten' },
    el('div', null, el('h3', null, T.kauf.gebracht), rechnung({ name: T.kauf.gebracht, balken: false, zeilen: neutral(zeilen) }), hinweise(r), angaben(r, K.ZR)),
    el('div', null, nachtragen(T.kauf.offenTitel(t), T.kauf.offenText(t), T.kauf.offenFolge, [preis ? null : preisKnopf(t), t.erloes_offen ? knopf(T.offen.erloesEintragen, { onclick: () => erloesDialog(t), 'data-schreibt': '' }) : null]))),
  handlungen(t, r)];
}
// Was zu diesem Kauf zu wissen ist, je ein Satz mit seinen Knöpfen
function hinweise(r) {
  const t = r.t, l = [], ks = D.kursstand[t.isin], satz = (text, k) => l.push(el('li', null, el('span', null, text), k ? el('div', { class: 'knopfreihe' }, k) : null)), fehlt = (...x) => l.push(el('li', null, nachtragen(...x))), offen = t.einstand == null || t.einstand_offen;
  const eigenerPreis = (t.korrigiert || []).includes('netto');
  if (t.ohne_beleg && keinBelegKommt(t)) satz(T.kauf.kommtNichtGesetzt, sendeKnopf(T.kauf.dochBeleg, T.wartet.speichern, () => belegErwarten(t)));
  else if (t.ohne_beleg) fehlt(T.beleg.fehlt, vonHand(t) ? T.kauf.handOhneText : T.kauf.belegFehltText, T.kauf.belegFehltFolge, [belegAnhaengen(),
    vonHand(t) ? sendeKnopf(T.kauf.kommtNicht, T.wartet.speichern, () => belegKommtNicht(t.buchung_id)) : null]);
  else if (vonHand(t)) satz(T.kauf.handMit);
  if (t.uebertrag) satz(erkl(T.kauf.uebertragen(datum(t.eingang)), T.kauf.uebertragenText));
  if (ezb(t)) satz(erkl(T.kauf.ezbTitel, T.kauf.ezbText));
  if (geschaetzt(t) && !offen) fehlt(T.kaeufe.geschaetzt, T.kauf.geschaetztText, T.kauf.geschaetzt, [preisKnopf(t)]);
  // „der frühere Wert“ nur, wenn es einen gab; beim Kauf von Hand sagt es der Satz oben schon
  else if (t.einstand_quelle === 'eigen' && !(vonHand(t) && !eigenerPreis)) satz(eigenerPreis ? erkl(T.kauf.eigenOhne, T.kauf.eigenText) : T.kauf.eigenOhne);
  if (kursFehlt(r)) fehlt(T.kaeufe.kursFehlt, T.kauf.kursFehltText, T.kauf.kursFehltFolge, [knopf(T.kauf.kursEintragen, { onclick: () => handkursDialog(t.isin, null), 'data-schreibt': '' })]);
  else if (ks && ks.veraltet && r.endStk > 0) fehlt(T.kauf.kursAlt(datum(ks.datum)), T.kauf.kursAltText(ks.quelle), T.kauf.kursAltFolge, [knopf(T.kauf.kursEintragen, { onclick: () => handkursDialog(t.isin, E.kursAm(t.isin, D.stand)), 'data-schreibt': '' })]);
  return l.length ? el('ul', { class: 'ka-hinweise' }, l) : null;
}
// „Es gibt keinen Beleg“ zurücknehmen: die Korrektur, die es vermerkt hat
async function belegErwarten(t) {
  const { korrekturen } = await holeKorrekturen(t.buchung_id), k = korrekturen.filter(x => x.feld === 'beleg_erwartet' && !x.wert_neu && !x.zurueckgenommen_durch).pop();
  const r = k && await sende(`/api/korrekturen/${k.id}/ruecknahme`, { grund: T.akt.rueckgaengigGrund }).catch(e => { if (e.grund !== 'schon_zurueckgenommen') throw e; });
  return { text: r ? r.hinweis || T.akt.zurueckgenommen : null, danach: neuLaden };
}
// Was in der Rechnung keinen Platz hat
function angaben(r, ZR) {
  const t = r.t, [kursName, kursErkl, kurs] = kaufkurs(t), zeile = (k, v, klasse) => v == null ? null : el('div', null, el('dt', null, k), el('dd', { class: klasse }, v)), ende = ZR.bis < D.stand;
  return aufklapper('angaben', T.kauf.angaben, el('dl', null,
    zeile(T.kauf.herkunft, T.herkunft[t.herkunft] || t.herkunft), zeile(T.kauf.kauftag, datum(kauftag(t))), t.eingang && t.eingang !== kauftag(t) ? zeile(T.kauf.eingang, datum(t.eingang)) : null,
    zeile(erkl(T.kauf.haltedauer, T.erkl.haltedauer), dauer(Math.round(r.tage))),
    zeile(erkl(kursName, kursErkl), kurs || '–', 'kurs'), zeile(erkl(ende ? T.kauf.kursEnde : T.kauf.kursHeute, T.erkl.kursEnde), r.kursEnde ? kursText(t.isin, r.kursEnde) : '–', 'kurs'),
    zeile(erkl(T.kauf.gebuehren, T.erkl.gebuehren), eur(r.gebuehren), 'eur'), zeile(erkl(T.kauf.steuern, T.erkl.steuern), eur(r.steuern), 'eur'),
    zeile(erkl(T.kauf.einstand, T.erkl.einstand), t.einstand_offen ? T.offen.fehlt : T.quelle[t.einstand_quelle] || t.einstand_quelle),
    t.faktor && t.faktor !== 1 ? zeile(T.kauf.stueck, T.kauf.split(stk(t.stueck_orig), nf2.format(t.faktor).replace(/,00$/, ''))) : null,
    depotsMitTranchen().length > 1 ? zeile(T.kauf.depot, depotName(t.depot)) : null), { class: 'ka-angaben' });
}
function handlungen(t, r) {
  const name = papier(t.isin).name, offen = t.einstand == null || t.einstand_offen, tag = kauftag(t), melden = (arten, text, klasse) => meldenKnopf({ arten, ziel: 'kauf', ziel_id: String(t.buchung_id), fuer: name }, text, { class: 'knopf leise ' + klasse, id: null });
  const [aendKnopf, aendBox] = klappe(t.id + '-verlauf', T.kauf.aenderungen, T.kauf.aenderungenZu, box => verlauf(box, t), 'knopf leise');
  const korrigieren = vonHand(t) && !t.uebertrag ? () => eingabeDialog({ bearbeite: t }) : geschaetzt(t) || offen ? null : () => einstandDialog(t, T.kauf.korrigieren);
  return el('div', { class: 'ka-handlungen' }, el('div', { class: 'knopfreihe' },
    korrigieren ? knopf(T.kauf.korrigieren, { onclick: korrigieren, 'data-schreibt': '' }) : null, aendKnopf,
    t.rest > 0 && !geschaetzt(t) && !offen && !t.erloes_offen ? melden(['gewinn'], T.meldungen.meldenGewinn, 'gewinnregel') : null,
    t.rest > 0 && !offen && Number(tag.slice(0, 4)) + 1 + tag.slice(4) >= heute() ? melden(['kauf_jahrestag'], T.meldungen.meldenJahrestag, 'jahrestag') : null,
    belegAdresse(t.beleg) ? knopf(T.akt.loesen + ' …', { onclick: () => loesenDialog(t.buchung_id, Number(t.beleg.slice(4))), 'data-schreibt': '' }, 'leise') : null,
    vonHand(t) ? sendeKnopf(T.kauf.zuruecknehmen, T.wartet.zuruecknehmen, () => buchungZuruecknehmen(t.buchung_id), {}, 'leise') : null), aendBox);
}

// ---------- mehrere Käufe zusammen ----------
export function auswahlInhalt(K, ids) {
  const rs = K.alle.filter(r => ids.includes(String(r.t.id))), g = gruppe(E, rs), ZR = K.ZR, ende = ZR.bis < D.stand, an = annahme(rs), name = r => papier(r.t.isin).name;
  const s = strich({ umfang: 'papier', tranchen: rs.map(r => r.t), kursstand: D.kursstand, teilmenge: teilmenge(ZR) }), satz = strichZusatz(s), vor = r => name(r) + ': ';
  // Übertrag zwischen eigenen Depots, beide Seiten gewählt: derselbe Kauf, das Geld zählt nur einmal (gruppe in rechnen.js)
  const abgang = abgangZeilen(rs, 'auswahl', vor).map(z => ({ ...z, wert: g.verkauf }));
  const zeilen = [...(g.wert ? [{ name: T.kauf.wertAlle(ende, datum(ZR.bis)), wert: g.wert, sub: [T.kaeufe.nKaeufe(rs.filter(r => r.endStk > 0).length), !an ? '' : an.ganz ? '. ' + T.kaeufe.zumKaufpreis : [', ', T.kaeufe.davonKaufpreis, ' ', B(an.wert)]] }] : []), ...abgang, ...ertragZeilen(rs, 'auswahl', vor),
    { name: T.kauf.kaufpreise, wert: -g.einsatz, sub: T.kaeufe.nKaeufe(rs.length) }];
  return [el('div', { class: 'wp-auszug-kopf' }, el('h2', null, T.kauf.zusammen(rs.length)), knopf(T.kauf.schliessen, { onclick: () => gehe({ k: '' }) })),
    el('div', { class: 'ka-spalten' }, el('div', null, el('h3', null, T.kauf.gebrachtAlle), rechnung({ name: T.kauf.gebrachtAlle, balken: false, ...mitGewinn(neutral(zeilen), an && an.ganz ? null : g.gewinn, s, satz) })),
      el('div', null, notizen(g, rs.length, an && an.ganz), el('h3', null, T.kauf.kaeufeListe), el('ul', { class: 'ka-liste' }, rs.map(r => el('li', null, el('a', { href: adresse('papier', r.t.isin, { k: String(r.t.id), sel: '' }) }, name(r)), ', ', datum(kauftag(r.t)))))))];
}

// Kurs und Index auf 100 ab dem ersten Tag mit Kurs (die Reihe kann erst nach dem Kauf beginnen); ohne Kurs ein Satz
function kursBild(kursBox, einzel, ZR, t, idx) {
  const i0 = E.tagDecke(einzel.start), i1 = E.tagBoden(ZR.bis), kr = D.kurse[t.isin] || [], ir = idx ? D.index[idx] : null;
  const x = D.tage.slice(i0, i1 + 1), erst = x.findIndex((_, j) => kr[i0 + j] != null), k0 = erst < 0 ? null : kr[i0 + erst];
  const ie = ir ? x.findIndex((_, j) => ir[i0 + j] != null) : -1, x0 = ie < 0 ? null : ir[i0 + ie];
  if (!k0) { ersetze(kursBox, leereAnsicht('klein', { satz: T.papier.keinKurs })); return; }
  const marken = einzel.abgIn.map(a => ({ i: E.tagDecke(a.datum) - i0, form: 'ab' })); marken.push({ i: 0, form: 'auf' });
  const reihen = [{ werte: x.map((_, j) => kr[i0 + j] == null ? null : kr[i0 + j] / k0 * 100), farbe: 's2', ende: T.kauf.endePapier }];
  if (x0) reihen.push({ werte: x.map((_, j) => ir[i0 + j] == null ? null : ir[i0 + j] / x0 * 100), farbe: 'neutral', breite: 1.5, ende: T.kauf.endeIndex });
  linien(kursBox, { x, titel: T.kauf.kursAria, wert: v => nf1.format(v) + ' €', hoehe: 190, fmt: v => (einzel.tage < 365 ? nf1 : nf0).format(v), achse: 'kurs', marken, reihen,
    tip: j => [ttK(datum(x[j])), ttZ(papier(t.isin).name, reihen[0].werte[j] == null ? '–' : nf1.format(reihen[0].werte[j]) + ' €', 'b-s2', 'kurs'), x0 && reihen[1].werte[j] != null ? ttZ(idx, nf1.format(reihen[1].werte[j]) + ' €', 'b-neutral', 'kurs') : null, ttZ(T.kauf.kurs, kr[i0 + j] == null ? '–' : kursText(t.isin, kr[i0 + j]), null, 'kurs')] });
}

// ---------- Änderungen ----------
const kiMarke = ki => ki ? [' ', el('span', { class: 'muted' }, T.ki.ueber(ki.zugang))] : null;
async function verlauf(box, t) {
  ersetze(box, laedtText(null, true));
  try {
    const { korrekturen, angelegt_ki } = await holeKorrekturen(t.buchung_id);
    const z = [el('li', null, el('span', { class: 'muted num' }, datum(t.eingang || t.datum)), el('span', null, T.kauf.angelegt(T.quelleBuchung[t.quelle] || t.quelle), kiMarke(angelegt_ki)))];
    for (const k of [...korrekturen].reverse()) z.push(el('li', { class: k.zurueckgenommen_durch ? 'zurueck' : '' }, el('span', { class: 'muted num' }, zeitpunkt(k.erstellt).slice(0, 10)),
      el('span', null, T.kauf.korrektur(t.eingang && k.feld === 'ex_tag' ? T.felder.kaufdatum : T.felder[k.feld] || k.feld, wertText(k.feld, k.wert_alt), wertText(k.feld, k.wert_neu), k.grund), k.zurueckgenommen_durch ? ' ' + T.kauf.zurueckgenommen : '', kiMarke(k.ki))));
    ersetze(box, el('ol', { class: 'verlauf' }, z));
  } catch (e) { ersetze(box, ladeFehler(T.laden.verlauf, e, () => verlauf(box, t))); }
}
function wertText(feld, v) {
  if (v == null) return '–';
  if (feld === 'beleg_verknuepft') return typeof v === 'object' && v.dokumente ? T.kauf.belegNr(v.dokumente.join(', ')) : T.kauf.handwerte;
  if (typeof v === 'boolean' || feld === 'beleg_erwartet') return v ? T.kauf.ja : T.kauf.nein;
  if (typeof v === 'number') return ['netto', 'brutto', 'gebuehren', 'steuern'].includes(feld) ? eur(v) : stk(v);
  if (/^\d{4}-\d\d-\d\d$/.test(v)) return datum(v);
  return typeof v === 'object' ? JSON.stringify(v) : String(v);
}
