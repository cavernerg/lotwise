// Seite eines Papiers: Stand heute als Rechnung, Kurs mit Käufen und Verkäufen, die Käufe (einer klappt in der Tabelle auf), Verkäufe,
// Ausschüttungen; Hinweise nur, wenn etwas zu tun ist.
import { $, el, ersetze } from '../dom.js';
import { D, E, depotName, depotsMitTranchen } from '../daten.js';
import { cls, datum, eur, nf0, nf1, nf2, pct, stk } from '../format.js';
import { belegOffen, belegeOhne, ertragJahre, gruppe, istZahlung, kauftag, kursFehlt, offenerWert, ohneLinie, strich } from '../rechnen.js';
import { R, S, adresse, filterLesen, gehe, seitenLink } from '../zustand.js';
import { T } from '../texte.js';
import { B, kachel, kasten, knopf, leereAnsicht, mehrKnopf, nachtragen, paEl, sobaldOffen, teil, zeigeStelle } from '../ui/bausteine.js';
import { belegOder, belegeFehlen } from '../ui/beleg.js';
import { schmal } from '../ui/breite.js';
import { linien } from '../ui/diagramme.js';
import { erkl } from '../ui/erklaerung.js';
import { rechnung, strichZusatz } from '../ui/rechnung.js';
import { ttK, ttZ } from '../ui/tooltip.js';
import { OHNE_ID, depotWahl, indexName, indexSatz, kopf, offenLink, zeitraumWahl } from '../ui/rahmen.js';
import { handkursDialog, selbstZurueck, splitSelbst } from './aktionen.js';
import { doppelt, einzeln, fehlt, gegenIndex, inProzent, keinBelegKommt, kursText, menge, nachSplit, pfeile, punkteText, reihe, sortKoepfe, sortierFeld, stueckZu, vergleich, vergleichLink, worte, zahlZellen, ungeprueftEl } from './kaeufe.js';
import { kaufInhalt, mitGewinn, teilmenge } from './kauf.js';
import { kurseTagZeile } from './kurse_tag.js';
import { meldenKnopf } from '../laden.js';


const NEUESTE = 8;
let alleErtraege = '';   // ISIN, deren Ausschüttungen alle gezeigt sind
const sub = (...x) => el('span', { class: 'sub' }, x);

export function papierSeite(box, K, isin) {
  const p = Object.hasOwn(D.papiere, isin) && D.papiere[isin], zurueck = el('a', { class: 'zurueck', href: seitenLink('kaeufe') }, T.papier.alle);
  if (!p) { ersetze(box, kopf(T.papier.nichtGefunden), leereAnsicht('anfang', { satz: T.papier.nichtGefundenText, knoepfe: [el('a', { class: 'knopf haupt', href: seitenLink('kaeufe') }, T.papier.zuAllen)] })); return; }
  const war = $('kaufAuszug') && $('kaufAuszug').dataset.kauf;
  // rs: gezählte Käufe; os: Käufe ohne Kaufpreis oder Erlös. Stückzahl, Wert, Verkäufe und Ausschüttungen enthalten sie, Gewinn und Rendite nicht
  const rs = K.alleD.filter(r => r.t.isin === isin), os = K.offenR.filter(r => r.t.isin === isin), alle = [...rs, ...os].sort((a, b) => kauftag(a.t) < kauftag(b.t) ? -1 : kauftag(a.t) > kauftag(b.t) ? 1 : 0);
  const g = rs.length ? gruppe(E, rs) : null, bestand = alle.reduce((s, r) => s + r.endStk, 0), ks = D.kursstand[isin], kursAlt = ks && ks.veraltet && bestand > 0;
  const abg = alle.flatMap(r => r.abgIn.filter(a => !a.uebertrag).map(a => [a, r])).sort((a, b) => a[0].datum < b[0].datum ? 1 : -1);
  const ertr = ertraegeJeTag(alle), jahre = ertragJahre(alle), su = k => jahre.reduce((s, x) => s + x[1][k], 0), kurs = el('div', { class: 'diagramm', id: 'cKurs', tabindex: '0', role: 'img', 'aria-label': T.papier.kursAria });
  const kursKnopf = art => knopf(T.papier.kursEintragen, { onclick: () => handkursDialog(isin, E.kursAm(isin, D.stand)), 'data-schreibt': '' }, art);
  ersetze(box, zurueck, kopfTeil(p, isin, bestand),
    kursAlt ? nachtragen(T.kauf.kursAlt(datum(ks.datum)), T.kauf.kursAltText(ks.quelle), T.kauf.kursAltFolge, [kursKnopf(), el('a', { href: seitenLink('einstellungen', 'h-pap') }, T.papier.quelleAendern)], { id: 'kursAlt' }) : null,
    os.length ? nachtragen(offenWort(os), os.length === 1 ? T.kauf.offenText(os[0].t) : null, T.kauf.offenFolge, offenWeg(os, isin), { id: OHNE_ID, tabindex: '-1' }) : null,
    alle.length ? kachel('h-stand', standTitel(K.ZR), null, null, teil(() => standTeil(K, isin, g, rs, os, bestand))) : K.ZR.von && !S.k ? leereAnsicht('zeitraum', { satz: T.papier.keinBestandZr, zurueck: () => gehe({ zr: 'seit' }) }) : null,
    schmal() ? meldenHier(p, isin) : null,
    kachel('h-kurs', T.papier.kursTitel, null, kursAlt ? null : kursKnopf('leise'), [kurs, el('p', { class: 'pa-legende' }, T.papier.legende, ertr.length ? ', ' + T.papier.legendeErtrag : ''), kurseTagZeile(isin),
      schmal() || ohneLinie(rs, os, g) ? null : el('p', { class: 'klein' }, el('a', { id: 'imVergleich', href: vergleichLink('papier', isin) }, T.charts.verweis.vergleich))],
      { klapp: 'zu', kern: kernKurs(isin, K.ZR.bis) }),
    kaufFrei(K, alle),
    kachel('h-pk', T.papier.kaeufe(alle.length), null, null, teil(() => kaufTeil(K, alle, g, rs, os, isin)), { klapp: 'auf', kern: kernKauf(alle), gelb: gelb(os.length ? [el('mark', null, offenWort(os)), ' ', offenWeg(os, isin)] : null, belegeFehlen(kaufBelege(alle))) }),
    splitTeil((D.splits[isin] || []).filter(s => s.von_selbst)),
    abg.length ? kachel('h-pv', T.papier.verkaeufe, null, null, teil(() => verkaufTabelle(abg, isin)), { klapp: 'zu', kern: kernVerkauf(abg), gelb: belegeFehlen(belegeOhne(abg.map(([a]) => a))) }) : null,
    ertr.length ? kachel('h-pe', T.papier.ertraege, null, null, teil(() => ertragTabelle(ertr, isin, su)), { klapp: 'zu', kern: kernErtrag(ertr, su), gelb: belegeFehlen(belegeOhne(alle.flatMap(r => r.ertIn))) }) : null);
  sobaldOffen(kurs, box => kasten(box, kb => kursBild(kb, isin, K.ZR, alle, abg, ertr)));
  // Über eine Adresse geöffnet (nicht mit dem Knopf der Zeile, nicht neu gezeichnet): Zeile unter den oberen Rand, Fokus darauf.
  // Danach, weil eine neue Seite zuerst nach oben rollt und den Inhalt fokussiert.
  if (S.k && (war !== S.k || springen) && geklickt !== S.k) setTimeout(zumKauf);
  geklickt = ''; springen = false;
}
let geklickt = '';   // eben angeklickte Zeile: Die Seite bleibt dann, wo sie ist
function zumKauf() {
  const a = $('kaufAuszug'), z = document.querySelector(`#seite button[data-k="${CSS.escape(S.k)}"]`);
  if (a) zeigeStelle(z ? z.closest('tr') : a).scrollIntoView({ block: 'start' });
  if (z || a) (z || a).focus({ preventScroll: true });
}
// Ein Verweis auf den Kauf, der schon offen ist: trotzdem dorthin, auch in die zugeklappte Kachel. Bleibt die Adresse dabei gleich, zeichnet niemand
// neu; lässt er nur Suche oder Zeitraum fallen, springt das nächste Zeichnen
let springen = false;
addEventListener('click', e => {
  const a = e.target.closest?.('#seite a[href^="#/papier/"]');
  if (!a || !S.k || e.ctrlKey || e.metaKey || e.shiftKey || a.hash.split('?')[0] !== adresse('papier', R.arg).split('?')[0] || new URLSearchParams(a.hash.split('?')[1]).get('k') !== S.k) return;
  if (a.hash === location.hash) setTimeout(zumKauf); else springen = true;
});

// ---------- Kernzeilen am Handy: was eine zugeklappte Kachel sagt, darunter das Gelbe aus ihr mit seinem Weg ----------
const ausgezahlt = v => [el('b', null, B(v)), ' ', erkl(T.papier.kernAusgezahlt, T.erkl.sp.netto)];
const kernKauf = alle => alle.length ? (alle.length > 1 ? T.papier.zuletztAm : T.kauf.am)(datum(kauftag(alle.at(-1).t))) : null;
// der Tag, von dem der Kurs ist, nicht der, bis zu dem gerechnet wird
function kernKurs(isin, bis) {
  const k = E.kursAm(isin, bis), ks = D.kursstand[isin], tag = D.tage[E.tagBoden(bis)];
  return k == null ? T.papier.nochKeinKurs : [el('b', { class: 'kurs' }, kursText(isin, k)), ' ', T.kauf.am(datum(ks && ks.datum < tag ? ks.datum : tag))];
}
const gelb = (...teile) => { const l = teile.filter(Boolean); return l.length ? l.flatMap((x, i) => i ? [el('br'), ...x] : x) : null; };
// Käufe, deren eigener Beleg fehlt, und Überträge ohne Beleg, wie in den Zeilen (worte); die Verkäufe zählt ihre eigene Kachel
const kaufBelege = alle => alle.filter(r => belegOffen(r.t)).length + belegeOhne(alle.flatMap(r => r.t.abgaenge.filter(a => a.uebertrag)));
// Fehlt ein Erlös, steht keine Summe da, denn sie wäre falsch. Ein Verkauf aus mehreren Käufen zählt einmal
function kernVerkauf(abg) {
  const zahl = l => new Set(l.map(([a]) => a.buchung_id)).size, ohne = zahl(abg.filter(([a]) => a.netto == null));
  return ohne ? T.papier.ohneErloes(ohne, zahl(abg)) : ausgezahlt(abg.reduce((s, [a]) => s + a.netto, 0));
}
// Dieselbe Summe wie unter der Tabelle und auf „Dividenden & Zinsen“: Steuern ohne Auszahlung und Papiere statt Geld sind nicht ausgezahlt
const kernErtrag = (ertr, su) => su('z') ? ausgezahlt(su('n')) : ertr.some(e => e.typ === 'sachdividende') ? T.ertr.sachSatz : T.papier.nurAbzuege;
// Käufe ohne Kaufpreis oder Erlös: das gelbe Wort und der Weg, oben auf der Seite und an der zugeklappten Kachel gleich
const offenWort = os => os.length === 1 ? T.kauf.offenTitel(os[0].t) : T.papier.offenTitel(os.length, os.some(r => r.t.erloes_offen));
const offenWeg = (os, isin) => el('a', { href: os.length === 1 ? adresse('papier', isin, { k: String(os[0].t.id) }) : offenLink(os.map(r => r.t.id)) }, os.length === 1 && !os[0].t.erloes_offen ? T.papier.eintragen : T.papier.ansehen);

function kopfTeil(p, isin, bestand) {
  const kopier = el('button', { type: 'button', class: 'pa-knopf', onclick: async e => { const b = e.target; try { await navigator.clipboard.writeText(isin); b.textContent = T.papier.kopiert; } catch (_) { b.textContent = T.papier.nichtMoeglich; } } }, T.papier.kopieren);
  const da = x => x && x !== '–', merkmale = [p.art, p.land, p.branche, p.waehrung].filter(da), luecken = ['art', 'land', 'branche'].filter(k => !da(p[k])).map(k => T.papier.angaben[k]);
  if (p.name === isin) luecken.unshift(T.papier.angaben.name);
  return kopf(p.name, [bestand ? T.papier.imBestand(menge(isin, bestand)) : T.papier.keinBestand, ' ISIN ', el('span', { class: 'num nw' }, isin), ' ', kopier], [zeitraumWahl(), schmal() ? null : meldenHier(p, isin)], [
    el('div', { class: 'unter' }, reihe([p.wkn ? ['WKN ', el('span', { class: 'num' }, p.wkn)] : null, ...merkmale, ungeprueftEl(p)]), luecken.length ? [merkmale.length || p.wkn ? '. ' : '', T.papier.angabenFehlen(luecken), ' ', el('a', { href: seitenLink('einstellungen', 'h-pap') }, T.papier.ergaenzen)] : null),
    depotWahl()]);
}
// „Benachrichtigen, wenn …“: am Rechner rechts im Kopf, am Handy unter den Zahlen
const meldenHier = (p, isin) => D.tranchen.some(t => t.isin === isin && t.rest > 0)
    ? meldenKnopf({ arten: ['kurs_marke', 'kurs_tag', 'kurs_hoch_abstand', 'gewinn', 'depot_anteil', 'ertrag_eingang', 'ertrag_ausgeblieben'], ziel: 'papier', ziel_id: isin, fuer: p.name }) : null;
const standTitel = ZR => ZR.bis < D.stand ? T.papier.stand(datum(ZR.bis)) : T.papier.heute;
// Stand heute als Rechnung, daneben Rendite und Vergleich
function standTeil(K, isin, g, rs, os, bestand) {
  const ZR = K.ZR, gezaehlt = g ? rs.reduce((x, r) => x + r.endStk, 0) : bestand, ende = ZR.bis < D.stand, gesamt = (g ? g.wert : 0) + offenerWert(os), nach = S.steuer === '1', kurs = E.kursAm(isin, ZR.bis);
  const unbekannt = rs.some(kursFehlt);                             // ohne Kurs ist der Wert der Kaufpreis und der Gewinn unbekannt
  const offenZurueck = os.reduce((x, r) => x + r.verkauf + r.ertraege, 0);
  const s = strich({ umfang: 'papier', tranchen: [...rs, ...os].map(r => r.t), papiere: D.papiere, kursstand: D.kursstand, teilmenge: teilmenge(ZR, !!filterLesen().depot) });
  const wert = { name: ende ? T.papier.wertEnde(datum(ZR.bis)) : T.papier.wertHeute, wert: g ? g.wert : gesamt || null,
    sub: [bestand ? [menge(isin, gezaehlt), kurs == null ? '. ' + T.kaeufe.zumKaufpreis : [T.papier.zu, el('span', { class: 'kurs' }, kursText(isin, kurs))]] : T.papier.keinBestand, g && gesamt !== g.wert ? [T.papier.mitPreis(menge(isin, bestand)), B(gesamt)] : ''] };
  const zurueck = (r, w) => ({ name: T.papier.zurueck, art: 'neutral', wert: w, sub: [S.div !== '1' ? T.papier.zurueckOhne : nach ? T.papier.zurueckNach : T.papier.zurueckVor, g && offenZurueck ? [T.papier.zurueckMitPreis, B(w + offenZurueck)] : ''] });
  const zeilen = g ? [wert, zurueck(g, g.verkauf + g.ertraege), { name: T.papier.kaufpreise, art: 'neutral', wert: -g.einsatz, sub: ZR.von ? T.papier.wertBeginn(datum(ZR.von)) : T.papier.mitGebuehren(rs.length) }]
    : [wert, zurueck(os, os.some(r => r.t.erloes_offen) ? null : offenZurueck), { name: T.papier.kaufpreise, wert: null }, { name: T.papier.gewinn, wert: null, klasse: 'su' }];
  const satz = g ? strichZusatz(s) : null;
  return el('div', { class: 'pa-stand', id: 'standHeute' },
    rechnung({ name: standTitel(ZR), balken: false, ...(g ? mitGewinn(zeilen, unbekannt ? null : g.gewinn, s, satz) : { zeilen }) }),
    el('section', { class: 'pa-notiz', 'aria-label': T.papier.notizen }, g && !unbekannt ? notizen(g) : null,
      el('p', null, nach ? null : [T.papier.gerechnetVor, ' '], el('button', { type: 'button', class: 'pa-knopf', id: 'rechenweise', onclick: () => gehe({ steuer: nach ? '0' : '1' }) }, nach ? T.papier.vorZeigen : T.papier.nachZeigen))));
}
function notizen(g) {
  const pa = E.pa(g), gi = gegenIndex(g), idx = indexName(), gross = (v, text) => el('span', { class: 'pa-gross ' + cls(v) }, text);
  return [g.rendite == null ? null : el('p', null, gross(g.rendite, pct(g.rendite)), ' ', erkl(T.papier.insgesamt, T.erkl.sp.rendite)),
    el('p', null, g.tage < 365 ? [T.kaeufe.sortNamen.pa, ': ', paEl(g, pa)] : pa == null ? (g.einsatz > 0 ? T.papier.paNicht : T.papier.paOhnePreis) : [gross(pa, pct(pa)), ' ', erkl(T.papier.imJahr, T.erkl.sp.pa)]),
    !gi || !idx ? null : el('p', null, indexSatz(gi.diff, idx, [T.kauf.indexErkl(eur(gi.index, 0, true)), gi.punkte == null ? null : ' ' + (gi.punkte ? T.papier.punkte(gi.punkte, punkteText(Math.abs(gi.punkte)).replace(/^\+/, '')) : T.papier.gleich)]))];
}

// ---------- Käufe ----------
const zelle = (nb, ...x) => el('td', { class: 'n' + (nb ? ' nb' : ''), 'data-wort': nb ? null : T.papier.ausgezahlt }, x);   // das Wort steht am Handy vor der Zahl
const auszug = K => teil(() => kaufInhalt(K, S.k));
// Kauf aus der Adresse, der nicht in der Tabelle steht (anderer Zeitraum oder anderes Depot): eigene Kachel über ihr, damit die Adresse nie ins Leere führt
function kaufFrei(K, alle) {
  const t = S.k && D.tranchen.find(x => String(x.id) === S.k);
  if (!t || alle.some(r => String(r.t.id) === S.k)) return null;
  const k = kachel('h-frei', T.kaeufe.kaufVom(datum(kauftag(t))), null, null, [auszug(K), knopf(T.kauf.schliessen, { onclick: () => gehe({ k: '' }) })], { klasse: 'pa-frei' });
  k.id = 'kaufAuszug'; k.dataset.kauf = S.k; k.tabIndex = -1;
  return k;
}
function kaufTeil(K, alle, g, rs, os, isin) {
  if (!alle.length) return leereAnsicht('klein', { satz: T.papier.keineKaeufe });
  const mitDepot = depotsMitTranchen().length > 1, zeilen = [], o = ordnung(), einzelne = alle.map(r => os.includes(r) ? { ...einzeln(r), g: null, offen: [r] } : einzeln(r)), vgl = vergleich(o);
  for (const z of einzelne.sort((a, b) => vgl(a, b) || (a.datum < b.datum ? -1 : 1))) {
    const r = z.r, x = r.t, id = z.id, auf = S.k === id, offen = !z.g;
    const klappen = () => { geklickt = id; gehe({ k: auf ? '' : id }); };
    zeilen.push(el('tr', { class: (offen ? 'klick offen-z' : 'klick') + (auf ? ' akt' : ''), onclick: e => { if (!e.target.closest('a,button')) klappen(); } },
      el('th', { scope: 'row' }, el('button', { type: 'button', class: 'pa-knopf pa-kauf', 'data-k': id, 'aria-expanded': String(auf), 'aria-controls': auf ? 'kaufAuszug' : null, onclick: klappen }, T.kaeufe.kaufVom(datum(kauftag(x)))),
        sub(reihe([stueckZu(x), nachSplit(x), offen ? el('mark', null, T.kauf.offenTitel(x)) : r.status === 'bestand' ? T.papier.imBestandKurz : null, ...worte(r), mitDepot ? depotName(x.depot) : null]))),
      zahlZellen(z, null, { mitIndex: true })));
    if (auf) zeilen.push(el('tr', { class: 'auszug', id: 'kaufAuszug', 'data-kauf': id }, el('td', { colspan: '7' }, el('div', { role: 'region', 'aria-label': T.kaeufe.kaufVom(datum(kauftag(x))) }, auszug(K)))));
  }
  const fuss = g && alle.length > 1 ? el('tfoot', null, el('tr', null, el('th', { scope: 'row' }, T.papier.summe, os.length ? sub(vermerk(os)) : null, doppelt(einzelne, g)), zahlZellen({ g, rs, offen: os }, null, { mitIndex: true }))) : null;
  return [schmal() && alle.length > 1 ? el('div', { class: 'werkzeug' }, sortierFeld(o, ['kauf', 'stueck', 'einsatz', 'erhalten', 'wert', 'gewinn', 'rendite', 'pa', 'idx'])) : null,
    el('div', { class: 'tab-scroll' }, el('table', { class: 't schmal pa-kaeufe' }, el('caption', { class: 'vh' }, T.papier.kaeufe(alle.length)),
      el('thead', null, el('tr', null, sortKoepfe(o, ['kauf', T.kaeufe.kopf.kauf], K.ZR.bis))),
      el('tbody', { onkeydown: e => pfeile(e, '.pa-kauf') }, zeilen), fuss))];
}
// Reihenfolge der Käufe, eigene Angabe in der Adresse (ks): ohne Wahl der älteste zuerst
function ordnung() {
  const [sort, dir] = (S.ks || 'kauf-auf').split('-');
  return { sort: sort in T.kaeufe.sortNamen ? sort : 'kauf', dir, setze: (k, d) => gehe({ ks: k === 'kauf' && d === 'auf' ? '' : k + '-' + d }, true) };
}
// In der Summe: wie viele Käufe im Gewinn fehlen; springt zum Hinweis oben
const vermerk = os => el('button', { type: 'button', class: 'ohne-preis', onclick: () => { const h = $(OHNE_ID); if (h) { h.scrollIntoView({ block: 'center' }); h.focus({ preventScroll: true }); } } }, T.kaeufe.imGewinnFehlt(os.length, os.some(r => r.t.erloes_offen)));

// ---------- Splits, die Lotwise von selbst gebucht hat ----------
const splitTeil = l => l.length ? kachel('h-ps', T.papier.splits, null, null, el('ul', { class: 'erledigt-l fr-erledigt-l' }, l.map(s => el('li', null,
  el('span', null, el('b', null, T.papier.splitAm(datum(s.datum), T.splits.inWorten(s.z, s.n))), sub(splitSelbst(s.von_selbst))), selbstZurueck(s.von_selbst.frage_id)))),
  { klasse: 'pa-splits', klapp: 'zu', kern: T.papier.kernSplit(datum(l.reduce((d, s) => s.datum > d ? s.datum : d, ''))) }) : null;

// ---------- Verkäufe und Ausschüttungen ----------
const belegZelle = (x, isin, tag) => el('td', { class: 'nb' }, belegOder(x, { spalte: true, papier: D.papiere[isin].name, tag }) || T.kauf.belegDa);
// am Handy gibt es die Spalte nicht: dort steht der Beleg unter dem Tag
const belegHandy = (x, isin, tag) => sub(belegOder(x, { papier: D.papiere[isin].name, tag }) || T.kauf.belegDa);
const tabelle = (titel, spalten, zeilen, fuss) => el('div', { class: 'tab-scroll' }, el('table', { class: 't schmal' }, el('caption', { class: 'vh' }, titel),
  el('thead', null, el('tr', null, spalten.map(([t, k, e]) => el('th', { scope: 'col', class: k }, e ? erkl(t, e) : t)))), el('tbody', null, zeilen), fuss ? el('tfoot', null, fuss) : null));
function verkaufTabelle(abg, isin) {
  const s = k => abg.reduce((x, [a]) => x + (a[k] || 0), 0), handy = schmal(), fehltErloes = abg.some(([a]) => a.netto == null);
  const betrag = v => v == null ? fehlt() : B(v);
  return tabelle(T.papier.verkaeufe, [[T.papier.tag], [inProzent(isin) ? T.papier.nennwert : T.papier.stueck, 'n nb'], [T.papier.vorSteuern, 'n nb', T.erkl.sp.brutto], [T.papier.steuern, 'n nb', T.erkl.sp.steuer], [T.papier.ausgezahlt, 'n', T.erkl.sp.netto], [T.papier.beleg, 'nb']],
    abg.map(([a, r]) => el('tr', null, el('th', { scope: 'row' }, datum(a.datum), sub(T.papier.ausKauf, el('a', { href: adresse('papier', isin, { k: String(r.t.id) }) }, T.papier.ausKaufVom(datum(kauftag(r.t)))), handy ? [', ', el('span', { class: 'nw' }, menge(isin, a.stueck)), ', ', el('span', { class: 'nw' }, T.papier.steuernSatz(eur(-a.steuern)))] : null), handy ? belegHandy(a, isin, a.datum) : null),
      zelle(true, stk(a.stueck)), zelle(true, betrag(a.brutto), a.gebuehren > 0 ? sub(T.papier.gebuehren(eur(a.gebuehren))) : null), zelle(true, B(-a.steuern)), zelle(false, betrag(a.netto)), belegZelle(a, isin, a.datum))),
    abg.length > 1 && !fehltErloes ? el('tr', null, el('th', { scope: 'row' }, T.papier.summe), zelle(true, stk(s('stueck'))), zelle(true, B(s('brutto')), s('gebuehren') > 0 ? sub(T.papier.gebuehren(eur(s('gebuehren')))) : null), zelle(true, B(-s('steuern'))), zelle(false, B(s('netto'))), el('td', { class: 'nb' })) : null);
}
// Eine Zahlung verteilt sich auf mehrere Käufe: je Tag und Art eine Zeile, die neueste zuerst
function ertraegeJeTag(alle) {
  const m = new Map();
  for (const r of alle) for (const e of r.ertIn) {
    const k = e.datum + e.typ, a = m.get(k) || { d: e.datum, typ: e.typ, b: 0, n: 0, ohne_beleg: false, beleg: e.beleg, selbst_gebucht: e.selbst_gebucht };
    a.b += e.brutto; a.n += e.netto; if (e.ohne_beleg && !(a.ohne_beleg && !keinBelegKommt(a))) Object.assign(a, { ohne_beleg: true, korrigiert: e.korrigiert }); m.set(k, a);
  }
  return [...m.values()].sort((a, b) => a.d < b.d ? 1 : -1);
}
// su: Summen aus ertragJahre(); was keine Auszahlung ist, steht neben ihrer Anzahl und nicht in der Summe
function ertragTabelle(l, isin, su) {
  const alleDa = alleErtraege === isin || l.length <= NEUESTE, handy = schmal(), da = k => Math.abs(su(k)) >= 0.005;
  return [tabelle(T.papier.ertraege, [[T.papier.tag], [T.papier.art, 'nb'], [T.papier.vorSteuern, 'n nb', T.erkl.sp.brutto], [T.papier.steuern, 'n nb', T.erkl.sp.steuer], [T.papier.ausgezahlt, 'n', T.erkl.sp.netto], [T.papier.beleg, 'nb']],
    (alleDa ? l : l.slice(0, NEUESTE)).map(e => el('tr', null, el('th', { scope: 'row' }, datum(e.d), handy ? sub(T.art[e.typ] || e.typ, ', ', el('span', { class: 'nw' }, T.papier.steuernSatz(eur(e.n - e.b)))) : null, handy ? belegHandy(e, isin, e.d) : null), el('td', { class: 'nb' }, T.art[e.typ] || e.typ),
      zelle(true, B(e.b)), zelle(true, B(e.n - e.b)), e.typ === 'sachdividende' ? el('td', { class: 'n' }, sub(T.ertr.keinGeld), handy ? sub(T.ertr.vorSteuernBetrag(eur(e.b))) : null) : istZahlung(e) ? zelle(false, B(e.n)) : el('td', { class: 'n' }, T.ertr.nurAbzug(e.typ), B(e.n)), belegZelle(e, isin, e.d))),
    l.length > 1 ? el('tr', null, el('th', { scope: 'row' }, T.papier.summe, sub(T.ertr.anzahl(su('z')), da('extra') ? [', ', T.ertr.dazuExtra(B(su('extra')))] : null, da('sach') ? [', ', T.papier.dazuSach(B(su('sach')))] : null)), el('td', { class: 'nb' }), zelle(true, B(su('b'))), zelle(true, B(su('n') - su('b'))), zelle(false, B(su('n'))), el('td', { class: 'nb' })) : null),
  l.length > NEUESTE ? mehrKnopf(alleDa, T.zeigen.aeltere(l.length - NEUESTE), () => { alleErtraege = isin; gehe({}, true); }, () => { alleErtraege = ''; gehe({}, true); }, { id: 'alleErtraege' }) : null];
}

function kursBild(kurs, isin, ZR, rs, abg, ertr) {
  const kr = D.kurse[isin] || [], erst = kr.findIndex(v => v != null), keiner = () => ersetze(kurs, leereAnsicht('klein', { satz: T.papier.keinKurs }));
  if (erst < 0) { keiner(); return; }
  const i0 = Math.max(E.tagDecke(ZR.von || D.tage[0]), erst), i1 = E.tagBoden(ZR.bis), x = D.tage.slice(i0, i1 + 1);
  if (x.length < 2) { keiner(); return; }
  const marken = [], prozent = inProzent(isin), klein = Math.max(...x.map((_, j) => kr[i0 + j] ?? 0)) < 10;   // kleine Kurse mit Cent, sonst stünde an jeder Linie dieselbe Zahl
  for (const r of rs) { if (r.imZeitraum && !r.t.uebertrag) marken.push({ i: E.tagDecke(r.t.datum) - i0, form: 'auf' }); for (const a of r.abgIn) if (!a.uebertrag) marken.push({ i: E.tagDecke(a.datum) - i0, form: 'ab' }); }
  for (const e of ertr) marken.push({ i: E.tagDecke(e.d) - i0, form: 'punkt' });
  linien(kurs, { x, titel: T.papier.kursAria, wert: v => kursText(isin, v), hoehe: schmal() ? 200 : 260, rechts: 12, fmt: v => prozent ? nf1.format(v * 100) + ' %' : (klein ? nf2 : nf0).format(v) + ' €', achse: 'kurs', marken: marken.filter(m => m.i >= 0 && m.i < x.length),
    reihen: [{ werte: x.map((_, j) => kr[i0 + j]), farbe: 's2' }],
    tip: j => {
      const d = x[j];
      return [ttK(datum(d)), ttZ(T.papier.kurs, kr[i0 + j] == null ? '–' : kursText(isin, kr[i0 + j]), 'b-s2', 'kurs'),
        rs.filter(r => r.t.datum === d && !r.t.uebertrag).map(r => ttZ(T.papier.kauf, menge(isin, r.t.stueck))), abg.filter(([a]) => a.datum === d).map(([a]) => ttZ(T.papier.verkauf, menge(isin, a.stueck))),
        ertr.filter(e => e.d === d).map(e => ttZ(T.art[e.typ] || e.typ, eur(e.b)))];
    } });
}
