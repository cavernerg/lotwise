// Seite „Charts“: Die Reihen je Tag, die Jahre und die Jahresrechnung (rechnen.js) zeigen an jeder Stelle die Zahl, die „Papiere“ und die
// Übersicht für dieselbe Auswahl nennen. Die Vergleichszahl kommt immer aus deren Funktionen (berechne, filtere, gruppe, ggIndex, kopfzahlen),
// je Tag mit dem Ende des Zeitraums an diesem Tag. Nur erfundene Bestände.
import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { WURZEL, referenz } from './helfer.js';
import { DepotEngine } from '../../oberflaeche/js/engine.js';
import { berechne, filtere, gegenIndexReihe, gezaehlt, ggIndex, gruppe, indexReihe, jahreMitIndex, jahresRechnung, jahresRenditen, kopfzahlen, kurseErgaenzen, linienVon,
  offeneRechnen, offenerWert, ohnePapier, reihen, schnelleRendite, zeitraumMitIndex } from '../../oberflaeche/js/rechnen.js';

const nah = (ist, soll, was, tol = 1e-9) => assert.ok(ist === soll || ist != null && soll != null && Math.abs(ist - soll) <= tol, `${was}: ${ist} statt ${soll}`);
const CENT = 0.005;
const iso = ms => new Date(ms).toISOString().slice(0, 10);
// Handelstage (ohne Wochenende) vom 2.1.2023 bis zum 14.3.2025; der 1.1. und der 31.12. liegen zum Teil am Wochenende
const TAGE = [];
for (let d = Date.UTC(2023, 0, 2); d <= Date.UTC(2025, 2, 14); d += 864e5) if (![0, 6].includes(new Date(d).getUTCDay())) TAGE.push(iso(d));
let nr = 0;
function tr(isin, datum, stueck, einstand, { abg = [], ert = [], ...mehr } = {}) {
  const abgaenge = abg.map(([d, n, netto, m]) => ({ buchung_id: ++nr, datum: d, art: 'verkauf', stueck: n, brutto: netto, netto, gebuehren: 0, steuern: 0, ...m }));
  return { id: ++nr, depot: 'd1', isin, datum, herkunft: 'kauf', stueck, rest: stueck - abgaenge.reduce((s, a) => s + a.stueck, 0), einstand, einstand_offen: einstand == null, erloes_offen: false,
    gebuehren: 0, steuern: 0, abgaenge, ertraege: ert.map(([d, netto, typ = 'dividende', brutto = netto]) => ({ buchung_id: ++nr, datum: d, typ, brutto, netto })), ...mehr };
}
// Übertrag wie vom Server (tests/js/eingezahlt.test.js): m von n Stück gehen am Tag ab mit ihrem Kaufpreis von d1 nach d2
function uebertrag(isin, kauf, ab, n, ct, m, nachher = {}) {
  const id = ++nr, wert = ct * m / n;
  return [tr(isin, kauf, n, ct, { abg: [[ab, m, wert, { buchung_id: id, art: 'auslieferung', uebertrag: id, uebertrag_wert: wert, kaufgebuehren: 0 }]] }),
    tr(isin, ab, m, wert, { depot: 'd2', herkunft: 'einlieferung', uebertrag: id, uebertrag_wert: wert, seit: kauf, kaufdatum: kauf, eingang: ab, ...nachher })];
}
// Kurse schwanken je Papier anders, fest über den Namen; ohne: Papiere ohne Kurs. Der Index beginnt erst nach indexAb Tagen
function depot(tranchen, { ohne = [], stand = TAGE.at(-1), indexAb = 0, tage = TAGE, ...mehr } = {}) {
  const welle = (s, i) => 100 * (1 + 0.3 * Math.sin((i + s * 37) / 60) + i / 1500 + 0.02 * Math.sin(i * (s + 2)));
  const isins = [...new Set(tranchen.map(t => t.isin))];
  return kurseErgaenzen({ tage, stand, tranchen, index: { I: tage.map((_, i) => i < indexAb ? null : welle(11, i)) }, kurse: Object.fromEntries(isins.filter(x => !ohne.includes(x)).map(x => [x, tage.map((_, i) => welle(x.charCodeAt(0) % 9, i))])),
    papiere: Object.fromEntries(isins.map((isin, i) => [isin, { isin, name: 'Muster ' + isin, land: ['DE', 'US', null][i % 3], branche: ['Energie', 'Verkehr'][i % 2], region: ['Europa', 'Amerika'][i % 2] }])), ...mehr });
}
const FAELLE = {
  Nachkauf: () => depot([tr('A', '2023-02-01', 10, 1005, { gebuehren: 5 }), tr('A', '2023-09-01', 20, 2400), tr('B', '2024-02-01', 5, 480)]),
  Umschichten: () => depot([tr('A', '2023-02-01', 10, 1000, { abg: [['2023-08-01', 10, 1100, { brutto: 1130, gebuehren: 10, steuern: 20 }]] }), tr('B', '2023-08-01', 11, 1100)]),
  'Übertrag ganz': () => depot([...uebertrag('A', '2023-02-01', '2023-10-02', 10, 1000, 10), tr('B', '2023-03-01', 4, 400)]),
  'Übertrag zum Teil, mit späterem Verkauf': () => depot(uebertrag('A', '2023-02-01', '2024-05-02', 10, 1000, 4, { rest: 1, abgaenge: [{ buchung_id: 9e6, datum: '2024-11-04', art: 'verkauf', stueck: 3, brutto: 390, netto: 380, gebuehren: 4, steuern: 6 }] })),
  'Übertrag am Wochenende zum Jahreswechsel': () => depot(uebertrag('A', '2023-02-01', '2023-12-31', 10, 1000, 10)),
  'Split und Verbrauch in Bruchteilen': () => depot([tr('A', '2023-02-01', 10 / 3 * 2, 700, { faktor: 2, abg: [['2024-01-10', 10 / 3, 400], ['2024-06-03', 10 / 3, 350]] }), tr('A', '2023-05-02', 20, 2100, { faktor: 2 })]),
  // der Verbrauch lässt 0,00005 Stück übrig: im Rechenkern nichts, zum Kurs von 100 € ein halber Cent
  'Rundungsrest der Stückzahl': () => depot([tr('A', '2023-02-01', 1000, 1e5, { rest: 0, abg: [['2024-02-01', 999.99995, 1.1e5]] }), tr('A', '2023-03-01', 1, 100)]),
  'Abspaltung und Kapitalrückzahlung': () => depot([tr('A', '2023-02-01', 10, 1000, { ert: [['2023-06-01', 190, 'sachdividende', 200], ['2024-04-02', 50, 'kapitalrueckzahlung'], ['2024-01-02', -7, 'vorabpauschale', 0]] }), tr('B', '2023-06-01', 2, 200, { herkunft: 'abspaltung' })]),
  'Dividende nach dem Verkauf': () => depot([tr('A', '2023-02-01', 10, 1000, { abg: [['2023-12-15', 10, 1200]], ert: [['2023-07-03', 20], ['2024-01-15', 25]] }), tr('B', '2023-03-01', 4, 400, { abg: [['2024-03-02', 4, 500]] })]),
  'Papier ohne Kurs': () => depot([tr('A', '2023-02-01', 10, 1000), tr('N', '2023-03-01', 9, 777, { abg: [['2024-02-01', 3, 300]], ert: [['2024-03-01', 12]] })], { ohne: ['N'] }),
  'Kauf ohne Kaufpreis': () => depot([tr('A', '2023-02-01', 10, 1000), tr('A', '2023-04-03', 5, null), tr('C', '2023-05-02', 7, null, { ert: [['2024-03-01', 8]] })]),
  'Kaufpreis 0 €': () => depot([tr('A', '2023-02-01', 10, 1000), tr('Z', '2023-04-03', 5, 0)]),
  'Totalverlust, danach neues Geld': () => depot([tr('A', '2023-02-01', 10, 1000, { abg: [['2023-11-01', 10, 0]] }), tr('B', '2024-02-01', 10, 2000)]),
  'Kauf am Wochenende': () => depot([tr('A', '2023-02-04', 10, 1000, { abg: [['2024-06-08', 4, 500]] }), tr('B', '2023-12-30', 4, 400)]),
  'Buchung nach dem letzten Kurstag': () => depot([tr('A', '2023-02-01', 10, 1000, { abg: [['2025-03-16', 6, 700]] }), tr('B', '2025-03-15', 3, 300)], { stand: '2025-03-16' }),
  'Index beginnt später': () => depot([tr('A', '2023-02-01', 10, 1000), tr('A', '2023-10-02', 10, 1200), tr('B', '2023-11-01', 4, 400)], { indexAb: 100 }),
  'Steuer ohne Papier': () => depot([tr('A', '2023-02-01', 10, 1000)], { ohne_papier: [{ datum: '2023-01-10', depot: 'd1', betrag: -9 }, { datum: '2024-12-31', depot: 'd1', betrag: -12.5 }, { datum: '2025-01-01', depot: 'd1', betrag: 4 }] }),
};
const alleDepots = () => { const r = referenz(); return [...Object.entries(FAELLE).map(([k, f]) => [k, f()]), ...['fifo', 'lifo', 'anteilig'].map(k => ['Musterdepot ' + k, kurseErgaenzen(r[k])])]; };
const indexVon = D => D.index.I ? 'I' : D.index_standard || Object.keys(D.index)[0];
const zeitraeume = E => [E.zeitraum('seit'), E.zeitraum('j2024'), E.zeitraum('1j'), { von: '2023-06-03', bis: '2024-06-09' }];
const PvonD = D => isin => D.papiere[isin] || { isin, name: isin };
// der Weg der Seite „Papiere“ (app.js: rechne, kaeufe.js: sammeln)
function papiere(E, D, ZR, index, bis = ZR.bis) {
  const opt = { von: ZR.von || null, bis, steuer: true, div: true, index }, { rs, offen } = berechne(E, D, opt);
  return { rs: filtere(rs, {}, '', PvonD(D)), offene: offeneRechnen(E, offen, opt) };
}
const letzter = w => w.findLast(x => x != null) ?? null;
const EBENEN = ['papier', 'kauf', 'land', 'branche', 'region'];

test('Das Ende jeder Linie ist genau die Zahl von „Papiere“, je Ebene und Zeitraum', () => {
  for (const [was, D] of alleDepots()) {
    const E = DepotEngine(D);
    for (const ZR of zeitraeume(E)) {
      const { rs, offene } = papiere(E, D, ZR, null);
      for (const li of EBENEN) {
        const linien = linienVon(rs, offene, li, PvonD(D)), r = reihen(E, D, [{ schluessel: 'alles', ts: rs.map(x => x.t) }, ...linien], ZR), wo = `${was}, ${li}, ab ${ZR.von}`;
        assert.equal(linien.reduce((s, l) => s + l.ts.length + l.offene.length, 0), rs.length + offene.length, wo + ': jeder Kauf in genau einer Linie');
        r.linien.forEach((l, i) => {
          const soll = i ? linien[i - 1].rs : rs, g = gruppe(E, soll);
          assert.equal(l.gewinn.length, r.tage.length);
          if (!soll.length) { assert.ok(l.gewinn.every(x => x === null) && l.ende === null, wo); return; }
          assert.equal(letzter(l.gewinn), g.gewinn, `${wo}, ${l.schluessel} Gewinn`);
          assert.equal(l.rendite[l.gewinn.findLastIndex(x => x != null)], g.rendite, `${wo}, ${l.schluessel} Rendite gesamt`);
          assert.equal(l.ende === null, soll.some(x => x.endStk > 0), wo + ': endet nur, wenn nichts mehr da ist');
          if (l.ende) assert.equal(r.tage[l.gewinn.findLastIndex(x => x != null)], l.ende, wo);
        });
      }
    }
  }
});

test('20 Tage je Fall wie „Papiere“ mit dem Ende an diesem Tag; Summe aller Linien = Depot', () => {
  let verglichen = 0;
  for (const [was, D] of alleDepots()) {
    const E = DepotEngine(D), idx = indexVon(D);
    for (const ZR of zeitraeume(E)) {
      const { rs, offene } = papiere(E, D, ZR, idx);
      if (!rs.length) continue;
      const ebenen = EBENEN.map(li => { const linien = linienVon(rs, offene, li, PvonD(D)).filter(l => l.ts.length); return { li, linien, r: reihen(E, D, linien, ZR) }; });
      const { tage } = ebenen[0].r, ix = ebenen.map(e => e.linien.map(l => indexReihe(E, D, l.ts, ZR, idx, tage)));
      if (ZR.von) assert.equal(tage[0], D.tage[Math.max(0, E.tagDecke(ZR.von) - 1)], `${was}: erster Tag des Bildes`);
      if (ZR.von && tage[0] < ZR.von) for (const e of ebenen) for (const l of e.r.linien) assert.ok(!l.gewinn[0], `${was}: Beginn bei 0 am Handelstag davor`);
      const schritte = [...new Set(Array.from({ length: 20 }, (_, k) => Math.round(k * (tage.length - 1) / 19)))].filter(i => !ZR.von || tage[i] >= ZR.von);
      for (const i of schritte) {
        const bis = i === tage.length - 1 ? ZR.bis : tage[i], am = new Map(papiere(E, D, ZR, idx, bis).rs.map(r => [r.t, r])), ganz = gruppe(E, [...am.values()]);
        ebenen.forEach(({ li, linien, r }, e) => {
          let summe = 0;
          linien.forEach((l, j) => {
            const da = l.ts.map(t => am.get(t)).filter(Boolean), g = gruppe(E, da), wo = `${was}, ${li} ${l.schluessel}, ab ${ZR.von}, am ${tage[i]}`, reihe = r.linien[j], x = reihe.gewinn[i];
            const stand = x ?? (tage[i] > reihe.ende && reihe.ende ? letzter(reihe.gewinn) : null);
            summe += stand ?? 0;
            nah(stand ?? 0, g.gewinn, wo + ' Gewinn', 1e-6);
            if (x != null) { nah(reihe.rendite[i], g.rendite, wo + ' Rendite'); nah(reihe.einsatz[i], g.einsatz, wo + ' bezahlt', 1e-6); }
            const v = ggIndex(g), q = ix[e][j], mit = v && gruppe(E, v.mit);
            if (v && q.gewinn[i] != null) {
              nah(q.gewinn[i], v.index, wo + ' Index', 1e-6); nah(q.rendite[i], mit.einsatz > 0 ? v.index / mit.einsatz : null, wo + ' Index in Prozent');
              if (!q.fehlt && x != null && g.einsatz > 0) nah((reihe.rendite[i] - q.rendite[i]) * g.einsatz, v.diff, wo + ' Gegenüber Index', CENT);
              verglichen++;
            }
          });
          nah(summe, ganz.gewinn, `${was}, Summe ${li}, am ${tage[i]}`, CENT);
          const ohne = ohnePapier(D, { von: ZR.von, bis });
          nah(summe + ohne.reduce((s, x) => s + x.betrag, 0), kopfzahlen(E, [...am.keys()], { von: ZR.von, bis }, null, ohne).gewinn, `${was}, mit ohne Papier, am ${tage[i]}`, CENT);
        });
      }
    }
  }
  assert.ok(verglichen > 5000, `Indexvergleiche: ${verglichen}`);
});

test('Gewinn gegen den Index endet bei den Zahlen der Übersicht', () => {
  for (const [was, D] of alleDepots()) {
    const E = DepotEngine(D), idx = indexVon(D);
    for (const ZR of zeitraeume(E)) {
      const ts = papiere(E, D, ZR, idx).rs.map(r => r.t), v = ggIndex(gruppe(E, kopfzahlen(E, ts, ZR, idx).rs)), r = gegenIndexReihe(E, D, ts, ZR, idx);
      if (!v) { assert.equal(r.index, null, was); continue; }
      assert.equal(letzter(r.gewinn), v.gewinn, was); assert.equal(letzter(r.index), v.index, was); nah(letzter(r.gewinn) - letzter(r.index), v.diff, was, CENT); assert.equal(r.fehlt, v.fehlt, was);
      assert.deepEqual(r.gewinn.map(x => x == null), r.index.map(x => x == null), was + ': beide beginnen und enden zusammen');
    }
  }
  const D = FAELLE.Nachkauf(), E = DepotEngine(D), ZR = E.zeitraum('seit'), r = gegenIndexReihe(E, D, D.tranchen, ZR, null);
  assert.equal(r.index, null); nah(letzter(r.gewinn), kopfzahlen(E, D.tranchen, ZR).gewinn, 'ohne Index: der ganze Gewinn');
});

test('Index: fehlt einem Kauf der Kurs, sagt es die Reihe; ein späterer Beginn hilft', () => {
  const D = FAELLE['Index beginnt später'](), E = DepotEngine(D), ts = D.tranchen;
  assert.equal(indexReihe(E, D, ts, E.zeitraum('seit'), 'I').fehlt, 1);
  assert.equal(indexReihe(E, D, ts, E.zeitraum('j2024'), 'I').fehlt, 0);
  // die Achse des Bildes gilt auch für eine Linie, die später beginnt
  const bild = reihen(E, D, [{ schluessel: 'x', ts }], E.zeitraum('seit')), b = indexReihe(E, D, [ts[2]], E.zeitraum('seit'), 'I', bild.tage);
  assert.deepEqual(b.tage, bild.tage); assert.equal(bild.tage[b.gewinn.findIndex(x => x != null)], '2023-11-01');
});

test('Jahresbalken und Durchschnitt wie in der Übersicht, der Index gleich gerechnet', () => {
  for (const [was, D] of alleDepots()) {
    const E = schnelleRendite(DepotEngine(D)), idx = indexVon(D);
    for (const ZR of zeitraeume(E)) {
      const ts = D.tranchen.filter(gezaehlt), soll = jahresRenditen(E, ts, ZR, D.stand), ist = jahreMitIndex(E, ts, ZR, D.stand, idx);
      assert.equal(ist.mittel, soll.mittel, was); assert.deepEqual(ist.jahre.map(j => [j.jahr, j.rendite, j.voll]), soll.jahre.map(j => [j.jahr, j.rendite, j.voll]), was);
      assert.ok(soll.jahre.every(j => j.index === null), was);
      for (const j of ist.jahre) assert.ok(j.fehlt ? j.index === null : j.index === null || isFinite(j.index), was);
    }
  }
  // von Hand: ein Papier, das genau dem Index folgt, hat in jedem Jahr dieselbe Rendite wie er, auch mit Nachkauf und Verkauf
  const D = depot([]), i = d => D.index.I[TAGE.indexOf(d)], n = (d, stk) => stk * i(d);
  D.tranchen = [tr('X', '2023-01-02', 10, n('2023-01-02', 10), { abg: [['2024-07-01', 4, n('2024-07-01', 4)]] }), tr('X', '2023-08-01', 5, n('2023-08-01', 5))]; D.kurse.X = D.index.I;
  const E = DepotEngine(D), j = jahreMitIndex(E, D.tranchen, E.zeitraum('seit'), D.stand, 'I');
  assert.deepEqual(j.jahre.map(x => x.jahr), [2023, 2024, 2025]);
  for (const x of j.jahre) nah(x.index, x.rendite, 'Index ' + x.jahr);
  nah(j.mittelIndex, j.mittel, 'Durchschnitt'); assert.equal(j.voll, 1);
  // ohne Nachkauf ist es die Jahreszahl des Index selbst
  D.kurse.Y = TAGE.map((_, k) => 50 + k / 10);
  const y = d => D.kurse.Y[TAGE.indexOf(d)], e = jahreMitIndex(E, [tr('Y', '2023-01-02', 10, 1)], E.zeitraum('j2024'), D.stand, 'I').jahre[0];
  nah(e.index, i('2024-12-31') / i('2023-12-29') - 1, 'Index 2024'); nah(e.rendite, y('2024-12-31') / y('2023-12-29') - 1, 'Papier 2024');
  // fehlt der Indexkurs eines Kaufs, entfällt nur dieses Jahr und mit ihm der Durchschnitt, wenn es voll war
  const S = depot([tr('A', '2023-01-02', 10, 1000)], { indexAb: 30 }), F = DepotEngine(S), k = jahreMitIndex(F, [{ ...S.tranchen[0], datum: '2023-01-01' }], F.zeitraum('seit'), S.stand, 'I');
  assert.deepEqual(k.jahre.map(x => [x.fehlt, x.index == null]), [[1, true], [0, false], [0, false]]); assert.equal(k.voll, 2); assert.equal(k.mittelIndex, null); assert.ok(k.mittel != null);
});

test('Jede Jahreszeile geht auf, das Ende ist der Anfang des nächsten Jahres, die letzte Zeile der Depotwert', () => {
  let ketten = 0;
  for (const [was, D] of alleDepots()) {
    const E = DepotEngine(D), depots = [null, ...new Set(D.tranchen.map(t => t.depot))];
    for (const d of depots) for (const ZR of zeitraeume(E)) {
      const dep = D.tranchen.filter(t => !d || t.depot === d), ts = dep.filter(gezaehlt), offen = dep.filter(t => !gezaehlt(t)), wo = `${was}, ${d || 'alle'}, ab ${ZR.von}`;
      const jahre = jahresRechnung(E, D, ts, offen, ZR, d && [d]);
      jahre.forEach((j, i) => {
        nah(j.anfang + j.netto + j.kurse + j.ertraege + j.kosten + j.weiteres, j.ende, `${wo}, Zeile ${j.jahr}`, CENT);
        if (i && jahre[i - 1].jahr === j.jahr - 1) { nah(jahre[i - 1].ende, j.anfang, `${wo}, Ende ${j.jahr - 1} = Anfang ${j.jahr}`, CENT); ketten++; }
        else if (i) { nah(jahre[i - 1].ende, 0, wo + ': vor einer Lücke ist nichts da', CENT); nah(j.anfang, 0, wo, CENT); }
      });
      const z = kopfzahlen(E, ts, ZR, null, ohnePapier(D, ZR, d && [d])), os = offeneRechnen(E, offen, { von: ZR.von, bis: ZR.bis, steuer: true, div: true });
      if (!jahre.length) { assert.ok(!z.rs.length, wo); continue; }
      nah(jahre.at(-1).ende + jahre.at(-1).ohnePreis, z.wert + offenerWert(os), wo + ': Depotwert', CENT);
      if (!d && (ZR.von || ts.every(t => t.datum >= D.tage[0]))) nah(jahre.reduce((s, j) => s + j.kurse + j.ertraege + j.kosten + j.weiteres, 0), z.gewinn, wo + ': Summe der Jahre = Gewinn (nur über alle Depots)', CENT);
    }
  }
  assert.ok(ketten > 100, `Jahreswechsel: ${ketten}`);
});

test('Jahresrechnung von Hand: Kauf, Dividende, Verkauf, Entgelt ohne Papier, Papier ohne Kaufpreis', () => {
  const tage = ['2023-12-29', '2024-06-03', '2024-12-30', '2025-06-02'];
  const D = kurseErgaenzen({ tage, stand: '2025-06-02', index: {}, papiere: {}, kurse: { A: [100, 110, 120, 130], C: [50, 50, 60, 70] }, ohne_papier: [{ datum: '2024-08-01', depot: 'd1', betrag: -3 }],
    tranchen: [tr('A', '2023-12-29', 10, 1005, { gebuehren: 5, ert: [['2024-06-03', 15, 'dividende', 20]], abg: [['2025-06-02', 4, 500, { brutto: 520, gebuehren: 8, steuern: 12 }]] }), tr('C', '2024-06-03', 2, null)] });
  const j = jahresRechnung(DepotEngine(D), D, D.tranchen.slice(0, 1), D.tranchen.slice(1), { von: null, bis: D.stand });
  assert.deepEqual(j, [
    { jahr: 2023, von: '2023-12-29', bis: '2023-12-31', anfang: 0, netto: 1005, kurse: 0, ertraege: 0, kosten: -5, weiteres: 0, ende: 1000, ohnePreis: 0 },
    { jahr: 2024, von: '2024-01-01', bis: '2024-12-31', anfang: 1000, netto: -12, kurse: 200, ertraege: 15, kosten: -3, weiteres: 0, ende: 1200, ohnePreis: 120 },
    { jahr: 2025, von: '2025-01-01', bis: '2025-06-02', anfang: 1200, netto: -500, kurse: 100, ertraege: 0, kosten: -20, weiteres: 0, ende: 780, ohnePreis: 140 }]);
});

test('Kauf vor dem Beginn der Kurse: Die Jahresrechnung beginnt mit dem ersten Jahr der Kurse', () => {
  const D = depot([tr('A', '2021-05-03', 10, 1000)]), j = jahresRechnung(DepotEngine(D), D, D.tranchen, [], { von: null, bis: D.stand });
  assert.deepEqual(j.map(x => [x.jahr, x.von]), [[2023, '2023-01-01'], [2024, '2024-01-01'], [2025, '2025-01-01']]); nah(j[0].anfang, 1000, 'zum Kaufpreis');
});

test('Von Hand: Nachkauf macht aus +50 % ohne Verlust +25 %; Umschichten zeigt +4,8 % statt +10 %', () => {
  const tage = TAGE.slice(0, 4), stand = tage[3], bau = (tranchen, kurse) => kurseErgaenzen({ tage, stand, tranchen, kurse, index: {}, papiere: {} }), ZR = { von: null, bis: stand };
  const N = bau([tr('A', tage[0], 10, 1000), tr('A', tage[2], 1000 / 150, 1000)], { A: [100, 150, 150, 150] }), n = reihen(DepotEngine(N), N, [{ schluessel: 'A', ts: N.tranchen }], ZR).linien[0];
  [0, 0.5, 0.25, 0.25].forEach((x, i) => nah(n.rendite[i], x, 'Nachkauf Tag ' + i)); [0, 500, 500, 500].forEach((x, i) => nah(n.gewinn[i], x, 'Gewinn Tag ' + i));
  const U = bau([tr('A', tage[0], 10, 1000, { abg: [[tage[1], 10, 1100]] }), tr('B', tage[1], 10, 1100)], { A: [100, 110, 110, 110], B: [110, 110, 110, 110] });
  const [alles, a] = reihen(DepotEngine(U), U, [{ schluessel: 'alles', ts: U.tranchen }, { schluessel: 'A', ts: U.tranchen.slice(0, 1) }], ZR).linien;
  nah(letzter(alles.rendite), 100 / 2100, '+4,8 %'); assert.deepEqual([a.ende, a.rendite], [tage[1], [0, 0.1, null, null]]);
});

test('Übertrag: im neuen Depot ab dem Eingangstag mit dem Gewinn von davor, im alten bleibt 0, zusammen glatt', () => {
  const D = FAELLE['Übertrag ganz'](), E = DepotEngine(D), [alt, neu] = D.tranchen, i = TAGE.indexOf('2023-10-02') - TAGE.indexOf('2023-02-01');
  const [a, n, z] = reihen(E, D, [{ schluessel: 'alt', ts: [alt] }, { schluessel: 'neu', ts: [neu] }, { schluessel: 'beide', ts: [alt, neu] }], E.zeitraum('seit')).linien;
  assert.equal(a.ende, '2023-10-02'); nah(a.gewinn[i], 0, 'alt'); assert.equal(n.gewinn[i - 1], null); nah(n.gewinn[i], 10 * D.kurse.A[TAGE.indexOf('2023-10-02')] - 1000, 'neu');
  assert.ok(z.einsatz.every(x => x === 1000), 'das Geld zählt einmal');
});

test('Linien: größte zuerst, Namen, Käufe ohne Kaufpreis, Merkmal ohne Angabe', () => {
  const D = FAELLE['Kauf ohne Kaufpreis'](), E = DepotEngine(D), { rs, offene } = papiere(E, D, E.zeitraum('seit'), null), P = PvonD(D);
  const p = linienVon(rs, offene, 'papier', P);
  assert.deepEqual(p.map(l => [l.schluessel, l.name, l.ts.length, l.offene.length]), [['A', 'Muster A', 1, 1], ['C', 'Muster C', 0, 1]]);
  nah(p.reduce((s, l) => s + l.wert, 0), gruppe(E, rs).wert + offenerWert(offene), 'Werte'); assert.ok(p[0].wert > p[1].wert);
  assert.ok(linienVon(rs, offene, 'kauf', P).some(l => l.name === 'Muster A, 01.02.2023' && l.schluessel === String(rs[0].t.id)));
  assert.deepEqual(linienVon(rs, offene, 'region', P).map(l => l.schluessel).sort(), ['Amerika', 'Europa']);
  assert.deepEqual(linienVon(rs, [], 'land', () => ({})).map(l => l.schluessel), ['–']);
  assert.deepEqual(reihen(E, D, [], E.zeitraum('seit')).linien, []);
});

// Zwei Fünftel des großen Musters (60 Papiere, 2.400 Buchungen, volle Zeitachse): Das ganze zu bauen dauert zehn Sekunden
test('Tempo am großen Muster: 50 Linien mit allen Tagen kosten weniger als 60 Tage im Rechenkern', t => {
  const ordner = fs.mkdtempSync(path.join(os.tmpdir(), 'lotwise-js-')), datei = path.join(ordner, 'depot.json');
  let D;
  try {
    const skript = 'import json, pathlib, sys\nfrom lotwise.ausgabe import depot_json\nfrom tests.muster import tempobestand\no = pathlib.Path(sys.argv[1])\ncon = tempobestand.bauen(o / "g.sqlite", teil=0.4)\n(o / "depot.json").write_text(json.dumps(depot_json.daten(con, "x")), encoding="utf-8")\ncon.close()\n';
    const r = spawnSync('uv', ['run', 'python', '-', ordner], { cwd: WURZEL, encoding: 'utf8', input: skript, shell: process.platform === 'win32' });
    assert.equal(r.status, 0, r.stderr);
    D = kurseErgaenzen(JSON.parse(fs.readFileSync(datei, 'utf8')));
  } finally { fs.rmSync(ordner, { recursive: true, force: true }); }
  const E = schnelleRendite(DepotEngine(D)), ZR = E.zeitraum('seit'), idx = indexVon(D), { rs, offene } = papiere(E, D, ZR, idx), ts = rs.map(r => r.t), P = PvonD(D);
  const miss = f => { let b = Infinity; for (let i = 0; i < 5; i++) { const a = performance.now(); f(); b = Math.min(b, performance.now() - a); } return b; };
  const linien = [{ schluessel: 'alles', ts }, ...linienVon(rs, offene, 'papier', P).filter(l => l.ts.length).slice(0, 49)];
  assert.equal(linien.length, 50); assert.ok(reihen(E, D, linien, ZR).tage.length > 3000);
  const kern = miss(() => { for (let k = 0; k < 60; k++) gruppe(E, papiere(E, D, ZR, null, D.tage[Math.round(k * (D.tage.length - 1) / 59)]).rs); });
  const zeit = { '50 Linien': miss(() => reihen(E, D, linien, ZR)), '50 Käufe': miss(() => reihen(E, D, linienVon(rs, offene, 'kauf', P).slice(0, 50), ZR)), 'Index zu allem': miss(() => indexReihe(E, D, ts, ZR, idx)),
    'gegen den Index': miss(() => gegenIndexReihe(E, D, ts, ZR, idx)), 'Jahre mit Index': miss(() => jahreMitIndex(E, ts, ZR, D.stand, idx)), Jahresrechnung: miss(() => jahresRechnung(E, D, ts, offene.map(r => r.t), ZR)) };
  t.diagnostic(`${ts.length} Käufe, ${D.tage.length} Tage, Rechenkern 60 Tage ${kern.toFixed(0)} ms; ` + Object.entries(zeit).map(([k, v]) => `${k} ${v.toFixed(0)} ms`).join(', '));
  assert.ok(zeit['50 Linien'] < kern, `${zeit['50 Linien']} ms statt höchstens ${kern} ms`);
});

test('Der längste Zeitraum mit Indexkurs für alle Käufe', () => {
  const wahl = ['5j', '3j', '1j', 'lj', 'j2024', 'j2023'], frage = (ts, mehr) => { const D = depot(ts, mehr); return zeitraumMitIndex(DepotEngine(D), D, D.tranchen, 'I', wahl); };
  const kaeufe = [tr('A', '2023-02-01', 10, 1000), tr('B', '2024-11-01', 4, 400)];
  assert.equal(frage(kaeufe), '5j');                                       // der Index reicht vor den ersten Kauf zurück
  assert.equal(frage(kaeufe, { indexAb: 100 }), '1j');                     // „5 Jahre“ und „3 Jahre“ enthalten den Kauf vor dem ersten Indexkurs
  assert.equal(frage(kaeufe, { indexAb: TAGE.indexOf('2024-11-01') }), 'lj');
  assert.equal(frage(kaeufe, { indexAb: TAGE.length }), null);
  // ein Zeitraum ganz ohne Bestand hilft nicht, auch wenn darin nichts fehlt
  assert.equal(frage([tr('A', '2023-02-01', 10, 1000, { abg: [['2023-04-03', 10, 1100]] })], { indexAb: 100 }), null);
});
