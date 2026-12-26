// Diagramme: Fläche zwischen zwei Linien und Abstand der Beschriftungen (reine Funktionen)
import test from 'node:test';
import assert from 'node:assert/strict';
import { abstandHalten, flaechen } from '../../oberflaeche/js/ui/diagramme.js';

test('Fläche: am Schnittpunkt wechselt sie von Plus nach Minus', () => {
  const f = flaechen([10, 20, 0], [10, 10, 10]);
  assert.deepEqual(f.map(x => x.plus), [true, false]);
  assert.deepEqual(f[0].punkte, [[0, 10], [1, 20], [1.5, 10], [1.5, 10], [1, 10], [0, 10]]);
  assert.deepEqual(f[1].punkte, [[1.5, 10], [2, 0], [2, 10], [1.5, 10]]);
});
test('Fläche: Lücken trennen, gleiche Linien ergeben keine', () => {
  assert.deepEqual(flaechen([1, 1], [1, 1]), []);
  assert.deepEqual(flaechen([2, 2, null, 2, 2], [1, 1, 1, 1, 1]).map(f => f.punkte.length), [4, 4]);
});
test('Beschriftungen am Linienende halten Abstand und bleiben im Bild', () => {
  assert.deepEqual(abstandHalten([[50, 'b'], [48, 'a'], [120, 'c']], 16, 200).map(x => x[0]), [48, 64, 120]);
  assert.deepEqual(abstandHalten([[100, 'a'], [100, 'b']], 16, 100).map(x => x[0]), [84, 100]);
});
