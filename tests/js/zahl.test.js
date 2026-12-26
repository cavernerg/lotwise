// Zahleneingabe in Masken (mehrdeutige Zahlen führen zur Rückfrage): deutsch, englisch, mit und ohne Tausenderpunkt.
import test from 'node:test';
import assert from 'node:assert/strict';
import { csvZelle, leseZahl } from '../../oberflaeche/js/zahl.js';

const wert = (s, art = 'betrag') => { const r = leseZahl(s, art); assert.equal(r.ok, true, `${s}: ${JSON.stringify(r)}`); return r.wert; };
const fehler = (s, art = 'betrag') => { const r = leseZahl(s, art); assert.equal(r.ok, false, s); return r; };

test('1.080,00 und 1080,00 und 1080.00 sind dasselbe', () => {
  for (const s of ['1.080,00', '1080,00', '1080.00', '1080', '1 080,00', '1 080,00', '1 080,00', '1080,00 €', '€ 1080', "1'080.00", '1,080.00', ' 1080,0 '])
    assert.equal(wert(s), 1080, s);
});

test('1.080 als Stückzahl ist mehrdeutig: Rückfrage mit beiden Lesarten', () => {
  const r = fehler('1.080', 'stueck');
  assert.deepEqual(r.mehrdeutig, [1.08, 1080]);
  assert.deepEqual(fehler('12.500', 'betrag').mehrdeutig, [12.5, 12500]);
  assert.deepEqual(fehler('1,080', 'stueck').mehrdeutig, [1.08, 1080]);
});

test('eindeutige Schreibweisen ohne Rückfrage', () => {
  assert.equal(wert('1.080.000', 'stueck'), 1080000);
  assert.equal(wert('1.080.000,5'), 1080000.5);
  assert.equal(wert('1,5'), 1.5);
  assert.equal(wert('1.5'), 1.5);
  assert.equal(wert('0.125', 'stueck'), 0.125);
  assert.equal(wert('0,125', 'stueck'), 0.125);
  assert.equal(wert('1.0800', 'kurs'), 1.08);
  assert.equal(wert(',5'), 0.5);
  assert.equal(wert('12.34'), 12.34);
  assert.equal(wert('2,123456', 'stueck'), 2.123456);
});

test('Vorzeichen: Minus in beiden Schreibweisen, Plus erlaubt', () => {
  assert.equal(wert('-45,00'), -45);
  assert.equal(wert('−45,00'), -45);
  assert.equal(wert('+12,34'), 12.34);
});

test('zu viele Nachkommastellen werden nie still gerundet', () => {
  assert.equal(fehler('10,555').fehler, 'stellen');
  assert.equal(fehler('1,1234567', 'stueck').fehler, 'stellen');
  assert.equal(wert('1,123456789', 'kurs'), 1.123456789);
});

test('Unsinn wird abgelehnt', () => {
  for (const s of ['abc', '1,2,3,4', '1.2.3', '1..0', '1,,0', '1e5', 'Infinity', 'NaN', '0x10', '1.08,0.5', '1,080.00,5', '12,34.5', '1.23,4.5', '--5', '5-', '1 2'])
    assert.equal(leseZahl(s, 'betrag').ok, false, s);
});

test('leeres Feld ist kein Fehler, nur leer', () => {
  assert.deepEqual(leseZahl('', 'betrag'), { ok: false, leer: true });
  assert.deepEqual(leseZahl('  ', 'stueck'), { ok: false, leer: true });
});

test('Tausendergruppen müssen dreistellig sein', () => {
  assert.equal(leseZahl('1.08,00', 'betrag').ok, false);
  assert.equal(leseZahl('10.80.00', 'betrag').ok, false);
  assert.equal(leseZahl('1.0800,00', 'betrag').ok, false);
});

test('Zelle einer CSV-Datei: Formeln entschärft, Zahlen bleiben Zahlen (wie im Server)', () => {
  for (const s of ['=1+1', '+a', '-a', '@x', '\t=1+1', '\r=1', "'=1", '-1+2']) assert.equal(csvZelle(s), "'" + s);
  for (const s of ['-12,3', '-12.3', '+5', '7', 'Nordlicht AG', "'n Abend", '']) assert.equal(csvZelle(s), s);
  assert.equal(csvZelle(null), ''); assert.equal(csvZelle(-3), '-3');
});
