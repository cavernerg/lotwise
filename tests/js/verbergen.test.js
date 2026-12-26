// „Beträge verbergen“: ein Schalter, den die Formatierer beachten; gemerkt im Browser (nur die Einstellung).
import test from 'node:test';
import assert from 'node:assert/strict';

const speicher = new Map();
globalThis.localStorage = { getItem: k => speicher.has(k) ? speicher.get(k) : null, setItem: (k, v) => speicher.set(k, String(v)) };
const { VERBORGEN, eur, kompakt, ohneBetraege, pct, stk, betrag, datum } = await import('../../oberflaeche/js/format.js');
const { verbergenSetzen } = await import('../../oberflaeche/js/thema.js');

test('verborgen: Beträge und Stückzahlen als fester Platzhalter, Prozent und Datum bleiben', () => {
  verbergenSetzen(false);
  assert.equal(eur(1234.5), '1.234,50 €');
  assert.equal(stk(12.5), '12,5');
  verbergenSetzen(true);
  assert.equal(VERBORGEN.an, true);
  const platz = eur(1);
  assert.ok(!/\d/.test(platz), platz);
  for (const v of [0, 7, 1234.56, -98765432.1]) {
    assert.equal(eur(v), platz); assert.equal(eur(v, 0, true), platz); assert.equal(kompakt(v), platz);
    assert.ok(!/\d/.test(stk(v)) && stk(v) === stk(1)); assert.ok(!/\d/.test(betrag(v)));
  }
  assert.equal(pct(0.123), '+12,3 %');
  assert.equal(datum('2026-12-21'), '21.12.2026');
  verbergenSetzen(false);
  assert.equal(eur(7), '7,00 €');
});

test('Texte vom Server: Beträge und Stückzahlen ersetzt, Kurse je Stück, Prozente und Datum bleiben', () => {
  const s = ohneBetraege('Bank 40 Stück, App 10 Stk. am 30.09.2026; Einstand 1.234,56 € statt 980 EUR (98.4000 EUR je Stück), Abweichung 12,5 %; −7,00 €');
  assert.ok(!/\d[\d.,]*\s?(€|Stück|Stk)/.test(s.replace('98.4000 EUR je Stück', '')), s);
  for (const bleibt of ['30.09.2026', '98.4000 EUR je Stück', '12,5 %']) assert.ok(s.includes(bleibt), bleibt + ' in ' + s);
});

test('der Schalter übersteht Neuladen (localStorage, nur die Einstellung)', async () => {
  verbergenSetzen(true);
  assert.equal(speicher.get('lotwise.verborgen'), '1');
  VERBORGEN.an = false;                                  // wie ein frischer Start
  await import('../../oberflaeche/js/thema.js?neu');     // liest beim Laden die Einstellung, vor dem ersten Zeichnen
  assert.equal(VERBORGEN.an, true);
  assert.deepEqual([...speicher.values()].filter(v => v !== '0' && v !== '1' && !['system', 'hell', 'dunkel'].includes(v)), []);
  verbergenSetzen(false);
  assert.equal(speicher.get('lotwise.verborgen'), '0');
});

test('gemeinsame Fallliste (tests/faelle_verbergen.json): Schreibweisen von Kontoauszügen', async () => {
  const fs = await import('node:fs');
  const { faelle } = JSON.parse(fs.readFileSync(new URL('../faelle_verbergen.json', import.meta.url), 'utf8'));
  assert.ok(faelle.length >= 10);
  for (const f of faelle) {
    const s = ohneBetraege(f.text);
    for (const w of f.weg) assert.ok(!s.includes(w), `${w} steht noch in ${s}`);
    for (const b of f.bleibt) assert.ok(s.includes(b), `${b} fehlt in ${s}`);
  }
});
