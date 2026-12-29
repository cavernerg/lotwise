// Rechenkern anwenden: Tranchen im Zeitraum rechnen, offene Einstände und Erlöse aussondern, filtern, gruppieren.
// Der Server rechnet dasselbe für Meldungen nach (lotwise/ausgabe/kennzahlen.py): Was hier an einer Rechnung geändert wird, dort auch
// ändern; tests/test_kennzahlen_gleich.py vergleicht beide.
import { datum } from './format.js';

// Nur Tranchen mit bekanntem Einstand und Erlös gehen in Gewinn, Rendite, „netto eingezahlt“ und Indexvergleich ein. Der Depotwert
// braucht beides nicht: Er enthält auch die übrigen (offeneRechnen), und die Oberfläche nennt sie bei den anderen Zahlen.
export const gezaehlt = t => t.einstand != null && !t.einstand_offen && !t.erloes_offen;

// Geladenes Depot vervollständigen, bevor der Rechenkern es sieht: ein Papier mit Tranchen ohne Kursreihe bekommt eine leere
// Reihe (jeder Tag ohne Kurs, also zum Einstand bewertet); fehlende Tabellen werden leer.
export function kurseErgaenzen(D) {
  for (const k of ['kurse', 'index', 'kursstand', 'splits', 'papiere']) D[k] = D[k] || {};
  for (const t of D.tranchen || []) if (!D.kurse[t.isin]) D.kurse[t.isin] = new Array(D.tage.length).fill(null);
  return D;
}
// Rechenkern mit schnellerer Suche nach der Rendite, Bit für Bit mit demselben Ergebnis (tests/js/rendite_schnell.test.js). Die Suche
// war über die Hälfte der Zeit bis zur fertigen Übersicht. Gespart wird nur Wiederholung: Zahlungen am selben Tag haben dieselbe Potenz,
// und liegt die Mitte auf einer Grenze, ändert kein weiterer Schritt mehr etwas. Summiert wird in derselben Reihenfolge.
export function schnelleRendite(E) {
  function xirr(f) {
    if (!f.length) return null;
    let t0 = Infinity; for (const x of f) if (x[0] < t0) t0 = x[0];
    const n = f.length, stelle = new Int32Array(n), betrag = new Float64Array(n), je = new Map(), hoch = [];
    for (let i = 0; i < n; i++) {
      const t = f[i][0];
      let j = je.get(t); if (j === undefined) { je.set(t, j = hoch.length); hoch.push(-(t - t0) / 365); }
      stelle[i] = j; betrag[i] = f[i][1];
    }
    const m = hoch.length, potenz = new Float64Array(m);
    const g = r => { const b = 1 + r; for (let j = 0; j < m; j++) potenz[j] = Math.pow(b, hoch[j]); let s = 0; for (let i = 0; i < n; i++) s += betrag[i] * potenz[stelle[i]]; return s; };
    let a = -0.999999, b = 1e4, ga = g(a), mitte = a;
    if (!(ga * g(b) <= 0)) return null;
    for (let i = 0; i < 200; i++) {
      mitte = (a + b) / 2;
      if (mitte === a || mitte === b) break;
      const gm = g(mitte); if (ga * gm <= 0) b = mitte; else { a = mitte; ga = gm; }
    }
    return mitte;
  }
  const pa = r => r._pa === undefined ? r._pa = xirr(r.fl) : r._pa;
  const paIdx = g => g._paI === undefined ? g._paI = g.idxFl && g.idxFl.length ? xirr(g.idxFl) : g.idx && g.idx.fl ? xirr(g.idx.fl) : null : g._paI;
  return { ...E, xirr, pa, paIdx };
}
// Papiere im Bestand ohne Kurs am Stichtag: Wert und Gewinn stehen zum Einstand
export const ohneKurs = (D, E) => [...new Set(D.tranchen.filter(t => t.rest > 0 && gezaehlt(t) && E.kursAm(t.isin, D.stand) == null).map(t => t.isin))];

// Dasselbe an Ergebnissen: `wert` ist dann der Kaufpreis, der Gewinn daraus sagt nichts. annahme: {n: Papiere ohne Kurs, wert: so viel
// steht zum Kaufpreis da, ganz: Es geht nur um dieses eine Papier, sein Gewinn ist also unbekannt}; null, wenn jeder Kurs da ist
export const kursFehlt = r => r.endStk > 0 && r.kursEnde == null;
export function annahme(rs) {
  const ohne = rs.filter(r => kursFehlt(r) && r.wert), n = new Set(ohne.map(r => r.t.isin)).size;
  return n ? { n, wert: ohne.reduce((s, r) => s + r.wert, 0), ganz: new Set(rs.map(r => r.t.isin)).size === 1 } : null;
}

// Von welchem Tag die Kurse sind: laut Status, sonst der jüngste Kurs eines Papiers, höchstens bis zum Ende des Zeitraums; null
// ohne jeden Kurs. Nie D.stand: der Stand rückt mit einer Buchung nach dem letzten Kurstag weiter, ohne dass es neue Kurse gibt.
export function kurseVom(D, laut, bis) {
  const tag = laut || Object.values(D.kursstand || {}).reduce((a, s) => s.datum > a ? s.datum : a, '') || null;
  return tag && bis && bis < tag ? bis : tag;
}

// Papiere im Bestand, deren letzter Kurs zu alt ist (kursstand.veraltet vom Server), der älteste zuerst
export const alteKurse = D => Object.entries(D.kursstand || {}).filter(([isin, s]) => s.veraltet && D.tranchen.some(t => t.isin === isin && t.rest > 0))
  .map(([isin, s]) => ({ isin, datum: s.datum })).sort((a, b) => a.datum < b.datum ? -1 : a.datum > b.datum ? 1 : 0);

// Kaufdatum; bei einem Übertrag aus einem eigenen Depot liegt es vor t.datum, dem Tag des Eingangs in diesem Depot
export const kauftag = t => t.kaufdatum || t.datum;

// Eine Tranche rechnen wie der Rechenkern, dazu die Überträge zwischen eigenen Depots (der Server erkennt sie: uebertrag an der Tranche
// und am Abgang). Ein Übertrag ist weder Verkauf noch Kauf. Im neuen Depot zählt der Kauf deshalb, seit er in den Büchern steht
// (t.seit): Gewinn, Rendite und Indexvergleich laufen durch, zu Beginn des Zeitraums zählt der Wert von damals. Aus dem alten Depot
// geht er mit genau dem hinaus, was im neuen ankommt; seine Zeit im Index zählt dort, nicht hier. Gibt null vor dem Eingangstag.
export function tranche(E, t, opt) {
  if (t.datum > (opt.bis || E.stand)) return null;
  const u = t.uebertrag ? { ...t, datum: t.seit } : t;
  let r = E.tranche(u, opt);
  if (!r || !t.uebertrag && !r.abgIn.some(a => a.uebertrag)) return r;
  if (!r.imZeitraum && r.startStk > 0) {
    const je = r.einsatz / r.startStk;
    r = E.tranche({ ...u, abgaenge: u.abgaenge.map(a => {
      if (!a.uebertrag || a.datum < opt.von) return a;
      const wert = a.stueck * je, gebuehren = a.gebuehren + a.kaufgebuehren;
      return { ...a, brutto: wert, gebuehren, kaufgebuehren: 0, netto: wert - gebuehren - a.steuern };
    }) }, opt);
  }
  if (r.idx) r.abgIn.forEach((a, i) => { if (a.uebertrag) { r.idx.gewinn += r.fl[i + 1][1] - r.idx.fl[i + 1][1]; r.idx.fl[i + 1] = r.fl[i + 1]; } });
  return Object.assign(r, { t, herein: !!t.uebertrag && (!opt.von || t.datum >= opt.von) });     // herein: kam in diesem Zeitraum aus einem eigenen Depot
}

// opt wie DepotEngine.tranche; gibt {rs: gerechnete Tranchen, offen: offene Tranchen bis zum Ende des Zeitraums}
export function berechne(E, D, opt) {
  const rs = [], offen = [];
  for (const t of D.tranchen) {
    if (!gezaehlt(t)) { if (t.datum <= (opt.bis || D.stand)) offen.push(t); continue; }
    const r = tranche(E, t, opt);
    if (r) rs.push(r);
  }
  return { rs, offen };
}

// Offene Tranchen (Kaufpreis oder Erlös fehlt) im Zeitraum, nur für Stückzahl, Wert und Erträge: Der Rechenkern bekommt eine Kopie, in
// der ein fehlender Kaufpreis 0 ist; so ist der Wert Stückzahl mal Kurs, und ohne Kurs 0 (ohneWert in offenePapiere, nie still).
// einsatz, gewinn und rendite dieser Ergebnisse sind deshalb ohne Bedeutung: nie in gruppe() oder kopfzahlen() geben.
const ersatz = t => t.einstand == null || t.einstand_offen ? { ...t, einstand: 0 } : t;
export function offeneRechnen(E, ts, opt) {
  const aus = [];
  for (const t of ts) { const r = E.tranche(ersatz(t), { ...opt, index: null }); if (r) aus.push(Object.assign(r, { t })); }
  return aus;
}
export const offenerWert = os => os.reduce((s, r) => s + r.wert, 0);
// Je Papier, was fehlt: [{isin, stueck (gekaufte, auch schon verkaufte), kaufpreis, erloes, ids, ohneWert: gehaltene Stück mit weder Kurs noch Kaufpreis}]
export function offenePapiere(os) {
  const je = new Map();
  for (const r of os) {
    const t = r.t, ohnePreis = t.einstand == null || !!t.einstand_offen;
    if (!je.has(t.isin)) je.set(t.isin, { isin: t.isin, stueck: 0, kaufpreis: false, erloes: false, ids: [], ohneWert: 0 });
    const p = je.get(t.isin);
    p.stueck += t.stueck; p.ids.push(t.id); p.kaufpreis ||= ohnePreis; p.erloes ||= !!t.erloes_offen;
    if (ohnePreis && r.endStk > 0 && r.kursEnde == null) p.ohneWert += r.endStk;
  }
  return [...je.values()];
}
// Verlauf des Depotwerts über alle Tranchen (wert) und davon der Teil, über den der Gewinn gerechnet ist (mit); ts gezählte, offene offene
export function verlaufGesamt(E, ts, offene, opt) {
  const v = E.verlauf([...ts, ...offene.map(ersatz)], opt);
  if (!v || !offene.length) return v && { ...v, mit: v.wert };
  const m = E.verlauf(ts, opt), mit = new Float64Array(v.wert.length);
  if (m) mit.set(m.wert, m.i0 - v.i0);
  return { ...v, mit };
}

// Summe mehrerer gerechneter Tranchen wie im Rechenkern; behält sie als rs, damit ggIndex die vergleichbaren findet. Sind bei einem
// Übertrag zwischen eigenen Depots beide Seiten dabei, zählt das Geld nur einmal: Es ist derselbe Kauf, im alten und im neuen Depot.
export function gruppe(E, rs) {
  const g = Object.assign(E.gruppe(rs), { rs }), hinaus = new Set();
  for (const r of rs) for (const a of r.abgIn) if (a.uebertrag) hinaus.add(a.uebertrag + '|' + (r.t.seit || r.t.datum));
  if (!hinaus.size) return g;
  for (const r of rs) {
    if (!r.t.uebertrag || !hinaus.has(r.t.uebertrag + '|' + r.t.seit)) continue;
    const weg = [[E.ord(r.start), r.einsatz], [E.ord(r.t.datum), -r.einsatz]];
    g.einsatz -= r.einsatz; g.verkauf -= r.einsatz; g.fl.push(...weg);
    if (r.idx) g.idxFl.push(...weg);
  }
  g.rendite = g.einsatz > 0 ? g.gewinn / g.einsatz : null;
  return g;
}
// Unterschied zum Vergleichsindex für einen Kauf oder eine Summe aus gruppe(): nur Käufe mit Indexkurs, auf beiden Seiten
// dieselben. {diff, gewinn, index, n, fehlt, mit}: gewinn und index sind der Gewinn dieser Käufe selbst und im Index. Ohne
// vergleichbaren Kauf null. Überall benutzen statt gewinn − idx.gewinn der Summe (dort fehlen im Index die übrigen Käufe).
export function ggIndex(g) {
  const rs = g.rs || [g], mit = rs.filter(r => r.idx);
  if (!mit.length) return null;
  const gewinn = mit.reduce((s, r) => s + r.gewinn, 0), index = mit.reduce((s, r) => s + r.idx.gewinn, 0);
  return { diff: gewinn - index, gewinn, index, n: mit.length, fehlt: rs.length - mit.length, mit };
}

// Zahlen der Übersicht rechnen immer mit dem Geld, das wirklich geflossen ist: Verkäufe und Erträge nach Steuern, Erträge
// eingerechnet (die Schalter „Steuern“ und „Erträge einrechnen“ gelten für Käufe und Papiere).
const ECHT = { steuer: true, div: true };
const echtOpt = (ZR, index) => ({ von: ZR.von || null, bis: ZR.bis, ...ECHT, index: index || null });
const rechneEcht = (E, ts, opt) => { const rs = []; for (const t of ts) { const r = tranche(E, t, opt); if (r) rs.push(r); } return rs; };

// Investiertes Kapital (eingezahlt minus entnommen), geschätzt aus den Depotvorgängen, solange die App die Ein- und Auszahlungen auf dem Konto nicht kennt:
// Käufe, Bezüge, Wahldividenden, Abspaltungen und Effekteneingänge mit ihrem Einstand hinein, Erlöse aus Verkäufen, Rückgaben,
// Rückzahlungen, Knock-outs und Auslieferungen (netto) sowie ausgezahlte Erträge (netto) hinaus. Split und Umtausch erzeugen
// keine Tranche und zählen nicht. Bestand vor dem Zeitraum zählt mit seinem Wert zu Beginn als „anfang“, getrennt vom netto
// Eingezahlten. Es gilt genau: wert − anfang − netto = Gewinn (gruppe(E, rs).gewinn mit ECHT, dazu „ohne“).
// Dazu die Zerlegung des Gewinns in Teile, die zusammen genau den Gewinn ergeben, ohne etwas doppelt zu zählen:
//   kurs:     Wert der gehaltenen Stücke minus ihr Anteil am Kaufpreis ohne Kaufgebühren
//   verkauf:  Erlöse vor Gebühren und Steuern minus Anteil am Kaufpreis ohne Kaufgebühren der verkauften Stücke
//   ertraege: Dividenden, Zinsen und Ausschüttungen nach Steuer (brutto daneben), ohne KOSTENARTEN
//   sach:     Wert eingebuchter Papiere aus Abspaltung oder Aktien statt Dividende, ohne Geldzufluss; die Steuer darauf unter kosten
//   rueck:    Kapitalrückzahlungen (beide nur, wenn es welche gibt)
//   kosten:   Kauf- und Verkaufsgebühren, Steuern auf Verkäufe und die KOSTENARTEN am Papier (negativ = bezahlt)
//   ohne:     Steuern und Entgelte ohne Papier (nur, wenn es welche gibt; mit Vorzeichen, Erstattungen positiv)
// Die Steuern auf Erträge stecken schon in „ertraege“ (nach Steuer) und zählen nicht noch einmal unter kosten.
// Übertrag zwischen eigenen Depots ist weder Ein- noch Auszahlung (tranche oben): Beide Seiten stehen im Verlauf am selben Tag mit
// demselben Wert und heben sich auf. Im einzelnen Depot fehlt die Gegenseite; dort ist er Aus- bzw. Eingang dieses Depots.
// uebertraege: [Tag, Betrag] für kontozahlen, wo Überträge mit uebertrag_wert stehen statt mit dem Wert zu Beginn des Zeitraums.
const KOSTENARTEN = new Set(['vorabpauschale', 'thesaurierung', 'steuer', 'gebuehr']);   // keine Auszahlung des Papiers
// Steuern und Entgelte, die zu keinem Papier gehören (D.ohne_papier), im Zeitraum; depots: null = alle. Ergebnis für kopfzahlen.
export const ohnePapier = (D, ZR, depots = null) => (D.ohne_papier || []).filter(x => (!depots || depots.includes(x.depot))
  && (!ZR.von || x.datum >= ZR.von) && (x.datum <= ZR.bis || ZR.bis >= D.stand));
export function kopfzahlen(E, ts, ZR, index, ohne = []) {
  const opt = echtOpt(ZR, index), rs = rechneEcht(E, ts, opt), g = gruppe(E, rs);
  const ev = [], uebertraege = [], ausgeliefert = new Set(rs.flatMap(r => r.abgIn.map(a => a.uebertrag)));
  let anfang = 0, netto = 0, eingeliefert = 0, kurs = 0, verkauf = 0, ertraege = 0, ertraegeBrutto = 0, kosten = 0;
  const eigene = {}, sachAus = new Set();
  for (const r of rs) {
    const kaufGeb = r.imZeitraum ? (r.t.gebuehren || 0) : 0, basis = r.einsatz - kaufGeb, gehalten = r.startStk > 0 ? r.endStk / r.startStk : 0;
    if (r.imZeitraum || r.herein) {
      netto += r.einsatz; ev.push([r.herein ? r.t.datum : r.start, r.einsatz]);
      if (r.t.herkunft === 'einlieferung' && !(r.t.uebertrag && ausgeliefert.has(r.t.uebertrag))) eingeliefert += r.einsatz;
      if (!r.imZeitraum) uebertraege.push([r.t.datum, r.einsatz - r.t.uebertrag_wert]);
    }
    else { anfang += r.einsatz; ev.push([r.start, r.einsatz]); }
    kurs += r.wert - basis * gehalten;
    verkauf -= basis * (1 - gehalten);
    kosten -= kaufGeb;
    for (const a of r.abgIn) {
      netto -= a.netto; ev.push([a.datum, -a.netto]);
      if (a.uebertrag && !r.imZeitraum) uebertraege.push([a.datum, a.uebertrag_wert - a.brutto]);
      verkauf += a.brutto; kosten += a.netto - a.brutto;
    }
    for (const e of r.ertIn) {
      netto -= e.netto; ev.push([e.datum, -e.netto]);
      if (KOSTENARTEN.has(e.typ)) kosten += e.netto; else if (e.typ === 'sachdividende') { eigene.sach = (eigene.sach || 0) + e.brutto; kosten += e.netto - e.brutto; sachAus.add(e.aus || e.typ); }
      else if (e.typ === 'kapitalrueckzahlung') eigene.rueck = (eigene.rueck || 0) + e.netto;
      else { ertraege += e.netto; ertraegeBrutto += e.brutto; }
    }
  }
  let ohneSumme = 0;                                    // fließt wie ein Ertrag; in Rendite und Indexvergleich, die nur Papiere kennen, fehlt es
  for (const x of ohne) { ohneSumme += x.betrag; netto -= x.betrag; ev.push([x.datum, -x.betrag]); }
  ev.sort((a, b) => a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0);
  const stufen = [];
  let s = 0;
  for (const [d, v] of ev) { s += v; if (stufen.length && stufen[stufen.length - 1][0] === d) stufen[stufen.length - 1][1] = s; else stufen.push([d, s]); }
  return { rs, g, opt, wert: g.wert, gewinn: g.gewinn + ohneSumme, anfang, netto, eingeliefert, stufen, amTag: tage => stufenAmTag(stufen, tage),
    teile: { kurs, verkauf, ertraege, ...eigene, kosten, ...(ohne.length ? { ohne: ohneSumme } : {}) }, ertraegeBrutto, sachAus: [...sachAus], uebertraege };
}
// Lücken (kontofluss.luecken) zum Anzeigen: gleichartige werden ab dieser Zahl eine Angabe {grund, anzahl, von: ältester Tag}, an der Stelle der ersten
const AB = { buchung: 2, zeile: 2, umbuchung: 2, auszug: 3 };
export function lueckenGruppen(luecken) {
  const je = {};
  for (const { grund, anzahl = 1, von } of luecken) {
    const g = je[grund] ||= { grund, anzahl: 0, von };
    g.anzahl += anzahl;
    if ((von || '') < (g.von || '')) g.von = von;
  }
  return luecken.flatMap((l, i) => je[l.grund].anzahl >= AB[l.grund] ? (luecken.findIndex(x => x.grund === l.grund) === i ? [je[l.grund]] : []) : [l]);
}
// Ende des letzten Kontoauszugs, wenn bis dahin alles bekannt ist: { bis, ab }, sonst null. Danach fehlt nur der nächste Auszug; eine
// Buchung kurz davor, deren Zahlung (sieben Tage Frist) noch darauf stehen kann, ist keine Lücke. ab: ab hier muss jede Buchung selbst belegt sein.
function auszugEnde(f, ab, heute) {
  const naechster = f.luecken.filter(l => l.grund === 'auszug' && l.von && !l.bis).map(l => l.von).sort()[0];
  if (!naechster) return null;
  const spaet = f.luecken.filter(l => l.grund === 'buchung' && l.von < naechster && l.bis >= naechster);
  if (f.luecken.some(l => !spaet.includes(l) && !(l.grund === 'auszug' && l.von && !l.bis) && (l.von || '') <= heute && (l.bis || '9999') >= ab)) return null;
  return { bis: new Date(Date.parse(naechster) - 864e5).toISOString().slice(0, 10), ab: spaet.reduce((a, l) => l.von < a ? l.von : a, naechster) };
}
// Mehrere Depots: bis zum frühesten Ende. selbst: Entgelte und Steuern ohne Papier danach, die kein Auszug mehr belegt (Käufe prüft strich()).
function nurBis(D, ZR, enden, depots) {
  const frueh = k => enden.map(e => e[k]).sort()[0], ab = frueh('ab');
  return { belegtBis: frueh('bis'), selbst: (D.ohne_papier || []).filter(x => depots.includes(x.depot) && x.datum >= ab && x.datum <= ZR.bis),
    vorschlaege: depots.reduce((s, d) => s + (D.kontofluss[d].vorschlaege || []).reduce((n, [t, z]) => t <= ZR.bis ? n + z : n, 0), 0) };
}
// Investiertes Kapital laut Kontoauszügen (D.kontofluss, api_formate.md 3) zu den Kopfzahlen z desselben Zeitraums. Gilt nur, wenn von jedem
// Bankkonto der gewählten Depots alles bekannt ist und alle Käufe mit Betrag zählen; sonst {gilt: false, grund, fehlt} und es bleibt
// ganz bei der Schätzung, nie eine Mischung. Das Guthaben zählt mit: Gewinn = (Depotwert + Guthaben am Ende) − (beides zu Beginn) − netto.
// bank: was davon nicht in z.teile steckt (Zinsen, Entgelte, Devisen und Buchungen, deren Zahlung auf keinem dieser Bankkonten steht).
// belegtBis: Es fehlt nur, was erst auf dem nächsten Kontoauszug stehen kann. Die Zahlen bleiben dann geschätzt, für den Strich genügt es.
// wahl: depots (null = alle), offen (Käufe ohne Betrag im Zeitraum), teilmenge (nur ein Teil der Käufe gewählt)
export function kontozahlen(z, D, ZR, { depots = null, offen = [], teilmenge = false } = {}) {
  const nein = (grund, fehlt = [], mehr) => ({ gilt: false, grund, fehlt, ...mehr }), fluss = D.kontofluss || {};
  if (teilmenge) return nein('teilmenge');
  const mit = Object.keys(fluss).filter(d => !depots || depots.includes(d));
  if (!mit.length) return nein('unbekannt');
  if (offen.length) return nein('offen');
  const fehlt = [], teile = [], enden = [];
  let luecke = false;
  for (const d of mit) {
    const f = fluss[d], ts = D.tranchen.filter(t => t.depot === d && t.datum <= ZR.bis);
    if (!ts.length && f.luecken.some(l => l.grund === 'kein_konto')) continue;
    const erster = ts.reduce((a, t) => t.datum < a ? t.datum : a, '9999'), ab = ZR.von || (ts.length ? erster : '');
    // seit Kauf: der Bereich muss vor dem ersten Kauf beginnen; ohne Kauf zählt nur der erste
    const i = f.vollstaendig.findIndex(([von, bis], n) => (von === null || von <= ab || !ab && !n) && (bis === null || ZR.bis <= bis));
    if (i < 0) { luecke = true; fehlt.push(...f.luecken.filter(l => (l.von || '') <= ZR.bis && (l.bis || '9999') >= ab)); enden.push(auszugEnde(f, ab || (f.vollstaendig[0] || [])[0] || '', ZR.bis)); continue; }
    const von = ZR.von || f.vollstaendig[i][0] || '', im = ([t]) => t >= von && t <= ZR.bis;
    const vorher = f.guthaben.filter(([t]) => t < von && t >= (f.vollstaendig[i][0] || '')).pop();
    teile.push({ anfang: vorher ? vorher[1] : f.guthaben_vor[i], guthaben: f.guthaben.filter(im), basis: stufenAmTag(f.stufen.filter(([t]) => t < von), ['9999'])[0],
      stufen: f.stufen.filter(im), vorschlaege: f.vorschlaege.filter(im).reduce((s, [, n]) => s + n, 0) });
  }
  // Einzahlungen und Auszahlungen von Hand, die noch kein Kontoauszug bestätigt: eine eigene Angabe, kein Beleg
  const vonHand = mit.some(d => (fluss[d].von_hand || []).some(t => t <= ZR.bis));
  if (luecke) return nein(fehlt.length && fehlt.every(l => l.grund === 'kein_konto') ? 'kein_konto' : 'luecke', fehlt, enden.every(Boolean) ? { ...nurBis(D, ZR, enden, mit), vonHand } : null);
  if (!teile.length) return nein('unbekannt');
  const summe = fn => teile.reduce((s, t) => s + fn(t), 0), jeTag = fn => tage => teile.map(t => fn(t, tage)).reduce((a, b) => a.map((v, i) => v + b[i]));
  const guthabenAmTag = jeTag((t, tage) => stufenAmTag([['', t.anfang], ...t.guthaben], tage));
  const uebertrag = tage => tage.map(tag => z.uebertraege.reduce((s, [t, v]) => t <= tag ? s + v : s, 0));
  const nettoAmTag = tage => { const u = uebertrag(tage); return jeTag((t, x) => stufenAmTag([['', t.basis], ...t.stufen], x).map(v => v - t.basis))(tage).map((v, i) => v + u[i]); };
  const geldAnfang = summe(t => t.anfang), guthaben = guthabenAmTag([ZR.bis])[0], netto = nettoAmTag([ZR.bis])[0], anfang = z.anfang + geldAnfang, wert = z.wert + guthaben;
  const gewinn = wert - anfang - netto;
  return { gilt: true, vonHand, wert, anfang, netto, gewinn, guthaben, bank: gewinn - z.gewinn, vorschlaege: summe(t => t.vorschlaege), guthabenAmTag, amTag: tage => nettoAmTag(tage).map(v => v + anfang) };
}
// Stand nach allen Vorgängen bis einschließlich des Tages, je Tag (iso-Daten aufsteigend)
function stufenAmTag(stufen, tage) {
  const z = new Array(tage.length);
  let j = -1;
  for (let i = 0; i < tage.length; i++) { while (j + 1 < stufen.length && stufen[j + 1][0] <= tage[i]) j++; z[i] = j < 0 ? 0 : stufen[j][1]; }
  return z;
}
// Ergebnis eines Zeitraums in Prozent des eingesetzten Geldes, geldgewichtet, nicht aufs Jahr hochgerechnet. Die Zeitabstände
// werden so gestreckt, dass die Zeit mit Bestand 365 Tage dauert: die Rate des Rechenkerns ist dann direkt das Ergebnis, auch
// nach wenigen Tagen. Was vor dem ersten oder nach dem letzten Bestand floss (Dividende nach dem Verkauf), zählt an dessen Rand.
// Findet das Näherungsverfahren nichts (Totalverlust) oder eine Rate, die Gewinn und Verlust vertauscht, gilt Gewinn durch
// durchschnittlich gebundenes Geld, höchstens −100 %. Das Vorzeichen stimmt also immer mit dem Gewinn überein. Ohne Einsatz null.
// zahlungen und gewinn: die des Depots, oder dieselben Käufe im Index (g.idxFl, g.idx.gewinn)
function ergebnisIn(E, rs, g, zahlungen = g.fl, gewinn = g.gewinn) {
  const mit = rs.filter(r => r.startStk > 0 && r.einsatz > 0);
  if (!mit.length) return null;
  const a0 = Math.min(...mit.map(r => E.ord(r.start))), a1 = Math.max(...mit.map(r => E.ord(r.ende))), spanne = a1 - a0;
  const einsatz = g.einsatz;
  if (!spanne) return Math.max(-1, gewinn / einsatz);          // am selben Tag gekauft und bewertet
  const fl = zahlungen.map(([t, v]) => [(Math.min(Math.max(t, a0), a1) - a0) * 365 / spanne, v]);
  const r = E.xirr(fl);
  if (r != null && r * gewinn >= 0) return r;
  const gebunden = fl.reduce((s, [t, v]) => s - v * (365 - t) / 365, 0);
  return Math.max(-1, gewinn / (gebunden > 0 ? gebunden : einsatz));
}
// Rendite je Kalenderjahr im Zeitraum (1.1. bis 31.12., laufendes Jahr bis zum Stand), in jedem Jahr geldgewichtet wie die
// Jahresrendite der Übersicht. Je Jahr: rendite = Ergebnis des Jahres (nicht hochgerechnet), voll = ganzes Jahr mit Bestand
// am 1.1. (oder Kauf am 1.1.). Mittel: geometrisch verkettet über die vollen Jahre, sonst null.
// total: Jahr, in dem alles eingesetzte Geld verloren ging (auch ein angebrochenes). Bleibt im Ganzen ein Verlust, ist das Mittel
// −100 %; kam später neues Geld und im Ganzen ein Gewinn, zählen die übrigen vollen Jahre, und die Kachel nennt das Jahr.
const TOTAL = -0.9995;       // steht als −100,0 % da
export const jahresRenditen = (E, ts, ZR, stand) => jahreMitIndex(E, ts, ZR, stand, null);
// Dasselbe, je Jahr dazu index: dasselbe Geld an denselben Tagen im Index, gleich gerechnet (nicht die Jahreszahl des Index selbst);
// null, sobald einem Kauf des Jahres der Indexkurs fehlt (fehlt: wie vielen). mittelIndex: über dieselben vollen Jahre wie mittel;
// null, wenn darin ein Jahr ohne Index ist oder mittel wegen eines Totalverlusts −100 % ist.
export function jahreMitIndex(E, ts, ZR, stand, index) {
  if (!ts.length) return { jahre: [], mittel: null, voll: 0, total: null, mittelIndex: null };
  const erst = ts.map(t => t.seit || t.datum).reduce((a, d) => d < a ? d : a, '9999'), von = ZR.von && ZR.von > erst ? ZR.von : erst, bis = ZR.bis || stand;
  const jahre = [];
  for (let y = +von.slice(0, 4); y <= +bis.slice(0, 4); y++) {
    const a = y + '-01-01', b = y + '-12-31', jv = von > a ? von : a, jb = bis < b ? bis : b;
    const rs = rechneEcht(E, ts, echtOpt({ von: jv, bis: jb }, index)), g = gruppe(E, rs), fehlt = index ? ohneIndex(rs) : 0;
    if (!rs.length) continue;
    const rendite = ergebnisIn(E, rs, g), mit = rs.filter(r => r.startStk > 0);
    // tatsächlicher Beginn: Bestand am Anfang oder der erste Kauf danach; ein früherer, längst verkaufter Kauf macht kein volles Jahr
    const ab = mit.length ? mit.reduce((x, r) => r.start < x ? r.start : x, '9999') : jv, seit11 = mit.length > 0 && ab === a;
    jahre.push({ jahr: y, von: ab, bis: jb, rendite, gewinn: g.gewinn, voll: seit11 && jb === b, seit11, laufend: jb === stand && jb < b,
      index: index && !fehlt && g.idx ? ergebnisIn(E, rs, g, g.idxFl, g.idx.gewinn) : null, fehlt });
  }
  const verlust = j => j.rendite != null && j.rendite <= TOTAL;
  const total = jahre.filter(verlust).pop() || null;
  const volle = jahre.filter(j => j.voll && j.rendite != null && !verlust(j));
  const alles = total && jahre.reduce((s, j) => s + j.gewinn, 0) < 0, schnitt = k => Math.pow(volle.reduce((p, j) => p * (1 + j[k]), 1), 1 / volle.length) - 1;
  return { jahre, mittel: alles ? -1 : volle.length ? schnitt('rendite') : null, voll: volle.length, total: total && total.jahr,
    mittelIndex: !alles && volle.length && volle.every(j => j.index != null) ? schnitt('index') : null };
}
// Käufe mit Bestand im Zeitraum, denen der Indexkurs fehlt (eine Dividende nach dem Verkauf braucht keinen)
const ohneIndex = rs => rs.filter(r => !r.idx && r.startStk > 0).length;

// ---------- Seite „Charts“: Reihen je Tag, immer nach Steuern und mit Erträgen ----------
// Jeder Punkt ist die Zahl, die „Papiere“ zeigte, endete der Zeitraum an diesem Tag: gruppe() mit bis = Tag (tests/js/charts.test.js).

// Was eine Linie ist: li = 'papier', 'kauf' oder ein Merkmal ('land', 'branche', 'region' …). rs: Ergebnisse nach Steuern (kopfzahlen().rs), offene: aus
// offeneRechnen. [{schluessel, name, ts, rs, offene, wert}], größte zuerst. Bei Merkmalen ist name der Wert selbst ('–': ohne Angabe),
// die Beschriftung macht dimWert(). Eine Linie nur aus offenen Käufen hat ts = [].
export function linienVon(rs, offene, li, P) {
  const je = new Map(), von = li === 'papier' ? r => r.t.isin : li === 'kauf' ? r => r.t.id : DIM[li];
  const linie = r => {
    const k = String(von(r, P));
    if (!je.has(k)) je.set(k, { schluessel: k, name: li === 'papier' ? P(k).name : li === 'kauf' ? P(r.t.isin).name + ', ' + datum(kauftag(r.t)) : k, ts: [], rs: [], offene: [], wert: 0 });
    const l = je.get(k);
    l.wert += r.wert;
    return l;
  };
  for (const r of rs) { const l = linie(r); l.ts.push(r.t); l.rs.push(r); }
  for (const r of offene) linie(r).offene.push(r);
  return [...je.values()].sort((a, b) => b.wert - a.wert);
}

// Warum es zu diesen Käufen keine Linie gibt: 'preis', 'kurs', 'uebertragen' (ganz in ein anderes Depot), 'leer' (im Zeitraum kein Bestand, nur noch
// Zahlungen) oder 'null' (Kaufpreis null); null: Es gibt
// eine. rs: gezählte Käufe, offene: die ohne Kaufpreis oder Erlös, g: gruppe() über rs oder null
const ganzUebertragen = r => r.status === 'verkauft' && r.abgIn.length > 0 && r.abgIn.every(a => a.uebertrag);
export function ohneLinie(rs, offene, g) {
  const an = annahme([...rs, ...offene]);
  return !g ? 'preis' : an && an.ganz ? 'kurs' : rs.every(ganzUebertragen) ? 'uebertragen' : rs.every(r => !r.startStk) ? 'leer' : g.rendite == null ? 'null' : null;
}

// Tage einer Ansicht als Stelle in D.tage: ab dem ersten Kauf, bei gewähltem Beginn ab dem Handelstag davor (dort steht jede Linie auf 0)
function achseVon(E, ts, ZR, tage) {
  if (tage) return { i0: tage.length ? E.tagDecke(tage[0]) : 0, n: tage.length };
  const ende = E.tagBoden(ZR.bis), ab = ZR.von ? E.tagDecke(ZR.von) - 1 : E.tagDecke(ts.reduce((a, t) => t.datum < a ? t.datum : a, '9999'));
  const i0 = Math.max(0, Math.min(ab, ende));
  return { i0, n: ende - i0 + 1 };
}
const tageVon = (D, { i0, n }) => D.tage.slice(i0, i0 + n);

// Gewinn, bezahltes Geld und ihr Verhältnis je Tag aus den Ergebnissen rs des ganzen Zeitraums; index: dasselbe Geld im Index (nur Käufe mit
// r.idx). soll {gewinn, einsatz}: Summe des Rechenkerns; am letzten Tag ersetzt sie den Rundungsrest, eine echte Abweichung bliebe stehen.
// Zu- und Abgänge liegen je Papier auf den Tagen und werden aufsummiert: Aufwand Papiere mal Tage, nicht Käufe mal Tage.
//   Was nach dem letzten Tag der Achse gebucht ist, zählt an diesem Tag, wie im Rechenkern.
//   Übertrag zwischen eigenen Depots: Der Kauf kommt am Eingangstag mit allem, was vorher war; sind beide Seiten dabei, zählt sein Geld ab da einmal.
function jeTag(E, D, rs, { i0, n }, von, soll, index = null) {
  const gewinn = new Array(n).fill(null), einsatz = gewinn.slice(), rendite = gewinn.slice(), leer = { gewinn, einsatz, rendite, letzter: -1 };
  if (!rs.length || n < 1) return leer;
  const geld = new Float64Array(n), bezahlt = new Float64Array(n), reihen = new Map(), hinaus = new Map();
  const stelle = d => Math.max(0, Math.min(E.tagDecke(d) - i0, n - 1));
  for (const r of rs) for (const a of r.abgIn) if (a.uebertrag) hinaus.set(a.uebertrag + '|' + (r.t.seit || r.t.datum), stelle(a.datum));
  let erster = n, letzter = 0;
  for (const r of rs) {
    const { t, abgIn, ertIn, startStk } = r, fl = index ? r.idx.fl : r.fl, ab = von && t.datum < von ? 0 : stelle(t.datum), k = index || t.isin;
    if (!reihen.has(k)) reihen.set(k, { kurse: (index ? D.index : D.kurse)[k] || [], stk: new Float64Array(n), kost: new Float64Array(n) });
    const p = reihen.get(k), anteil = !startStk ? 0 : index ? r.einsatz / indexBeginn(E, D, index, r) / startStk : 1, kost = startStk ? r.einsatz / startStk : 0;
    const lege = (i, stueck) => { p.stk[i] += stueck * anteil; p.kost[i] += stueck * kost; };
    let rest = startStk, zuletzt = ab;
    geld[ab] += fl[0][1]; bezahlt[ab] += r.einsatz; lege(ab, startStk);
    abgIn.forEach((a, j) => { const i = Math.max(ab, stelle(a.datum)); geld[i] += fl[j + 1][1]; lege(i, -a.stueck); rest -= a.stueck; zuletzt = Math.max(zuletzt, i); });
    lege(zuletzt, r.endStk - rest);                      // Rundungsrest der Stückzahl, den der Rechenkern weglässt
    ertIn.forEach((e, j) => { const i = Math.max(ab, stelle(e.datum)); if (!index) geld[i] += fl[abgIn.length + 1 + j][1]; zuletzt = Math.max(zuletzt, i); });
    if (t.uebertrag && hinaus.has(t.uebertrag + '|' + t.seit)) bezahlt[Math.max(ab, hinaus.get(t.uebertrag + '|' + t.seit))] -= r.einsatz;
    erster = Math.min(erster, ab); letzter = Math.max(letzter, r.endStk > 0 ? n - 1 : zuletzt);
  }
  const wert = new Float64Array(n);
  for (const { kurse, stk, kost } of reihen.values()) {
    let s = 0, k = 0;
    for (let i = 0; i <= letzter; i++) { s += stk[i]; k += kost[i]; if (s > 1e-9) { const x = kurse[i0 + i]; wert[i] += x != null ? s * x : k; } }
  }
  let g = 0, b = 0;
  for (let i = 0; i <= letzter; i++) {
    g += geld[i]; b += bezahlt[i];
    if (i < erster) continue;
    const x = g + wert[i], genau = i === letzter && Math.abs(x - soll.gewinn) < 1e-6 && Math.abs(b - soll.einsatz) < 1e-6;
    gewinn[i] = genau ? soll.gewinn : Math.abs(x) < 1e-7 ? 0 : x; einsatz[i] = genau ? soll.einsatz : b;
    rendite[i] = einsatz[i] > 0 ? gewinn[i] / einsatz[i] : null;
  }
  return { gewinn, einsatz, rendite, letzter };
}
// Indexkurs, zu dem ein Kauf in den Index ging, wie im Rechenkern: am Kauftag, zu Beginn des Zeitraums am Handelstag davor
function indexBeginn(E, D, index, r) {
  if (r.imZeitraum) return E.idxAm(index, r.start);
  const i = E.tagDecke(r.start) - 1;
  return D.index[index][i >= 0 ? i : E.tagBoden(r.start)];
}

// linien: [{schluessel, ts}], ts nur Käufe mit Kaufpreis und Erlös. {tage, linien: [{schluessel, gewinn, einsatz, rendite, ende}]}: null vor dem ersten Kauf und
// nach dem Ende; ende: Tag der Achse mit der letzten Zahlung, wenn nichts mehr im Bestand ist. Letzter Wert = gruppe(E, rs).gewinn und .rendite.
export function reihen(E, D, linien, ZR) {
  const a = achseVon(E, linien.flatMap(l => l.ts), ZR), opt = echtOpt(ZR);
  return { tage: tageVon(D, a), linien: linien.map(l => {
    const rs = rechneEcht(E, l.ts, opt), { letzter, ...r } = jeTag(E, D, rs, a, ZR.von, gruppe(E, rs));
    return { schluessel: l.schluessel, ...r, ende: letzter < 0 || rs.some(x => x.endStk > 0) ? null : D.tage[a.i0 + letzter] };
  }) };
}
// Dasselbe Geld an denselben Tagen im Index, geteilt durch dasselbe Bezahlte. tage: die Achse aus reihen(), sonst beginnt die Reihe mit dem
// ersten Kauf aus ts. fehlt > 0: So vielen Käufen fehlt der Indexkurs, die Reihe gilt nur für die übrigen; der Vergleich zeichnet sie dann nicht.
export function indexReihe(E, D, ts, ZR, index, tage) {
  const a = achseVon(E, ts, ZR, tage), rs = rechneEcht(E, ts, echtOpt(ZR, index)), mit = rs.filter(r => r.idx), g = gruppe(E, mit);
  const { gewinn, rendite } = jeTag(E, D, mit, a, ZR.von, { gewinn: g.idx ? g.idx.gewinn : 0, einsatz: g.einsatz }, index);
  return { tage: tageVon(D, a), gewinn, rendite, fehlt: ohneIndex(rs) };
}
// Der längste der Zeiträume wahl (Schlüssel für E.zeitraum, bei gleicher Länge der frühere in der Liste), in dem jeder Kauf aus ts mit Bestand einen
// Indexkurs hat; null, wenn es keinen gibt
export function zeitraumMitIndex(E, D, ts, index, wahl) {
  const laenge = ({ von, bis }) => E.ord(bis) - E.ord(von);
  const treffer = wahl.map(zr => [zr, E.zeitraum(zr)]).sort((a, b) => laenge(b[1]) - laenge(a[1])).find(([, ZR]) => {
    const rs = rechneEcht(E, ts, echtOpt(ZR, index));
    return rs.some(r => r.startStk > 0) && !ohneIndex(rs);
  });
  return treffer ? treffer[0] : null;
}
// „Gewinn gegen den Index“ in Euro: beide Reihen nur über Käufe mit Indexkurs, Ende = ggIndex().gewinn und .index. fehlt: so viele Käufe
// zählen auf keiner Seite. Ohne Index oder ohne einen vergleichbaren Kauf ist index null und gewinn der über alle Käufe.
export function gegenIndexReihe(E, D, ts, ZR, index) {
  const a = achseVon(E, ts, ZR), rs = rechneEcht(E, ts, echtOpt(ZR, index)), v = ggIndex({ rs }), g = gruppe(E, v ? v.mit : rs);
  return { tage: tageVon(D, a), gewinn: jeTag(E, D, g.rs, a, ZR.von, g).gewinn, index: v && jeTag(E, D, g.rs, a, ZR.von, { gewinn: v.index, einsatz: g.einsatz }, index).gewinn, fehlt: v ? v.fehlt : rs.length };
}

// Jahresrechnung, nur Wertpapiere, ältestes Jahr zuerst: anfang + netto + kurse + ertraege + kosten + weiteres = ende, und ende ist der
// Anfang des nächsten Jahres. offene: Käufe ohne Kaufpreis oder Erlös; ihr Wert am Jahresende steht für sich in ohnePreis. depots wie bei
// ohnePapier (null: alle). Beginnt mit dem ersten Jahr der Kurse; Jahre ohne jeden Vorgang und Bestand fehlen.
export function jahresRechnung(E, D, ts, offene, ZR, depots = null) {
  const alles = ohnePapier(D, ZR, depots), erst = [...ts, ...offene, ...alles].reduce((a, x) => x.datum < a ? x.datum : a, '9999');
  const ab = [ZR.von || '', erst, (D.tage[0] || '9999').slice(0, 4) + '-01-01'].reduce((a, b) => a > b ? a : b), aus = [];
  for (let y = +ab.slice(0, 4); y <= +ZR.bis.slice(0, 4); y++) {
    const a = y + '-01-01', b = y + '-12-31', zr = { von: ZR.von > a ? ZR.von : a, bis: ZR.bis < b ? ZR.bis : b };
    const ohne = ohnePapier(D, zr, depots), z = kopfzahlen(E, ts, zr, null, ohne), os = offeneRechnen(E, offene, echtOpt(zr)), t = z.teile;
    if (!z.rs.length && !ohne.length && !os.length) continue;
    aus.push({ jahr: y, von: ab > zr.von ? ab : zr.von, bis: zr.bis, anfang: z.anfang, netto: z.netto, kurse: t.kurs + t.verkauf, ertraege: t.ertraege, kosten: t.kosten + (t.ohne || 0),
      weiteres: (t.sach || 0) + (t.rueck || 0), ende: z.wert, ohnePreis: offenerWert(os) });
  }
  return aus;
}

// Erträge je Kalenderjahr mit derselben Abgrenzung wie die Übersicht (kopfzahlen): [[jahr, {b, n, st, sp, extra, rueck, sach, z}]]
//   b, n:   Auszahlungen der Papiere vor und nach Steuern und Spesen (ertraege + rueck der Übersicht); rueck: Kapitalrückzahlungen darin
//   st, sp: alle Steuern und Spesen; extra: der Teil davon, der nicht von einer Auszahlung abging (Vorabpauschale …): n = b − st − sp + extra
//   sach:   Wert eingebuchter Papiere, kein Geld; z: Zahl der Gutschriften (eine Buchung zählt einmal, auch über mehrere Käufe)
export const istZahlung = e => !KOSTENARTEN.has(e.typ) && e.typ !== 'sachdividende';
export function ertragJahre(gef) {
  const j = new Map();
  for (const r of gef) for (const e of r.ertIn) {
    const y = e.datum.slice(0, 4), sp = e.gebuehren || 0, st = e.typ === 'gebuehr' ? -e.netto - sp : e.brutto - e.netto - sp;
    let a = j.get(y); if (!a) j.set(y, a = { b: 0, n: 0, st: 0, sp: 0, extra: 0, rueck: 0, sach: 0, ids: new Set() });
    a.st += st; a.sp += sp;
    if (istZahlung(e)) { a.b += e.brutto; a.n += e.netto; a.ids.add(e.buchung_id); if (e.typ === 'kapitalrueckzahlung') a.rueck += e.netto; }
    else { a.extra += st + sp; if (e.typ === 'sachdividende') a.sach += e.brutto; }
  }
  return [...j].sort((a, b) => a[0] < b[0] ? -1 : 1).map(([y, { ids, ...a }]) => [y, { ...a, z: ids.size }]);
}

// Eine Zeile je Tag, Papier und Art, die jüngste zuerst (eine Zahlung verteilt sich auf mehrere Käufe); fehlt: Buchungen darin, deren Beleg fehlt
export function zahlungen(gef) {
  const je = new Map();
  for (const r of gef) for (const e of r.ertIn) {
    const k = e.datum + r.t.isin + e.typ;
    if (!je.has(k)) je.set(k, { tag: e.datum, isin: r.t.isin, typ: e.typ, aus: e.aus, b: 0, n: 0, ohne: false, fehlt: new Set(), belege: new Set(), zahlung: istZahlung(e), ids: new Set() });
    const a = je.get(k);
    a.ids.add(e.buchung_id); if (e.selbst_gebucht) a.selbst_gebucht = e.selbst_gebucht; a.b += e.brutto; a.n += e.netto; if (e.ohne_beleg) a[kommtNicht(e) ? 'keiner' : 'ohne'] = true;
    if (belegOffen(e)) a.fehlt.add(e.buchung_id);
    if (/^dok\/\d+$/.test(e.beleg || '')) a.belege.add(e.beleg);
  }
  return [...je.values()].sort((a, b) => a.tag < b.tag ? 1 : a.tag > b.tag ? -1 : 0);
}
// Ausgezahlt nach Steuern aus Käufen ohne Kaufpreis oder Erlös (offeneRechnen), getrennt wie in kopfzahlen: Der Gewinn enthält das nicht,
// die Seite Dividenden & Zinsen schon. Die Übersicht nennt es daneben.
export function offeneErtraege(os) {
  let ertraege = 0, rueck = 0;
  for (const r of os) for (const e of r.ertIn) if (istZahlung(e)) { if (e.typ === 'kapitalrueckzahlung') rueck += e.netto; else ertraege += e.netto; }
  return { ertraege, rueck };
}

// Dimensionen für Filter und Zusammenlegen: [schluessel, wert(r, P)]; Beschriftungen in texte.js (T.dim).
export const DIMS = [
  ['land', (r, P) => P(r.t.isin).land || '–'], ['art', (r, P) => P(r.t.isin).art || '–'], ['anlageklasse', (r, P) => P(r.t.isin).anlageklasse || '–'],
  ['branche', (r, P) => P(r.t.isin).branche || '–'], ['region', (r, P) => P(r.t.isin).region || '–'], ['papier', r => r.t.isin], ['waehrung', (r, P) => P(r.t.isin).waehrung || '–'], ['herkunft', r => r.t.herkunft],
  ['jahr', r => kauftag(r.t).slice(0, 4)], ['status', r => r.status], ['beleg', r => ohneBeleg(r.t) ? 'ohne' : 'mit'],
  ['kurs', r => r.endStk > 0 && r.kursEnde == null ? 'ohne' : 'mit'], ['depot', r => r.t.depot],
  ['einstand', r => !gezaehlt(r.t) ? 'offen' : geschaetzt(r.t) ? 'geschaetzt' : 'belegt']];   // „offen“ gibt es nur als Link (Ergebnisse aus offeneRechnen)
// nur angeboten, wenn es mehr als einen Wert gibt
export const DIM_BEDARF = new Set(['kurs', 'depot', 'einstand']);
export const DIM = Object.fromEntries(DIMS);
export const ohneBeleg = t => !!(t.ohne_beleg || t.abgaenge.some(a => a.ohne_beleg));
const SCHAETZ = ['marktwert', 'nennwert', 'rechnerisch', 'steuer'];
export const geschaetzt = t => SCHAETZ.includes(t.einstand_quelle) && !(t.korrigiert || []).includes('netto');
export const vonHand = t => t.quelle === 'hand' || t.quelle === 'datei';

// filter: {dim: [werte]}, q: Suchtext. Gibt die passenden Ergebnisse.
export function filtere(rs, f, q, P) {
  q = (q || '').trim().toLowerCase();
  return rs.filter(r => {
    for (const [k, fn] of DIMS) { const w = f[k]; if (w && w.length && !w.includes(String(fn(r, P)))) return false; }
    if (q) { const p = P(r.t.isin); if (!((p.name || '') + ' ' + p.isin + ' ' + (p.wkn || '')).toLowerCase().includes(q)) return false; }
    return true;
  });
}
// Welcher Strich unter einer Summe steht: 'belegt' (doppelt), 'einfach' oder 'offen' (gestrichelt). Keine Seite entscheidet selbst.
// Der Doppelstrich ist ein Versprechen: Zu jeder Zeile gibt es einen Beleg, und die Rechnung geht auf. Deshalb gilt eine Angabe, die
// fehlt (undefined), als verletzt, mit dem Grund 'unbekannt'; er nennt nichts, was die App gar nicht weiß.
//   umfang     'kauf' | 'papier' | 'zahlungen' | 'gesamt' | 'neutral' (Vorschau, Monats- und Jahressummen: verspricht nichts)
//   tranchen   die Käufe, um die es geht (D.tranchen bzw. eine Auswahl); bei 'zahlungen' zählen nur ihre Erträge
//   papiere    D.papiere (Zahl der Fragen für 'papier'); kursstand: D.kursstand; status: STATUS
//   konto      Ergebnis von kontozahlen()
//   teilmenge  Filter, Zeitraum oder „vor Steuern“ gewählt: höchstens einfach
// Gibt { art, umfang, grund, n, mehr, wo, datum, abweichung }: grund ist ein Schlüssel in T.re (null: nichts zu sagen), n die Anzahl dazu, mehr:
// bis: Ende des letzten Kontoauszugs, wenn es vor dem Kurstag liegt (nur bei 'belegt' im Umfang 'gesamt'); mehr:
// es gibt weitere Gründe, wo der erste betroffene Eintrag ({isin, id, beleg}), fehlt: Buchungen ohne Beleg je Art, datum der Tag des alten Kurses.
const eigene = x => (x.korrigiert || []).length > 0 || x.einstand_quelle === 'eigen';
export const kommtNicht = x => (x.korrigiert || []).includes('beleg_erwartet');           // „Es gibt keinen Beleg“: nichts mehr zu tun
const teileVon = t => [t, ...(t.abgaenge || []), ...(t.ertraege || [])];
export const belegOffen = x => !!x.ohne_beleg && !kommtNicht(x);
// Bei wie vielen Buchungen der Beleg fehlt: Eine Zahlung oder ein Verkauf aus mehreren Käufen zählt einmal, wie in strich()
export const belegeOhne = l => new Set(l.filter(belegOffen).map(x => x.buchung_id)).size;
// Beleg zu Kauf, jedem Abgang und jedem Ertrag; ohneBeleg() oben prüft Erträge nicht und bleibt für den Filter
export const allesBelegt = t => teileVon(t).every(x => x.ohne_beleg === false);

export function strich({ umfang, tranchen = [], papiere, kursstand, status, konto, teilmenge } = {}) {
  const einfach = grund => ({ art: 'einfach', grund, n: 0, mehr: false, umfang });
  if (umfang === 'neutral') return einfach(null);
  const zahlungen = umfang === 'zahlungen';
  // [Eintrag, seine Buchungen]: ein Kauf mit allem, was dazugehört, oder eine Zahlung (über mehrere Käufe verteilt nur einmal)
  const einmal = new Map();
  if (zahlungen) for (const t of tranchen) for (const e of t.ertraege || []) if (!einmal.has(e.buchung_id)) einmal.set(e.buchung_id, [{ ...e, isin: t.isin, id: t.id }, [e]]);
  const eintraege = zahlungen ? [...einmal.values()] : tranchen.map(t => [t, teileVon(t)]);
  const gruende = [];
  const melde = (grund, n = 1, mehr) => { if (n) gruende.push({ grund, n, ...mehr }); };
  // pruefe(x) gibt den verletzten Grund oder nichts; je Eintrag zählt der erste seiner Buchungen
  const je = (pruefe, nurKauf) => {
    const treffer = new Map();
    for (const [e, teile] of eintraege) {
      const x = (nurKauf ? teile.slice(0, 1) : teile).find(pruefe);
      if (!x) continue;
      const g = pruefe(x);
      if (!treffer.has(g)) treffer.set(g, { n: 0, wo: { isin: e.isin, id: e.id, beleg: x.beleg || null } });
      treffer.get(g).n++;
    }
    for (const [g, m] of treffer) melde(g, m.n, { wo: m.wo });
  };
  const jeKauf = pruefe => { if (!zahlungen) je(pruefe, true); };

  jeKauf(t => t.einstand == null || t.einstand_offen ? 'preisFehlt' : t.erloes_offen ? 'erloesFehlt'
    : t.einstand_offen === undefined || t.erloes_offen === undefined || !t.einstand_quelle ? 'unbekannt' : null);
  jeKauf(t => geschaetzt(t) ? 'geschaetzt' : null);
  je(x => x.ohne_beleg === undefined || !Array.isArray(x.korrigiert) ? 'unbekannt' : x.ohne_beleg && !kommtNicht(x) ? 'belegFehlt' : null);
  const ohne = gruende.find(g => g.grund === 'belegFehlt');
  if (ohne) {                                                                       // Buchungen zählen, je Art und jede nur einmal
    const ids = { kauf: new Set(), verkauf: new Set(), zahlung: new Set() };
    for (const [e, teile] of eintraege) for (const x of teile) if (x.ohne_beleg && !kommtNicht(x))
      ids[zahlungen || (e.ertraege || []).includes(x) ? 'zahlung' : x === e ? 'kauf' : 'verkauf'].add(x === e ? e.id : x.buchung_id);
    ohne.fehlt = Object.fromEntries(Object.entries(ids).map(([k, s]) => [k, s.size]));
    ohne.n = ids.kauf.size + ids.verkauf.size + ids.zahlung.size;
  }
  je(x => x.fx === 'ezb' ? 'devisenkurs' : null);
  je(x => x.probe === 'ok' ? null : x.probe === 'bestaetigt' ? 'probe'
    : x.probe === null && (x.ohne_beleg || eigene(x)) ? null : 'unbekannt');       // ohne Beleg steht es schon oben, mit eigenen Werten unten
  // was sich von selbst löst, ist keine Frage an den Nutzer; der Stand ist damit aber noch nicht vollständig
  const offeneVon = x => (x.offene_fragen || 0) - (x.fragen_wartend || 0);
  je(x => x.offene_fragen === undefined ? 'unbekannt' : offeneVon(x) ? 'frage' : x.offene_fragen ? 'stoerung' : null);
  const frage = gruende.find(g => g.grund === 'frage');
  if (frage) {                                                                      // Fragen zählen, nicht Käufe
    const isins = [...new Set(tranchen.map(t => t.isin))];
    frage.n = umfang === 'papier' && papiere ? isins.reduce((s, i) => s + offeneVon(papiere[i] || {}), 0) || frage.n
      : zahlungen ? eintraege.reduce((s, [x]) => s + offeneVon(x), 0) : Math.max(...tranchen.map(offeneVon), 1);
  }
  jeKauf(t => {
    if (t.rest === undefined || t.rest > 0 && !kursstand) return 'unbekannt';
    const k = t.rest > 0 ? kursstand[t.isin] : null;
    return !(t.rest > 0) ? null : !k || k.veraltet ? 'kurs' : k.veraltet === undefined ? 'unbekannt' : null;
  });
  const kurs = gruende.find(g => g.grund === 'kurs');
  if (kurs) kurs.datum = (kursstand[kurs.wo.isin] || {}).datum || null;

  if (umfang === 'gesamt') {
    const s = status || {}, p = s.pruefliste || {}, offen = p.offen && p.offen - (p.wartend || 0), wartend = s.belege && s.belege.wartend;
    if (offen === undefined) melde('unbekannt'); else if (offen) { if (frage) frage.n = offen; else melde('frage', offen); } else if (p.offen) melde('stoerung');
    if (wartend === undefined) melde('unbekannt'); else if (wartend) melde('stoerung');
    if (!konto || konto.gilt === undefined || konto.gilt && konto.vorschlaege === undefined) melde('unbekannt'); else if (!konto.gilt && !konto.belegtBis) melde('konto');
    else melde('vorlaeufig', konto.vorschlaege);
    const selbst = konto && konto.belegtBis && konto.selbst || [], ohneB = selbst.filter(x => x.ohne_beleg === true).length;
    if (ohneB && ohne) { ohne.n += ohneB; ohne.fehlt.zahlung += ohneB; } else melde('belegFehlt', ohneB, { fehlt: { kauf: 0, verkauf: 0, zahlung: ohneB }, wo: {} });
    melde('unbekannt', selbst.filter(x => x.ohne_beleg === undefined || !x.ohne_beleg && x.probe !== 'ok' && x.probe !== 'bestaetigt').length);
    melde('probe', selbst.filter(x => x.ohne_beleg === false && x.probe === 'bestaetigt').length, { wo: {} });
    const jeDepot = s.abgleich && s.abgleich.je_depot;
    if (!jeDepot) melde('unbekannt');
    else {
      const abweichung = jeDepot.some(d => d.abweichungen !== 0), depots = new Set(tranchen.filter(t => t.rest > 0).map(t => t.depot));
      if (abweichung || [...depots].some(d => !jeDepot.some(x => x.depot_id === d))) melde('abgleich', 1, { abweichung });
    }
    if (!s.stoerungen || s.kontobewegungen === undefined) melde('unbekannt');
    else if (s.stoerungen.some(x => x.eigen !== false) || (s.kontobewegungen || {}).laeuft) melde('stoerung');      // der Verwalter sieht auch fremde
  }
  // was die App nicht weiß, steht hinter dem, was sie weiß: Ein genannter Grund hilft mehr
  const erster = gruende.find(g => g.grund !== 'unbekannt') || gruende[0];
  if (erster) return { art: 'offen', umfang, ...erster, mehr: gruende.some(g => g.grund !== erster.grund), ...(erster.grund === 'preisFehlt' ? { erloese: (gruende.find(g => g.grund === 'erloesFehlt') || {}).n } : {}) };
  if (!umfang || !eintraege.length) return einfach(null);
  if (eintraege.some(([, teile]) => teile.some(eigene)) || umfang === 'gesamt' && konto.vonHand) return einfach('eigen');
  return teilmenge ? einfach(null) : { art: 'belegt', grund: null, n: 0, mehr: false, umfang, ...(umfang === 'gesamt' && !konto.gilt ? { bis: konto.belegtBis } : {}) };
}
