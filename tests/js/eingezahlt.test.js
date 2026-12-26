// Zahlen der Übersicht (rechnen.js: kopfzahlen, jahresRenditen): netto eingezahlt, Gewinn, Zerlegung des Gewinns, Verlauf
// des Eingezahlten, Rendite je Kalenderjahr. Kleine erfundene Depots mit Tageskursen, dazu das Musterdepot je Depot.
import test from 'node:test';
import assert from 'node:assert/strict';
import { referenz } from './helfer.js';
import { DepotEngine } from '../../oberflaeche/js/engine.js';
import { alteKurse, berechne, ggIndex, jahresRenditen, kopfzahlen, kurseErgaenzen, kurseVom } from '../../oberflaeche/js/rechnen.js';

const nah = (ist, soll, was, tol = 0.01) => assert.ok(Math.abs(ist - soll) <= tol + 1e-9, `${was}: ${ist} statt ${soll}`);
// Kalendertage ab 2024-01-01 (der Rechenkern braucht keine Handelstage); Stand ist der letzte Tag
const TAGE = Array.from({ length: 900 }, (_, i) => new Date(Date.UTC(2024, 0, 1 + i)).toISOString().slice(0, 10));
const tag = i => TAGE[i];
let nr = 0;
// Tranche: am Tag i, n Stück für einstand; abg: [{i, stueck, netto, brutto?, gebuehren?, steuern?, art?}], ert: [{i, brutto, netto, typ?}]
function tr(isin, i, n, einstand, { herkunft = 'kauf', abg = [], ert = [], depot = 'd1', gebuehren = 0 } = {}) {
  const ab = abg.map(a => ({ buchung_id: ++nr, datum: tag(a.i), art: a.art || 'verkauf', stueck: a.stueck, brutto: a.brutto ?? a.netto, netto: a.netto, gebuehren: a.gebuehren || 0, steuern: a.steuern || 0 }));
  const rest = n - ab.reduce((s, a) => s + a.stueck, 0);
  return { id: ++nr, depot, isin, datum: tag(i), herkunft, stueck: n, rest, einstand, einstand_offen: false, erloes_offen: false, gebuehren, steuern: 0,
    abgaenge: ab, ertraege: ert.map(e => ({ buchung_id: ++nr, datum: tag(e.i), typ: e.typ || 'dividende', brutto: e.brutto ?? e.netto, netto: e.netto })) };
}
// Kurs je Papier: bis Tag 200 der erste Wert, danach der zweite
function depot(tranchen, kurse = {}) {
  const k = {};
  for (const t of tranchen) if (!k[t.isin]) { const [a, b] = kurse[t.isin] || [10, 12]; k[t.isin] = TAGE.map((_, i) => i < 200 ? a : b); }
  return kurseErgaenzen({ tage: TAGE, stand: TAGE[TAGE.length - 1], kurse: k, index: {}, tranchen, papiere: {} });
}
const SEIT = { von: null, bis: TAGE[TAGE.length - 1] };
const zahlen = (D, ZR = SEIT) => kopfzahlen(DepotEngine(D), D.tranchen, { von: ZR.von, bis: ZR.bis || D.stand });
// Wert − Anfang − netto eingezahlt = Gewinn, die Teile ergeben ihn, und er ist der Gewinn des Rechenkerns nach Steuern mit Erträgen
function gehtAuf(E, D, ts, ZR, was, tol = 0.01) {
  const z = kopfzahlen(E, ts, ZR), { rs } = berechne(E, { ...D, tranchen: ts }, { von: ZR.von, bis: ZR.bis, steuer: true, div: true, index: null });
  nah(z.gewinn, E.gruppe(rs).gewinn, was + ' Gewinn wie Rechenkern', tol);
  nah(z.wert - z.anfang - z.netto, z.gewinn, was + ' Gleichung', tol);
  nah(Object.values(z.teile).reduce((a, b) => a + b, 0), z.gewinn, was + ' Zerlegung', tol);
  return z;
}

test('Umschichten: netto eingezahlt bleibt beim ersten Kauf', () => {
  const D = depot([
    tr('A', 0, 100, 1000, { abg: [{ i: 50, stueck: 100, netto: 1100 }] }),
    tr('B', 50, 110, 1100, { abg: [{ i: 120, stueck: 110, netto: 1300 }] }),
    tr('C', 130, 100, 1300)]);
  const z = zahlen(D);
  nah(z.netto, 1000, 'netto eingezahlt');
  nah(z.wert, 1200, 'Wert'); nah(z.gewinn, 200, 'Gewinn');
});

test('Einlieferung zählt mit ihrem Einstand, Auslieferung geht hinaus', () => {
  const D = depot([tr('A', 0, 100, 1000), tr('B', 60, 50, 500, { herkunft: 'einlieferung', abg: [{ i: 300, stueck: 50, netto: 600, art: 'auslieferung' }] })]);
  const z = zahlen(D);
  nah(z.eingeliefert, 500, 'eingeliefert'); nah(z.netto, 900, 'netto: 1000 + 500 − 600');
  nah(z.gewinn, 1200 - 900, 'Gewinn');
});

test('Ausgezahlte Erträge mindern das Eingezahlte; mehr entnommen als eingezahlt wird negativ', () => {
  const D = depot([tr('A', 0, 100, 1000, { ert: [{ i: 30, brutto: 80, netto: 60 }], abg: [{ i: 250, stueck: 100, netto: 1150 }] })]);
  const z = zahlen(D);
  nah(z.netto, 1000 - 60 - 1150, 'netto'); nah(z.wert, 0, 'Wert'); nah(z.gewinn, 210, 'Gewinn');
  nah(z.teile.ertraege, 60, 'Erträge nach Steuer'); nah(z.ertraegeBrutto, 80, 'brutto');
});

test('Zerlegung: Gebühren und Steuern einmal, Steuer auf Erträge nur in den Erträgen', () => {
  const D = depot([tr('A', 0, 100, 1010, { gebuehren: 10, abg: [{ i: 250, stueck: 40, brutto: 480, gebuehren: 5, steuern: 20, netto: 455 }],
    ert: [{ i: 30, brutto: 50, netto: 37 }, { i: 400, typ: 'vorabpauschale', brutto: 0, netto: -3 }] })]);
  const z = zahlen(D), t = z.teile;
  nah(t.kurs, 60 * 12 - 600, 'Kursgewinn gehaltener Stücke ohne Kaufgebühr');
  nah(t.verkauf, 480 - 400, 'Gewinn aus dem Verkauf vor Kosten');
  nah(t.ertraege, 37, 'Erträge nach Steuer');
  nah(t.kosten, -(10 + 5 + 20 + 3), 'Gebühren und Steuern');
  nah(t.kurs + t.verkauf + t.ertraege + t.kosten, z.gewinn, 'Summe');
});

test('Zeitraum: Wert zu Beginn steht für sich, netto eingezahlt nur im Zeitraum', () => {
  const D = depot([tr('A', 0, 100, 1000), tr('B', 250, 10, 300)], { A: [10, 12], B: [30, 30] });
  const z = zahlen(D, { von: tag(220), bis: D.stand });
  nah(z.anfang, 1200, 'Anfang zum Kurs vor dem Beginn'); nah(z.netto, 300, 'netto im Zeitraum'); nah(z.gewinn, 0, 'Gewinn');
});

test('Verlauf des Eingezahlten: Stufen, Endwert = netto eingezahlt', () => {
  const D = depot([tr('A', 0, 100, 1000, { abg: [{ i: 50, stueck: 100, netto: 800 }] }), tr('B', 60, 150, 1500)]);
  const z = zahlen(D), reihe = z.amTag(TAGE);
  assert.deepEqual(z.stufen.map(([d]) => d), [tag(0), tag(50), tag(60)]);
  nah(reihe[0], 1000, 'Tag 0'); nah(reihe[55], 200, 'nach dem Verkauf'); nah(reihe[60], 1700, 'Tag 60'); nah(reihe.at(-1), z.netto, 'Ende');
});

// Übertrag zwischen eigenen Depots, wie der Server ihn liefert (tests/test_uebertrag.py): Die Käufe gehen mit ihrem Kaufpreis aus d1
// hinaus und kommen damit am selben Tag in d2 an. kaeufe: [[Tag, Stück, Kaufpreis, Gebühr]]
function uebertrag(i, kaeufe = [[0, 100, 1000, 0]], bewegt = k => k[1]) {
  const id = ++nr, alt = [], neu = [];
  for (const k of kaeufe) {
    const [t, n, ct, gebuehren] = k, m = bewegt(k), wert = ct * m / n, geb = (gebuehren || 0) * m / n;
    const a = tr('A', t, n, ct, { gebuehren, abg: [{ i, stueck: m, netto: wert, brutto: wert - geb, gebuehren: -geb, art: 'auslieferung' }] });
    Object.assign(a.abgaenge[0], { buchung_id: id, uebertrag: id, uebertrag_wert: wert, kaufgebuehren: geb });
    alt.push({ ...a, kaufdatum: tag(t) });
    neu.push({ ...tr('A', i, m, wert, { gebuehren: geb, depot: 'd2', herkunft: 'einlieferung' }), uebertrag: id, uebertrag_wert: wert, seit: tag(t), kaufdatum: tag(t), eingang: tag(i) });
  }
  return [...alt, ...neu];
}
test('Übertrag zwischen eigenen Depots: weder Ein- noch Auszahlung, in der Kopfzahl und im Verlauf', () => {
  const ts = uebertrag(300), D = depot(ts), E = DepotEngine(D), z = gehtAuf(E, D, ts, SEIT, 'Übertrag'), reihe = z.amTag(TAGE);
  nah(z.netto, 1000, 'netto'); nah(z.gewinn, 200, 'Gewinn'); nah(z.g.einsatz, 1000, 'Kaufpreis zählt einmal'); nah(z.g.rendite, 0.2, 'Rendite');
  for (let i = 0; i < TAGE.length; i++) nah(reihe[i], 1000, `Verlauf am Tag ${i}`);
  nah(z.eingeliefert, 0, 'kein Effekteneingang von außen');
});
test('Übertrag: jede Zahl über beide Depots ist die des Kaufs ohne Übertrag, in jedem Zeitraum', () => {
  const kaeufe = [[0, 60, 605, 5], [150, 40, 420, 0]], ohne = kaeufe.map(([t, n, ct, gebuehren]) => tr('A', t, n, ct, { gebuehren }));
  for (const bewegt of [k => k[1], k => k[1] / 2]) for (const [von, bis] of [[null, 899], [100, 899], [100, 250], [250, 350], [250, 299], [301, 899], [300, 300], [160, 300]]) {
    const index = { X: TAGE.map((_, i) => 100 + i / 10) }, ZR = { von: von && tag(von), bis: tag(bis) }, was = `${von}–${bis}`;
    const [a, b] = [uebertrag(300, kaeufe, bewegt), ohne].map(ts => { const D = { ...depot(ts), index }, E = DepotEngine(D); return { z: gehtAuf(E, D, ts, ZR, was), E, D, ts, ZR }; });
    for (const k of ['wert', 'gewinn', 'anfang', 'netto', 'eingeliefert']) nah(a.z[k], b.z[k], `${was} ${k}`);
    for (const k of Object.keys(b.z.teile)) nah(a.z.teile[k], b.z.teile[k], `${was} Teil ${k}`);
    nah(a.z.g.einsatz, b.z.g.einsatz, was + ' Einsatz'); nah(a.E.pa(a.z.g), b.E.pa(b.z.g), was + ' pro Jahr', 1e-6);
    const [i, j] = [a, b].map(({ E, D, ts, ZR }) => ggIndex(kopfzahlen(E, ts, ZR, 'X').g));
    nah(i.index, j.index, was + ' Index'); nah(i.diff, j.diff, was + ' gegen Index');
    const [m, n] = [a, b].map(({ E, D, ts, ZR }) => jahresRenditen(E, ts, ZR, D.stand));
    m.jahre.forEach((x, y) => { nah(x.rendite, n.jahre[y].rendite, was + ' Jahr ' + x.jahr, 1e-6); assert.equal(x.voll, n.jahre[y].voll, was); });
  }
});
test('Übertrag: der einzelne Kauf im neuen Depot läuft seit seinem Kauf, im alten bleibt kein Gewinn', () => {
  const ts = uebertrag(300), D = { ...depot(ts), index: { X: TAGE.map((_, i) => i < 200 ? 100 : 110) } }, E = DepotEngine(D);
  const { rs: [alt, neu] } = berechne(E, D, { bis: D.stand, steuer: true, div: true, index: 'X' });
  nah(neu.gewinn, 200, 'neu'); nah(neu.idx.gewinn, 100, 'Index neu'); assert.equal(neu.start, tag(0)); assert.equal(neu.t, ts[1]);
  nah(alt.gewinn, 0, 'alt'); nah(alt.idx.gewinn, 0, 'Index alt');
  const vorher = berechne(E, D, { bis: tag(299), steuer: true, div: true });
  assert.equal(vorher.rs.length, 1, 'vor dem Eingang gibt es ihn im neuen Depot nicht'); nah(vorher.rs[0].gewinn, 200, 'alt bis dahin');
});
test('Kein Übertrag (keine Marke des Servers): Ausgang und Eingang zählen für sich', () => {
  const ts = [tr('A', 0, 100, 1000, { abg: [{ i: 300, stueck: 100, netto: 1200, art: 'auslieferung' }] }), tr('A', 302, 100, 1200, { herkunft: 'einlieferung', depot: 'd2' })];
  const z = zahlen(depot(ts)), reihe = z.amTag(TAGE);
  nah(reihe[301], -200, 'Auslieferung ist eine Auszahlung'); nah(z.eingeliefert, 1200, 'Effekteneingang von außen');
});
test('Übertrag im einzelnen Depot: Ausgang und Eingang dieses Depots, im Zeitraum zum Wert zu dessen Beginn', () => {
  const ts = uebertrag(300), D = depot(ts), nur = i => ({ ...D, tranchen: [ts[i]] }), ab = { von: tag(250), bis: D.stand };
  nah(zahlen(nur(1)).netto, 1000, 'Zieldepot'); nah(zahlen(nur(1)).eingeliefert, 1000, 'dort ein Eingang'); nah(zahlen(nur(0)).netto, 0, 'Quelldepot gibt ihn ab');
  for (const i of [0, 1]) gehtAuf(DepotEngine(nur(i)), nur(i), [ts[i]], ab, 'Depot ' + i);
  const [alt, neu] = [0, 1].map(i => kopfzahlen(DepotEngine(nur(i)), [ts[i]], ab));
  nah(alt.anfang, 1200, 'alt zu Beginn'); nah(alt.netto, -1200, 'alt hinaus'); nah(neu.anfang, 0, 'neu zu Beginn'); nah(neu.netto, 1200, 'neu herein'); nah(neu.gewinn, 0, 'Kurs unverändert');
});

test('Gleichung und Zerlegung an mehreren Mustern und Zeiträumen', () => {
  const muster = [
    [tr('A', 0, 100, 1005, { gebuehren: 5, abg: [{ i: 50, stueck: 40, netto: 450, brutto: 480, gebuehren: 5, steuern: 25 }], ert: [{ i: 30, brutto: 30, netto: 22 }, { i: 300, brutto: 30, netto: 22 }] }),
      tr('B', 60, 50, 700, { herkunft: 'einlieferung', abg: [{ i: 260, stueck: 50, netto: 600, art: 'auslieferung' }] }),
      tr('C', 210, 20, 230, { ert: [{ i: 230, typ: 'vorabpauschale', brutto: 0, netto: -5 }] })],
    [tr('A', 0, 10, 100, { abg: [{ i: 10, stueck: 10, netto: 90 }] }), tr('A', 10, 10, 90, { abg: [{ i: 20, stueck: 10, netto: 80 }] }),
      tr('A', 20, 10, 80, { abg: [{ i: 250, stueck: 10, netto: 130 }] })]];
  for (const ts of muster) {
    const D = depot(ts), E = DepotEngine(D);
    for (const ZR of [SEIT, { von: tag(100), bis: D.stand }, { von: tag(250), bis: tag(500) }, { von: '2025-01-01', bis: '2025-12-31' }]) gehtAuf(E, D, ts, { von: ZR.von, bis: ZR.bis || D.stand }, ZR.von || 'seit Kauf');
  }
});

test('Rendite je Kalenderjahr: volle Jahre geometrisch gemittelt, angebrochene einzeln', () => {
  // Kauf am 1.1.2024: 2024 Kurs 10 → 12, 2025: 12 → 15 ab Tag 600, 2026 (laufend, bis zum Stand) unverändert
  const ts = [tr('A', 0, 100, 1000)], D = depot(ts), kurse = D.kurse.A;
  for (let i = 600; i < TAGE.length; i++) kurse[i] = 15;
  const E = DepotEngine(D), j = jahresRenditen(E, ts, SEIT, D.stand);
  assert.deepEqual(j.jahre.map(x => [x.jahr, x.voll]), [[2024, true], [2025, true], [2026, false]]);
  nah(j.jahre[0].rendite, 0.2, '2024', 1e-6);
  nah(j.jahre[1].rendite, 0.25, '2025 (Kurs 15 ab dem 23.08.2025)', 1e-6);
  nah(j.jahre[2].rendite, 0, '2026 seit 1.1.', 1e-6);
  assert.equal(j.voll, 2);
  nah(j.mittel, Math.sqrt(1.2 * 1.25) - 1, 'geometrisches Mittel der vollen Jahre', 1e-6);
  assert.ok(j.jahre[2].laufend && j.jahre[2].seit11);
  // Wert über die Jahre verkettet = Gesamtergebnis
  const kette = j.jahre.reduce((p, x) => p * (1 + x.rendite), 1);
  nah(kette, 1500 / 1000, 'verkettet', 1e-6);
});

test('Rendite je Kalenderjahr: ohne volles Jahr kein Mittel', () => {
  const ts = [tr('A', 400, 100, 1000)], D = depot(ts), j = jahresRenditen(DepotEngine(D), ts, SEIT, D.stand);
  assert.equal(j.mittel, null); assert.equal(j.voll, 0);
  assert.ok(j.jahre.every(x => !x.voll));
});

test('Musterdepot: Gleichung und Zerlegung im Ganzen und je Depot, in jedem Zeitraum', () => {
  const D = referenz().fifo, E = DepotEngine(D), ts = D.tranchen.filter(t => t.einstand != null && !t.einstand_offen && !t.erloes_offen);
  for (const z of ['seit', 'lj', '1j', '3j', 'j2024', 'j2023']) {
    const ZR = E.zeitraum(z);
    for (const d of [null, ...new Set(ts.map(t => t.depot))]) gehtAuf(E, D, d ? ts.filter(t => t.depot === d) : ts, { von: ZR.von, bis: ZR.bis }, `${z} ${d || 'alle'}`, 0.02);
  }
  // Kalenderjahre verkettet ergeben über die vollen Jahre ein endliches Mittel
  const j = jahresRenditen(E, ts, E.zeitraum('seit'), D.stand);
  assert.ok(j.jahre.length >= 2 && j.jahre.every(x => x.rendite == null || isFinite(x.rendite)));
});

test('Umschichten nach dem letzten Kurstag: der Kauf zählt wie der Verkauf', () => {
  // Kurse bis Tag 10; am Tag 13 A für 1.000 € verkauft und B für 1.000 € gekauft. Der Server legt den Stand auf Tag 13 und führt den Kurs fort
  const ts = [tr('A', 0, 100, 1000, { abg: [{ i: 13, stueck: 100, netto: 1000 }] }), tr('B', 13, 100, 1000)];
  const D = { ...depot(ts), tage: TAGE.slice(0, 14), stand: tag(13), kursstand: { A: { datum: tag(10) }, B: { datum: tag(9) } } };
  const z = zahlen(D);
  nah(z.wert, 1000, 'Wert'); nah(z.netto, 1000, 'netto eingezahlt'); nah(z.gewinn, 0, 'Gewinn');
  assert.equal(kurseVom(D, null), tag(10), 'die Kurse sind von Tag 10, nicht vom Stand');
  assert.equal(kurseVom(D, tag(11), D.stand), tag(11), 'laut Status');
  assert.equal(kurseVom(D, tag(11), tag(5)), tag(5), 'Zeitraum endet vorher');
  assert.equal(kurseVom({ ...D, kursstand: {} }, null, D.stand), null, 'ohne Kurse kein Tag');
});

// Depot über mehrere Jahre mit Kursstufen: kurse = {isin: [[ab Datum, Kurs], …]}, Stand frei; tage lückenlos ab 2019-12-31
function mehrjahre(stand, tranchen, stufen) {
  const tage = [];
  for (let d = Date.UTC(2019, 11, 31); d <= Date.parse(stand); d += 864e5) tage.push(new Date(d).toISOString().slice(0, 10));
  const kurse = {};
  for (const [isin, st] of Object.entries(stufen)) kurse[isin] = tage.map(t => { let k = null; for (const [ab, v] of st) if (ab <= t) k = v; return k; });
  return kurseErgaenzen({ tage, stand, kurse, index: {}, tranchen, papiere: {} });
}
const kauf = (isin, datum, stueck, einstand, abg = [], ert = []) => ({ id: ++nr, depot: 'd1', isin, datum, herkunft: 'kauf', stueck, rest: stueck - abg.reduce((s, a) => s + a[1], 0), einstand,
  einstand_offen: false, erloes_offen: false, gebuehren: 0, steuern: 0, abgaenge: abg.map(([d, n, netto]) => ({ buchung_id: ++nr, datum: d, art: 'verkauf', stueck: n, brutto: netto, netto, gebuehren: 0, steuern: 0 })),
  ertraege: ert.map(([d, netto, typ]) => ({ buchung_id: ++nr, datum: d, typ: typ || 'dividende', brutto: netto, netto })) });
const jahreVon = (D, bis) => jahresRenditen(DepotEngine(D), D.tranchen, { von: null, bis: bis || D.stand }, D.stand);
const je = j => Object.fromEntries(j.jahre.map(x => [x.jahr, x]));

test('Totalverlust ist −100 %, auch mit einem Rest von Centbeträgen und im laufenden Jahr', () => {
  // 1.000 € Einsatz: 2023 10 → 15, 2024 unverändert, 2025 wertlos ausgebucht
  const K = { A: [['2022-12-31', 10], ['2023-06-01', 15]] };
  for (const [was, stand, abg] of [['wertlos', '2026-02-01', ['2025-06-02', 100, 0]], ['0,30 € Mitte Januar', '2026-02-01', ['2025-01-15', 100, 0.3]],
    ['wertlos im laufenden Jahr', '2025-08-01', ['2025-06-02', 100, 0]]]) {
    const j = jahreVon(mehrjahre(stand, [kauf('A', '2023-01-01', 100, 1000, [abg])], K));
    nah(je(j)[2023].rendite, 0.5, was + ' 2023', 1e-6); nah(je(j)[2024].rendite, 0, was + ' 2024', 1e-6);
    nah(je(j)[2025].rendite, -1, was + ' 2025', 3e-4);
    nah(j.mittel, -1, was + ' pro Jahr', 1e-9);
    assert.equal(j.total, 2025, was);
  }
});

test('Totalverlust in einem Papier, danach neues Geld mit Gewinn im Ganzen: Mittel der übrigen Jahre, der Verlust ist genannt', () => {
  // 2021: 100 € verloren. 2022 und 2023: 10.000 € → 11.000 € → 12.100 €; zusammen +2.000 €
  const D = mehrjahre('2024-01-10', [kauf('A', '2021-01-01', 10, 100, [['2021-05-03', 10, 0]]), kauf('B', '2022-01-01', 100, 10000)],
    { A: [['2020-12-31', 10]], B: [['2021-12-31', 100], ['2022-07-01', 110], ['2023-07-01', 121]] });
  const j = jahreVon(D);
  nah(je(j)[2021].rendite, -1, '2021', 1e-9); nah(j.mittel, 0.1, 'Mittel 2022 und 2023', 1e-6);
  assert.equal(j.total, 2021); assert.equal(j.voll, 2);
  // dasselbe mit 20.000 € Verlust 2021: im Ganzen ein Verlust, also kein Plus
  D.tranchen[0].einstand = 20000;
  nah(jahreVon(D).mittel, -1, 'Verlust im Ganzen', 1e-9);
});

test('Kurze Zeiträume haben eine Rendite: das Ergebnis selbst, nicht hochgerechnet', () => {
  for (const [tage, faktor] of [[0, 0.99], [1, 0.96], [2, 0.9], [3, 1.1], [7, 1.2]]) {
    const stand = new Date(Date.UTC(2025, 2, 3 + tage)).toISOString().slice(0, 10);
    const j = jahreVon(mehrjahre(stand, [kauf('A', '2025-03-03', 100, 1000)], { A: [['2025-03-03', tage ? 10 : 10 * faktor], ...(tage ? [[stand, 10 * faktor]] : [])] }));
    nah(je(j)[2025].rendite, faktor - 1, `${faktor} nach ${tage} Tagen`, 1e-9);
    assert.equal(j.mittel, null);
  }
});

test('Volles Jahr nur mit Bestand am 1.1. oder Kauf an diesem Tag', () => {
  // Anfang 2020 gekauft und verkauft, neuer Kauf am 2.12.2024, +10 % bis Silvester, 2025 +20 %
  const D = mehrjahre('2026-01-10', [kauf('A', '2020-01-10', 100, 1000, [['2020-03-02', 100, 1000]]), kauf('A', '2024-12-02', 100, 1000)],
    { A: [['2019-12-31', 10], ['2024-12-20', 11], ['2025-06-02', 13.2]] });
  const j = jahreVon(D, '2024-12-31');
  assert.equal(j.mittel, null); assert.equal(j.voll, 0);
  assert.deepEqual([je(j)[2024].voll, je(j)[2024].seit11, je(j)[2024].von], [false, false, '2024-12-02']);
  nah(je(j)[2024].rendite, 0.1, 'Dezember 2024', 1e-9);
  const k = jahreVon(D);
  assert.equal(k.voll, 1); nah(k.mittel, 0.2, 'nur 2025 ist voll', 1e-6);
});

test('Dividende nach dem Verkauf streckt den Zeitraum nicht und macht kein volles Jahr', () => {
  // A 2024 ganz verkauft, Dividende von 5 € im Januar 2025; B am 2.12.2025 für 1.000 €, am 31.12.2025 1.100 € wert. Die 5 € mindern
  // das neue Geld: 1.100 / 995
  const D = mehrjahre('2025-12-31', [kauf('A', '2024-02-01', 100, 1000, [['2024-11-04', 100, 1000]], [['2025-01-15', 5]]), kauf('B', '2025-12-02', 100, 1000)],
    { A: [['2024-01-01', 10]], B: [['2025-12-02', 10], ['2025-12-30', 11]] });
  const j = jahreVon(D);
  nah(je(j)[2025].rendite, 1100 / 995 - 1, '2025', 1e-9); assert.equal(je(j)[2025].voll, false);
  // nur der Ertrag, kein Geld im Depot: keine Rendite
  const nur = jahreVon({ ...D, tranchen: [D.tranchen[0]] });
  assert.equal(je(nur)[2025].rendite, null);
});

test('Gebühr, Steuer und Thesaurierung an einem Papier zählen zu Gebühren und Steuern, nicht zu den Dividenden', () => {
  const D = depot([tr('A', 0, 100, 1000, { ert: [{ i: 30, brutto: 80, netto: 60 }, { i: 40, netto: -20, typ: 'gebuehr' }, { i: 50, brutto: 0, netto: -7, typ: 'steuer' },
    { i: 60, brutto: 0, netto: -3, typ: 'thesaurierung' }, { i: 70, brutto: 0, netto: -5, typ: 'vorabpauschale' }, { i: 80, brutto: 0, netto: 12, typ: 'steuer' }] })]);
  const z = gehtAuf(DepotEngine(D), D, D.tranchen, SEIT, 'Kosten am Papier');
  nah(z.teile.ertraege, 60, 'Dividenden');                    // vorher 60 − 20 − 7 − 3 + 12 = 42
  nah(z.teile.kosten, -20 - 7 - 3 - 5 + 12, 'Gebühren und Steuern');
  nah(z.ertraegeBrutto, 80, 'vor Steuer');
  nah(z.gewinn, 200 + 60 - 23, 'Gewinn bleibt');
});

test('Rechenkern mit festen Handzahlen: 1.000 € auf 0 € sind −100 %, −4 % an einem Tag sind −4 %', () => {
  for (const [stand, ende, rendite] of [['2024-01-01', 0, -1], ['2023-01-02', 9.6, -0.04], ['2024-01-01', 11, 0.1]]) {
    const D = mehrjahre(stand, [kauf('A', '2023-01-01', 100, 1000, ende ? [] : [[stand, 100, 0]])], { A: [['2023-01-01', 10], [stand, ende || 10]] });
    const z = kopfzahlen(DepotEngine(D), D.tranchen, { von: null, bis: stand });
    nah(z.gewinn, 1000 * rendite, `Gewinn bis ${stand}`, 1e-9); nah(z.g.rendite, rendite, `Rendite bis ${stand}`, 1e-12);
  }
});

test('Alte Kurse: nur Papiere im Bestand, der älteste zuerst', () => {
  const ts = [tr('A', 0, 10, 100), tr('B', 0, 10, 100), tr('C', 0, 10, 100, { abg: [{ i: 5, stueck: 10, netto: 120 }] }), tr('N', 0, 10, 100)];
  const alt = i => ({ datum: tag(i), quelle: 'hand', veraltet: true });
  const D = { ...depot(ts), kursstand: { A: alt(7), B: alt(3), C: alt(1), N: { datum: tag(400), quelle: 'beleg', veraltet: false } } };
  assert.deepEqual(alteKurse(D), [{ isin: 'B', datum: tag(3) }, { isin: 'A', datum: tag(7) }]);
  assert.deepEqual(alteKurse({ ...D, kursstand: {} }), []);
});
