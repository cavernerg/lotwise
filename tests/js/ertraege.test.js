// Erträge: dieselbe Abgrenzung auf der Seite „Erträge“ und in der Übersicht. Sachwerte sind kein Geld, Spesen keine Steuern, eine
// Kapitalrückzahlung ist ein eigener Posten. Alle Sollzahlen von Hand gerechnet.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { OBERFLAECHE } from './helfer.js';
import { DepotEngine } from '../../oberflaeche/js/engine.js';
import { zahlungsJahre } from '../../oberflaeche/js/ui/jahresbild.js';
import { belegeOhne, berechne, ertragJahre, kopfzahlen, kurseErgaenzen, zahlungen } from '../../oberflaeche/js/rechnen.js';

const nah = (ist, soll, was) => assert.ok(Math.abs(ist - soll) <= 0.005, `${was}: ${ist} statt ${soll}`);
const TAGE = ['2025-01-02', '2025-03-03', '2025-06-02', '2025-12-30'];
let nr = 0;
const ertrag = (typ, brutto, netto, gebuehren = 0, o = {}) => ({ buchung_id: ++nr, datum: '2025-06-02', typ, brutto, netto, gebuehren, ...o });
const kauf = (isin, stueck, einstand, ertraege = [], o = {}) => ({ id: ++nr, buchung_id: nr, depot: 'e', isin, datum: '2025-01-02', herkunft: 'kauf', stueck, rest: stueck, einstand,
  einstand_offen: false, erloes_offen: false, gebuehren: 0, steuern: 0, abgaenge: [], ertraege, ...o });
function rechne(tranchen, kurse) {
  const D = kurseErgaenzen({ tage: TAGE, stand: TAGE.at(-1), tranchen, kurse, papiere: {}, index: {} }), E = DepotEngine(D), ZR = { von: null, bis: D.stand };
  const { rs } = berechne(E, D, { ...ZR, steuer: true, div: true }), z = kopfzahlen(E, tranchen, ZR);
  nah(Object.values(z.teile).reduce((a, b) => a + b, 0), z.gewinn, 'Teile = Gewinn');
  return { z, rs, j: ertragJahre(rs) };
}

test('Dividende mit Spesen, Vorabpauschale, Kapitalrückzahlung: 50 € Steuern, 10 € Spesen, 270 € ausgezahlt wie in der Übersicht', () => {
  const { z, j: [[jahr, a]] } = rechne([kauf('A', 100, 10000, [ertrag('dividende', 100, 70, 10), ertrag('vorabpauschale', 0, -30), ertrag('kapitalrueckzahlung', 200, 200)])], { A: [100, 100, 100, 100] });
  assert.equal(jahr, '2025');
  nah(a.b, 300, 'brutto'); nah(a.st, 50, 'Steuern'); nah(a.sp, 10, 'Spesen'); nah(a.n, 270, 'ausgezahlt'); nah(a.extra, 30, 'ohne Auszahlung'); nah(a.rueck, 200, 'Rückzahlung');
  nah(a.b - a.st - a.sp + a.extra, a.n, 'geht auf'); assert.equal(a.z, 2);
  nah(z.teile.ertraege, 70, 'Dividenden und Zinsen'); nah(z.teile.rueck, 200, 'Kapitalrückzahlung'); nah(z.teile.ertraege + z.teile.rueck, a.n, 'beide Seiten gleich');
  nah(z.gewinn, 240, 'Gewinn');
});

test('Abspaltung: kein Geld, keine Dividende, eigener Posten; der Gewinn bleibt 0', () => {
  const { z, j } = rechne([kauf('A', 100, 10000, [ertrag('sachdividende', 2000, 1900, 0, { aus: 'abspaltung' })]), kauf('B', 100, 2000, [], { datum: '2025-06-02', herkunft: 'abspaltung' })],
    { A: [100, 100, 80, 80], B: [20, 20, 20, 20] });
  nah(j[0][1].n, 0, 'ausgezahlt'); nah(j[0][1].b, 0, 'brutto'); nah(j[0][1].sach, 2000, 'Sachwert'); nah(j[0][1].st, 100, 'Steuer darauf'); assert.equal(j[0][1].z, 0);
  nah(z.teile.ertraege, 0, 'Dividenden'); nah(z.teile.sach, 2000, 'Sachwert'); nah(z.teile.kosten, -100, 'Steuer'); nah(z.teile.kurs, -2000, 'Kurs'); nah(z.gewinn, -100, 'Gewinn');
  assert.deepEqual(z.sachAus, ['abspaltung']);
});

test('Gebühr zum Papier ist Spesen, Steuererstattung mindert die Steuern; eine Buchung über zwei Käufe ist eine Zahlung', () => {
  const g = ertrag('gebuehr', -5, -5, 5), s = ertrag('steuer', 0, 12), d = ertrag('dividende', 50, 50);
  const { z, j: [[, a]] } = rechne([kauf('A', 100, 1000, [g, s, d]), kauf('A', 100, 1000, [d])], { A: [10, 10, 10, 10] });
  nah(a.sp, 5, 'Spesen'); nah(a.st, -12, 'Steuern'); nah(a.n, 100, 'ausgezahlt'); assert.equal(a.z, 1);
  nah(z.teile.kosten, 7, 'Kosten'); assert.equal('sach' in z.teile || 'rueck' in z.teile, false);
});

test('die Rechnung der Seite geht auf: vor Steuern minus Steuern minus Spesen der Zahlungen ist ausgezahlt', () => {
  const { rs } = rechne([kauf('A', 100, 10000, [ertrag('dividende', 100, 70, 10), ertrag('vorabpauschale', 0, -30), ertrag('kapitalrueckzahlung', 200, 200), ertrag('gebuehr', -5, -5, 5),
    ertrag('zins', 33.33, 24.54, 0.01, { datum: '2025-12-30' })])], { A: [100, 100, 100, 100] });
  const [[, a]] = zahlungsJahre(rs);
  nah(a.stZ, 28.78, 'Steuern der Zahlungen'); nah(a.spZ, 10.01, 'Spesen der Zahlungen'); nah(a.extra, 35, 'ohne Auszahlung');
  assert.ok(Math.abs(a.b - a.stZ - a.spZ - a.n) < 1e-9);
});

test('eine Zahlung über zwei Käufe ist eine Zeile, die jüngste zuerst; der Beleg steht einmal da', () => {
  const d = ertrag('dividende', 50, 40, 0, { beleg: 'dok/7', ohne_beleg: false }), o = ertrag('dividende', 10, 10, 0, { datum: '2025-12-30', beleg: null, ohne_beleg: true });
  const { rs } = rechne([kauf('A', 100, 1000, [d, o]), kauf('A', 100, 1000, [d])], { A: [10, 10, 10, 10] });
  assert.deepEqual(zahlungen(rs).map(z => [z.tag, z.b, z.n, z.ohne, [...z.belege]]), [['2025-12-30', 10, 10, true, []], ['2025-06-02', 100, 80, false, ['dok/7']]]);
});

// „Zuletzt eingegangen“ (Übersicht) und „Zuletzt“ (Dividenden & Zinsen) nennen dieselben Zahlungen: eine Funktion, in keiner Ansicht eine eigene
test('beide Seiten nehmen die Zahlungen aus rechnen.js', () => {
  for (const seite of ['uebersicht', 'ertraege']) {
    const text = fs.readFileSync(path.join(OBERFLAECHE, 'js', 'ansichten', seite + '.js'), 'utf8');
    assert.match(text, /import \{[^}]*\bzahlungen\b[^}]*\} from '\.\.\/rechnen\.js';/, seite);
    assert.doesNotMatch(text, /function zahlungen\(/, seite);
  }
});

test('fehlende Belege zählen als Buchungen: zwei am selben Tag sind zwei, eine aus zwei Käufen ist eine, eine vermerkte keine', () => {
  const o = { ohne_beleg: true, korrigiert: [] }, a = ertrag('dividende', 10, 10, 0, o), b = ertrag('dividende', 5, 5, 0, o), c = ertrag('dividende', 5, 5, 0, { ohne_beleg: true, korrigiert: ['beleg_erwartet'] });
  const { rs } = rechne([kauf('A', 10, 1000, [a, b, c]), kauf('A', 10, 1000, [a])], { A: [100, 100, 100, 100] }), l = zahlungen(rs);
  assert.deepEqual([l.length, l[0].fehlt.size, belegeOhne(rs.flatMap(r => r.ertIn))], [1, 2, 2]);
});
