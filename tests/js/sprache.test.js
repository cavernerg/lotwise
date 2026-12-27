// Zahlen, Tage und Uhrzeiten stehen immer in deutscher Schreibweise, gleich, welche Sprache der Browser hat.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { OBERFLAECHE } from './helfer.js';

test('keine Schreibweise ohne feste Sprache', () => {
  const dateien = fs.readdirSync(OBERFLAECHE, { recursive: true }).filter(f => f.endsWith('.js'));
  assert.ok(dateien.length > 30);
  for (const f of dateien) {
    const text = fs.readFileSync(path.join(OBERFLAECHE, f), 'utf8');
    const offen = [...text.matchAll(/\.toLocale(?:Date|Time|Upper|Lower)?(?:String|Case)\((?!'(?:de-DE|sv)')|\bIntl\.\w+\((?!'de-DE'|\['de'\])|navigator\.languages?\b/g)].map(m => text.slice(m.index, m.index + 60));
    assert.deepEqual(offen, [], f);
  }
});
