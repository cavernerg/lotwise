import assert from 'node:assert/strict';
import { test } from 'node:test';
import { sortiert } from '../../oberflaeche/js/ui/sortieren.js';

const l = [{ n: 'b', z: 2 }, { n: 'Ä', z: null }, { n: 'c', z: 10 }, { n: 'a', z: 2 }], wert = { n: x => x.n, z: x => x.z }, namen = o => sortiert(l, o, wert).map(x => x.n).join('');
test('Sortieren: Leeres steht hinten, Gleiches behält die Reihenfolge, Umlaute stehen richtig', () => {
  assert.equal(namen({ sort: 'z', dir: 'auf' }), 'bacÄ');
  assert.equal(namen({ sort: 'z', dir: 'ab' }), 'cbaÄ');
  assert.equal(namen({ sort: 'n', dir: 'auf' }), 'aÄbc');
});
