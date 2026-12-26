// Die schnellere Suche nach der Rendite (rechnen.js: schnelleRendite) gibt Bit für Bit dasselbe wie der Rechenkern, mit einem Bruchteil
// der Potenzen: je Tag eine statt je Zahlung, und Schluss, sobald sich das Intervall nicht mehr teilen lässt.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { DepotEngine } from '../../oberflaeche/js/engine.js';
import { schnelleRendite } from '../../oberflaeche/js/rechnen.js';

const alt = DepotEngine({ tage: ['2020-01-01'], stand: '2020-01-01', kurse: {}, index: {}, tranchen: [] }), neu = schnelleRendite(alt);
let saat = 7;
const zufall = () => (saat = (saat * 1103515245 + 12345) % 2147483648) / 2147483648;
const fluesse = (n, tage) => Array.from({ length: n }, () => [18000 + Math.floor(zufall() * tage), (zufall() < 0.5 ? -1 : 1) * Math.round(zufall() * 1e6) / 100]);

test('xirr bitgleich mit dem Rechenkern', () => {
  let gefunden = 0;
  for (let i = 0; i < 1500; i++) {
    const f = fluesse(1 + Math.floor(zufall() * 40), [1, 30, 400, 7000][i % 4]), a = alt.xirr(f);
    assert.ok(Object.is(neu.xirr(f), a), JSON.stringify(f));
    if (a != null) gefunden++;
  }
  assert.ok(gefunden > 300);
});

test('Randfälle bitgleich', () => {
  for (const f of [[], [[1, 0]], [[1, -100]], [[1, -100], [1, 100]], [[1, -100], [366, 100]], [[1, -100], [366, 0]], [[1, -100], [366, 1e-9]], [[1, -1], [2, 1e9]],
    [[5, 100], [1, -100], [5, -3], [1, 4]], [[1, -100], [366, NaN]], [[1, -100], [731, 121]]])
    assert.ok(Object.is(neu.xirr(f), alt.xirr(f)), JSON.stringify(f));
});

test('pa und paIdx merken sich ihr Ergebnis wie im Rechenkern', () => {
  const f = [[1, -100], [366, 110]], i = [[1, -100], [366, 105]];
  assert.ok(Object.is(neu.pa({ fl: f }), alt.pa({ fl: f })));
  for (const g of [{ idxFl: i }, { idx: { fl: i } }, { idxFl: [] }, {}]) assert.ok(Object.is(neu.paIdx({ ...g }), alt.paIdx({ ...g })));
  assert.equal(neu.pa({ fl: f, _pa: 5 }), 5);
  assert.equal(neu.paIdx({ idxFl: i, _paI: null }), null);
});

test('höchstens ein Fünftel der Potenzen', () => {
  const f = fluesse(3000, 700), pow = Math.pow;
  const zaehle = E => { let n = 0; Math.pow = (a, b) => { n++; return pow(a, b); }; try { E.xirr([[17000, -1e9], ...f, [18800, 1.1e9]]); } finally { Math.pow = pow; } return n; };
  const a = zaehle(alt), b = zaehle(neu);
  assert.ok(a > 500_000 && b * 5 < a, `${b} statt ${a}`);
});
