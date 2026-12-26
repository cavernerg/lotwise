// Vergleich mit dem Index (engine.js je Kauf, rechnen.js für Gruppen und Summen), alle Zahlen von Hand gerechnet.
import test from 'node:test';
import assert from 'node:assert/strict';
import { DepotEngine } from '../../oberflaeche/js/engine.js';
import { berechne, ggIndex, gruppe } from '../../oberflaeche/js/rechnen.js';

const nah = (ist, soll, was) => assert.ok(ist != null && Math.abs(ist - soll) <= 0.005, `${was}: ${ist} statt ${soll}`);
const TAGE = ['2024-01-02', '2024-02-01', '2024-03-01', '2024-04-01'];
const t = (id, datum, einstand, stueck, abg = []) => ({ id, isin: 'A', datum, einstand, stueck, rest: stueck - abg.reduce((s, a) => s + a.stueck, 0), einstand_offen: false, erloes_offen: false, gebuehren: 0, steuern: 0, abgaenge: abg, ertraege: [] });
const ab = (datum, stueck, netto) => ({ datum, stueck, brutto: netto, netto, gebuehren: 0, steuern: 0 });
function rechne(tranchen, kurs, index, zr = {}) {
  const D = { tage: TAGE, stand: TAGE.at(-1), kurse: { A: kurs }, index: { I: index }, tranchen };
  const E = DepotEngine(D);
  return { E, rs: berechne(E, D, { von: zr.von || null, bis: zr.bis || D.stand, steuer: true, div: true, index: 'I' }).rs };
}

test('Zwei Käufe, ein Teilverkauf, ein fehlender Indexkurs', () => {
  // Kauf 1 (2.1.): 10 Stück für 1.000 €, kein Indexkurs. Heute 10 × 150 = 1.500 €, Gewinn 500 €.
  // Kauf 2 (1.2.): 10 Stück für 1.200 €, Index 50. Am 1.3. 4 Stück für 560 € verkauft (Index 60), heute 6 × 150 = 900 € (Index 55).
  //   Gewinn: 560 + 900 − 1.200 = 260 €
  //   Im Index: 1.200 / 50 = 24 Anteile; 4/10 davon verkauft: 9,6 × 60 = 576 €, Rest 14,4 × 55 = 792 €; Gewinn 576 + 792 − 1.200 = 168 €
  const { E, rs } = rechne([t(1, TAGE[0], 1000, 10), t(2, TAGE[1], 1200, 10, [ab(TAGE[2], 4, 560)])], [100, 120, 140, 150], [null, 50, 60, 55]);
  assert.equal(rs[0].idx, null, 'Kauf 1 ohne Vergleich');
  nah(rs[1].gewinn, 260, 'Gewinn Kauf 2'); nah(rs[1].idx.gewinn, 168, 'Kauf 2 im Index');
  const v = ggIndex(gruppe(E, rs));
  nah(v.diff, 92, 'ggü. Index: 260 − 168'); nah(v.gewinn, 260, 'Gewinn der vergleichbaren Käufe'); nah(v.index, 168, 'im Index');
  assert.deepEqual([v.n, v.fehlt], [1, 1]);
  nah(gruppe(E, rs).gewinn, 760, 'Gewinn beider Käufe');
  nah(ggIndex(rs[1]).diff, 92, 'einzelner Kauf'); assert.equal(ggIndex(rs[0]), null); assert.equal(ggIndex(gruppe(E, [rs[0]])), null);
});

test('Beide Käufe mit je 1.000 € Gewinn, nur einer mit Indexkurs, Index unverändert: 1.000 €', () => {
  const { E, rs } = rechne([t(1, TAGE[0], 1000, 10), t(2, TAGE[1], 1000, 10)], [100, 100, 100, 200], [null, 50, 50, 50]);
  const g = gruppe(E, rs);
  nah(ggIndex(g).diff, 1000, 'ggü. Index');
  nah(g.gewinn - g.idx.gewinn, 2000, 'der bloße Abzug der Summen (früher) zählt den Gewinn von Kauf 1 als Vorsprung');
});

test('Alle vergleichbar: Summe der einzelnen Unterschiede; im Zeitraum ab dem Schlusskurs davor', () => {
  // Kauf 1: 1.000 € bei Index 40 → 25 Anteile × 55 = 1.375 €, Gewinn im Index 375 €; selbst 1.500 − 1.000 = 500 €: +125 €
  // Kauf 2: 1.200 € bei Index 50 → 24 × 55 = 1.320 €, 120 €; selbst 1.500 − 1.200 = 300 €: +180 €
  const ts = [t(1, TAGE[0], 1000, 10), t(2, TAGE[1], 1200, 10)], kurs = [100, 120, 140, 150], idx = [40, 50, 60, 55];
  const a = rechne(ts, kurs, idx), v = ggIndex(gruppe(a.E, a.rs));
  nah(v.diff, 305, '125 + 180'); assert.equal(v.fehlt, 0);
  // ab 1.3.: Beginn zum Schluss vom 1.2.: 20 × 120 = 2.400 €, Index 50 → 48 Anteile × 55 = 2.640 €, 240 €; selbst 3.000 − 2.400 = 600 €
  const b = rechne(ts, kurs, idx, { von: '2024-03-01' });
  nah(ggIndex(gruppe(b.E, b.rs)).diff, 360, '600 − 240');
});
