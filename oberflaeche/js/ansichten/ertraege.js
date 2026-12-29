// Dividenden & Zinsen in Kacheln: eine Rechnung von „Vor Steuern“ bis „Ausgezahlt“, Säulen je Jahr mit Tabelle, je Papier, die letzten Zahlungen.
// Am Handy bleibt die Rechnung offen, „Zuletzt“ ist anfangs offen, die anderen sind zu und nennen in der Kernzeile ihre wichtigste Zahl.
import { $, el, ersetze } from '../dom.js';
import { D, STATUS, papier } from '../daten.js';
import { datum, eur } from '../format.js';
import { S, filterLesen, gehe, seitenLink } from '../zustand.js';
import { T } from '../texte.js';
import { B, kachel, kachelReihe, kasten, leereAnsicht, mehrKnopf, sobaldOffen } from '../ui/bausteine.js';
import { belegAnhaengen, belegWeg, belegeFehlen, selbstWeg } from '../ui/beleg.js';
import { balken } from '../ui/diagramme.js';
import { erkl } from '../ui/erklaerung.js';
import { jahresBild, jahresTabelle, zahlungsJahre } from '../ui/jahresbild.js';
import { rechnung, strichZusatz } from '../ui/rechnung.js';
import { kopfZellen, sortWahl, sortiert } from '../ui/sortieren.js';
import { belegeOhne, istZahlung, offeneErtraege, strich, zahlungen } from '../rechnen.js';
import { chips, depotWahl, kopf, leereAuswahl, offenePruef, zeitraumWahl, zrSatz } from '../ui/rahmen.js';
import { meldenKnopf } from '../laden.js';
import { ersteErtraege, ersterSchritt } from './uebersicht.js';

const JE_PAPIER = 12, ZULETZT = 12, AELTERE = 24;
let ORDNUNG = { sort: 'tag', dir: 'ab' };      // wie zuletzt sortiert ist, bleibt bis zum Neuladen
let allePapiere = false, zuletztBis = { ansicht: '', n: ZULETZT };   // bleibt, wie man es gelassen hat, solange die Auswahl dieselbe ist

const da = v => Math.abs(v) >= 0.005;

function rechnungEl(gef, su, teilmenge, offen_) {
  const o = offeneErtraege(offen_), ohnePreis = o.ertraege + o.rueck;
  const E = T.ertr, s = strich({ umfang: 'zahlungen', tranchen: gef.map(r => ({ ...r.t, ertraege: r.ertIn.filter(istZahlung) })), kursstand: D.kursstand, status: STATUS, teilmenge });
  const satz = [da(ohnePreis) ? E.ausAllen : null, strichZusatz(s)].filter(Boolean).flatMap((x, i) => i ? ['. ', x] : [x]);   // was fehlt, steht an der Summe
  return el('div', null, rechnung({ id: 'ertrRechnung', name: E.rechnung, balken: false,
    zeilen: [{ name: erkl(E.vorSteuern, E.erkl.vorSteuern), sub: [E.anzahl(su('z')), da(su('rueck')) ? E.davonRueck(B(su('rueck'))) : null], wert: su('b'), art: 'grund' },
      { name: erkl(E.steuer, E.erkl.steuer), sub: da(su('extra')) ? E.dazuExtra(B(su('extra'))) : null, wert: -su('stZ'), art: 'neutral' },
      ...(da(su('spZ')) ? [{ name: erkl(E.spesen, E.erkl.spesen), wert: -su('spZ'), art: 'neutral' }] : [])],
    summe: { name: erkl(E.ausgezahltSumme, [E.erkl.ausgezahlt, da(ohnePreis) ? [' ', E.ohnePreis(B(ohnePreis))] : null]), sub: satz, wert: su('n'), strich: s } }),
  // Papiere statt Geld: eine eigene Zeile unter der Summe, denn sie sind nicht aufs Konto gegangen
  da(su('sach')) ? rechnung({ id: 'ertrSach', name: E.sachwerte, balken: false, zeilen: [{ name: erkl(E.sachwerte, E.erkl.sach), sub: E.sachSatz, wert: su('sach'), art: 'grund' }] }) : null);
}

// Die Balken zeichnet erst zeige(): in einer zugeklappten Kachel beim Aufklappen. erster: [isin, Betrag] mit dem größten Betrag
function jePapier(gef) {
  const je = new Map(), box = el('div', { class: 'balken', id: 'ertrPapiere' }), fuss = el('div');
  for (const r of gef) for (const e of r.ertIn) if (istZahlung(e)) je.set(r.t.isin, (je.get(r.t.isin) || 0) + e.netto);
  const l = [...je].filter(([, w]) => da(w)).sort((a, b) => b[1] - a[1]);
  const zeichne = () => {
    const zs = allePapiere ? l : l.slice(0, JE_PAPIER);
    kasten(box, b => balken(b, zs.map(([isin, w]) => ({ name: el('a', { href: seitenLink('papier', isin) }, papier(isin).name), wert: w, inhalt: B(w) })), { divergent: l.some(([, w]) => w < 0), leerText: T.ertr.nichts }));
    ersetze(fuss, l.length > JE_PAPIER ? mehrKnopf(allePapiere, T.zeigen.alle(l.length), () => { allePapiere = true; zeichne(); box.querySelectorAll('a')[JE_PAPIER].focus(); },
      () => { allePapiere = false; zeichne(); fuss.firstChild.focus(); }, { id: 'ertrAllePapiere' }) : null);
  };
  return { inhalt: [box, fuss], box, zeige: zeichne, erster: l[0] };
}

function zahlungZeile(z) {
  const E = T.ertr, sach = z.typ === 'sachdividende', art = T.art[z.aus] || T.herkunft[z.aus] || T.art[z.typ] || z.typ, leer = () => '–';
  const belege = [...z.belege], beleg = b => belegWeg(b, { spalte: true, papier: papier(z.isin).name, tag: z.tag });
  return el('tr', null, el('td', { class: 'nb dv-tag' }, datum(z.tag)),
    el('th', { scope: 'row', class: 'dv-papier' }, el('a', { href: seitenLink('papier', z.isin) }, papier(z.isin).name), el('span', { class: 'sub' }, el('span', { class: 'nur-schmal' }, datum(z.tag), ', '), art)),
    el('td', { class: 'n nb' }, z.zahlung || sach ? B(z.b) : leer()), el('td', { class: 'n nb' }, da(z.b - z.n) ? B(z.n - z.b) : leer()),
    el('td', { class: 'n dv-netto', 'data-wort': z.zahlung ? E.ausgezahltSumme : null }, sach ? el('span', { class: 'sub' }, E.keinGeld) : z.zahlung ? B(z.n) : [E.nurAbzug(z.typ), B(z.n)],
      z.zahlung || sach ? el('span', { class: 'sub nur-schmal' }, E.vorSteuernBetrag(eur(z.b))) : null),
    el('td', { class: 'dv-beleg' }, belege.map((b, i) => [i ? ', ' : null, beleg(b)]), z.selbst_gebucht ? [', ', selbstWeg(z)] : null, z.ohne || z.keiner ? [belege.length ? ', ' : null, z.ohne ? [el('mark', null, T.beleg.fehlt), ' ', belegAnhaengen('leise mini')] : T.beleg.keiner] : null));
}
function zuletzt(gef, zl) {
  const E = T.ertr, spalten = [{ k: 'tag', text: E.tag, klasse: 'nb' }, { k: 'papier', text: E.papier }, { k: 'b', text: E.vorSteuern, klasse: 'n nb', erkl: T.erkl.sp.brutto },
    { k: 'steuer', text: gef.some(r => r.ertIn.some(e => da(e.gebuehren || 0))) ? E.abzugSpesen : E.steuer, klasse: 'n nb', erkl: T.erkl.sp.steuer }, { k: 'n', text: E.ausgezahltSumme, klasse: 'n', erkl: T.erkl.sp.netto }, { text: E.beleg }];
  const o = { ...ORDNUNG, erste: { papier: 'auf' }, setze: (sort, dir) => { ORDNUNG = { sort, dir }; gehe({}, true); } };
  const l = sortiert(zl, o, { tag: z => z.tag, papier: z => papier(z.isin).name, b: z => z.b, steuer: z => z.b - z.n, n: z => z.n }), ansicht = [S.zr, S.f, S.q].join('|');
  if (!l.length) return leereAnsicht('klein', { satz: E.nichts });
  if (zuletztBis.ansicht !== ansicht) zuletztBis = { ansicht, n: ZULETZT };
  const koerper = el('tbody'), fuss = el('div', { class: 'fuss-z' });
  // Gezählt wird wie im Kopf der Seite: Zahlungen. Steuern ohne Auszahlung und Papiere statt Geld stehen dazwischen und zählen nicht mit.
  const bis = []; let alle = 0;
  for (const z of l) bis.push(alle += z.zahlung ? z.ids.size : 0);
  const zeilen = n => { const i = alle > ZULETZT && n < alle ? bis.findIndex(x => x >= n) : -1; return i < 0 ? l.length : i + 1; };
  const zeige = n => {
    zuletztBis.n = n;
    const m = zeilen(n), da_ = bis[m - 1], weiter = bis[zeilen(da_ + AELTERE) - 1] - da_;
    ersetze(koerper, l.slice(0, m).map(zahlungZeile));
    ersetze(fuss, alle > ZULETZT ? [el('span', { class: 'muted klein', id: 'ertrStand' }, m < l.length ? E.vonAllen(da_, alle) : E.anzahl(alle)), ' ',
      mehrKnopf(m >= l.length, T.zeigen.aeltere(weiter), () => { zeige(da_ + AELTERE); koerper.rows[m].querySelector('a').focus({ preventScroll: true }); },
        () => { zeige(ZULETZT); $('ertrAeltere').focus(); }, { id: 'ertrAeltere' })] : null);
  };
  zeige(zuletztBis.n);
  return [l.length > 1 ? sortWahl(o, spalten, 'ertrSortieren') : null, el('table', { class: 't schmal dv-zuletzt', id: 'ertrZuletzt' }, el('caption', { class: 'vh' }, E.zuletzt), el('thead', null, el('tr', null, kopfZellen(o, spalten))), koerper), fuss];
}

// ---------- Kernzeilen am Handy: was eine zugeklappte Kachel sagt, jede mit einem erklärten Wort ----------
const jahrKern = j => { const [jahr, a] = j.at(-1), E = T.ertr; return [el('b', null, B(a.n, 0)), ' ', erkl(E.ausgezahlt, E.erkl.jahr), ' ' + jahr]; };
const papierKern = x => x ? [el('b', null, B(x[1])), ' ', erkl(T.ertr.ausgezahlt, [T.ertr.erkl.meisten, ' ', T.ertr.erkl.papier]), ', ' + papier(x[0]).name] : null;
// Die jüngste Zahlung, wie auf der Übersicht; Steuern ohne Auszahlung und Papiere statt Geld sind keine
function zuletztKern(zl) {
  const z = zl.find(x => x.zahlung), E = T.ertr;
  return z ? [el('b', null, B(z.n)), ' ', erkl(E.ausgezahlt, [T.erkl.sp.netto, ' ', E.erkl.zuletzt]), T.ueb.amTag(datum(z.tag))] : null;
}

export function ertraege(box, K) {
  if (!D.tranchen.length) { ersterSchritt(box, T.seiten.ertraege, true); return; }
  const E = T.ertr, gef = [...K.gef, ...K.offenGef], j = zahlungsJahre(gef), su = k => j.reduce((s, x) => s + x[1][k], 0);   // Dividenden brauchen keinen Kaufpreis
  const auswahl = !!S.q || Object.values(filterLesen()).some(v => v.length), kopfEl = kopf(T.seiten.ertraege, E.unter(j.reduce((s, x) => s + x[1].z, 0), zrSatz(K.ZR)), [zeitraumWahl(), meldenKnopf({ arten: ['ertrag_eingang', 'ertrag_ausgeblieben'] })], depotWahl());
  if (!j.length) {
    const nieZahlung = !D.tranchen.some(t => (t.ertraege || []).length);
    ersetze(box, kopfEl, chips({ ohneWeg: !nieZahlung }), nieZahlung ? ersteErtraege(offenePruef())
      : leereAuswahl(K, zahlungsJahre([...K.alleD, ...K.offenR]).length > 0, { treffer: T.leer.keineZahlung, zeitraum: E.nichtsImZeitraum }));
    return;
  }
  const bild = el('div', { class: 'diagramm', id: 'cErtrag2' }), zl = zahlungen(gef), geld = da(su('b')) || da(su('n')), pap = geld ? jePapier(gef) : null;
  ersetze(box, kopfEl, chips(),
    kachelReihe('', kachel('h-ertr-rechnung', E.rechnung, null, null, rechnungEl(gef, su, auswahl || !!K.ZR.von, K.offenGef)),
      geld ? kachel('h-ertr-jahr', E.jeJahrEuro, E.erkl.jahr, null, [bild, jahresTabelle(j)], { klapp: 'zu', kern: jahrKern(j) }) : null),
    geld ? kachel('h-ertr-papier', E.jePapier, E.erkl.papier, null, pap.inhalt, { klapp: 'zu', kern: papierKern(pap.erster) }) : null,
    kachel('h-ertr-zuletzt', E.zuletzt, E.erkl.zuletzt, null, zuletzt(gef, zl), { klapp: 'auf', kern: zuletztKern(zl), gelb: belegeFehlen(belegeOhne(gef.flatMap(r => r.ertIn))) }));
  if (!geld) return;
  sobaldOffen(bild, b => kasten(b, x => jahresBild(x, j)));   // erst im Dokument und offen haben sie ihre Breite
  sobaldOffen(pap.box, pap.zeige);
}