// Wertpapiere: eine Zeile je Papier (aufklappbar zu den Käufen), je Kauf oder je Gruppe; Suche, Filter, Summenzeile, Auswahl mehrerer
// Käufe. Am Handy dieselbe Tabelle als Zeilen (Klasse „schmal“). Dazu, was Papier und Kauf mitbenutzen: Beleglink, Kaufkurs, Vergleich.
import { $, el, ersetze } from '../dom.js';
import { D, E, depotsMitTranchen, papier } from '../daten.js';
import { MINUS, datum, eur, nf1, nf2, pct, stk, waehrung } from '../format.js';
import { DIM, DIMS, DIM_BEDARF, annahme, belegOffen, filtere, geschaetzt, ggIndex, gruppe, kauftag, kommtNicht, offenerWert, vonHand } from '../rechnen.js';
import { S, STD, adresse, filterLesen, filterText, gehe, seitenLink, wahlText } from '../zustand.js';
import { richtung, sortKnopf } from '../ui/sortieren.js';
import { T } from '../texte.js';
import { B, BF, kachel, kachelFlaeche, knopf, leer, linkKnopf, mehrKnopf, paEl, PF, teil } from '../ui/bausteine.js';
import { belegAdresse, belegWort } from '../ui/beleg.js';
import { filterKnopf, leiste, suchFeld } from '../ui/leiste.js';
import { chipZahl, chips, depotWahl, dimWert, indexMehr, indexSatz, kopf, leereAuswahl, offenLink, zeitraumWahl, zrSatz } from '../ui/rahmen.js';
import { schmal } from '../ui/breite.js';
import { oeffnen } from '../ui/maske.js';
import { toast } from '../ui/meldung.js';
import { nachfragen } from '../ui/dateischutz.js';
import { erkl } from '../ui/erklaerung.js';
import { geladen, mit } from '../laden.js';
import { csvZelle } from '../zahl.js';
import { ersterSchritt, ohneVon, summeVon } from './uebersicht.js';


// ---------- auch für Papier und Kauf ----------
// Kurs beim Kauf: wie gedruckt, sonst aus Kaufpreis ohne Gebühren und Stückzahl errechnet: [Name, Erklärung, Wert oder null]
export function kaufkurs(t) {
  if (t.kurs != null) return [belegAdresse(t.beleg) ? T.kauf.kaufkursBeleg : T.kauf.kaufkurs, T.erkl.kaufkurs, nf2.format(t.kurs) + ' ' + (t.einheit === 'prozent' ? '%' : waehrung(t.kurs_waehrung))];
  const n = t.stueck_orig || t.stueck, ohneGeb = t.einstand - (t.gebuehren || 0);
  return n > 0 && ohneGeb > 0 && t.einheit !== 'prozent' && !t.einstand_offen ? [T.kauf.kaufkursErrechnet, T.erkl.kaufkursErrechnet, nf2.format(ohneGeb / n) + ' €'] : [T.kauf.kaufkurs, T.erkl.kaufkurs, null];
}
// Schlusskurs je Stück; bei Anleihen in Prozent, dort ist der Euro je Stück nur ein gerundeter Bruchteil
export const inProzent = isin => D.tranchen.some(t => t.isin === isin && t.einheit === 'prozent');
export const kursText = (isin, v) => inProzent(isin) ? nf2.format(v * 100) + ' %' : nf2.format(v) + ' €';
// „25 Stück“; eine Anleihe zählt nach ihrem Nennwert: „10.000 € Nennwert“
export const menge = (isin, n) => (inProzent(isin) ? T.kaeufe.nennwert : T.kaeufe.nStueck)(stk(n));
// „25 Stück zu 49,80 €“: der Kurs bleibt auch bei „Beträge verbergen“ stehen. Nach einem Split gehört der Kurs zur Stückzahl des Belegs.
export const stueckZu = t => { const k = kaufkurs(t)[2]; return [menge(t.isin, t.stueck_orig || t.stueck), k ? [' ', T.kaeufe.zu, el('span', { class: 'kurs' }, k)] : null]; };
// Nach einem Split sind es mehr oder weniger Stücke als auf dem Beleg: „nach Split 40“, sonst ginge „10 Stück, noch 20 da“ nicht auf
export const nachSplit = t => t.faktor && t.faktor !== 1 ? T.kaeufe.nachSplit(stk(t.stueck)) : null;
export const fehlt = () => el('span', { class: 'wp-platz' }, el('span', { class: 'nur-vorlesen' }, T.offen.fehlt));
export const reihe = teile => teile.filter(Boolean).flatMap((x, i) => i ? [', ', x] : [x]);
export { kommtNicht as keinBelegKommt };
// Was vom Üblichen abweicht, in Worten. mitVerkauf: auch der fehlende Beleg eines Verkaufs; auf der Seite des Papiers steht er unter „Verkäufe“
export function worte(r, mitVerkauf = false) {
  const t = r.t, ks = D.kursstand[t.isin], w = [];
  if (r.status === 'verkauft') w.push(r.abgIn.length && r.abgIn.every(a => a.uebertrag) ? T.kaeufe.uebertragen : T.kaeufe.verkauft);
  else if (r.status === 'teil') w.push(T.kaeufe.nochDa(inProzent(t.isin) ? menge(t.isin, r.endStk) : stk(r.endStk)));
  if (t.uebertrag) w.push(T.kaeufe.herein);
  if (vonHand(t)) w.push(T.kaeufe.vonHand);
  if (geschaetzt(t) && !t.einstand_offen) w.push(T.kaeufe.geschaetzt);
  if ((t.korrigiert || []).some(f => f !== 'beleg_erwartet')) w.push(T.kaeufe.eigeneAngabe);
  if (ks && ks.veraltet && r.endStk > 0) w.push(T.kaeufe.kursVom(datum(ks.datum)));
  if (t.ohne_beleg) w.push(belegWort(t));
  const offen = t.abgaenge.filter(belegOffen);
  if (offen.some(a => a.uebertrag)) w.push(el('mark', null, T.beleg.fehltUebertrag));
  if (mitVerkauf && offen.some(a => !a.uebertrag)) w.push(el('mark', null, T.beleg.fehltVerkauf));
  return w;
}
// Vergleich mit dem Index für einen Kauf oder eine Summe: ggIndex und dazu „punkte“, der Unterschied der Rendite im Jahr in
// Prozentpunkten (auf eine Stelle), beide Seiten über dieselben Käufe; null unter einem Jahr
export function gegenIndex(g) {
  if (g._gi !== undefined) return g._gi;
  const gi = ggIndex(g);
  if (!gi) return g._gi = null;
  const gm = gi.fehlt ? gruppe(E, gi.mit) : g, pa = gm.tage < 365 ? null : E.pa(gm), pi = pa == null ? null : E.paIdx(gm);
  return g._gi = { ...gi, punkte: pa == null || pi == null ? null : Math.round((pa - pi) * 1000) / 10 };
}
export const punkteText = d => (d > 0 ? '+' : d < 0 ? MINUS : '') + nf1.format(Math.abs(d));
// Pfeil auf und ab: von Zeile zu Zeile, auf das, was sie öffnet
export function pfeile(e, ziel) {
  if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp' || !e.target.matches(ziel)) return;
  const alle = [...e.currentTarget.querySelectorAll(ziel)], n = alle[alle.indexOf(e.target) + (e.key === 'ArrowDown' ? 1 : -1)];
  e.preventDefault();
  if (n) n.focus();
}

// ---------- Zeilen ----------
const SPALTEN = {
  papier: z => name(z), kauf: z => z.datum, stueck: z => (z.r || z.offen[0]).t.stueck, einsatz: z => einsatzVon(z), erhalten: z => erhaltenVon(z), wert: z => wertVon(z),
  gewinn: z => z.g.gewinn, rendite: z => z.g.rendite ?? -9, pa: z => E.pa(z.g) ?? -9, idx: z => { const x = gegenIndex(z.g); return x ? x.diff : -1e12; } };
const ZAHLEN = ['einsatz', 'erhalten', 'wert', 'gewinn', 'pa', 'idx'], SCHMAL = new Set(['wert', 'gewinn']);   // am Handy nur diese beiden
// Tranchen ohne Kaufpreis oder Erlös (K.offenGef) stehen als eigene Zeilen da. Was von ihnen bekannt ist (Wert, Zurückbekommenes, bei
// fehlendem Erlös der Kaufpreis), zählt in seiner Spalte mit, damit jede Summe die ihrer Zeilen ist; in Gewinn, Rendite und Index fehlen
// sie. z.offen: die einer Gruppe; z.g ist null, wenn eine Gruppe nur aus ihnen besteht.
const wertVon = z => (z.g ? z.g.wert : 0) + offenerWert(z.offen || []);
// Wert ohne Kurs: der Kaufpreis. Er ist als Annahme gekennzeichnet, und der Gewinn dazu ist unbekannt (nicht 0,00 €)
const annahmeVon = z => z._an === undefined ? z._an = annahme([...(z.r ? [z.r] : z.rs || (z.kinder || []).map(k => k.r)), ...(z.offen || [])]) : z._an;
const preisDa = r => r.t.einstand != null && !r.t.einstand_offen;
const einsatzVon = z => (z.g ? z.g.einsatz : 0) + (z.offen || []).reduce((s, r) => s + (preisDa(r) ? r.einsatz : 0), 0);
const erhaltenVon = z => (z.g ? z.g.verkauf + z.g.ertraege : 0) + (z.offen || []).reduce((s, r) => s + r.verkauf + r.ertraege, 0);
const GRUPPEN = ['papier', 'kauf', 'land', 'branche', 'anlageklasse', 'jahr', 'depot'];
const OFFEN = new Set();
const name = z => z.dim ? dimWert(S.g, z.gruppe) : papier(z.isin).name;
export const einzeln = r => ({ r, g: r, isin: r.t.isin, datum: kauftag(r.t), id: String(r.t.id) });
// Reihenfolge einer Tabelle: { sort, dir, setze(sort, dir) }; auf der Seite Papiere aus S.sort und S.dir, die Seite eines Papiers hat ihre eigene
const ordnung = () => ({ sort: S.sort in SPALTEN ? S.sort : STD.sort, dir: S.dir, setze: (sort, dir) => gehe({ sort, dir }, true) });
const OHNE_GEWINN = new Set(['papier', 'kauf', 'stueck', 'einsatz', 'erhalten', 'wert']);   // Spalten, die auch ein Kauf ohne Kaufpreis hat
export function vergleich({ sort: sp, dir: d } = ordnung()) {
  const dir = d === 'auf' ? 1 : -1, w = z => z.g && !(annahmeVon(z) || {}).ganz || OHNE_GEWINN.has(sp) ? SPALTEN[sp](z) : -1e15;
  return (a, b) => { const x = w(a), y = w(b); return (x < y ? -1 : x > y ? 1 : 0) * dir; };
}
function sammeln(rs, offen, schluessel, dim) {
  const m = new Map(), vgl = vergleich(), in_ = r => { const k = schluessel(r); if (!m.has(k)) m.set(k, { kinder: [], offen: [] }); return m.get(k); };
  for (const r of rs) in_(r).kinder.push(einzeln(r));
  for (const r of offen) in_(r).offen.push(r);
  return [...m].map(([k, { kinder, offen: o }]) => ({ gruppe: k, dim, g: kinder.length ? gruppe(E, kinder.map(z => z.r)) : null, kinder: kinder.sort(vgl), offen: o, isin: kinder.length ? kinder[0].isin : o[0].t.isin,
    datum: [...kinder.map(z => z.datum), ...o.map(r => kauftag(r.t))].reduce((a, d) => d < a ? d : a, '9999') })).sort(vgl);
}
const jePapier = (rs, offen) => sammeln(rs, offen, r => r.t.isin, false);
function zeilen(gef, offen) {
  if (S.g === 'kauf') return gef.map(einzeln).sort(vergleich());
  return S.g === 'papier' ? jePapier(gef, offen) : sammeln(gef, offen, r => String(DIM[S.g](r, papier)), true);
}

// data-wort: das Wort vor der Zahl am Handy, wo die Spaltenköpfe fehlen (app.css, .t.schmal)
const zelle = (k, ...inhalt) => el('td', { class: SCHMAL.has(k) ? 'n' : 'n nb', 'data-sp': k, 'data-wort': SCHMAL.has(k) ? T.kaeufe[k] : null }, inhalt);
const sub = (...x) => el('span', { class: 'sub' }, x);
// mitIndex: am Handy, wo die Spalte fehlt, steht der Vergleich mit dem Index unter dem Gewinn
export function zahlZellen(z, stueck, { mitIndex = false } = {}) {
  const g = z.g, an = annahmeVon(z), wert = wertVon(z), handy = schmal(), o = z.offen || [], erhalten = erhaltenVon(z), einsatz = einsatzVon(z);
  if (!g) {   // nur Käufe ohne Kaufpreis oder Erlös: der Wert steht da, der Rest fehlt
    const erloes = o.some(r => r.t.erloes_offen), preis = o.every(preisDa);
    return [zelle('einsatz', einsatz ? B(einsatz) : null, preis ? null : fehlt()), zelle('erhalten', erhalten ? B(erhalten) : null, erloes ? fehlt() : erhalten ? null : leer()), zelle('wert', wert ? B(wert) : leer(), an ? sub(T.kaeufe.zumKaufpreis) : null, stueck && !handy ? sub(stueck) : null),
      zelle('gewinn', fehlt()), zelle('pa', leer()), zelle('idx', leer())];
  }
  const gi = gegenIndex(g), davon = (alle, mit) => alle !== mit ? el('span', { class: 'sub wp-eng' }, erkl(T.offen.davon, T.offen.davonErkl), ' ', B(mit)) : null;
  return [zelle('einsatz', B(einsatz), davon(einsatz, g.einsatz)), zelle('erhalten', erhalten ? B(erhalten) : leer(), erhalten < 0 ? el('span', { class: 'sub wp-eng' }, T.kaeufe.nurSteuern) : null, davon(erhalten, g.verkauf + g.ertraege)),
    zelle('wert', wert ? B(wert) : leer(), an ? el('span', { class: 'sub wp-eng' }, an.ganz ? T.kaeufe.zumKaufpreis : [T.kaeufe.davonKaufpreis, ' ', B(an.wert)]) : null, handy ? null : [davon(wert, g.wert), stueck ? sub(stueck) : null]),
    ...(an && an.ganz ? [zelle('gewinn', leer()), zelle('pa', leer()), zelle('idx', leer())] : [zelle('gewinn', BF(g.gewinn), an ? el('span', { class: 'sub wp-eng' }, T.rahmen.ohneKurs(an.n)) : null, !handy ? sub(PF(g.rendite)) : mitIndex && gi ? el('span', { class: 'sub wp-eng' }, indexSatz(gi.diff)) : null), zelle('pa', paEl(g, E.pa(g))),
    zelle('idx', !gi ? leer() : [indexMehr(gi.diff), gi.punkte == null ? null : sub(T.kaeufe.punkte(punkteText(gi.punkte)))])])];
}
const bestand = rs => rs.reduce((s, r) => s + r.endStk, 0);
const stueckText = (isin, n) => n ? menge(isin, n) : null;
const zumKauf = t => adresse('papier', t.isin, { k: String(t.id), sel: '' });
// Von selbst angelegt und noch nicht durchgesehen: gepunktetes Wort mit Erklärung
export const ungeprueftEl = p => p.ungeprueft ? erkl(T.durchsicht.ungeprueft, T.erkl.ungeprueft) : null;
function papierUnter(z) {
  const p = papier(z.isin), rs = [...z.kinder.map(k => k.r), ...z.offen], rest = bestand(rs), ks = D.kursstand[z.isin], n = z.offen.length;
  const ohneName = p.name === z.isin, ohneKurs = rest > 0 && E.kursAm(z.isin, D.stand) == null, erloes = z.offen.some(r => r.t.erloes_offen);
  return reihe([ungeprueftEl(p), T.kaeufe.seit(rs.length, z.datum.slice(0, 4)), rest ? null : T.kaeufe.nichtMehr, ks && ks.veraltet && rest ? T.kaeufe.kursVom(datum(ks.datum)) : null,
    ohneName || ohneKurs ? [el('mark', null, ohneName && ohneKurs ? T.kaeufe.nameUndKurs : ohneName ? T.kaeufe.nameFehlt : T.kaeufe.kursFehlt), [' ', el('a', { href: seitenLink('einstellungen', 'h-pap') }, T.kaeufe.ergaenzen)]] : null,
    n ? [el('mark', null, T.kaeufe.ohnePreis(n, erloes)), [' ', el('a', { href: n === 1 ? zumKauf(z.offen[0].t) : seitenLink('papier', z.isin) }, erloes ? T.kaeufe.ansehen : T.offen.eintragen)]] : null]);
}
const zurKaufliste = z => adresse('kaeufe', '', { g: 'kauf', f: filterText({ ...filterLesen(), [S.g]: [z.gruppe] }) });
const weiter = () => schmal() ? el('span', { 'aria-hidden': 'true' }, '\u00a0›') : null;
const daneben = e => !e.target.closest('a,button,input');   // Klick auf die Zeile, nicht auf etwas, das selbst etwas tut
// Eine Zeile je Papier oder je Gruppe. Am Rechner klappt sie auf, am Handy führt sie weiter.
function gruppenZeile(z, stufe, schluessel, mitWahl) {
  const auf = OFFEN.has(schluessel), klappe = () => { auf ? OFFEN.delete(schluessel) : OFFEN.add(schluessel); gehe({}, true); };
  const handy = schmal(), ziel = z.dim ? zurKaufliste(z) : seitenLink('papier', z.isin), n = z.kinder.length + z.offen.length;
  const klapp = handy ? null : el('button', { type: 'button', class: 'wp-auf' + (z.dim ? ' wp-haupt' : ''), 'aria-expanded': String(auf), 'aria-label': T.kaeufe.klappen(name(z), auf), onclick: klappe }, auf ? '▾' : '▸');
  return el('tr', { class: 'gruppe klick ' + (z.dim ? 'wp-gruppe' : 'wp-papier') + (stufe ? ' wp-stufe-' + stufe : ''), onclick: e => { if (daneben(e)) { if (handy) location.hash = ziel; else klappe(); } } },
    mitWahl ? el('td', { class: 'wahl' }) : null,
    el('th', { scope: 'row' }, el('div', { class: 'wp-name' }, klapp, el('div', null, z.dim && !handy ? name(z) : el('a', { class: 'wp-haupt', href: ziel }, name(z), weiter()),
      sub(z.dim ? reihe([T.kaeufe.nKaeufe(n), z.offen.length ? T.offen.anzahl(z.offen.length, z.offen.some(x => x.t.erloes_offen)) : null]) : papierUnter(z))))),
    zahlZellen(z, z.dim ? null : stueckText(z.isin, bestand([...z.kinder.map(k => k.r), ...z.offen]))));
}
function kaufZeile(z, stufe, sel) {
  const r = z.r, t = r.t, ziel = zumKauf(t);
  return el('tr', { class: 'klick' + (stufe ? ' wp-stufe-' + stufe : ''), onclick: e => { if (daneben(e)) location.hash = ziel; } },
    sel ? el('td', { class: 'wahl' }, el('input', { type: 'checkbox', checked: sel.has(z.id), 'aria-label': T.kaeufe.waehlen(papier(z.isin).name, datum(z.datum)),
      onchange: e => { const s = new Set(S.sel ? S.sel.split(',') : []); e.target.checked ? s.add(z.id) : s.delete(z.id); gehe({ sel: [...s].join(','), k: '' }, true); } })) : null,
    el('th', { scope: 'row' }, el('a', { class: 'wp-haupt', 'data-k': z.id, href: ziel }, stufe ? T.kaeufe.kaufVom(datum(z.datum)) : papier(z.isin).name, weiter()),
      sub(reihe([stufe ? null : datum(z.datum), stueckZu(t), nachSplit(t), ...worte(r, true)]))),
    zahlZellen(z, r.status === 'teil' ? stueckText(z.isin, r.endStk) : null));
}
function offenZeile(r, stufe, mitWahl) {
  const t = r.t, ziel = zumKauf(t);
  return el('tr', { class: 'offen-z' + (stufe ? ' wp-stufe-' + stufe : ''), onclick: e => { if (daneben(e)) location.hash = ziel; } }, mitWahl ? el('td', { class: 'wahl' }) : null,
    el('th', { scope: 'row' }, el('a', { class: 'wp-haupt', 'data-k': String(t.id), href: ziel }, stufe ? T.kaeufe.kaufVom(datum(kauftag(t))) : papier(t.isin).name, weiter()),
      sub(reihe([stufe ? null : datum(kauftag(t)), menge(t.isin, t.stueck), [el('mark', null, T.kauf.offenTitel(t)), t.erloes_offen ? null : [' ', el('a', { href: ziel }, T.offen.eintragen)]]]))),
    zahlZellen({ g: null, offen: [r] }, null));
}
// Unter der Summe der Käufe: Steuern und Entgelte ohne Papier (wie in der Übersicht) und der Gewinn samt ihnen. Diese Zahl nennen
// auch die Übersicht und die Gewinnregel für ein Depot oder alles. Nur in der Rechenweise, in der auch jene rechnen.
function ohneZeilen(K, summe) {
  const ohne = S.steuer === '1' && S.div === '1' ? ohneVon(K) : [];
  if (!ohne.length) return null;
  const betrag = ohne.reduce((s, x) => s + x.betrag, 0), gewinn = summe.gewinn + betrag;
  return { betrag, gewinn, rendite: summe.einsatz > 0 ? gewinn / summe.einsatz : null };
}
const ohneZeile = (klasse, breite, titel, wort, gewinn, rendite) => el('tr', { class: klasse }, el('th', { scope: 'row', colspan: String(breite) }, titel),
  el('td', { class: 'n', 'data-sp': 'gewinn', 'data-wort': wort }, BF(gewinn), rendite == null ? null : sub(PF(rendite))), el('td', { class: 'nb', colspan: '2' }));
// Käufe, die zwischen eigenen Depots übertragen sind, stehen in zwei Zeilen; in der Summe zählt das Geld einmal. Das sagt sie dazu.
export const doppelt = (zs, g) => { const d = zs.reduce((s, z) => s + (z.g ? z.g.einsatz : 0), 0) - g.einsatz; return d > 0.005 ? sub(T.kaeufe.uebertragEinmal(eur(d))) : null; };
function summenZeile(summe, offen, mitWahl, zs) {
  const v = offen.length ? el('a', { class: 'ohne-preis', href: offenLink(offen.map(r => r.t.id)) }, T.kaeufe.imGewinnFehlt(offen.length, offen.some(r => r.t.erloes_offen))) : null;   // zum Kauf oder zur Liste dieser Käufe
  return el('tr', { class: 'wp-summe' }, mitWahl ? el('td', { class: 'wahl nb' }) : null, el('th', { scope: 'row' }, T.kaeufe.nKaeufe(summe.n + offen.length), v ? sub(v) : null, doppelt(zs, summe)), zahlZellen({ g: summe, rs: summe.rs, offen }, null));
}
// Erste Spalte mit ihrem einen Namen, dann die Zahlen; unter „Gewinn“ steht die Rendite gesamt, sie sortiert für sich
export function sortKoepfe(o, erste, bis) {
  const th = (klasse, ks, ...inhalt) => el('th', { scope: 'col', class: klasse, 'aria-sort': richtung(o, ...ks) }, inhalt);
  return [th(null, [erste[0]], el('span', { class: 'th-in' }, sortKnopf(o, ...erste, T.erkl.sp[erste[0]]))),
    ZAHLEN.map(k => th(SCHMAL.has(k) ? 'n' : 'n nb', k === 'gewinn' ? ['gewinn', 'rendite'] : [k], el('span', { class: 'th-in' + (k === 'gewinn' ? ' wp-koepfe' : k === 'pa' ? ' pa-kopf' : '') },
      sortKnopf(o, k, k === 'wert' && bis < D.stand ? T.kauf.wertAlle(true, datum(bis)) : T.kaeufe.kopf[k], T.erkl.sp[k], k === 'pa' ? T.kaeufe.paSpanne(S.zr === 'seit') : null),
      k === 'gewinn' ? sortKnopf(o, 'rendite', T.kaeufe.sortNamen.rendite, T.erkl.sp.rendite) : null)))];
}
function kopfZeile(mitWahl, bis) {
  return el('tr', null, mitWahl ? el('th', { scope: 'col', class: 'wahl' }, el('span', { class: 'vh' }, T.kaeufe.auswahl)) : null,
    sortKoepfe(ordnung(), ['papier', S.g === 'papier' || S.g === 'kauf' ? T.kaeufe.kopf.papier : T.dim[S.g]], bis));
}
// Lange Tabellen: zuerst die ersten ZEILEN in der gewählten Sortierung, der Rest auf Wunsch (Aufbau und Layout aller Zeilen
// dauern sonst Sekunden). Gilt für dieselbe Ansicht, bis die Adresse sich ändert.
const ZEILEN = 100, AB = 150;
let alleBei = null;
function tabelle(alleZs, { sel, summe, offen, summeOffen, ohne, bis }) {
  const ansicht = [S.zr, S.f, S.q, S.g, S.sort, S.dir, S.steuer, S.div].join('|'), kurz = alleZs.length > AB && alleBei !== ansicht;
  const body = [], mitWahl = !!sel, breite = mitWahl ? 5 : 4;
  const kaeufeVon = (p, stufe) => { for (const x of p.kinder) body.push(kaufZeile(x, stufe, null)); for (const r of p.offen) body.push(offenZeile(r, stufe)); };
  for (const z of kurz ? alleZs.slice(0, ZEILEN) : alleZs) {
    if (z.r) { body.push(kaufZeile(z, 0, sel)); continue; }
    const k = String(z.gruppe);
    body.push(gruppenZeile(z, 0, k, mitWahl));
    if (schmal() || !OFFEN.has(k)) continue;
    if (!z.dim) { kaeufeVon(z, 1); continue; }
    for (const p of z.papiere || (z.papiere = jePapier(z.kinder.map(x => x.r), z.offen))) {   // in einer Gruppe: ihre Papiere, darin die Käufe
      const pk = k + '|' + p.gruppe;
      body.push(gruppenZeile(p, 1, pk, false));
      if (OFFEN.has(pk)) kaeufeVon(p, 2);
    }
  }
  for (const r of offen) body.push(offenZeile(r, 0, mitWahl));
  return [el('div', { class: 'tab-scroll' }, el('table', { class: 't schmal wp-tabelle' }, el('caption', { class: 'vh' }, T.seiten.kaeufe), el('thead', null, kopfZeile(mitWahl, bis)),
    el('tbody', { onkeydown: e => pfeile(e, '.wp-haupt') }, body),
    summe ? el('tfoot', null, summenZeile(summe, summeOffen, mitWahl, alleZs),
      ohne ? [ohneZeile('ohne-papier', breite, erkl(T.ueb.teile.ohne, T.erkl.ohnePapier), T.kaeufe.betrag, ohne.betrag, null), ohneZeile('gesamt', breite, T.kaeufe.gewinnGesamt, T.kaeufe.gewinn, ohne.gewinn, ohne.rendite)] : null) : null)),
  kurz ? el('div', { class: 'fuss-z' }, el('span', { class: 'muted klein' }, T.kaeufe.ersteZeilen(ZEILEN, alleZs.length)), ' ',
    mehrKnopf(false, T.zeigen.alle(alleZs.length), () => { alleBei = ansicht; gehe({}, true); }, null, { id: 'alleZeilen' }))
    : alleZs.length > AB && alleBei === ansicht ? el('div', { class: 'fuss-z' }, mehrKnopf(true, '', null, () => { alleBei = null; gehe({}, true); }, { id: 'alleZeilen' })) : null];
}

// ---------- Seite ----------
const auswahlFeld = (id, titel, punkte, gewaehlt, waehlen) => el('select', { class: 'feld', id, 'aria-label': titel, onchange: e => waehlen(e.target.value) }, punkte.map(([w, t]) => el('option', { value: w, selected: w === gewaehlt }, t)));
// Sortieren am Handy: je Spalte die übliche Richtung, dazu die gerade gewählte, wenn sie anders ist
export function sortierFeld(o = ordnung(), namen = Object.keys(SPALTEN).filter(k => k !== 'stueck')) {
  const auf = k => k === 'papier' ? 'auf' : 'ab', jetzt = o.sort + '|' + o.dir, l = namen.map(k => [k + '|' + auf(k), T.kaeufe.sortiertNach(T.kaeufe.sortNamen[k])]);
  if (!l.some(([w]) => w === jetzt)) l.push([jetzt, T.kaeufe.sortiertNach(T.kaeufe.sortNamen[o.sort], o.dir)]);
  return auswahlFeld('sortierung', T.kaeufe.sortiert, l, jetzt, w => o.setze(...w.split('|')));
}
// Verweis in „Charts“: diese Linie (ein Papier oder ein Kauf) ausgewählt neben „Alles zusammen“ (Schlüssel „*“). Suche und Filter nach Land oder
// Branche fallen weg, sonst fehlte die Linie vielleicht; das Depot bleibt gewählt, wenn die Linie darin liegt.
export function vergleichLink(li, schluessel, depot = null) {
  const gew = filterLesen().depot, f = gew && (depot == null || gew.includes(depot)) ? filterText({ depot: gew }) : '';
  return adresse('charts', 'vergleich', { li, wa: wahlText(['*', schluessel]), hl: schluessel, f, q: '', k: '', ks: '', sel: '' });
}

export function kaeufe(box, K) {
  if (!D.tranchen.length) { ersterSchritt(box, T.seiten.kaeufe); return; }
  const zk = 'zeilen|' + S.g + '|' + S.sort + '|' + S.dir, zs = K.merk[zk] || (K.merk[zk] = zeilen(K.gef, K.offenGef)), summe = summeVon(K), sel = S.sel ? S.sel.split(',') : [];
  const offen = K.offenGef, imBestand = [...K.gef, ...offen].filter(r => r.endStk > 0).length, aktiv = chipZahl();
  const handy = schmal(), gruppen = GRUPPEN.filter(k => k !== 'depot' || depotsMitTranchen().length > 1).map(k => [k, T.kaeufe.gruppen[k]]);
  const suche = suchFeld({ id: 'suche', wert: S.q, platz: T.kaeufe.suchePlatz, name: T.kaeufe.sucheAria, suchen: q => gehe({ q }, true) });
  const ansicht = auswahlFeld('ansicht', T.kaeufe.zusammenlegen, gruppen, S.g, g => { OFFEN.clear(); gehe({ g, sel: '', k: '' }); });
  const mehr = filterKnopf('filterBtn', aktiv, () => filterFenster(K, handy ? gruppen : null));
  const datei = knopf(T.filterleiste.csv, { id: 'csvBtn', onclick: () => nachfragen(() => csv(zs, S.g === 'kauf' ? offen : []), T.kaeufe.csvName(D.stand)) }, 'leise');
  const neue = Object.values(D.papiere).filter(p => p.ungeprueft).length;
  const durchsehen = neue ? knopf(T.durchsicht.knopf(neue), { 'data-schreibt': '', onclick: () => mit('durchsicht', m => m.durchsichtDialog()) }, 'leise') : null;
  // Am Rechner dieselbe Auswahl als Linien; das Handy hat keine Charts
  const linienArt = Object.hasOwn(T.charts.vergleich.je, S.g) ? S.g : 'papier';
  const vergleichen = K.gef.length ? linkKnopf(T.charts.verweis.vergleich, adresse('charts', 'vergleich', { li: linienArt, wa: '', hl: '', k: '', sel: '' }), 'leise') : null;
  const klappAlle = () => { if (OFFEN.size) OFFEN.clear(); else zs.forEach(z => OFFEN.add(String(z.gruppe))); gehe({}, true); };
  const zusammen = S.k === 'auswahl' ? sel.filter(id => K.alle.some(r => String(r.t.id) === id)) : [], neu = zusammen.length && !$('kaufAuszug');
  const unter = [T.kaeufe.unter(K.gef.length + offen.length, imBestand, K.ZR.von ? zrSatz(K.ZR) : ''), S.steuer === '1' ? '' : T.kaeufe.vorSteuern, S.div === '1' ? '' : T.kaeufe.ohneErtraege];
  ersetze(box,
    kopf(T.seiten.kaeufe, unter.filter(Boolean).join(' '), zeitraumWahl(), depotWahl()),
    leiste({ ansicht, suche, mehr, sortierung: handy || S.g === 'kauf' || S.sort === 'kauf' ? sortierFeld() : null,   // das Kaufdatum hat keinen Spaltenkopf
      ausgabe: handy ? [] : [durchsehen, S.g !== 'kauf' ? knopf(OFFEN.size ? T.kaeufe.alleZu : T.kaeufe.alleAuf, { onclick: klappAlle }, 'leise') : null, vergleichen, datei] }, 'wp-werkzeug'),
    chips({ ohneWeg: !K.gef.length && !offen.length }),
    zusammen.length ? kachelFlaeche('section', { id: 'kaufAuszug', class: 'wp-auszug', tabindex: '-1', 'aria-label': T.kauf.zusammen(zusammen.length) }, teil(() => geladen('kauf').auswahlInhalt(K, zusammen))) : null,
    S.g === 'kauf' && !handy && !sel.length && K.gef.length > 1 ? el('p', { class: 'muted klein', id: 'ankreuzen' }, T.kaeufe.ankreuzen) : null,
    K.gef.length || offen.length ? kachel('h-tab', T.seiten.kaeufe, null, null, tabelle(zs, { sel: S.g === 'kauf' && !handy ? new Set(sel) : null, summe: K.gef.length ? summe : null, ohne: ohneZeilen(K, summe), bis: K.ZR.bis, offen: S.g === 'kauf' ? offen : [], summeOffen: offen }), { stumm: true })
      : leereAuswahl(K, K.alleD.length + K.offenR.length > 0, { treffer: T.leer.keinKauf, zeitraum: T.ertr.keineKaeufeZr }),
    handy ? el('div', { class: 'knopfreihe' }, durchsehen, datei) : null,
    sel.length ? auswahlLeiste(K.gef, sel) : null);
  if (neu) setTimeout(() => { const a = $('kaufAuszug'); if (a) { a.scrollIntoView({ block: 'start' }); a.focus({ preventScroll: true }); } });
}
function auswahlLeiste(gef, ids) {
  const rs = gef.filter(r => ids.includes(String(r.t.id))); if (!rs.length) return null;
  const g = gruppe(E, rs), an = annahme(rs);
  return el('div', { class: 'auswahl', role: 'region', 'aria-label': T.kaeufe.auswahl },
    el('span', null, el('b', null, T.kaeufe.nKaeufe(rs.length)), ', ', T.kaeufe.kopf.einsatz, ' ', el('b', { class: 'eur' }, eur(g.einsatz, 0)), ', ', T.kaeufe.wert, ' ', el('b', { class: 'eur' }, eur(g.wert, 0)), an ? ` (${an.ganz ? T.kaeufe.zumKaufpreis : T.rahmen.ohneKurs(an.n)})` : null, ', ', T.kaeufe.gewinn, ' ', an && an.ganz ? el('b', null, '–') : el('b', { class: 'eur' }, eur(g.gewinn, 0, true)), ', ',
      T.kaeufe.imJahr, ' ', el('b', null, an && an.ganz ? '–' : g.tage < 365 ? T.bau.paKurz : pct(E.pa(g)))),
    el('span', { class: 'r' }, knopf(T.kaeufe.zusammenAnsehen, { 'data-k': 'auswahl', onclick: () => gehe({ k: 'auswahl' }) }, 'haupt'), knopf(T.kaeufe.aufheben, { onclick: () => gehe({ sel: '', k: '' }, true) })));
}

// Filter: Merkmale der Käufe und die Rechenweise; der Hauptknopf zählt mit. Am Handy auch die Ansicht.
const SELTEN = new Set(['herkunft', 'kurs', 'waehrung', 'papier']);
function filterFenster(K, gruppen) {
  const f = filterLesen(), dlg = $('formular'), alle = [...K.alle, ...K.offenA];
  const block = (legende, ...inhalt) => el('fieldset', { class: 'feldgruppe' }, el('legend', null, legende), inhalt);
  const kaestchen = (typ, n, w, an, ...text) => el('label', { class: 'schalter' }, el('input', { type: typ, name: n, value: w, checked: an }), el('span', null, text));
  const merkmal = ([k, fn]) => {
    const zahl = new Map(); for (const r of alle) { const w = String(fn(r, papier)); zahl.set(w, (zahl.get(w) || 0) + 1); }
    const werte = [...zahl.keys()].sort((a, b) => dimWert(k, a).localeCompare(dimWert(k, b), 'de'));
    if (DIM_BEDARF.has(k) && werte.length < 2 && !(f[k] || []).length) return null;
    return block(T.dim[k], werte.map(w => kaestchen('checkbox', k, w, (f[k] || []).includes(w), dimWert(k, w), ' ', el('span', { class: 'muted klein' }, String(zahl.get(w))))));
  };
  const zeigen = el('button', { class: 'knopf haupt', value: 'ok' });
  const form = el('form', { method: 'dialog' }, el('h2', { id: 'h-formular' }, T.kaeufe.filterTitel),
    el('div', { class: 'wp-merkmale' },
      block(T.rahmen.rechenweise, kaestchen('radio', 'steuer', '1', S.steuer === '1', T.rahmen.nachSteuern), kaestchen('radio', 'steuer', '0', S.steuer === '0', T.rahmen.vorSteuern), kaestchen('checkbox', 'div', '1', S.div === '1', T.kaeufe.ertraegeEin)),
      gruppen ? block(T.kaeufe.zusammenlegen, gruppen.map(([k, t]) => kaestchen('radio', 'g', k, S.g === k, t))) : null,
      DIMS.filter(([k]) => !SELTEN.has(k)).map(merkmal)),
    el('details', { class: 'auf wp-mehr', open: Object.keys(f).some(k => SELTEN.has(k)) }, el('summary', null, T.kaeufe.mehrMerkmale), el('div', { class: 'wp-merkmale' }, DIMS.filter(([k]) => SELTEN.has(k)).map(merkmal))),
    el('div', { class: 'fuss' }, knopf(T.filterleiste.zurueck, { onclick: () => { dlg.close(); gehe({ f: '', div: STD.div }); } }, 'leise'), zeigen));
  const gewaehlt = () => { const fd = new FormData(form), nf = {}; for (const [k] of DIMS) { const w = fd.getAll(k); if (w.length) nf[k] = w; } return [nf, fd]; };
  const zaehlen = () => { zeigen.textContent = T.kaeufe.zeigen(filtere(alle, gewaehlt()[0], S.q, papier).length); };
  form.addEventListener('change', zaehlen);
  zaehlen();
  oeffnen(dlg, { klasse: 'filter breit wp-filter fester-fuss', titelId: 'h-formular', inhalt: form });
  dlg.onclose = () => {
    if (dlg.returnValue !== 'ok') return;
    const [nf, fd] = gewaehlt();
    if (gruppen) OFFEN.clear();
    gehe({ f: filterText(nf), steuer: fd.get('steuer'), div: fd.get('div') ? '1' : '0', ...(gruppen ? { g: fd.get('g') || STD.g, sel: '', k: '' } : {}) });
  };
}
// CSV der sichtbaren Tabelle; keine Zelle wird zur Formel (csvZelle)
function csv(zs, offen) {
  const zahl = v => v == null || !isFinite(v) ? '' : String(Math.round(v * 100) / 100).replace('.', ',');
  const zeilenCsv = [Object.entries(T.kaeufe.spalten).map(([k, t]) => k === 'pa' ? t + ' ' + T.kaeufe.paSpanne(S.zr === 'seit') : t)];
  const wieBewertet = z => { const an = annahmeVon(z); return !an ? '' : an.ganz ? T.kaeufe.zumKaufpreis : T.rahmen.ohneKurs(an.n); };
  // ohne Kaufpreis oder Erlös: nur Wert und Erhaltenes, die übrigen Felder bleiben leer (nie 0)
  const offenZ = r => [papier(r.t.isin).name, kauftag(r.t), preisDa(r) ? zahl(r.einsatz) : '', r.t.erloes_offen && !(r.verkauf + r.ertraege) ? '' : zahl(r.verkauf + r.ertraege), r.wert ? zahl(r.wert) : '', '', '', '', '', wieBewertet({ offen: [r] })];
  const oder = v => v ? zahl(v) : '';
  // ohne Kurs: Der Wert ist der Kaufpreis, das steht in der letzten Spalte; ein Gewinn daraus wäre erfunden
  const zeile = z => !z.g ? [name(z), z.datum, oder(einsatzVon(z)), oder(erhaltenVon(z)), oder(wertVon(z)), '', '', '', '', wieBewertet(z)] : [name(z), z.datum, zahl(einsatzVon(z)), zahl(erhaltenVon(z)), zahl(wertVon(z)), ...((annahmeVon(z) || {}).ganz ? ['', '', '', ''] : [zahl(z.g.gewinn), zahl((z.g.rendite ?? NaN) * 100), zahl((E.pa(z.g) ?? NaN) * 100), zahl(ggIndex(z.g)?.diff)]), wieBewertet(z)];
  for (const z of zs) { zeilenCsv.push(zeile(z)); for (const k of z.kinder || []) zeilenCsv.push(zeile(k)); for (const r of z.offen || []) zeilenCsv.push(offenZ(r)); }
  for (const r of offen) zeilenCsv.push(offenZ(r));
  const text = '\ufeff' + zeilenCsv.map(r => r.map(c => '"' + csvZelle(c).replace(/"/g, '""') + '"').join(';')).join('\r\n');
  const a = el('a', { href: URL.createObjectURL(new Blob([text], { type: 'text/csv' })), download: T.kaeufe.csvName(D.stand) });
  document.body.append(a); a.click(); a.remove();
  toast(T.kaeufe.csvFertig);
}
