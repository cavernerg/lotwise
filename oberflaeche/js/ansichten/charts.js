// Charts: der Rahmen der Seite (Kopf, Index, Reiter, Platzhalter am Handy) und der Reiter „Depot“; „Vergleich“ steht in charts_vergleich.js.
// Beide Reiter rechnen immer nach Steuern und mit Erträgen, und ihre Kacheln klappen nie zu.
import { $, el, ersetze } from '../dom.js';
import { D, E, liste, papier } from '../daten.js';
import { datum, eur, kompakt, nf1, pct } from '../format.js';
import { gegenIndexReihe, jahreMitIndex, jahresRechnung, kursFehlt, offenePapiere, ohnePapier } from '../rechnen.js';
import { S, filterLesen, seitenLink } from '../zustand.js';
import { T } from '../texte.js';
import { B, BF, PF, aufklapper, kachel, kachelReihe, kasten, laedtText, leer, leereAnsicht, linkKnopf, nachtragen, reiter } from '../ui/bausteine.js';
import { schmal } from '../ui/breite.js';
import { balken, linien } from '../ui/diagramme.js';
import { erkl } from '../ui/erklaerung.js';
import { ladeFehler } from '../ui/felder.js';
import { geprueft, strichEl } from '../ui/rechnung.js';
import { depotSatz, depotWahl, indexSatz, indexWahl, indexWeg, kopf, leereAuswahl, offenLink, rechenHinweis, zeitraumWahl, zrSatz } from '../ui/rahmen.js';
import { ttK, ttZ } from '../ui/tooltip.js';
import { vergleichReiter } from './charts_vergleich.js';
import { ersterSchritt } from './uebersicht.js';

// Ein Index für die ganze Seite, gewählt wie auf der Übersicht
function indexZeile(idx) {
  return el('p', { class: 'ch-index' }, idx ? [T.charts.vergleichMit, erkl(idx, T.erkl.index), indexWahl(Object.keys(D.index), idx)]
    : [T.ueb.keinIndex, '. ', el('a', { href: seitenLink('einstellungen', 'h-index') }, T.ueb.indexEinrichten)]);
}
export function charts(box, K, arg) {
  const C = T.charts;
  if (schmal()) {
    ersetze(box, kopf(T.seiten.charts), leereAnsicht('anfang', { titel: C.schmal.titel, satz: C.schmal.satz, knoepfe: [linkKnopf(C.schmal.knopf, seitenLink('uebersicht'), 'haupt')] }));
    return;
  }
  if (!D.tranchen.length) { ersterSchritt(box, T.seiten.charts); return; }
  const vergleich = arg === 'vergleich', alle = K.alleD.length + K.offenR.length, n = vergleich ? K.gef.length + K.offenGef.length : alle;
  const inhalt = el('div', { id: 'chartsInhalt' });
  ersetze(box,
    kopf(T.seiten.charts, T.ueb.unter(depotSatz(), n === alle ? T.ueb.kaeufe(n) : T.ueb.vonAllen(n, alle), zrSatz(K.ZR)), zeitraumWahl(), [rechenHinweis(), depotWahl(), indexZeile(K.OPT.index)]),
    reiter(C.reiter.name, [{ k: 'depot', text: C.reiter.depot, href: seitenLink('charts') }, { k: 'vergleich', text: C.reiter.vergleich, href: seitenLink('charts', 'vergleich') }], vergleich ? 'vergleich' : 'depot'),
    inhalt,
    n && (S.steuer === '0' || S.div === '0') ? el('p', { class: 'zusatzzeile', id: 'immerEcht' }, erkl(C.immerEcht, T.ueb.immerEchtErkl)) : null);
  kasten(inhalt, b => (vergleich ? vergleichReiter : depotReiter)(b, K));   // steht schon im Dokument: Bilder darin haben ihre Breite
}

// Reiter „Depot“: Es gelten nur Depotwahl, Zeitraum und Index, kein Filter und keine Suche; gerechnet wird mit K.alleD und K.offenR.
function depotReiter(box, K) {
  const C = T.charts.depot, rs = [...K.alleD, ...K.offenR];
  if (!rs.length) { ersetze(box, leereAuswahl(K, false, { treffer: T.leer.keinKauf, zeitraum: T.ueb.keinBestand })); return; }
  // ein Depot aus einem alten Lesezeichen, das es nicht mehr gibt, zählt nirgends mit; der Server lehnte es ab
  const gew = filterLesen().depot, depots = gew ? gew.filter(d => D.tranchen.some(t => t.depot === d)) : null, ohne = ohnePapier(D, K.ZR, depots).reduce((s, x) => s + x.betrag, 0);
  const bild = id => el('div', { id });
  ersetze(box,
    kachel('h-ch-index', C.index.titel, [C.index.erkl, Math.abs(ohne) < 0.005 ? null : [' ', C.index.ohnePapier(B(ohne))]], null, bild('cGegenIndex')),
    kachel('h-ch-jahre', C.jahre.titel, C.jahre.erkl, null, bild('cJahre')),
    kachelReihe('',
      kachel('h-ch-rueckgang', C.rueckgang.titel, C.rueckgang.erkl, null, bild('cRueckgang')),
      kachel('h-ch-anteil', C.anteil.titel, C.anteil.erkl, el('a', { href: seitenLink('kaeufe') }, T.ueb.allePapiere(new Set(rs.map(r => r.t.isin)).size)), bild('cAnteil'))));
  // erst im Dokument haben die Bilder ihre Breite
  for (const [id, zeichne] of [['cGegenIndex', gegenIndex], ['cJahre', jahre], ['cRueckgang', rueckgang], ['cAnteil', anteil]]) kasten($(id), b => zeichne(b, K, depots));
}

// Tage als Zeilen „Zahlen zeigen“: die Zahlen zum Bild als Text. kopf: Spaltenüberschriften, zeilen: [[erste Zelle, …Zahlen]]
const tafel = (name, kopf, zeilen) => el('table', { class: 't' }, el('caption', { class: 'vh' }, name),
  el('thead', null, el('tr', null, kopf.map((t, i) => el('th', { scope: 'col', class: i ? 'n' : null }, t)))),
  el('tbody', null, zeilen.map(([erste, ...rest]) => el('tr', null, el('th', { scope: 'row' }, erste), rest.map(z => el('td', { class: 'n' }, z))))));
const zahlen = (schluessel, name, kopf, zeilen) => aufklapper(schluessel, T.ertr.zahlenZeigen, el('div', { class: 'tab-scroll' }, tafel(name, kopf, zeilen)), { class: 'dv-zahlen' });
// Von den Stellen da der Achse die letzte in jedem Kalenderjahr, neuestes zuerst
const jahresEnden = (tage, da) => da.filter((i, j) => j === da.length - 1 || tage[i].slice(0, 4) !== tage[da[j + 1]].slice(0, 4)).reverse();

function gegenIndex(box, K) {
  const C = T.charts.depot.index, idx = K.OPT.index, ts = K.alleD.map(r => r.t);
  if (!ts.length) {
    ersetze(box, leereAnsicht('klein', { satz: [T.ueb.erstKaufpreis, ' ', el('a', { href: offenLink(K.offenR.map(r => r.t.id)) }, T.offen.ansehen)] }));
    return;
  }
  const v = K.merk.gegen || (K.merk.gegen = gegenIndexReihe(E, D, ts, K.ZR, idx)), { tage: x, gewinn, index } = v;
  // Vor dem ersten Kauf und nach der letzten Zahlung haben die Reihen keinen Wert: Der Satz gilt für den letzten Tag mit Wert, wie die Übersicht
  const da = x.map((_, i) => i).filter(i => gewinn[i] != null), n = da.at(-1);
  const bild = el('div', { class: 'diagramm', id: 'chGegen', tabindex: '0', role: 'img', 'aria-label': C.titel });
  const namen = [...new Set(K.alleD.filter(kursFehlt).map(r => papier(r.t.isin).name))];
  const satz = index ? indexSatz(gewinn[n] - index[n], idx, T.erkl.index)
    : idx ? [T.ueb.indexNichts, idx, '.'] : [T.ueb.keinIndex, '. ', el('a', { href: seitenLink('einstellungen', 'h-index') }, T.ueb.indexEinrichten)];
  ersetze(box, bild,
    el('p', { id: 'chIndexSatz' }, satz),
    index && v.fehlt ? el('p', { class: 'muted', id: 'chIndexFehlt' }, T.ueb.indexFehlt(v.fehlt), indexWeg(K, 'depot', ts, bild)) : null,
    namen.length ? el('p', { class: 'muted', id: 'chOhneKurs' }, C.ohneKurs(namen.length > 3 ? T.ueb.nPapiere(namen.length) : namen.join(', '))) : null,
    zahlen('ch-index', C.titel, [C.tag, C.dein, ...(index ? [idx, C.unterschied] : [])],
      jahresEnden(x, da).map(i => [datum(x[i]), BF(gewinn[i]), ...(index ? [BF(index[i]), BF(gewinn[i] - index[i])] : [])])));
  linien(bild, { x, hoehe: 300, fmt: kompakt, unterNull: true, titel: C.titel, wert: w => eur(w, 0),
    reihen: [{ werte: gewinn, farbe: 's2', breite: 2.2, ende: C.dein }, ...(index ? [{ werte: index, farbe: 'neutral', breite: 2, ende: idx }] : [])],
    flaeche: index ? { oben: 0, unten: 1 } : null,
    tip: i => [ttK(datum(x[i])), ttZ(C.dein, eur(gewinn[i], 0, true), 'b-s2'),
      index && index[i] != null ? [ttZ(idx, eur(index[i], 0, true), 'b-neutral'), ttZ(C.unterschied, eur(gewinn[i] - index[i], 0, true))] : null] });
}

// Wie auf der Übersicht: „ab“, „bis“ oder „seit 1.1.“ hinter einem angebrochenen Jahr
const angebrochen = x => x.voll ? '' : x.laufend && x.seit11 ? T.ueb.jahrSeit11 : x.von.slice(5) !== '01-01' ? T.ueb.jahrAb(datum(x.von)) : x.bis.slice(5) !== '12-31' ? T.ueb.jahrBis(datum(x.bis)) : '';
// [2016, 2017, 2018, 2020] → „2016 bis 2018, 2020“
const jahresSpannen = l => l.reduce((a, y) => { const z = a.at(-1); if (z && z[1] === y - 1) z[1] = y; else a.push([y, y]); return a; }, []).map(([a, b]) => a === b ? String(a) : T.charts.depot.jahre.spanne(a, b)).join(', ');
// Was fehlt, steht einmal über der Tabelle, mit dem Weg; die Spalte „Ohne Kaufpreis“ nennt nur noch die Werte
function fehlt(K) {
  const l = offenePapiere(K.offenR), preis = l.some(p => p.kaufpreis), erloes = l.some(p => p.erloes), eins = K.offenR.length === 1;
  return nachtragen(preis && erloes ? T.ueb.beidesFehlt : erloes ? T.ueb.erloesFehlt : T.ueb.kaufpreisFehlt, null, [T.charts.depot.jahre.fehlt, ' '],
    [el('a', { href: offenLink(K.offenR.map(r => r.t.id)) }, !eins ? T.offen.ansehen : preis ? T.offen.eintragen : T.offen.erloesEintragen)], { id: 'chOhnePreis' });
}
function jahre(box, K, depots) {
  const C = T.charts.depot.jahre, idx = K.OPT.index, ts = K.alleD.map(r => r.t);
  const j = K.merk.jahreIdx || (K.merk.jahreIdx = jahreMitIndex(E, ts, K.ZR, D.stand, idx));
  const rechnung = K.merk.rechnung || (K.merk.rechnung = jahresRechnung(E, D, ts, K.offenR.map(r => r.t), K.ZR, depots));
  const jahr = x => { const l = j.jahre.find(y => y.jahr === x.jahr); return l ? angebrochen(l) : ''; };
  const ohneIndex = j.jahre.filter(x => x.fehlt), mitBalken = j.jahre.filter(x => x.rendite != null).length >= 2;            // bei einem Jahr sagt die Tabelle alles
  const balkenBox = el('div', { class: 'balken', id: 'chBalken', role: 'group', 'aria-label': C.balken });
  const schnitt = j.mittel === -1 ? T.ueb.paTotal(j.total)
    : j.mittel != null ? C.durchschnitt(j.voll, pct(j.mittel), idx && j.mittelIndex != null ? pct(j.mittelIndex) : null) + (j.total ? T.ueb.paOhneTotal(j.total) : '') : null;
  const spalten = ['anfang', 'netto', 'kurse', 'ertraege', 'kosten', 'weiteres', 'ende', 'ohnePreis'].filter(k => !['weiteres', 'ohnePreis'].includes(k) || rechnung.some(z => Math.abs(z[k]) >= 0.005));
  const zelle = (z, k) => {
    if (k === 'anfang' || k === 'ende') {
      const w = B(z[k]), s = k === 'ende' && geprueft([z.anfang, z.netto, z.kurse, z.ertraege, z.kosten, z.weiteres].map(wert => ({ wert })), z.ende, { art: 'einfach', grund: null });
      return s && s.art === 'offen' ? strichEl(s, w) : w;                          // gestrichelt nur, wenn die Zeile nicht aufgeht
    }
    // Neu investiertes Geld wechselt nur den Platz: weder Gewinn noch Verlust, darum ohne Farbe
    return Math.abs(z[k]) < 0.005 ? leer() : k === 'ohnePreis' ? B(z[k]) : k === 'netto' ? B(z[k], 2, true) : BF(z[k]);
  };
  const tabelle = el('table', { class: 't', id: 'chRechnung' }, el('caption', { class: 'vh' }, C.tabelle),
    el('thead', null, el('tr', null, ['jahr', ...spalten].map((k, i) => el('th', { scope: 'col', class: i ? 'n' : null }, C.kopfErkl[k] ? erkl(C.kopf[k], C.kopfErkl[k]) : C.kopf[k])))),
    el('tbody', null, [...rechnung].reverse().map(z => el('tr', null, el('th', { scope: 'row' }, String(z.jahr), jahr(z) ? el('span', { class: 'sub' }, jahr(z)) : null),
      spalten.map(k => el('td', { class: 'n' }, zelle(z, k)))))));
  ersetze(box,
    mitBalken ? balkenBox : null,
    schnitt ? el('p', { id: 'chSchnitt' }, schnitt) : null,
    idx && mitBalken && ohneIndex.length ? el('p', { class: 'muted ch-fehlt' }, C.ohneIndex(jahresSpannen(ohneIndex.map(x => x.jahr)), ohneIndex.length === 1 ? ohneIndex[0].fehlt : null)) : null,
    spalten.includes('ohnePreis') ? fehlt(K) : null,
    rechnung.length ? el('div', { class: 'k-rand ch-rechnung' }, el('div', { class: 'tab-scroll' }, tabelle)) : leereAnsicht('klein', { satz: T.ueb.keinBestand }),
    ts.length && ts.some(t => t.datum < '2015-01-01') && !(K.ZR.von >= '2015-01-01') ? el('p', { class: 'muted' }, C.abKurse) : null);
  if (mitBalken) balken(balkenBox, [...j.jahre].reverse().map(x => ({
    name: el('span', null, String(x.jahr), angebrochen(x) ? el('span', { class: 'sub' }, angebrochen(x)) : null),
    wert: x.rendite || 0, inhalt: x.rendite == null ? leer() : PF(x.rendite),
    ...(idx && x.index != null ? { wert2: x.index, inhalt2: el('span', { class: 'num' }, pct(x.index)) } : {}) })),
  idx ? { paare: true, namen: [C.dein, idx] } : { divergent: true });
}

// Der Rückgang rechnet der Server (GET /api/rueckgang). Die Antwort bleibt an K, ein Wechsel von Hell und Dunkel zeigt sie sofort.
function rueckgang(box, K, depots) {
  const C = T.charts.depot.rueckgang, q = new URLSearchParams([...(depots || []).map(d => ['depot', d]), ...(K.ZR.von ? [['von', K.ZR.von]] : []), ['bis', K.ZR.bis]]);
  const hole = () => { ersetze(box, laedtText()); frage(); };
  const frage = () => {
    liste('/api/rueckgang?' + q).then(r => {
      K.merk.rueckgang = r;
      if (box.isConnected) kasten(box, b => rueckgangBild(b, K, r));             // sonst ist die Seite inzwischen neu gezeichnet
    }, e => {
      if (!box.isConnected) return;
      // Der Server rechnet noch an früheren Anfragen, etwa nach schnellem Blättern im Zeitraum: Solange die Kachel zu sehen ist, fragt sie weiter
      if (e.status === 429 && e.warten > 0 && e.warten <= 30) setTimeout(() => { if (box.isConnected) frage(); }, e.warten * 1000);
      else ersetze(box, ladeFehler(C.laden, e, hole));
    });
  };
  if (K.merk.rueckgang) rueckgangBild(box, K, K.merk.rueckgang); else hole();
}
function rueckgangBild(box, K, r) {
  const C = T.charts.depot.rueckgang;
  if (!r.tage.length) { ersetze(box, leereAnsicht('klein', { satz: C.leer })); return; }
  const x = r.tage, werte = r.werte.map(v => v == null ? null : -v), bild = el('div', { class: 'diagramm', tabindex: '0', role: 'img', 'aria-label': C.titel });
  const zeile = (name, a) => [name, el('span', { class: 'num' }, pct(-a.prozent / 100)), a.hoch, a.wieder];
  const zeilen = [];
  if (r.jetzt) zeilen.push(zeile((r.jetzt.prozent === 0 ? C.aufHoch : C.jetzt(datum(r.jetzt.tag))), { prozent: r.jetzt.prozent, hoch: datum(r.jetzt.hoch_tag), wieder: '–' }));
  const t = r.tiefster;
  if (t) {
    const monate = t.aufgeholt_am ? Math.round((Date.parse(t.aufgeholt_am) - Date.parse(t.tag)) / 864e5 / 30.4375) : 0;
    zeilen.push(zeile(C.tiefster(datum(t.tag)), { prozent: t.prozent, hoch: datum(t.hoch_tag),
      wieder: t.aufgeholt_am ? [datum(t.aufgeholt_am), monate ? el('span', { class: 'sub' }, C.nach(monate)) : null] : C.nochNicht }));
  }
  // je Kalenderjahr der tiefste Tag; der erste Tag ist der vor dem Zeitraum und zählt nicht mit, Tage ohne Bestand (null) auch nicht
  const je = new Map();
  x.forEach((d, i) => { if (r.werte[i] != null && (!K.ZR.von || d >= K.ZR.von)) { const y = d.slice(0, 4), a = je.get(y); if (!a || r.werte[i] > a[1]) je.set(y, [d, r.werte[i]]); } });
  ersetze(box,
    r.frage_offen ? el('p', { id: 'chFrage' }, el('mark', null, C.frage), ' ', el('a', { href: seitenLink('belege') }, C.frageWeg)) : null,
    t ? bild : el('p', { id: 'chKeiner' }, C.keiner),
    zeilen.length ? el('div', { class: 'k-rand' }, el('div', { class: 'tab-scroll' }, tafel(C.tabelle, [el('span', { class: 'vh' }, C.zeile), C.kopf.prozent, C.kopf.hoch, C.kopf.aufgeholt], zeilen))) : null,
    je.size ? zahlen('ch-rueckgang', C.titel, [C.jahr, C.groesster, C.am], [...je].reverse().map(([y, [d, v]]) => [y, el('span', { class: 'num' }, pct(-v)), datum(d)])) : null);
  if (t) linien(bild, { x, hoehe: 220, fmt: v => pct(v).replace(',0 %', ' %'), unterNull: true, titel: C.titel, wert: v => pct(v),
    reihen: [{ werte, farbe: 's2', breite: 1.6 }], flaeche: { oben: 0 },
    tip: i => [ttK(datum(x[i])), ttZ(C.kopf.prozent, werte[i] == null ? '–' : pct(werte[i]))] });
}

// Anteil am Depotwert am Ende des Zeitraums, Papiere ohne Kaufpreis zählen mit (wie die Benachrichtigung „Anteil am Depot“)
function anteil(box, K) {
  const C = T.charts.depot.anteil, je = new Map(), ohneKurs = new Set();
  for (const r of [...K.alleD, ...K.offenR]) if (r.wert > 0) { je.set(r.t.isin, (je.get(r.t.isin) || 0) + r.wert); if (kursFehlt(r)) ohneKurs.add(r.t.isin); }
  const summe = [...je.values()].reduce((a, b) => a + b, 0), alle = [...je].sort((a, b) => b[1] - a[1]), rest = alle.slice(12);
  if (!alle.length) { ersetze(box, leereAnsicht('klein', { satz: T.ueb.keinBestand })); return; }
  const p = v => nf1.format(v / summe * 100) + ' %', balkenBox = el('div', { class: 'balken', id: 'chAnteil' });
  ersetze(box, balkenBox, alle.length > 5 ? el('p', { id: 'chFuenf' }, C.fuenf(p(alle.slice(0, 5).reduce((s, x) => s + x[1], 0)))) : null);
  balken(balkenBox, [...alle.slice(0, 12).map(([isin, w]) => {
    const { name, art } = papier(isin);
    return { name: el('span', null, el('a', { href: seitenLink('papier', isin) }, name), art && art !== '–' ? el('span', { class: 'muted' }, ', ' + art) : null,
      ohneKurs.has(isin) ? el('span', { class: 'sub' }, C.kursFehlt) : null), wert: w, inhalt: p(w) };
  }), ...(rest.length ? [{ name: C.uebrige(rest.length), wert: rest.reduce((s, x) => s + x[1], 0), inhalt: p(rest.reduce((s, x) => s + x[1], 0)) }] : [])],
  { neutral: true });
}
